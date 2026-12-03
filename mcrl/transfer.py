"""Evaluate a frozen curriculum policy on fresh starts and the original pilot gap."""
import argparse
import json
from pathlib import Path

import numpy as np
import torch
from stable_baselines3 import PPO

from .curriculum import Curriculum
from .parkour_train import evaluate
from .replay import Recorder
from .train import save_json


def transfer(run, output, port, count, seed, tracks):
    settings=json.loads((run/"manifest.json").read_text())["config"]
    if not 1<=count<=10000:
        raise ValueError("Choose 1 to 10000 starts per track")
    reserved={course["seed"] for course in Curriculum(settings).courses}
    rng=np.random.default_rng(seed)
    starts=[]
    while len(starts)<count:
        candidate=int(rng.integers(0,2**31))
        if candidate not in reserved:
            starts.append(candidate)
            reserved.add(candidate)
    torch.set_num_threads(2)
    agents={"rule":None,"initial":PPO.load(run/"initial.zip",device="cpu"),
            "trained":PPO.load(run/"export.zip",device="cpu"),"random":None}
    output.mkdir(parents=True,exist_ok=False)
    archive=Recorder(output/"attempts.sqlite3")
    results=[]
    try:
        for track in tracks:
            for name,model in agents.items():
                row=evaluate(name,model,settings,port,track,count,archive,seeds=starts)
                results.append(row)
                save_json(output/"results.json",dict(seed=seed,policy_step=agents["trained"].num_timesteps,
                                                     results=results))
                print(f"{track} {name} {row['successes']}/{count}",flush=True)
    finally:
        archive.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--port",type=int,default=47182)
    parser.add_argument("--count",type=int,default=10)
    parser.add_argument("--seed",type=int,default=79073)
    parser.add_argument("--tracks",nargs="+",default=["stage-2","stage-3","jump_test"])
    args=parser.parse_args()
    transfer(args.run,args.output,args.port,args.count,args.seed,args.tracks)
