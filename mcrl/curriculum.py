"""Use only courses with a recorded successful vanilla verification run."""
from collections import deque
import hashlib
import json
from pathlib import Path

from .replay import canonical


def fingerprint(geometry):
    return hashlib.sha256(canonical(geometry).encode()).hexdigest()


class Curriculum:
    def __init__(self, settings):
        opts = settings["curriculum"]
        self.window = opts["window"]
        self.threshold = opts["threshold"]
        self.stage = settings["stage"]
        self.history = deque(maxlen=self.window)
        path = Path(opts["catalog"])
        if not path.is_absolute():
            path = Path(__file__).resolve().parents[1]/path
        self.courses = json.loads(path.read_text(encoding="utf-8"))["courses"]
        if not 0<self.threshold<=1 or self.window<1:
            raise ValueError("Invalid curriculum promotion settings")
        for stage in range(1,10):
            for split in ("train","validation","test"):
                if not self.choices(stage,split):
                    raise ValueError(f"No certified {split} courses for stage {stage}")

    def choices(self,stage,split):
        return [c for c in self.courses if c["stage"]==stage and c["split"]==split]

    def choose(self,rng):
        choices = self.choices(self.stage,"train")
        return choices[int(rng.integers(len(choices)))]

    def record(self,success):
        self.history.append(bool(success))
        if self.stage<9 and len(self.history)==self.window and sum(self.history)/self.window>=self.threshold:
            self.stage += 1
            self.history.clear()
            return True
        return False

    def state(self):
        return dict(stage=self.stage,history=list(self.history),catalog_digest=fingerprint(self.courses))

    def restore(self,state):
        if state["catalog_digest"]!=fingerprint(self.courses):
            raise ValueError("Certified course catalog differs from checkpoint")
        self.stage = state["stage"]
        self.history.extend(state["history"])
