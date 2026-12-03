"""Serve a local replay editor and render edits in the Minecraft spectator client."""
import argparse
import base64
import binascii
from functools import lru_cache, partial
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import shutil
import sqlite3
import threading
import uuid
from urllib.parse import parse_qs, urlsplit

from PIL import Image, UnidentifiedImageError

from . import replay
from .bridge import BridgeError
from .viewer import VIDEO_FRAME_RATES, Viewer, catalog, course_surface, frame_count, load_runs


WEB = Path(__file__).with_name("studio_web")
ASSETS = {
    "/": ("index.html","text/html"),
    "/studio.css": ("studio.css","text/css"),
    "/studio.js": ("studio.js","text/javascript"),
}


def integer(value, low, high, label):
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"{label} muss zwischen {low} und {high} liegen.")
    return value


def selection(body):
    values = body.get("episodes")
    if values is None:
        values = [body.get("episode")]
    if not isinstance(values,list) or not 1<=len(values)<=4:
        raise ValueError("Wähle ein bis vier Versuche.")
    episodes = tuple(integer(value,1,2**53-1,"Versuch") for value in values)
    if len(set(episodes))!=len(episodes):
        raise ValueError("Ein Versuch kann nur einmal ausgewählt werden.")
    return episodes


@lru_cache(maxsize=8)
def skin_png(encoded):
    try:
        with Image.open(BytesIO(base64.b64decode(encoded, validate=True)), formats=["PNG"]) as image:
            if image.size != (64, 64):
                raise ValueError("Der Skin muss 64 × 64 Pixel groß sein.")
            clean = BytesIO()
            image.convert("RGBA").save(clean, "PNG")
            return base64.b64encode(clean.getvalue()).decode("ascii")
    except (binascii.Error, UnidentifiedImageError, OSError, Image.DecompressionBombError) as error:
        raise ValueError("Der Skin konnte nicht als PNG gelesen werden.") from error


def scene(value):
    if not isinstance(value, dict):
        raise ValueError("Ungültige Szeneneinstellungen.")
    shot = value.get("shot", "follow")
    if shot not in ("wide", "follow"):
        raise ValueError("Ungültige Kameraperspektive.")
    shaders = value.get("shaders")
    slim = value.get("slim", False)
    if (shaders is not None and type(shaders) is not bool) or type(slim) is not bool:
        raise ValueError("Ungültige Skin- oder Shader-Auswahl.")
    encoded = value.get("skin")
    if encoded is not None:
        if not isinstance(encoded, str) or len(encoded) > 65536:
            raise ValueError("Wähle einen Minecraft-Skin als 64 × 64 PNG.")
        encoded = skin_png(encoded)
    return dict(time=integer(value.get("time", 6000),0,23999,"Tageszeit"), shot=shot,
                shaders=shaders, slim=slim, skin=encoded)


class Studio:
    def __init__(self, archives, port, output, preferred):
        self.archives = [path.resolve(strict=True) for path in archives]
        self.port = port
        self.output = output.resolve()
        self.preferred = preferred
        self.render_lock = threading.Lock()
        self.job_lock = threading.Lock()
        self.viewer = self.key = self.look = None
        self.look_status = {}
        self.jobs = {}

    def archive(self, index):
        return self.archives[integer(index,0,len(self.archives)-1,"Archiv")]

    def episode(self,index,episode):
        path = self.archive(index)
        integer(episode,1,2**53-1,"Versuch")
        with sqlite3.connect(path.as_uri()+"?mode=ro",uri=True) as db:
            header,outcome,frames = replay.read_episode(db,episode)
        points = [dict(tick=0,pos=header["start"]["pos"],events=0,action=0,reward=0.)]
        for frame in frames:
            points.append(dict(tick=frame["tick"],pos=frame["pos"],events=frame["events"],
                               action=frame["action"],reward=sum(frame["parts"].values())))
        return dict(id=episode,track=header["track"],discipline=header["discipline"],
                    stage=header.get("stage"),outcome=outcome,geometry=header["geometry"],
                    surface=hashlib.sha256(replay.canonical(course_surface(header["geometry"])).encode()).hexdigest(),
                    model=header.get("model"),frames=points)

    def close(self):
        if self.viewer:
            self.viewer.close()
        self.viewer = self.key = self.look = None

    def prepare(self,index,episodes,look):
        if self.key!=(index,episodes):
            self.close()
            self.viewer = Viewer(self.archive(index),episodes,self.port,show_start=False)
            self.key = (index,episodes)
        if self.look!=look:
            self.look_status = self.viewer.client.request("VIEW_STYLE", **look)
            self.look = look
        return self.viewer

    def frame(self,body):
        look = scene(body["scene"])
        episodes = selection(body)
        if not self.render_lock.acquire(blocking=False):
            raise RuntimeError("Der Minecraft-Renderer ist beschäftigt.")
        try:
            viewer = self.prepare(body["archive"],episodes,look)
            tick = body["tick"]
            if type(tick) not in (int,float) or not 0<=tick<=viewer.length:
                raise ValueError("Der Bildzeitpunkt liegt außerhalb der ausgewählten Versuche.")
            image = viewer.capture(tick)
            return image,dict(self.look_status,ghosts=len(episodes))
        except (ConnectionError, OSError) as error:
            self.close()
            raise RuntimeError(f"Der Minecraft-Zuschauer auf Port {self.port} antwortet gerade nicht.") from error
        except BridgeError:
            self.close()
            raise
        finally:
            self.render_lock.release()

    def export(self,body):
        if not shutil.which("ffmpeg"):
            raise RuntimeError("Für MP4-Export muss FFmpeg im PATH verfügbar sein.")
        look = scene(body["scene"])
        index,episodes = body["archive"],selection(body)
        runs = load_runs(self.archive(index),episodes)
        end_tick = max(len(frames) for _,_,frames in runs)
        start = integer(body["start"],0,end_tick,"Clip-Start")
        end = integer(body["end"],start,end_tick,"Clip-Ende")
        fps = body.get("fps",60)
        if type(fps) is not int or fps not in VIDEO_FRAME_RATES:
            raise ValueError("Wähle 20, 30 oder 60 FPS.")
        with self.job_lock:
            if any(job["state"]=="rendering" for job in self.jobs.values()):
                raise RuntimeError("Ein Export läuft bereits.")
            if len(self.jobs)>=20:
                self.jobs.pop(next(iter(self.jobs)))
            ident = uuid.uuid4().hex[:12]
            name = f"replay-{'-'.join(map(str,episodes))}-{start}-{end}-{fps}fps-{ident}.mp4"
            self.jobs[ident] = dict(state="rendering",frames=0,total=frame_count(start,end,fps),
                                    fps=fps,ghosts=len(episodes),file=name)
        threading.Thread(target=self.render_clip,args=(ident,index,episodes,look,start,end,fps,name),
                         daemon=True).start()
        return ident

    def render_clip(self,ident,index,episodes,look,start,end,fps,name):
        def update(**fields):
            with self.job_lock:
                self.jobs[ident].update(fields)
        try:
            self.output.mkdir(parents=True,exist_ok=True)
            with self.render_lock:
                viewer = self.prepare(index,episodes,look)
                try:
                    viewer.export(self.output/name,start,end,lambda count: update(frames=count),fps=fps)
                except (ConnectionError, OSError, BridgeError):
                    self.close()
                    raise
            update(state="done",url=f"/export/{ident}")
        except (OSError,ValueError,RuntimeError) as error:
            update(state="error",error=str(error))

    def job(self,ident):
        with self.job_lock:
            if ident not in self.jobs:
                raise ValueError("Dieser Export ist nicht mehr in der Sitzung.")
            return dict(self.jobs[ident])


class Handler(BaseHTTPRequestHandler):
    def __init__(self,*args,studio,**kwargs):
        self.studio = studio
        super().__init__(*args,**kwargs)

    def log_message(self,format,*args):
        if len(args)>1 and str(args[1]).startswith("5"):
            super().log_message(format,*args)

    def allowed(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        return (host in (f"127.0.0.1:{port}",f"localhost:{port}") and
                self.headers.get("Origin") in (None,f"http://{host}"))

    def headers_for(self,status,mime,length,extra=None):
        self.send_response(status)
        self.send_header("Content-Type",mime)
        self.send_header("Content-Length",str(length))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' blob: data:; frame-ancestors 'none'")
        for key,value in (extra or {}).items():
            self.send_header(key,value)
        self.end_headers()

    def send(self,data,mime,status=200,extra=None):
        self.headers_for(status,mime,len(data),extra)
        self.wfile.write(data)

    def send_json(self,value,status=200):
        self.send(json.dumps(value,ensure_ascii=False).encode(), "application/json; charset=utf-8",status)

    def do_GET(self):
        if not self.allowed():
            self.send_json({"error":"Nur der lokale Editor ist erlaubt."},403)
            return
        parsed = urlsplit(self.path)
        query = parse_qs(parsed.query)
        try:
            if parsed.path in ASSETS:
                name,mime = ASSETS[parsed.path]
                self.send((WEB/name).read_bytes(),mime+"; charset=utf-8")
            elif parsed.path=="/api/session":
                self.send_json(dict(archives=[f"{p.parent.name} · {p.stem}" for p in self.studio.archives],
                                    episode=self.studio.preferred))
            elif parsed.path=="/api/episodes":
                self.send_json(catalog(self.studio.archive(int(query["archive"][0]))))
            elif parsed.path=="/api/episode":
                self.send_json(self.studio.episode(int(query["archive"][0]),int(query["id"][0])))
            elif parsed.path=="/api/export":
                self.send_json(self.studio.job(query["id"][0]))
            elif parsed.path.startswith("/export/"):
                job = self.studio.job(parsed.path.removeprefix("/export/"))
                if job["state"]!="done":
                    raise ValueError("Der Clip wird noch gerendert.")
                path = self.studio.output/job["file"]
                with path.open("rb") as file:
                    self.headers_for(200,"video/mp4",path.stat().st_size,
                                     {"Content-Disposition":f'attachment; filename="{path.name}"'})
                    shutil.copyfileobj(file,self.wfile)
            else:
                self.send_json({"error":"Seite nicht gefunden."},404)
        except (KeyError,ValueError,sqlite3.Error) as error:
            self.send_json({"error":str(error)},400)
        except (BrokenPipeError,ConnectionResetError):
            pass

    def do_POST(self):
        if not self.allowed():
            self.send_json({"error":"Nur der lokale Editor ist erlaubt."},403)
            return
        try:
            length = int(self.headers.get("Content-Length","0"))
            if not 0<length<=90000 or self.headers.get_content_type()!="application/json":
                raise ValueError("Ungültige Editor-Anfrage.")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body,dict):
                raise ValueError("Ungültige Editor-Anfrage.")
            if self.path=="/api/frame":
                image,status = self.studio.frame(body)
                self.send(image,"image/png",extra={
                    "X-MCRL-Iris":str(int(status["iris"])),
                    "X-MCRL-Shaders":str(int(status["shaders_active"])),
                    "X-MCRL-Ghosts":str(status["ghosts"]),
                })
            elif self.path=="/api/export":
                self.send_json({"id":self.studio.export(body)},202)
            else:
                self.send_json({"error":"Aktion nicht gefunden."},404)
        except (ValueError,KeyError,TypeError,sqlite3.Error) as error:
            self.send_json({"error":str(error)},400)
        except (BrokenPipeError,ConnectionResetError):
            pass
        except (OSError,RuntimeError) as error:
            self.send_json({"error":str(error)},503)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive",required=True,type=Path,action="append")
    parser.add_argument("--viewer-port",type=int,default=47186)
    parser.add_argument("--port",type=int,default=8765)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--episode",type=int)
    args = parser.parse_args()
    studio = Studio(args.archive,args.viewer_port,args.output,args.episode)
    with ThreadingHTTPServer(("127.0.0.1",args.port),partial(Handler,studio=studio)) as server:
        print(f"Replay Studio: http://127.0.0.1:{server.server_port}",flush=True)
        try:
            server.serve_forever()
        finally:
            with studio.render_lock:
                studio.close()


if __name__=="__main__":
    main()
