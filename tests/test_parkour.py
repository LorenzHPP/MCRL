import sqlite3
import numpy as np
import pytest

from mcrl.env import config
from mcrl.parkour import ACTION_VERSION, DEFAULT, LEGACY_ACTION_VERSION, ParkourScore, action_version, pack, unpack, DIMS
from mcrl import replay


def frame(z=0., **kw):
    return dict(dict(pos=[0.,197.,z],vel=[0.,0.,0.],yaw=0.,pitch=0.,action=0,ground=True,
                     support=0,collision=False,sprint=False),**kw)


def test_actions_round_trip():
    for action in np.ndindex(*DIMS):
        assert tuple(unpack(pack(action))) == action


def test_legacy_camera_version_and_current_presets():
    assert action_version({}) == LEGACY_ACTION_VERSION == 1
    assert action_version(config(DEFAULT)) == ACTION_VERSION == 2
    with pytest.raises(ValueError,match="Unsupported Parkour action version"):
        action_version({"action_version":3})


@pytest.mark.parametrize("filename", ["parkour-pilot.json", "parkour-curriculum.json",
                                     "parkour-long.json", "parkour-jump-chain.json"])
def test_spatial_presets_use_local_sensors_without_target_hint(filename):
    from mcrl.parkour import ParkourEnv

    settings = config(DEFAULT.with_name(filename))
    assert settings["target_vector"] is False
    env = ParkourEnv(settings)
    env.initial_yaw = 0.
    env.history = [0, 0]
    env.sample = frame(grid="0"*105, rays=[6.]*10, edges=[4.]*4)
    first = env.observation(env.sample)
    shifted = {**env.sample, "pos": [512., 227., -512.]}
    env.sample = shifted
    assert first.shape == env.observation_space.shape == (147,)
    np.testing.assert_array_equal(env.observation(shifted), first)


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


def test_hard_exit_preserves_confirmed_partial_block(tmp_path):
    import subprocess
    import sys

    path=tmp_path/"crash.sqlite3"
    worker="""import os, sys
from mcrl.replay import Recorder
r=Recorder(sys.argv[1])
r.begin(dict(track='jump',reward_names=['time']))
f=dict(pos=[0.,0.,0.],vel=[0.,0.,0.],yaw=0.,pitch=0.,ground=True,sprint=False,
       collision=False,support=0,action=0)
for i in range(71):
    r.append(i+1,0,f,dict(time=-.01),0)
os._exit(7)
"""
    assert subprocess.run([sys.executable,"-c",worker,str(path)]).returncode==7
    recovered=replay.Recorder(path)
    try:
        _,end,frames=replay.read_episode(recovered.db,1)
        assert end=="interrupted" and [f["decision"] for f in frames]==list(range(1,72))
    finally:
        recovered.close()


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
    assert saved.mcrl["action_version"]==ACTION_VERSION
    assert saved.num_timesteps==saved.mcrl["policy_step"]==4
    saved.learn(4,reset_num_timesteps=False)
    assert (tmp_path/"checkpoints"/"ppo-00000008.zip").is_file()


def test_alternate_route_and_illegal_skip():
    geo=dict(platforms=[[0,196,z,2,196,z+1] for z in (0,4,4,8)],
             routes=[[1,2],[3],[3],[]],movement=False,floor=196)
    weights=config(DEFAULT)["reward"]
    for branch in (1,2):
        score=ParkourScore(geo,frame(),weights)
        score.tick(frame(3,ground=False,support=-1),False)
        parts,events,end=score.tick(frame(4,support=branch),False)
        assert not end and events & replay.CHECKPOINT and parts["checkpoint"]==20
        score.tick(frame(7,ground=False,support=-1),False)
        assert score.tick(frame(8,support=3),False)[2]=="finish"
    score=ParkourScore(geo,frame(),weights)
    score.tick(frame(7,ground=False,support=-1),False)
    parts,_,end=score.tick(frame(8,support=3),False)
    assert end=="invalid" and parts["finish"]==0 and parts["landing"]==0


def test_curriculum_promotion_and_resume():
    from mcrl.curriculum import Curriculum
    settings=config(DEFAULT.with_name("parkour-curriculum.json"))
    c=Curriculum(settings)
    for _ in range(19): assert not c.record(True)
    snapshot=c.state()
    restored=Curriculum(settings)
    restored.restore(snapshot)
    assert restored.record(False) and restored.stage==2 and not restored.history
    for stage in range(1,10):
        train={r["seed"] for r in c.choices(stage,"train")}
        held_out={r["seed"] for r in c.choices(stage,"test")}
        assert train.isdisjoint(held_out)
