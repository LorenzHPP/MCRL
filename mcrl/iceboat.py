"""Policy inputs and scoring for Iceboat. Position and gate data stay outside the policy."""
import math
import numpy as np

ACTIONS = ("idle", "W", "A", "D", "S", "W+A", "W+D", "S+A", "S+D")
KEYS = np.array([[int(k in action.split("+")) for k in ("W", "A", "D", "S")]
                 for action in ACTIONS], dtype=np.float32)
OBS_VERSION = 1


def body_frame(vector, yaw):
    x, y, z = vector
    angle = math.radians(yaw)
    return np.array([-x * math.sin(angle) + z * math.cos(angle),
                     -x * math.cos(angle) - z * math.sin(angle), y])


def observation(current, previous, history, mode):
    yaw = current["yaw"]
    velocity = np.asarray(current["vel"])
    acceleration = velocity - previous["vel"]
    yaw_rate = (yaw - previous["yaw"] + 180) % 360 - 180
    values = [*body_frame(velocity, yaw) / 4, np.linalg.norm(velocity) / 4,
              *body_frame(acceleration, yaw) / 0.25, yaw_rate / 30,
              float(current["collision"]), *KEYS[history[0]], *KEYS[history[1]]]
    if mode == "lidar":
        values.extend(np.asarray(current["lidar"]) / 32)
    elif mode != "telemetry":
        raise ValueError(f"Unknown observation mode {mode}")
    obs = np.asarray(values, dtype=np.float32)
    if not np.isfinite(obs).all():
        raise ValueError("Non-finite Minecraft observation")
    return np.clip(obs, -1, 1)


class Race:
    def __init__(self, length, weights, start):
        self.gates = [length / 3, 2 * length / 3, length]
        self.weights = weights
        self.furthest = self.previous = start["along"]
        self.next_gate = 0
        self.touching = start["collision"]
        self.collisions = 0
        self.ended = False

    def score(self, frames):
        if self.ended:
            raise ValueError("Episode already ended")
        parts = dict.fromkeys(self.weights, 0.0)
        reason = ""
        for frame in frames:
            along = frame["along"]
            parts["time"] += self.weights["time"]
            if frame["collision"] and not self.touching:
                self.collisions += 1
                parts["collision"] += self.weights["collision"]
            self.touching = frame["collision"]
            if not frame["valid"]:
                parts["off_track"] += self.weights["off_track"]
                reason = "off_track"
            else:
                parts["progress"] += max(0, along - self.furthest) * self.weights["progress"]
                self.furthest = max(self.furthest, along)
                while self.next_gate < len(self.gates) and self.previous < self.gates[self.next_gate] <= along:
                    self.next_gate += 1
                    if self.next_gate == len(self.gates):
                        parts["finish"] += self.weights["finish"]
                        reason = "finish"
                    else:
                        parts["checkpoint"] += self.weights["checkpoint"]
            self.previous = along
            if reason:
                self.ended = True
                break
        return parts, reason
