"""Record one real boat race, reopen the archive and replay its inputs in Minecraft."""
import argparse
from pathlib import Path

from .env import IceboatEnv
from .playback import play
from .replay import Recorder


def check(path,port):
    if path.exists():
        raise FileExistsError(path)
    recorder = Recorder(path)
    env = IceboatEnv(port=port,recorder=recorder)
    try:
        env.reset(options={"map_seed":47181})
        episode = recorder.episode
        while True:
            _,_,done,timeout,info = env.step(1)
            if done or timeout:
                break
        if info["outcome"] != "finish":
            raise RuntimeError(f"Unexpected reference race outcome: {info['outcome']}")
    finally:
        env.close()
        recorder.close()
    return play(path,episode,port)


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    parser.add_argument("--port",type=int,default=47181)
    args = parser.parse_args()
    print(check(args.archive,args.port))
