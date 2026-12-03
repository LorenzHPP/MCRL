"""Verify an archived episode by playing its inputs back in the local Minecraft client."""
import argparse
import sqlite3
import numpy as np

from .parkour import LEGACY_ACTION_VERSION, ParkourEnv, unpack
from .env import IceboatEnv
from .replay import read_episode


def play(path, episode, port):
    with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
        header,outcome,frames = read_episode(db,episode)
    env_type = {"parkour":ParkourEnv,"iceboat":IceboatEnv}[header["discipline"]]
    settings = {**header["config"],"ticks":1}
    if header["discipline"]=="parkour":
        settings["action_version"] = header.get("action_version",LEGACY_ACTION_VERSION)
    env = env_type(settings,port=port,track=header["track"])
    maximum = 0.
    try:
        env.reset(options={"map_seed":header["seed"]})
        if env.geometry != header["geometry"] or env.sample != header["start"]:
            raise ValueError("Start state or course differs from recording")
        for expected in frames:
            act = unpack(expected["action"]) if header["discipline"]=="parkour" else expected["action"]
            _,_,_,_,info = env.step(act)
            f,parts,events = env.last_ticks[0]
            for name in ("pos","yaw","pitch","vel",*(["rider"] if header.get("rider_pose") else [])):
                delta = np.max(np.abs(np.asarray(f[name])-expected[name]))
                maximum = max(maximum,float(delta))
            if maximum > 1e-5 or any(f[k] != expected[k] for k in ("ground","sprint","support","collision","action")):
                raise ValueError(f"Movement differs at tick {env.tick}")
            if events != expected["events"] or parts != expected["parts"]:
                raise ValueError(f"Scoring differs at tick {env.tick}")
        if frames and outcome not in ("open","interrupted","budget") and outcome != info["outcome"]:
            raise ValueError("Replayed outcome differs")
    finally:
        env.close()
    return dict(episode=episode,ticks=len(frames),outcome=outcome,max_difference=maximum)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive")
    parser.add_argument("episode",type=int)
    parser.add_argument("--port",default=47182,type=int)
    args = parser.parse_args()
    print(play(args.archive,args.episode,args.port))
