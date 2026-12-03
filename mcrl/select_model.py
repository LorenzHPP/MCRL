"""Rank optimizer checkpoints on fixed validation starts, then test the selected policy."""
import argparse
import json
import os
from pathlib import Path
import time

import numpy as np
import torch
from stable_baselines3 import PPO

from .curriculum import Curriculum
from .parkour_train import evaluate
from .replay import Recorder
from .train import save_json


def select(run, port, limit):
    if limit<2:
        raise ValueError("Select at least the initial and final policies")
    settings=json.loads((run/"manifest.json").read_text())["config"]
    checkpoints=[run/"initial.zip",*sorted((run/"checkpoints").glob("ppo-*.zip"))]
    indices=np.linspace(0,len(checkpoints)-1,min(len(checkpoints),limit),dtype=int)
    torch.set_num_threads(2)
    final=PPO.load(checkpoints[-1],device="cpu")
    if final.num_timesteps!=settings["decisions"]:
        raise ValueError("Model selection requires the final optimizer checkpoint")
    curriculum=Curriculum(settings) if "curriculum" in settings else None
    stages=list(range(final.mcrl["stage"],settings["stage"]-1,-1)) if curriculum else [settings["stage"]]
    directory=run/f"selection-{time.time_ns()}"
    directory.mkdir()
    recorder=Recorder(directory/"attempts.sqlite3")
    rows=[]
    best_key=None
    def measure(model,path,stage,split):
        track=f"stage-{stage}" if curriculum else settings[split+"_track"]
        courses=curriculum.choices(stage,split) if curriculum else None
        return evaluate(path.stem,model,settings,port,track,len(courses) if courses else 5,recorder,courses)
    try:
        for i in indices:
            path=checkpoints[i]
            model=final if path==checkpoints[-1] else PPO.load(path,device="cpu")
            measured=[measure(model,path,stage,"validation") for stage in stages]
            rows.extend(measured)
            # Compare highest unlocked stages first, then time within successful stages.
            rank=([r["success_rate"] for r in measured],
                  [-(r["mean_seconds"] or float("inf")) for r in measured],model.num_timesteps)
            if best_key is None or rank>best_key:
                best_key=rank
                winner=path
            print(f"{path.stem}: {[r['successes'] for r in measured]} validation finishes",flush=True)
        best=PPO.load(winner,device="cpu")
        test=[measure(best,winner,stage,"test") for stage in stages]
        result=dict(agent=winner.stem,policy_step=best.num_timesteps,validation=rows,test=test,
                    stages=stages,archive=str(directory.relative_to(run)/"attempts.sqlite3"))
        save_json(directory/"results.json",result)
        temporary=directory/"winner.zip"
        best.save(temporary)
        os.replace(temporary,run/"best.zip")
        save_json(run/"best.json",result)
    finally:
        recorder.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("--port",default=47182,type=int)
    parser.add_argument("--limit",default=9,type=int)
    args=parser.parse_args()
    select(args.run,args.port,args.limit)
