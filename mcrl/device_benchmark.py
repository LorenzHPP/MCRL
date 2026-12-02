"""Compare inference and SB3 optimizer time on identical data collected in Minecraft."""
import argparse
import copy
import json
from pathlib import Path
import statistics
import time

import numpy as np
import torch
from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import BaseCallback
from stable_baselines3.common.logger import configure

from .parkour import ParkourEnv


class Capture(BaseCallback):
    def _on_step(self):
        return True


def benchmark(run,port):
    settings = json.loads((run/"manifest.json").read_text())["config"]
    torch.set_num_threads(2)
    if not torch.cuda.is_available():
        raise RuntimeError("Run this comparison from a CUDA-enabled PyTorch environment")
    env = ParkourEnv(settings,port=port,track=settings["validation_track"])
    snapshot = run/"export.zip"
    try:
        source = PPO.load(snapshot,env=env,device="cpu")
        source.tensorboard_log = None
        # Collect once. Both devices receive the same rollout and minibatch permutation.
        _,callback = source._setup_learn(512,callback=Capture(),reset_num_timesteps=False)
        start = time.perf_counter()
        source.collect_rollouts(source.env,callback,source.rollout_buffer,source.n_steps)
        collection = time.perf_counter()-start
        buffer = source.rollout_buffer
    finally:
        env.close()
    report = dict(rollout_decisions=source.n_steps,collection_seconds=collection,torch=torch.__version__,
                  cuda=torch.version.cuda,gpu=torch.cuda.get_device_name(0),devices={})
    for device in ("cpu","cuda"):
        inference,updates = [],[]
        for repeat in range(3):
            model = PPO.load(snapshot,device=device)
            model.rollout_buffer = copy.deepcopy(buffer)
            model.rollout_buffer.device = torch.device(device)
            model.set_logger(configure(format_strings=[]))
            samples = buffer.observations[:,0]
            for obs in samples[:10]:
                model.predict(obs,deterministic=True)
            start = time.perf_counter()
            for obs in samples:
                model.predict(obs,deterministic=True)
            if device=="cuda":
                torch.cuda.synchronize()
            inference.append(time.perf_counter()-start)
            np.random.seed(settings["seed"]+repeat)
            start = time.perf_counter()
            model.train()
            if device=="cuda":
                torch.cuda.synchronize()
            updates.append(time.perf_counter()-start)
        report["devices"][device] = dict(inference_seconds=statistics.median(inference),
                                         optimizer_seconds=statistics.median(updates))
    (run/"device-benchmark.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("--port",default=47182,type=int)
    args = parser.parse_args()
    print(json.dumps(benchmark(args.run,args.port),indent=2))
