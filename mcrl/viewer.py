"""Play or export local episode poses in the dedicated Minecraft spectator world."""
import argparse
import base64
import json
import math
from pathlib import Path
import shutil
import sqlite3
import subprocess
import time

from .bridge import Client
from .replay import read_episode

TICKS_PER_SECOND = 20
VIDEO_FRAME_RATES = (20,30,60)


def course_surface(geometry):
    return {key:value for key,value in geometry.items() if key not in ("start","name")}


def load_runs(archive,episodes):
    if not 1<=len(episodes)<=4 or len(set(episodes))!=len(episodes):
        raise ValueError("Wähle ein bis vier verschiedene Versuche.")
    with sqlite3.connect(Path(archive).resolve().as_uri()+"?mode=ro",uri=True) as db:
        runs = [read_episode(db,int(episode)) for episode in episodes]
    surface = course_surface(runs[0][0]["geometry"])
    if any(course_surface(header["geometry"])!=surface for header,_,_ in runs[1:]):
        raise ValueError("Ghosts brauchen dieselbe Streckengeometrie.")
    return runs


def frame_count(start,end,fps):
    return math.ceil((end-start+1)*fps/TICKS_PER_SECOND)


def angle_delta(start,end):
    return (end-start+180)%360-180


def interpolated_pose(left,right,amount):
    return [a+(b-a)*amount for a,b in zip(left[:3],right[:3])] + [
        a+angle_delta(a,b)*amount for a,b in zip(left[3:5],right[3:5])
    ]


def parkour_motion(start,frames):
    """Rebuild the 1.21.1 player gait and torso heading from tick positions."""
    phase = stride = 0.
    body_yaw = start["yaw"]
    motion = [(phase,stride,body_yaw)]
    prev_x,_,prev_z = start["pos"]
    for frame in frames:
        x,_,z = frame["pos"]
        dx,dz = x-prev_x,z-prev_z
        distance = math.hypot(dx,dz)
        stride += (min(1.,4.*distance)-stride)*.4
        phase += stride
        # LivingEntity follows movement gradually and keeps facing forward when stepping backwards.
        if distance > .05:
            movement_yaw = math.degrees(math.atan2(dz,dx))-90.
            head_yaw = angle_delta(0.,frame["yaw"])
            if 95.<abs(head_yaw-movement_yaw)<265.:
                movement_yaw -= 180.
            body_yaw += .3*angle_delta(body_yaw,movement_yaw)
        head_offset = angle_delta(body_yaw,frame["yaw"])
        body_yaw += head_offset-max(-50.,min(50.,head_offset))
        motion.append((phase,stride,body_yaw))
        prev_x,prev_z = x,z
    return motion


def actor_poses(header,frames,tick,episode,*,color=0,labels=False,motion=None):
    tick = min(tick,len(frames))
    lower = int(tick)
    left = frames[lower-1] if lower else header["start"]
    amount = tick-lower
    right = frames[lower] if amount else left
    pose = interpolated_pose([*left["pos"],left["yaw"],left["pitch"]],
                             [*right["pos"],right["yaw"],right["pitch"]],amount)
    boat = header["discipline"]=="iceboat"
    style = dict(label=f"#{episode}",color=color)
    actors = [dict(boat=boat,pose=pose,sneak=not boat and bool(left["action"] & 64),
                   show_label=labels and not boat,**style)]
    if motion is not None:
        right_index = lower+bool(amount)
        phase,stride,body_yaw = (a+(b-a)*amount for a,b in zip(motion[lower],motion[right_index]))
        actors[0]["motion"] = dict(phase=phase,stride=stride,body_yaw=body_yaw,tick=tick)
    if boat:
        actors.append(dict(boat=False,pose=interpolated_pose(left["rider"],right["rider"],amount),
                           show_label=labels,**style))
    return actors


def catalog(archive, after=0):
    with sqlite3.connect(Path(archive).resolve().as_uri()+"?mode=ro",uri=True) as db:
        return db.execute("""SELECT e.id,json_extract(header,'$.track'),outcome,ticks,json_extract(header,'$.model'),
            COALESCE(group_concat(h.label,', '),'') FROM episodes e LEFT JOIN highlights h ON e.id=h.episode
            WHERE e.id>? GROUP BY e.id ORDER BY e.id""",(after,)).fetchall()


class Viewer:
    def __init__(self,archive,episodes,port=47186,*,show_start=True):
        self.episodes = list(episodes)
        self.runs = load_runs(archive,self.episodes)
        self.motion = [parkour_motion(header["start"],frames) if header["discipline"]=="parkour" else None
                       for header,_,frames in self.runs]
        geometry = self.runs[0][0]["geometry"]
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

    def frame(self,tick,*,capture=False):
        if not 0<=tick<=self.length:
            raise ValueError("Tick outside this replay")
        actors = []
        for color,(episode,(header,_,frames)) in enumerate(zip(self.episodes,self.runs)):
            actors.extend(actor_poses(header,frames,tick,episode,color=color,labels=len(self.runs)>1,
                                      motion=self.motion[color]))
        result = self.client.request("VIEW_FRAME",actors=actors,capture=capture)
        if result["actors"]!=len(actors):
            raise RuntimeError("Ghost count differs from the selected episodes")
        return result

    def seek(self,tick):
        return self.frame(tick).get("ids",[])

    def export(self,output,start=0,end=None,on_frame=None,*,fps=TICKS_PER_SECOND):
        output = Path(output)
        end = self.length if end is None else end
        if type(start) is not int or type(end) is not int or not 0<=start<=end<=self.length:
            raise ValueError("Clip bounds are outside this replay")
        if fps not in VIDEO_FRAME_RATES:
            raise ValueError("Wähle 20, 30 oder 60 FPS.")
        if output.suffix.lower()!=".mp4" or output.exists():
            raise ValueError("Choose a new .mp4 output file")
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("FFmpeg is required for video export")
        cmd = [ffmpeg,"-hide_banner","-loglevel","error","-n","-f","image2pipe","-framerate",str(fps),
               "-vcodec","png","-i","pipe:0","-c:v","libx264","-crf","18","-pix_fmt","yuv420p",
               "-movflags","+faststart",str(output)]
        process = subprocess.Popen(cmd,stdin=subprocess.PIPE)
        total = frame_count(start,end,fps)
        try:
            self.seek(start)
            # The first render of a freshly loaded course can require chunk mesh uploads.
            time.sleep(.8)
            for index in range(total):
                tick = min(end,start+index*TICKS_PER_SECOND/fps)
                process.stdin.write(self.capture(tick))
                if on_frame is not None:
                    on_frame(index+1)
            process.stdin.close()
            if process.wait()!=0:
                raise RuntimeError("FFmpeg failed to encode the replay")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
        return dict(frames=total,fps=fps,path=str(output))

    def capture(self,tick=None):
        response = self.frame(tick,capture=True) if tick is not None else {}
        if "png" not in response:
            response = self.client.request("VIEW_CAPTURE")
        return base64.b64decode(response["png"],validate=True)

    def play(self,speed=1.):
        if speed<=0:
            raise ValueError("Playback speed must be positive")
        start = time.monotonic()
        for tick in range(self.length+1):
            time.sleep(max(0,start+tick/(TICKS_PER_SECOND*speed)-time.monotonic()))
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
    parser.add_argument("--fps",type=int,choices=VIDEO_FRAME_RATES,default=TICKS_PER_SECOND)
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
                print(json.dumps(viewer.export(args.video,fps=args.fps)))
            elif args.flashback:
                print(viewer.record_flashback(args.speed))
            else:
                viewer.play(args.speed)
        finally:
            viewer.close()
