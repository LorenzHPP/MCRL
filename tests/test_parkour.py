import sqlite3
import numpy as np
import pytest

from mcrl.env import config
from mcrl.parkour import DEFAULT, ParkourScore, pack, unpack, DIMS
from mcrl import replay


def frame(z=0., **kw):
    return dict(dict(pos=[0.,197.,z],vel=[0.,0.,0.],yaw=0.,pitch=0.,action=0,ground=True,
                     support=0,collision=False,sprint=False),**kw)


def test_actions_round_trip():
    for action in np.ndindex(*DIMS):
        assert tuple(unpack(pack(action))) == action


def test_landing_requires_support_and_progress_is_not_repeatable():
    layout = dict(platforms=[[0,196,0,2,196,3],[0,196,6,2,196,9]],movement=False,floor=196)
    score = ParkourScore(layout,frame(),config(DEFAULT)["reward"])
    assert score.tick(frame(2),False)[0]["progress"] > 0
    score.tick(frame(1),False)
    assert score.tick(frame(2),False)[0]["progress"] == 0
    assert score.tick(frame(7,ground=False,support=-1),False)[2] == ""
    parts,events,end = score.tick(frame(7,support=1),False)
    assert parts["landing"]==10 and end=="finish" and events & replay.LAND
    with pytest.raises(ValueError):
        score.tick(frame(7,support=1),False)


def test_lossless_multiblock_recording_interrupt_and_corruption(tmp_path):
    path = tmp_path/"test.sqlite3"
    rec = replay.Recorder(path)
    with pytest.raises(RuntimeError,match="writer"):
        replay.Recorder(path)
    episode = rec.begin(dict(track="first_jump",reward_names=["progress","time"]))
    expected = []
    for i in range(135):
        f = frame(i/7,action=49,yaw=i/17)
        parts = dict(progress=i/27,time=-.01)
        rec.append(i+1,0,f,parts,replay.JUMP if i==3 else 0)
        expected.append((f,parts))
    rec.close()
    with sqlite3.connect(path) as db:
        _,end,frames = replay.read_episode(db,episode)
        assert end=="interrupted" and len(frames)==len(expected)
        for result,(f,parts) in zip(frames,expected):
            assert all(result[k]==v for k,v in f.items()) and result["parts"]==parts
        db.execute("UPDATE blocks SET digest=zeroblob(32) WHERE first_tick=65")
        with pytest.raises(ValueError,match="checksum"):
            replay.read_episode(db,episode)


def test_parkour_optimizer_checkpoint_metadata_and_resume(tmp_path):
    import gymnasium as gym
    import torch
    from mcrl.parkour_train import ParkourPPO

    class SyntheticParkour(gym.Env):
        action_space = gym.spaces.MultiDiscrete(DIMS)
        observation_space = gym.spaces.Box(-1,1,(28,),np.float32)
        model = "synthetic"
        settings = config(DEFAULT)

        def reset(self, *, seed=None, options=None):
            super().reset(seed=seed)
            return self.observation_space.low.copy(), {}

        def step(self, action):
            return self.observation_space.high.copy(), 1., True, False, {}

    torch.set_num_threads(1)
    env = SyntheticParkour()
    model = ParkourPPO("MlpPolicy",env,seed=10,n_steps=4,batch_size=4,n_epochs=1,
                       tensorboard_log=str(tmp_path/"tb"))
    model.learn(4)
    saved = ParkourPPO.load(tmp_path/"checkpoints"/"ppo-00000004.zip",env=env)
    assert saved.mcrl["stage"]==2 and saved.mcrl["config"]==env.settings
    assert saved.num_timesteps==saved.mcrl["policy_step"]==4
    saved.learn(4,reset_num_timesteps=False)
    assert (tmp_path/"checkpoints"/"ppo-00000008.zip").is_file()
