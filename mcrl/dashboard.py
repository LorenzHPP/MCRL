"""Local training dashboard and Minecraft replay controls. No web service or remote telemetry."""
import argparse
from collections import Counter
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from . import replay
from .parkour import DEFAULT, unpack
from .viewer import Viewer, catalog


def load_json(path,default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError,ValueError):
        return default


def keys(code):
    a,b,s,j,c,t = unpack(code)
    return " ".join(filter(None,[("","W","S")[a],("","A","D")[b],"Sprint" if s else "",
                    "Jump" if j else "","Sneak" if c else "",("","←5°","→5°","←15°","→15°")[t]])) or "Idle"


class Dashboard:
    def __init__(self,root,args):
        self.root,self.args = root,args
        self.run = args.run.resolve() if args.run else None
        self.archive = None
        self.viewer = self.trainer = self.exporter = None
        self.playing = False
        self.geometry = None
        self.last_id = 0
        self.stats = Counter()
        self.reward_sum = self.time_sum = 0.
        self.best = None
        self.trace = []
        root.title("MCRL · Local training")
        root.geometry("1000x720")
        notebook = ttk.Notebook(root)
        notebook.pack(fill="both",expand=True,padx=12,pady=10)
        training,replays,models = [ttk.Frame(notebook,padding=10) for _ in range(3)]
        for panel,label in [(training,"Training"),(replays,"Replays"),(models,"Models")]:
            notebook.add(panel,text=label)
        bar = ttk.Frame(training)
        bar.pack(fill="x")
        for label,fn in [("Open run",self.open_run),("Start…",self.new_run),("Pause",self.pause),
                         ("Resume",self.resume),("Save model…",self.save_model)]:
            ttk.Button(bar,text=label,command=self.safe(fn)).pack(side="left",padx=2)
        self.session = tk.StringVar()
        ttk.Label(training,textvariable=self.session,font=("Segoe UI",15,"bold")).pack(anchor="w",pady=(12,3))
        self.summary = tk.StringVar()
        ttk.Label(training,textvariable=self.summary,justify="left").pack(anchor="w")
        self.canvas = tk.Canvas(training,background="#122029",height=255,highlightthickness=0)
        self.canvas.pack(fill="both",expand=True,pady=8)
        self.details = tk.Text(training,height=6,wrap="word",font=("Consolas",9))
        self.details.pack(fill="x")
        rbar = ttk.Frame(replays)
        rbar.pack(fill="x")
        for label,fn in [("Open archive…",self.open_archive),("Load selected ghosts",self.load_ghosts),
                         ("Play / pause",self.toggle),("Export MP4…",self.export)]:
            ttk.Button(rbar,text=label,command=self.safe(fn)).pack(side="left",padx=2)
        self.table = ttk.Treeview(replays,columns=("id","track","outcome","ticks","model","highlights"),show="headings",selectmode="extended")
        for k,w in zip(self.table["columns"],(55,150,95,60,205,190)):
            self.table.heading(k,text=k.title())
            self.table.column(k,width=w)
        self.table.pack(fill="both",expand=True,pady=8)
        transport = ttk.Frame(replays)
        transport.pack(fill="x")
        self.tick = tk.IntVar(value=0)
        self.slider = tk.Scale(transport,from_=0,to=0,orient="horizontal",variable=self.tick,
                               command=self.safe(self.seek),label="Simulation tick")
        self.slider.pack(side="left",fill="x",expand=True)
        self.speed = tk.StringVar(value="1")
        ttk.Label(transport,text="Playback speed").pack(side="left",padx=5)
        ttk.Combobox(transport,textvariable=self.speed,values=(".25",".5","1","2","4","8"),
                     width=5,state="readonly").pack(side="left")
        self.model = tk.StringVar()
        ttk.Button(models,text="Select model…",command=self.safe(self.select_model)).pack(anchor="w")
        ttk.Label(models,textvariable=self.model).pack(anchor="w",pady=4)
        ttk.Button(models,text="Watch selected model in Minecraft",command=self.safe(self.watch)).pack(anchor="w")
        ttk.Button(models,text="Compare with another model…",command=self.safe(self.compare)).pack(anchor="w")
        self.comparison = tk.Text(models,height=20,font=("Consolas",10))
        self.comparison.pack(fill="both",expand=True,pady=10)
        self.status = tk.StringVar()
        ttk.Label(root,textvariable=self.status).pack(anchor="w",padx=20)
        self.select_run(self.run)
        self.root.after(200,self.refresh)
        self.root.protocol("WM_DELETE_WINDOW",self.close)

    def safe(self,fn):
        def guarded(*args):
            try:
                return fn(*args)
            except Exception as error:
                self.status.set(str(error))
                messagebox.showerror("MCRL",str(error),parent=self.root)
        return guarded

    def select_run(self,path):
        if self.viewer:
            self.viewer.close()
            self.viewer = None
        self.playing = False
        self.run = path
        self.last_id = 0
        self.stats.clear()
        self.reward_sum = self.time_sum = 0.
        self.best = self.geometry = None
        self.trace = []
        self.archive = None
        self.table.delete(*self.table.get_children())
        if path and (path/"training.sqlite3").exists():
            self.show_archive(path/"training.sqlite3")
        self.session.set(path.name if path else "Choose a local run")

    def open_run(self):
        path = filedialog.askdirectory()
        if path: self.select_run(Path(path))

    def launch(self,args):
        if self.trainer and self.trainer.poll() is None:
            raise RuntimeError("A local trainer is already running")
        cmd = [sys.executable,"-m","mcrl.supervise","--run",str(self.run),"--port",str(self.args.port),*args]
        for key in ("runtime","jdk"):
            if getattr(self.args,key):
                cmd.extend(["--"+key,str(getattr(self.args,key))])
        if self.args.repair_assets:
            cmd.append("--repair-assets")
        self.trainer = subprocess.Popen(cmd)
        if os.name=="nt":
            script=Path(__file__).resolve().parents[1]/"scripts"/"measure-hardware.ps1"
            subprocess.Popen(["powershell.exe","-NoProfile","-ExecutionPolicy","RemoteSigned","-File",str(script),"-Run",str(self.run),
                              "-TrainerPid",str(self.trainer.pid)],creationflags=subprocess.CREATE_NO_WINDOW)

    def new_run(self):
        from tkinter import simpledialog
        directory = filedialog.askdirectory(title="Parent directory for the new run")
        if not directory: return
        name = simpledialog.askstring("New run","Run name",parent=self.root)
        if not name: return
        if Path(name).name!=name or name in (".",".."): raise ValueError("Choose a directory name")
        source = filedialog.askopenfilename(title="Training configuration",initialdir=str(DEFAULT.parent),filetypes=[("JSON","*.json")])
        if not source: return
        settings = load_json(Path(source))
        if not settings: raise ValueError("Unable to read configuration")
        budget = simpledialog.askinteger("Training","Decision budget",initialvalue=settings["decisions"],minvalue=1)
        if budget is None: return
        if budget%settings["rollout"]: raise ValueError("Use a whole number of PPO rollouts")
        path = Path(directory)/name
        if path.exists(): raise FileExistsError(path)
        settings["decisions"] = budget
        experiment = Path(directory)/(name+".config.json")
        with experiment.open("x",encoding="utf-8") as file:
            json.dump(settings,file,indent=2)
        self.select_run(path)
        self.launch(["--config",str(experiment)])

    def pause(self):
        if self.run and (self.run/"live.json").exists() and not (self.run/"export.zip").exists():
            (self.run/"pause.request").touch()
            self.status.set("Pause requested at the next decision boundary")

    def resume(self):
        if not self.run: return
        signal = self.run/"pause.request"
        if signal.exists():
            signal.unlink()
            self.status.set("Pause released")
        elif not (self.run/"export.zip").exists() and (self.run/"manifest.json").exists():
            self.launch(["--resume","--config",str(self.manifest_config())])

    def manifest_config(self):
        path = self.run/"resume-config.json"
        path.write_text(json.dumps(load_json(self.run/"manifest.json")["config"],indent=2),encoding="utf-8")
        return path

    def save_model(self):
        if not self.run: return
        models = sorted((self.run/"checkpoints").glob("ppo-*.zip"))
        if not models: raise ValueError("No complete optimizer update yet")
        dest = filedialog.asksaveasfilename(defaultextension=".zip",initialfile=models[-1].name)
        if dest: shutil.copyfile(models[-1],dest)

    def select_model(self):
        path = filedialog.askopenfilename(initialdir=self.run,filetypes=[("SB3 model","*.zip")])
        if path: self.model.set(path)

    def watch(self):
        if self.run and self.model.get():
            subprocess.Popen([sys.executable,"-m","mcrl.watch",str(self.run),self.model.get(),"--port",str(self.args.watch_port)])

    def compare(self):
        if not self.model.get(): raise ValueError("Select the first model")
        path=filedialog.askopenfilename(initialdir=self.run,filetypes=[("SB3 model","*.zip")])
        if path:
            subprocess.Popen([sys.executable,"-m","mcrl.watch",str(self.run),self.model.get(),path,
                              "--port",str(self.args.watch_port),"--output",str(self.run/"model-comparison.json")])

    def show_archive(self,path):
        rows = catalog(path)
        self.archive = path
        selected = self.table.selection()
        self.table.delete(*self.table.get_children())
        for row in rows:
            self.table.insert("","end",iid=str(row[0]),values=row)
        self.table.selection_set([item for item in selected if self.table.exists(item)])

    def update_archive(self,path,after):
        for row in catalog(path,after):
            item=str(row[0])
            if self.table.exists(item):
                self.table.item(item,values=row)
            else:
                self.table.insert("","end",iid=item,values=row)

    def open_archive(self):
        path = filedialog.askopenfilename(initialdir=self.run,filetypes=[("MCRL archive","*.sqlite3")])
        if path: self.show_archive(Path(path))

    def load_ghosts(self):
        if self.viewer:
            self.viewer.close()
            self.viewer = None
        self.playing = False
        self.viewer = Viewer(self.archive,self.table.selection(),self.args.viewer_port)
        self.slider.configure(to=self.viewer.length)
        self.tick.set(0)
        self.status.set("Ghosts loaded in the local spectator world")

    def seek(self,value):
        if self.viewer:
            self.viewer.seek(int(float(value)))

    def toggle(self):
        if not self.viewer: self.load_ghosts()
        self.playing = not self.playing
        if self.playing:
            if self.tick.get()>=self.viewer.length: self.tick.set(0)
            self.advance()

    def advance(self):
        if not self.playing or not self.viewer: return
        tick = self.tick.get()
        self.viewer.seek(tick)
        if tick>=self.viewer.length:
            self.playing = False
            return
        self.tick.set(tick+1)
        self.root.after(max(1,round(50/float(self.speed.get()))),self.safe(self.advance))

    def export(self):
        episodes = self.table.selection()
        if not 1<=len(episodes)<=4: raise ValueError("Select one to four episodes")
        if self.exporter and self.exporter.poll() is None: raise RuntimeError("Export is already running")
        path = filedialog.asksaveasfilename(defaultextension=".mp4")
        if not path: return
        self.playing = False
        if self.viewer:
            self.viewer.close()
            self.viewer = None
        self.exporter = subprocess.Popen([sys.executable,"-m","mcrl.viewer",str(self.archive),*episodes,
                "--port",str(self.args.viewer_port),"--video",path])
        self.status.set("Rendering selected episodes in Minecraft")

    def collect(self):
        path = self.run/"training.sqlite3"
        if not path.exists(): return
        if self.archive is None:
            self.show_archive(path)
        previous_id=self.last_id
        with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=.1) as db:
            ids = db.execute("SELECT id FROM episodes WHERE id>? AND outcome!='open' ORDER BY id",(self.last_id,)).fetchall()
            for (episode,) in ids:
                h,end,frames = replay.read_episode(db,episode)
                self.geometry = h["geometry"]
                self.trace = [h["start"]["pos"]]+[f["pos"] for f in frames]
                self.stats[end]+=1
                self.stats["jumps"]+=sum(bool(f["events"]&replay.JUMP) for f in frames)
                self.stats["landings"]+=sum(bool(f["events"]&replay.LAND and f["events"]&replay.TARGET) for f in frames)
                airborne = False
                for f in frames:
                    flags = f["events"]
                    airborne |= bool(flags&replay.JUMP)
                    if airborne and flags&(replay.LAND|replay.FALL):
                        self.stats["failed_jumps"]+=int(not bool(flags&replay.TARGET))
                        airborne=False
                if end in ("finish","fall","timeout","invalid"):
                    self.stats["completed"]+=1
                    self.reward_sum+=sum(sum(f["parts"].values()) for f in frames)
                if end=="finish":
                    duration=len(frames)/20
                    self.time_sum+=duration
                    self.best=duration if self.best is None else min(self.best,duration)
                self.last_id=episode
            latest = db.execute("SELECT header FROM episodes ORDER BY id DESC LIMIT 1").fetchone()
            if latest:
                geometry=json.loads(latest[0])["geometry"]
                if self.geometry and self.geometry.get("platforms")!=geometry.get("platforms"):
                    self.trace=[]
                self.geometry=geometry
            if ids and self.archive==path:
                self.update_archive(path,previous_id)

    def draw(self,live):
        c=self.canvas
        c.delete("all")
        boxes=(self.geometry or {}).get("platforms",[])
        if not boxes: return
        minx,minz=min(b[0] for b in boxes),min(b[2] for b in boxes)
        maxx,maxz=max(b[3]+1 for b in boxes),max(b[5]+1 for b in boxes)
        w,h=c.winfo_width(),c.winfo_height()
        scale=min((w-42)/max(1,maxz-minz),(h-42)/max(1,maxx-minx))
        def xy(x,z): return (w/2+(z-(minz+maxz)/2)*scale,h/2+(x-(minx+maxx)/2)*scale)
        for b in boxes:
            c.create_rectangle(*xy(b[0],b[2]),*xy(b[3]+1,b[5]+1),fill="#436d65",outline="#94b7a5")
        if len(self.trace)>1:
            c.create_line(*(v for x,_,z in self.trace for v in xy(x,z)),fill="#f3c58a",width=2)
        if "pos" in live:
            x,_,z=live["pos"]
            px,py=xy(x,z)
            s=live.get("sensors",{})
            for angle,d in zip((-90,-45,0,45,90),s.get("rays",[])[::2]):
                theta=math.radians(s["yaw"]+angle)
                c.create_line(px,py,*xy(x-d*math.sin(theta),z+d*math.cos(theta)),fill="#7db5d9")
            c.create_oval(px-4,py-4,px+4,py+4,fill="#ffe8b0",outline="")

    def refresh(self):
        try:
            if self.exporter and self.exporter.poll() is not None:
                self.status.set("Video exported" if self.exporter.returncode==0 else "Video export failed")
                self.exporter=None
            if self.run and self.run.exists():
                self.collect()
                live=load_json(self.run/"live.json",{})
                manifest=load_json(self.run/"manifest.json",{})
                config=manifest.get("config",{})
                n=self.stats["completed"]
                rate=f"{100*self.stats['finish']/n:.1f}%" if n else "—"
                best=f"{self.best:.2f} s" if self.best is not None else "—"
                mean=f"{self.time_sum/self.stats['finish']:.2f} s" if self.stats["finish"] else "—"
                action=live.get("action",0)
                label=keys(action) if isinstance(action,int) else action
                self.summary.set(f"{live.get('decisions',0):,} decisions   ·   Stage {live.get('stage',config.get('stage','—'))}   ·   "
                    f"{self.stats['jumps']} takeoffs   ·   {self.stats['landings']} target landings   ·   {self.stats['failed_jumps']} failed jumps\n"
                    f"{self.stats['fall']} falls   ·   {rate} completions   ·   Best {best}   ·   Mean finish {mean}\n"
                    f"Episode reward {live.get('reward',0):.2f}   ·   Mean reward {self.reward_sum/n if n else 0:.2f}   ·   "
                    f"{live.get('speed',0):.2f} blocks/s   ·   {label}")
                self.draw(live)
                hardware=last_json_line(self.run/"hardware.jsonl")
                self.details.delete("1.0","end")
                self.details.insert("end",f"Decisions/s  {live.get('decisions_per_second','—')}    CPU  {hardware.get('cpu_percent','—')}%    GPU  {hardware.get('gpu_percent','—')}%\n"
                    +json.dumps(live.get("observation",[])))
                results=load_json(self.run/"evaluation.json",[])+load_json(self.run/"model-comparison.json",[])
                self.comparison.delete("1.0","end")
                for row in results:
                    self.comparison.insert("end",f"{row['agent']:9}  {row['track']:18}  {row['successes']}/{row['attempts']}   mean finish {row['mean_seconds'] or '—'}\n")
        except (OSError,sqlite3.Error,ValueError,KeyError) as error:
            self.status.set(str(error))
        self.root.after(1000,self.refresh)

    def close(self):
        if self.viewer: self.viewer.close()
        self.root.destroy()


def last_json_line(path):
    if not path.exists(): return {}
    with path.open("rb") as file:
        file.seek(max(0,path.stat().st_size-4096))
        lines=file.read().splitlines()
    return json.loads(lines[-1].decode("utf-8-sig")) if lines else {}


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",type=Path)
    parser.add_argument("--port",default=47182,type=int)
    parser.add_argument("--watch-port",default=47183,type=int)
    parser.add_argument("--viewer-port",default=47186,type=int)
    parser.add_argument("--runtime",type=Path)
    parser.add_argument("--jdk",default=os.environ.get("JAVA_HOME"),type=Path)
    parser.add_argument("--repair-assets",action="store_true")
    root=tk.Tk()
    Dashboard(root,parser.parse_args())
    root.mainloop()
