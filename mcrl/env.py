import json
from pathlib import Path
import gymnasium as gym
import numpy as np

from .bridge import Client, BridgeError
from .iceboat import ACTIONS, Race, observation
from . import replay

DEFAULT = Path(__file__).resolve().parents[1] / "configs" / "pilot.json"


def config(path=DEFAULT):
    return json.loads(Path(path).read_text(encoding="utf-8"))


class IceboatEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(self, settings=None, *, port=47181, track=None, recorder=None):
        self.settings = settings or config()
        self.track = track or self.settings["track"]
        self.mode = self.settings["mode"]
        self.port = port
        self.recorder = recorder
        self.decisions = self.policy_step = 0
        self.model = "iceboat"
        self.client = None
        self.action_space = gym.spaces.Discrete(len(ACTIONS))
        self.observation_space = gym.spaces.Box(-1, 1, (36 if self.mode == "lidar" else 17,), np.float32)

    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        if self.client is None:
            self.client = Client(self.port)
        start_seed = (options or {}).get("map_seed")
        if start_seed is None:
            start_seed = int(self.np_random.integers(0, 2**31))
        reply = self.client.request("RESET", seed=start_seed, track=self.track, limit=self.settings["episode_ticks"])
        self.episode = reply["episode"]
        self.tick = 0
        self.sample = reply["sample"]
        self.history = [0, 0]
        self.race = Race(reply["length"], self.settings["reward"], self.sample)
        self.geometry = reply.get("geometry")
        if self.recorder:
            if self.geometry is None or "rider" not in self.sample:
                raise BridgeError("Iceboat recording requires the replay-capable MCRL mod")
            self.recorder.begin(dict(discipline="iceboat",track=self.track,seed=start_seed,start=self.sample,
                geometry=self.geometry,model=self.model,policy_step=self.policy_step,decision=self.decisions,
                config=self.settings,obs_version=1,action_version=1,stage=0,rider_pose=True,
                reward_names=sorted(self.settings["reward"])))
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
        self.decisions += 1
        parts = dict.fromkeys(self.settings["reward"],0.)
        self.last_ticks = []
        for offset,frame in enumerate(frames,1):
            gate,contacts = self.race.next_gate,self.race.collisions
            tick_parts,reason = self.race.score([frame])
            events = 0
            if self.race.next_gate > gate and gate < 2:
                events |= replay.CHECKPOINT
            if self.race.collisions > contacts:
                events |= replay.CONTACT
            if reason == "finish":
                events |= replay.FINISH
            elif reason == "off_track":
                events |= replay.FALL
            elif self.tick+offset == self.settings["episode_ticks"]:
                events |= replay.TIMEOUT
            self.last_ticks.append((frame,tick_parts,events))
            if self.recorder:
                self.recorder.append(self.decisions,self.policy_step,frame,tick_parts,events)
            for k,value in tick_parts.items():
                parts[k] += value
        if reason != ("" if reply["end"] == "timeout" else reply["end"]):
            raise BridgeError("Client and scorer disagree about race termination")
        previous = frames[-2] if count > 1 else self.sample
        if self.recorder and reply["end"]:
            self.recorder.end(reply["end"])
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
        if self.recorder:
            self.recorder.end("interrupted")
        if self.client is not None:
            self.client.close()
            self.client = None
