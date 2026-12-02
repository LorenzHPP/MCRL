"""Validate, collect real PPO rollouts and evaluate on an independently laid-out track."""
import argparse
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import time

import numpy as np
import torch
from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import BaseCallback

from .env import DEFAULT, IceboatEnv, config
from .iceboat import OBS_VERSION
from .validate import validate
from .replay import Recorder


def save_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def append(path, record):
    with path.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record) + "\n")


class CheckpointPPO(PPO):
    """Persist only after SB3 finishes the optimizer update for an entire rollout."""
    def train(self):
        super().train()
        env = self.env.envs[0].unwrapped
        if isinstance(env, IceboatEnv):
            env.policy_step = self.num_timesteps
            self.mcrl = dict(config=env.settings,obs_version=OBS_VERSION,action_version=1,
                             policy_step=self.num_timesteps,stage=0,model=env.model)
        directory = Path(self.tensorboard_log).parent / "checkpoints"
        directory.mkdir(exist_ok=True)
        target = directory / f"ppo-{self.num_timesteps:08d}.zip"
        tmp = directory / "writing.zip"
        self.save(tmp)
        os.replace(tmp, target)


class Metrics(BaseCallback):
    def __init__(self, directory):
        super().__init__()
        self.directory = directory
        self.reset_episode()

    def reset_episode(self):
        self.parts = {}
        self.line = []

    def _on_step(self):
        info = self.locals["infos"][0]
        self.line.append(info["pos"])
        for key, value in info["reward_parts"].items():
            self.parts[key] = self.parts.get(key, 0) + value
        if self.num_timesteps % 8 == 0 or info["outcome"]:
            fields = ("tick", "outcome", "reward_parts", "collisions", "pos", "speed", "lidar", "action")
            snapshot = {key: info[key] for key in fields}
            save_json(self.directory / "live.json", dict(snapshot, decisions=self.num_timesteps))
        if self.locals["dones"][0]:
            result = dict(step=self.num_timesteps, ticks=info["tick"], outcome=info["outcome"],
                          reward=self.parts, collisions=info["collisions"])
            append(self.directory / "episodes.jsonl", result)
            if info["outcome"] == "finish":
                append(self.directory / "lines.jsonl", dict(result,pos=self.line))
            self.reset_episode()
        return True


def evaluate(model, settings, port, name, directory, count=5, recorder=None):
    env = IceboatEnv(settings, port=port, track=settings["validation_track"],recorder=recorder)
    env.model = name
    env.policy_step = getattr(model,"num_timesteps",0)
    rows = []
    try:
        for i in range(count):
            seed = settings["seed"] + 1000 + i
            rng = np.random.default_rng(seed)
            obs, _ = env.reset(seed=seed)
            reward = 0
            pieces = {}
            line = []
            while True:
                if name == "random":
                    action = rng.integers(9)
                elif name == "rule":
                    left, right = env.sample["lidar"][0], env.sample["lidar"][-1]
                    action = 6 if left < 2 else 5 if right < 2 else 1
                else:
                    action, _ = model.predict(obs, deterministic=True)
                obs, r, done, timeout, info = env.step(action)
                reward += r
                line.append(info["pos"])
                for k, v in info["reward_parts"].items():
                    pieces[k] = pieces.get(k, 0) + v
                if done or timeout:
                    break
            rows.append(dict(seed=seed,outcome=info["outcome"],ticks=info["tick"],
                             collisions=info["collisions"],reward=reward,parts=pieces))
            if info["outcome"] == "finish":
                append(directory / "eval-lines.jsonl", dict(agent=name,seed=seed,pos=line))
    finally:
        env.close()
    times = [r["ticks"]/20 for r in rows if r["outcome"] == "finish"]
    return dict(agent=name, attempts=count, finishes=len(times), rate=len(times)/count,
                best=min(times,default=None), median=statistics.median(times) if times else None,
                mean=statistics.mean(times) if times else None, episodes=rows)


def run(settings, directory, port, resume):
    if settings.get("discipline") == "parkour":
        from .parkour_train import run as parkour_run
        return parkour_run(settings,directory,port,resume)
    directory.mkdir(parents=True, exist_ok=resume)
    manifest_path = directory / "manifest.json"
    torch.set_num_threads(2)
    manifest = dict(config=settings, obs_version=OBS_VERSION, python=platform.python_version(),
                    torch=torch.__version__, platform=platform.platform(),
                    commit=subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip())
    if resume:
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if old["config"] != settings or old["obs_version"] != OBS_VERSION:
            raise ValueError("Incompatible checkpoint configuration")
    else:
        save_json(manifest_path, manifest)
    save_json(directory / "validation.json", validate(port))
    recorder = Recorder(directory/"training.sqlite3")
    env = IceboatEnv(settings,port=port,recorder=recorder)
    env.model = f"{directory.name}/{manifest['commit']}"
    checkpoints = directory / "checkpoints"
    try:
        if resume:
            saved = sorted(checkpoints.glob("ppo-*.zip"))
            if not saved:
                raise ValueError("No completed rollout checkpoint")
            model = CheckpointPPO.load(saved[-1],env=env,device=settings["device"])
            env.decisions = env.policy_step = model.num_timesteps
            # Restart at an episode boundary with a deterministic, distinct seed stream.
            model.get_env().seed(settings["seed"] + model.num_timesteps)
        else:
            model = CheckpointPPO("MlpPolicy",env,seed=settings["seed"],device=settings["device"],
                                  n_steps=settings["rollout"],batch_size=64,verbose=1,
                                  tensorboard_log=str(directory / "tb"))
            model.save(directory / "initial.zip")
        remaining = settings["decisions"] - model.num_timesteps
        if remaining > 0:
            start = time.monotonic()
            model.learn(remaining,reset_num_timesteps=False,callback=Metrics(directory))
            seconds = time.monotonic() - start
            append(directory / "throughput.jsonl",dict(decisions=remaining,seconds=seconds,steps_per_second=remaining/seconds))
        recorder.end("budget")
        model.save(directory / "export.zip")
    finally:
        env.close()
        recorder.close()
    results = []
    initial = PPO.load(directory / "initial.zip",device="cpu")
    eval_recorder = Recorder(directory/"evaluation.sqlite3")
    try:
        for name, agent in [("random",None),("rule",None),("initial",initial),("trained",model)]:
            results.append(evaluate(agent,settings,port,name,directory,recorder=eval_recorder))
            save_json(directory / "evaluation.json", results)
    finally:
        eval_recorder.close()
    policies = [r for r in results if r["agent"] in ("initial","trained")]
    winner = max(policies,key=lambda r:(r["rate"], -(r["median"] or float("inf"))))
    (initial if winner["agent"] == "initial" else model).save(directory/"best.zip")
    save_json(directory / "best.json",dict(agent=winner["agent"],validation_track=settings["validation_track"]))
    print(json.dumps([{k:v for k,v in r.items() if k != "episodes"} for r in results],indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, default=DEFAULT)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--port", type=int)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    settings = config(args.config)
    if settings["decisions"] % settings["rollout"]:
        parser.error("Decision budget must be a whole number of PPO rollouts")
    port = args.port if args.port is not None else (47182 if settings.get("discipline")=="parkour" else 47181)
    run(settings,args.run.resolve(),port,args.resume)
