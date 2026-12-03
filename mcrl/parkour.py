"""Vanilla player environment. The policy sees only the selected observation channels."""
import math
import base64
from collections import deque
from io import BytesIO
from pathlib import Path

import gymnasium as gym
import numpy as np

from . import replay
from .bridge import BridgeError, Client
from .env import config
from .iceboat import body_frame
from .curriculum import Curriculum, fingerprint

DEFAULT = Path(__file__).resolve().parents[1] / "configs" / "parkour-pilot.json"
DIMS = (3, 3, 2, 2, 2, 5)
ACTION_VERSION = 2
LEGACY_ACTION_VERSION = OBS_VERSION = 1


def action_version(settings):
    version = settings.get("action_version",LEGACY_ACTION_VERSION)
    if type(version) is not int or version not in (LEGACY_ACTION_VERSION,ACTION_VERSION):
        raise ValueError(f"Unsupported Parkour action version {version}")
    return version


def pack(action):
    a,b,sprint,jump,sneak,turn = map(int,action)
    return (0,1,2)[a] | (0,4,8)[b] | sprint*16 | jump*32 | sneak*64 | turn*128


def unpack(code):
    return [code & 3, (code >> 2) & 3, (code >> 4) & 1, (code >> 5) & 1,
            (code >> 6) & 1, code >> 7]


def action_features(code):
    return [float(bool(code & (1 << bit))) for bit in range(7)] + [(0,-1/3,1/3,-1,1)[code >> 7]]


class ParkourScore:
    def __init__(self, geometry, start, weights):
        self.geometry = geometry
        self.weights = weights
        self.previous = start
        self.reached = 0
        self.routes = geometry.get("routes",[[1],[]])
        self.visited = {0}
        self.closest = self.distance(start)
        self.ended = False

    def distance(self, f):
        x,y,z = f["pos"]
        distances = []
        for idx in self.routes[self.reached]:
            left,floor,near,right,_,far = self.geometry["platforms"][idx]
            distances.append(math.hypot(max(left-x,0,x-right-1), max(near-z,0,z-far-1)))
        return min(distances,default=0.)

    def tick(self, f, timeout):
        if self.ended:
            raise ValueError("Episode already ended")
        events = 0
        parts = dict.fromkeys(self.weights,0.)
        parts["time"] = self.weights["time"]
        if self.previous["ground"] and not f["ground"] and f["vel"][1] > 0:
            events |= replay.JUMP
        landed = not self.previous["ground"] and f["ground"]
        if landed:
            events |= replay.LAND
        if f["collision"] and not self.previous["collision"]:
            events |= replay.CONTACT
        outcome = ""
        if f["pos"][1] < self.geometry["floor"]-2:
            outcome = "fall"
            parts["fall"] = self.weights["fall"]
            events |= replay.FALL
        else:
            distance = self.distance(f)
            parts["progress"] = max(0., self.closest-distance) * self.weights["progress"]
            self.closest = min(self.closest,distance)
            platform = f["support"]
            if f["ground"] and platform>=0 and platform!=self.reached and (landed or self.geometry["movement"]):
                if platform not in self.routes[self.reached] or platform in self.visited:
                    outcome = "invalid"
                else:
                    self.reached = platform
                    self.visited.add(platform)
                    if landed:
                        parts["landing"] = self.weights["landing"]
                    events |= replay.TARGET
                    if platform==len(self.geometry["platforms"])-1:
                        parts["finish"] = self.weights["finish"]
                        events |= replay.FINISH
                        outcome = "finish"
                    else:
                        parts["checkpoint"] = self.weights["checkpoint"]
                        events |= replay.CHECKPOINT
                        self.closest = self.distance(f)
            if not outcome and timeout:
                events |= replay.TIMEOUT
                outcome = "timeout"
        self.previous = f
        self.ended = bool(outcome)
        return parts,events,outcome


class ParkourEnv(gym.Env):
    metadata = {"render_modes": []}

    def __init__(self, settings=None, *, port=47182, track=None, recorder=None):
        self.settings = settings or config(DEFAULT)
        self.action_version = action_version(self.settings)
        self.track = track or self.settings["track"]
        self.mode = self.settings["mode"]
        if self.mode not in ("spatial","telemetry","vision") or self.settings["ticks"] not in (1,2):
            raise ValueError("Unknown observation mode or tick interval")
        if self.mode=="vision" and (self.settings["ticks"]!=1 or self.settings["target_vector"]):
            raise ValueError("Vision uses consecutive single-tick images")
        self.port = port
        self.client = None
        self.recorder = recorder
        self.curriculum = Curriculum(self.settings) if "curriculum" in self.settings and track is None else None
        self.decisions = self.policy_step = 0
        self.model = "validation"
        self.action_space = gym.spaces.MultiDiscrete(DIMS)
        size = 28 + (119 if self.mode == "spatial" else 0) + 3*int(self.settings["target_vector"])
        self.observation_space = gym.spaces.Box(-1,1,(size,),np.float32)
        if self.mode=="vision":
            self.images=deque(maxlen=4)
            self.observation_space=gym.spaces.Box(0,255,(4,84,84),np.uint8)

    def observation(self, prev):
        if self.mode=="vision":
            from PIL import Image
            capture=self.client.request("OBSERVE_IMAGE",episode=self.episode)
            if capture["tick"]!=self.tick: raise BridgeError("Image tick does not match the confirmed step")
            with Image.open(BytesIO(base64.b64decode(capture["png"],validate=True))) as image:
                frame=np.asarray(image.convert("L"),dtype=np.uint8)
            if frame.shape!=(84,84): raise BridgeError("Invalid image dimensions")
            self.images.append(frame)
            while len(self.images)<4: self.images.append(frame)
            return np.stack(self.images)
        f = self.sample
        yaw = f["yaw"]
        theta = math.radians(yaw-self.initial_yaw)
        v = np.array(f["vel"])
        values = [*body_frame(v,yaw), *body_frame(v-prev["vel"],yaw)*2,
                  math.sin(theta),math.cos(theta),((yaw-prev["yaw"]+180)%360-180)/15,
                  f["ground"],f["sprint"],f["collision"],
                  *action_features(self.history[0]),*action_features(self.history[1])]
        if self.mode == "spatial":
            values.extend(int(bit) for bit in f["grid"])
            values.extend(np.asarray(f["rays"])/6)
            values.extend(np.asarray(f["edges"])/4)
        if self.settings["target_vector"]:
            targets = self.score.routes[self.score.reached]
            x,y,z,x2,_,z2 = self.geometry["platforms"][targets[0] if targets else -1]
            vector = np.array([(x+x2+1)/2,y+1,(z+z2+1)/2])-f["pos"]
            values.extend(body_frame(vector,yaw)/16)
        return np.clip(np.asarray(values,dtype=np.float32),-1,1)

    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        if self.client is None:
            self.client = Client(self.port)
        start_seed = (options or {}).get("map_seed")
        selected = None
        if self.curriculum and start_seed is None:
            selected = self.curriculum.choose(self.np_random)
            self.track = f"stage-{selected['stage']}"
            start_seed = selected["seed"]
        elif start_seed is None:
            start_seed = int(self.np_random.integers(0,2**31))
        s = self.client.request("RESET",discipline="parkour",track=self.track,seed=start_seed,
                                mode=self.mode,limit=self.settings["episode_ticks"],action_version=self.action_version)
        if s.get("action_version",LEGACY_ACTION_VERSION)!=self.action_version:
            raise BridgeError("Parkour action version mismatch. Launch the matching Minecraft mod")
        self.episode = s["episode"]
        self.geometry = s["geometry"]
        if selected and fingerprint(self.geometry)!=selected["geometry_sha256"]:
            raise BridgeError("Course differs from its vanilla feasibility certificate")
        self.tick = s["tick"]
        self.world_time = s["world_time"]
        self.sample = s["sample"]
        self.initial_yaw = self.sample["yaw"]
        self.history = [0,0]
        if self.mode=="vision": self.images.clear()
        self.score = ParkourScore(self.geometry,self.sample,self.settings["reward"])
        self.last_ticks = []
        if self.recorder:
            self.recorder.begin(dict(discipline="parkour",track=self.track,seed=start_seed,start=self.sample,
                geometry=self.geometry,model=self.model,policy_step=self.policy_step,decision=self.decisions,
                stage=self.geometry.get("stage",self.settings["stage"]),config=self.settings,obs_version=OBS_VERSION,action_version=self.action_version,
                reward_names=sorted(self.settings["reward"])))
        return self.observation(self.sample), {"seed": start_seed}

    def step(self, action):
        if not self.action_space.contains(np.asarray(action)):
            raise ValueError("Invalid parkour action")
        code = pack(action)
        ticks = self.settings["ticks"]
        s = self.client.request("STEP",episode=self.episode,action=code,ticks=ticks)
        fs = s["frames"]
        if (s["episode"] != self.episode or s["start"] != self.tick or
                not 1 <= len(fs) <= ticks or (len(fs)<ticks and not s["end"]) or
                s["server_tick"] != s["tick"] or s["tick"] != self.tick+len(fs) or
                s["world_time"] != self.world_time+len(fs)):
            raise BridgeError("Parkour tick acknowledgement mismatch")
        self.world_time = s["world_time"]
        self.decisions += 1
        totals = dict.fromkeys(self.settings["reward"],0.)
        self.last_ticks = []
        for f in fs:
            self.tick += 1
            prev, self.sample = self.sample, f
            parts,events,outcome = self.score.tick(f,self.tick >= self.settings["episode_ticks"])
            if f["action"] != code:
                raise BridgeError("Applied action mismatch")
            for name,value in parts.items():
                totals[name] += value
            self.last_ticks.append((f,parts,events))
            if self.recorder:
                self.recorder.append(self.decisions,self.policy_step,f,parts,events)
        if outcome != s["end"]:
            raise BridgeError("Parkour termination disagrees with game")
        episode_id=self.recorder.episode if self.recorder else None
        if self.recorder and outcome:
            self.recorder.end(outcome)
        if self.curriculum and outcome:
            promoted=self.curriculum.record(outcome=="finish")
            if promoted and self.recorder:
                self.recorder.mark(episode_id,f"reached_stage_{self.curriculum.stage}")
        self.history = [self.history[-1],code]
        info = dict(tick=self.tick,outcome=outcome,pos=f["pos"],speed=float(np.linalg.norm(f["vel"]))*20,
                    reward_parts=totals,action=code,events=[row[2] for row in self.last_ticks],
                    stage=self.geometry.get("stage",self.settings["stage"]))
        obs = self.observation(prev)
        info["sensors"] = {k:f[k] for k in ("grid","rays","edges","yaw","ground","support") if k in f}
        info["observation"] = dict(shape=list(obs.shape),mean_intensity=float(obs.mean())) if self.mode=="vision" else obs.tolist()
        return obs,sum(totals.values()),outcome in ("finish","fall","invalid"),outcome=="timeout",info

    def close(self):
        if self.recorder:
            self.recorder.end("interrupted")
        if self.client:
            self.client.close()
            self.client = None


def reference_action(env):
    if "routes" in env.geometry:
        targets = env.score.routes[env.score.reached]
        box = env.geometry["platforms"][targets[-1] if getattr(env,"alternate",False) else targets[0]]
        px,_,pz = env.sample["pos"]
        tx, tz = (box[0]+box[3]+1)/2, (box[2]+box[5]+1)/2
        wanted = math.degrees(math.atan2(px-tx,tz-pz))
        delta = (wanted-env.sample["yaw"]+180)%360-180
        turn = 0 if abs(delta)<2.5 else (2 if delta>0 else 1) if abs(delta)<10 else (4 if delta>0 else 3)
        jump = not env.geometry["movement"] and env.sample["ground"] and env.sample["edges"][0]<.95
        return [1,0,1,int(jump),0,turn]
    at_edge = env.sample["edges"][0] < .85 and env.sample["ground"]
    return [1,0,1,int(at_edge),0,0]
