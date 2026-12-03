"""Train, audit and evaluate parkour on a real single-player Fabric client."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import statistics
import subprocess
import time

import numpy as np
import torch
from stable_baselines3 import PPO
from stable_baselines3.common.callbacks import BaseCallback
from . import replay
from .env import config
from .parkour import OBS_VERSION, DEFAULT, ParkourEnv, action_version, reference_action
from .curriculum import fingerprint
from .parkour_validate import validate
from .train import CheckpointPPO, append, save_json


class ParkourPPO(CheckpointPPO):
    def train(self):
        env = self.env.envs[0].unwrapped
        curriculum = getattr(env,"curriculum",None)
        self.mcrl = dict(config=env.settings,obs_version=OBS_VERSION,action_version=action_version(env.settings),
                         stage=curriculum.stage if curriculum else env.settings["stage"],policy_step=self.num_timesteps,model=env.model,
                         seed_state=env.np_random.bit_generator.state)
        if curriculum:
            self.mcrl["curriculum"] = curriculum.state()
        super().train()
        env.policy_step = self.num_timesteps


class Metrics(BaseCallback):
    def __init__(self, directory):
        super().__init__()
        self.directory = directory
        self.episode_reward = 0.
        self.jumps = 0
        self.started = time.monotonic()
        self.start_step = None

    def _on_step(self):
        info = self.locals["infos"][0]
        if self.start_step is None:
            self.start_step = self.num_timesteps-1
        self.episode_reward += sum(info["reward_parts"].values())
        self.jumps += sum(bool(flags & replay.JUMP) for flags in info["events"])
        if self.num_timesteps % 8 == 0 or info["outcome"]:
            save_json(self.directory/"live.json",dict(decisions=self.num_timesteps, tick=info["tick"],
                action=info["action"],pos=info["pos"],speed=info["speed"],reward=self.episode_reward,
                jumps=self.jumps,outcome=info["outcome"],stage=info["stage"],sensors=info["sensors"],
                observation=info["observation"],decisions_per_second=(self.num_timesteps-self.start_step)/
                max(.001,time.monotonic()-self.started)))
        if info["outcome"]:
            append(self.directory/"episodes.jsonl",dict(step=self.num_timesteps,ticks=info["tick"],
                    outcome=info["outcome"],reward=self.episode_reward,jumps=self.jumps,stage=info["stage"]))
            self.logger.record_mean("parkour/success",float(info["outcome"]=="finish"))
            self.episode_reward = 0.
            self.jumps = 0
        pause = self.directory/"pause.request"
        if pause.exists():
            paused_at = time.monotonic()
            while pause.exists():
                time.sleep(.15)
            self.started += time.monotonic()-paused_at
        return True


def audit(path):
    outcomes = Counter()
    ticks = decisions = jumps = 0
    with sqlite3.connect(f"file:{path}?mode=ro",uri=True) as db:
        for (episode,) in db.execute("SELECT id FROM episodes ORDER BY id"):
            header,outcome,frames = replay.read_episode(db,episode)
            outcomes[outcome] += 1
            ticks += len(frames)
            previous = header["decision"]
            for f in frames:
                if f["decision"] != previous:
                    if f["decision"] != previous+1:
                        raise ValueError(f"Missing decision in episode {episode}")
                    decisions += 1
                    previous = f["decision"]
                jumps += int(bool(f["events"] & replay.JUMP))
    return dict(episodes=dict(outcomes),ticks=ticks,decisions=decisions,jumps=jumps,
                archive_bytes=path.stat().st_size,
                bytes_per_1000_decisions=path.stat().st_size*1000/max(1,decisions))


def evaluate(agent, model, settings, port, track, count, recorder, courses=None, seeds=None):
    env = ParkourEnv(settings,port=port,track=track,recorder=recorder)
    env.model = agent
    env.policy_step = getattr(model,"num_timesteps",0)
    rows = []
    try:
        for i in range(count):
            seed = settings["seed"] + (20000 if track==settings["test_track"] else 10000) + i
            if courses:
                seed = courses[i]["seed"]
            elif seeds is not None:
                seed = seeds[i]
            obs,_ = env.reset(options={"map_seed":seed})
            if courses and fingerprint(env.geometry)!=courses[i]["geometry_sha256"]:
                raise ValueError("Held-out course certificate mismatch")
            env.action_space.seed(seed)
            total = 0.
            while True:
                if agent=="random":
                    action = env.action_space.sample()
                elif agent=="rule":
                    action = reference_action(env)
                else:
                    action = model.predict(obs,deterministic=True)[0]
                obs,r,done,timeout,info = env.step(action)
                total += r
                if done or timeout:
                    break
            rows.append(dict(seed=seed,geometry_sha256=fingerprint(env.geometry),
                             outcome=info["outcome"],reward=total,ticks=env.tick))
    finally:
        env.close()
    times = [r["ticks"]/20 for r in rows if r["outcome"]=="finish"]
    return dict(agent=agent,track=track,attempts=count,successes=len(times),success_rate=len(times)/count,
                best_seconds=min(times,default=None),mean_seconds=statistics.mean(times) if times else None,
                episodes=rows)


def run(settings, directory, port, resume=False):
    if settings["decisions"] % settings["rollout"] or settings["rollout"] % 64:
        raise ValueError("Use complete rollouts and minibatches")
    version = action_version(settings)
    directory.mkdir(parents=True,exist_ok=resume)
    commit = subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip()
    torch.set_num_threads(2)
    if resume:
        manifest = json.loads((directory/"manifest.json").read_text())
        if manifest["config"] != settings:
            raise ValueError("Incompatible experiment")
    else:
        manifest = dict(commit=commit,config=settings,torch=torch.__version__,obs_version=OBS_VERSION,
                        action_version=version,replay_version=replay.VERSION)
        save_json(directory/"manifest.json",manifest)
    acceptance = directory / "acceptance"
    if not (acceptance/"validation.json").exists() and not (directory/"accepted.json").exists():
        target = acceptance if not acceptance.exists() else directory/f"acceptance-{time.time_ns()}"
        validate(port,target)
        save_json(directory/"accepted.json",dict(directory=target.name,commit=commit))
    path = directory/"training.sqlite3"
    recorder = replay.Recorder(path)
    env = ParkourEnv(settings,port=port,recorder=recorder)
    env.model = f"{directory.name}/{manifest['commit']}"
    try:
        if resume and (directory/"initial.zip").exists():
            files = sorted((directory/"checkpoints").glob("ppo-*.zip"))
            source = files[-1] if files else directory/"initial.zip"
            model = ParkourPPO.load(source,env=env,device=settings["device"])
            if model.mcrl["obs_version"]!=OBS_VERSION or model.mcrl["action_version"]!=version:
                raise ValueError("Incompatible model")
            env.decisions = env.policy_step = model.num_timesteps
            if "seed_state" in model.mcrl:
                env.np_random.bit_generator.state = model.mcrl["seed_state"]
                model.get_env()._reset_seeds()
            if env.curriculum and "curriculum" in model.mcrl:
                env.curriculum.restore(model.mcrl["curriculum"])
        else:
            policy="CnnPolicy" if settings["mode"]=="vision" else "MlpPolicy"
            model = ParkourPPO(policy,env,seed=settings["seed"],device=settings["device"],
                               n_steps=settings["rollout"],batch_size=64,verbose=0,
                               tensorboard_log=str(directory/"tb"))
            model.mcrl = dict(manifest,stage=settings["stage"],policy_step=0)
            model.save(directory/"initial.zip")
        remaining = settings["decisions"] - model.num_timesteps
        if remaining > 0:
            start = time.monotonic()
            model.learn(remaining,reset_num_timesteps=False,callback=Metrics(directory))
            append(directory/"throughput.jsonl",dict(decisions=remaining,seconds=time.monotonic()-start))
        if model.num_timesteps != settings["decisions"]:
            raise ValueError("Training budget mismatch")
        recorder.end("budget")
        model.save(directory/"export.zip")
    finally:
        env.close()
        recorder.close()
    result = audit(path)
    save_json(directory/"archive-report.json",result)
    if not resume and result["decisions"] != settings["decisions"]:
        raise ValueError("Replay decision count differs from PPO")
    models = {"random":None,"rule":None,"initial":PPO.load(directory/"initial.zip"),"trained":model}
    evaluation_recorder = replay.Recorder(directory/"evaluation.sqlite3")
    def compare(split):
        track = settings[split+"_track"]
        courses = None
        if env.curriculum:
            track = f"stage-{env.curriculum.stage}"
            courses = env.curriculum.choices(env.curriculum.stage,split)
        return [dict(evaluate(name,agent,settings,port,track,len(courses) if courses else 5,
                              evaluation_recorder,courses),split=split) for name,agent in models.items()]
    try:
        results = compare("validation")
        winner = max((r for r in results if models[r["agent"]] is not None),
                     key=lambda r:(r["success_rate"],-(r["mean_seconds"] or float("inf"))))
        models[winner["agent"]].save(directory/"best.zip")
        save_json(directory/"best.json",dict(agent=winner["agent"],track=winner["track"]))
        results.extend(compare("test"))
        save_json(directory/"evaluation.json",results)
    finally:
        evaluation_recorder.close()
    if settings.get("selection_candidates"):
        from .select_model import select
        select(directory,port,settings["selection_candidates"])
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",type=Path,default=DEFAULT)
    parser.add_argument("--run",type=Path,required=True)
    parser.add_argument("--port",type=int,default=47182)
    parser.add_argument("--resume",action="store_true")
    args = parser.parse_args()
    run(config(args.config),args.run.resolve(),args.port,args.resume)
