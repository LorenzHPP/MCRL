"""Publish a course seed only after every offered route finishes in real Minecraft."""
import argparse
import json
from pathlib import Path
from .curriculum import fingerprint
from .env import config
from .parkour import DEFAULT, LEGACY_ACTION_VERSION, ParkourEnv, reference_action
from .replay import Recorder
from .train import save_json


def certify(port,directory,per_split,start_stage=1,end_stage=9):
    directory.mkdir(parents=True,exist_ok=True)
    catalog = directory/"catalog.json"
    records = json.loads(catalog.read_text())["courses"] if catalog.exists() else []
    settings = {**config(DEFAULT),"episode_ticks":280,"ticks":1,"action_version":LEGACY_ACTION_VERSION}
    recorder = Recorder(directory/"feasibility.sqlite3")
    try:
        for stage in range(start_stage,end_stage+1):
            for split_id,split in enumerate(("train","validation","test")):
                count = per_split if split=="train" else max(1,per_split//2)
                existing = [r for r in records if r["stage"]==stage and r["split"]==split]
                found = len(existing)
                env = ParkourEnv(settings,port=port,track=f"stage-{stage}",recorder=recorder)
                env.model = "feasibility-reference"
                try:
                    for i in range(64):
                        if found>=count:
                            break
                        seed = 47181+stage*100000+split_id*10000+i
                        if any(r["seed"]==seed for r in existing):
                            continue
                        attempts = []
                        env.alternate = False
                        for branch in range(2):
                            env.reset(options={"map_seed":seed})
                            env.alternate = bool(branch)
                            episode = recorder.episode
                            while True:
                                _,_,done,timeout,info = env.step(reference_action(env))
                                if done or timeout:
                                    break
                            attempts.append(dict(episode=episode,ticks=env.tick,outcome=info["outcome"]))
                            if info["outcome"]!="finish" or not any(len(edges)>1 for edges in env.geometry["routes"]):
                                break
                        if all(a["outcome"]=="finish" for a in attempts):
                            records.append(dict(stage=stage,split=split,seed=seed,
                                geometry_sha256=fingerprint(env.geometry),witnesses=attempts))
                            found += 1
                            save_json(catalog,dict(version=1,courses=records))
                            print(f"Certified stage {stage}, {split} seed {seed}, {attempts}",flush=True)
                    if found<count:
                        raise RuntimeError(f"Only {found}/{count} feasible courses for stage {stage} {split}")
                finally:
                    env.close()
    finally:
        recorder.close()


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",default=47182,type=int)
    parser.add_argument("--output",required=True,type=Path)
    parser.add_argument("--per-split",default=4,type=int)
    parser.add_argument("--start-stage",default=1,type=int)
    parser.add_argument("--end-stage",default=9,type=int)
    args = parser.parse_args()
    certify(args.port,args.output,args.per_split,args.start_stage,args.end_stage)
