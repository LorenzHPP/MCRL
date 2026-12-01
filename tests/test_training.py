"""Synthetic training lifecycle only. Minecraft measurements come from mcrl.validate."""
import json
import gymnasium as gym
import numpy as np
import torch
from mcrl.train import CheckpointPPO, Metrics


class ShortEpisode(gym.Env):
    observation_space = gym.spaces.Box(-1,1,(17,),np.float32)
    action_space = gym.spaces.Discrete(9)

    def reset(self, *, seed=None, options=None):
        super().reset(seed=seed)
        return self.observation_space.low.copy(), {}

    def step(self, action):
        info = dict(outcome="finish", tick=1, reward_parts={"finish": 1.0}, collisions=0,
                    pos=[0,197,1], speed=.1, lidar=[32]*19, action="W")
        return self.observation_space.high.copy(), 1.0, True, False, info


def test_terminal_logging_and_resume_after_update(tmp_path):
    torch.set_num_threads(1)
    env = ShortEpisode()
    model = CheckpointPPO("MlpPolicy",env,seed=12,n_steps=4,batch_size=4,n_epochs=1,
                          tensorboard_log=str(tmp_path/"tb"))
    model.learn(4,callback=Metrics(tmp_path))
    first = tmp_path / "checkpoints" / "ppo-00000004.zip"
    saved = CheckpointPPO.load(first, env=env)
    np.testing.assert_equal(saved.predict(env.reset()[0],deterministic=True)[0],
                            model.predict(env.reset()[0],deterministic=True)[0])
    saved.learn(4,reset_num_timesteps=False,callback=Metrics(tmp_path))
    assert (tmp_path/"checkpoints"/"ppo-00000008.zip").is_file()
    assert len((tmp_path/"episodes.jsonl").read_text().splitlines()) == 8
    assert json.loads((tmp_path/"live.json").read_text())["decisions"] == 8
