import numpy as np
import pytest
from mcrl.env import config
from mcrl.iceboat import Race, observation


def sample(along=0, **kw):
    return dict(dict(pos=[0,197,along], along=along, valid=True, vel=[0.1,0,1.3],
                     yaw=15, collision=False, lidar=[32]*19), **kw)


def race():
    return Race(48, config()["reward"], sample())


@pytest.mark.parametrize("mode,size", [("telemetry",17), ("lidar",36)])
def test_rotation_and_bounds(mode, size):
    a = sample()
    b = sample(vel=[.2,.03,1.4], yaw=20)
    def turn(s):
        x,y,z = s["vel"]
        return {**s, "vel":[-z,y,x], "yaw":s["yaw"]+90, "pos":[94,197,-64]}
    obs = observation(b,a,[2,5],mode)
    assert obs.shape == (size,) and np.all(abs(obs)<=1)
    np.testing.assert_allclose(obs, observation(turn(b),turn(a),[2,5],mode), atol=1e-6)


def test_progress_and_gate_cannot_be_farmed():
    r = race()
    first, _ = r.score([sample(17)])
    repeat, _ = r.score([sample(15),sample(17)])
    assert first["checkpoint"] == 10 and repeat["checkpoint"] == repeat["progress"] == 0


def test_sweep_multiple_gates_and_finish():
    r = race()
    parts, reason = r.score([sample(49)])
    assert parts["checkpoint"] == 20 and parts["finish"] == 100 and reason == "finish"
    with pytest.raises(ValueError):
        r.score([sample(49)])


def test_skipped_gate_and_shortcut():
    r = Race(48,config()["reward"],sample(19))
    parts, reason = r.score([sample(50)])
    assert parts["checkpoint"] == parts["finish"] == 0 and not reason
    parts, reason = race().score([sample(50,valid=False)])
    assert reason == "off_track" and parts["off_track"] == -20 and parts["finish"] == 0


def test_collision_onset_and_fast_time():
    r = race()
    parts, _ = r.score([sample(1,collision=True),sample(1,collision=True)])
    assert parts["collision"] == -1 and r.collisions == 1
    fast, _ = race().score([sample(48)])
    slow, _ = race().score([sample(0),sample(48)])
    assert sum(fast.values()) > sum(slow.values())
