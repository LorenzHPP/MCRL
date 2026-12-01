import json
from pathlib import Path
import gymnasium as gym
import numpy as np

from .bridge import Client, BridgeError
from .iceboat import ACTIONS, Race, observation

DEFAULT = Path(__file__).resolve().parents[1] / "configs" / "pilot.json"


def config(path=DEFAULT):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class IceboatEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(self, settings=None, *, port=47181, track=None):
        self.settings = settings or config()
        self.track = track or self.settings["track"]
        self.mode = self.settings["mode"]
        self.port = port
        self.client = None
        self.action_space = gym.spaces.Discrete(len(ACTIONS))
        self.observation_space = gym.spaces.Box(-1, 1, (36 if self.mode == "lidar" else 17,), np.float32)

    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        if self.client is None:
            self.client = Client(self.port)
        start_seed = int(self.np_random.integers(0, 2**31))
        reply = self.client.request("RESET", seed=start_seed, track=self.track, limit=self.settings["episode_ticks"])
        self.episode = reply["episode"]
        self.tick = 0
        self.sample = reply["sample"]
        self.history = [0, 0]
        self.race = Race(reply["length"], self.settings["reward"], self.sample)
        return observation(self.sample, self.sample, self.history, self.mode), {"seed": start_seed}

    def step(self, action):
        ticks = self.settings["ticks"]
        reply = self.client.request("STEP", episode=self.episode, action=int(action), ticks=ticks)
        frames = reply["frames"]
        count = len(frames)
        if (reply["episode"] != self.episode or reply["start"] != self.tick or
                reply["server_tick"] != reply["tick"] or reply["tick"] != self.tick + count or
                not 1 <= count <= ticks or (count < ticks and not reply["end"])):
            raise BridgeError("Inconsistent tick acknowledgement")
        parts, reason = self.race.score(frames)
        if reason != ("" if reply["end"] == "timeout" else reply["end"]):
            raise BridgeError("Client and scorer disagree about race termination")
        previous = frames[-2] if count > 1 else self.sample
        self.tick = reply["tick"]
        self.sample = frames[-1]
        self.history = [self.history[-1], int(action)]
        info = dict(tick=self.tick, outcome=reply["end"], reward_parts=parts,
                    collisions=self.race.collisions, pos=self.sample["pos"],
                    speed=float(np.linalg.norm(self.sample["vel"])) * 20,
                    lidar=self.sample["lidar"], action=ACTIONS[int(action)])
        return (observation(self.sample, previous, self.history, self.mode), sum(parts.values()),
                bool(reason), reply["end"] == "timeout", info)

    def close(self):
        if self.client is not None:
            self.client.close()
            self.client = None
