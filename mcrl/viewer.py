"""Play or export local episode poses in the dedicated Minecraft spectator world."""
import argparse
import base64
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import time

from .bridge import Client
from .replay import read_episode


def catalog(archive, after=0):
    with sqlite3.connect(Path(archive).resolve().as_uri()+"?mode=ro",uri=True) as db:
        return db.execute("""SELECT e.id,json_extract(header,'$.track'),outcome,ticks,json_extract(header,'$.model'),
            COALESCE(group_concat(h.label,', '),'') FROM episodes e LEFT JOIN highlights h ON e.id=h.episode
            WHERE e.id>? GROUP BY e.id ORDER BY e.id""",(after,)).fetchall()


class Viewer:
    def __init__(self,archive,episodes,port=47186,*,show_start=True):
        if not 1<=len(episodes)<=4:
            raise ValueError("Select one to four episodes")
        with sqlite3.connect(Path(archive).resolve().as_uri()+"?mode=ro",uri=True) as db:
            self.runs = [read_episode(db,int(i)) for i in episodes]
        geometry = self.runs[0][0]["geometry"]
        def surfaces(g):
            return {k:v for k,v in g.items() if k not in ("start","name")}
        if any(surfaces(h["geometry"])!=surfaces(geometry) for h,_,_ in self.runs):
            raise ValueError("Ghosts must share course geometry")
        self.length = max(len(frames) for _,_,frames in self.runs)
        self.client = Client(port)
        try:
            health = self.client.request("HEALTH_CHECK")
            if not health["ready"] or health.get("discipline")!="replay":
                raise ValueError("Open the dedicated replay world on the selected port")
            self.client.request("VIEW_LOAD",geometry=geometry)
            if show_start:
                self.seek(0)
        except BaseException:
            self.close()
            raise

    def seek(self,tick):
        if not 0<=tick<=self.length:
            raise ValueError("Tick outside this replay")
        actors = []
        for header,_,frames in self.runs:
            f = frames[min(tick,len(frames))-1] if tick and frames else header["start"]
            boat = header["discipline"]=="iceboat"
            actors.append(dict(boat=boat,pose=[*f["pos"],f["yaw"],f["pitch"]],
                               sneak=not boat and bool(f["action"] & 64)))
            if boat:
                actors.append(dict(boat=False,pose=f["rider"][:5]))
        result = self.client.request("VIEW_FRAME",actors=actors)
        if result["actors"]!=len(actors):
            raise RuntimeError("Ghost count differs from the selected episodes")
        return result.get("ids",[])

    def export(self,output,start=0,end=None,on_frame=None):
        output = Path(output)
        end = self.length if end is None else end
        if not 0<=start<=end<=self.length:
            raise ValueError("Clip bounds are outside this replay")
        if output.suffix.lower()!=".mp4" or output.exists():
            raise ValueError("Choose a new .mp4 output file")
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("FFmpeg is required for video export")
        cmd = [ffmpeg,"-hide_banner","-loglevel","error","-n","-f","image2pipe","-framerate","20",
               "-vcodec","png","-i","pipe:0","-c:v","libx264","-pix_fmt","yuv420p",
               "-movflags","+faststart",str(output)]
        process = subprocess.Popen(cmd,stdin=subprocess.PIPE)
        try:
            self.seek(start)
            # The first render of a freshly loaded course can require chunk mesh uploads.
            time.sleep(.8)
            for tick in range(start,end+1):
                self.seek(tick)
                process.stdin.write(self.capture())
                if on_frame is not None:
                    on_frame(tick-start+1)
            process.stdin.close()
            if process.wait()!=0:
                raise RuntimeError("FFmpeg failed to encode the replay")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        return dict(frames=end-start+1,fps=20,path=str(output))

    def capture(self):
        response = self.client.request("VIEW_CAPTURE")
        return base64.b64decode(response["png"],validate=True)

    def play(self,speed=1.):
        if speed<=0:
            raise ValueError("Playback speed must be positive")
        start = time.monotonic()
        for tick in range(self.length+1):
            time.sleep(max(0,start+tick/(20*speed)-time.monotonic()))
            self.seek(tick)

    def record_flashback(self,speed):
        self.client.request("VIEW_FLASHBACK",start=True)
        try:
            # Spawn after recording starts so the archive gets the full entity spawn packet.
            time.sleep(.75)
            ids=self.seek(0)
            if not ids:
                raise RuntimeError("Flashback requires server-tracked replay actors")
            deadline=time.monotonic()+3
            while self.client.request("VIEW_ACTORS",ids=ids)["present"]!=len(ids):
                if time.monotonic()>deadline:
                    raise RuntimeError("Replay actors did not arrive in the Flashback client")
                time.sleep(.1)
            self.play(speed)
            time.sleep(.25)
        finally:
            result = self.client.request("VIEW_FLASHBACK",start=False)
        return result["directory"]

    def close(self):
        self.client.close()


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("episodes",type=int,nargs="*")
    parser.add_argument("--port",type=int,default=47186)
    export = parser.add_mutually_exclusive_group()
    export.add_argument("--video",type=Path)
    export.add_argument("--flashback",action="store_true",help="Save an editable Flashback recording in the viewer profile")
    parser.add_argument("--speed",type=float,default=1.)
    args = parser.parse_args()
    if not args.episodes:
        for row in catalog(args.archive):
            print(*row,sep="\t")
    else:
        if args.speed<=0:
            parser.error("--speed must be positive")
        viewer = Viewer(args.archive,args.episodes,args.port,show_start=not args.flashback)
        try:
            if args.video:
                print(json.dumps(viewer.export(args.video)))
            elif args.flashback:
                print(viewer.record_flashback(args.speed))
            else:
                viewer.play(args.speed)
        finally:
            viewer.close()
