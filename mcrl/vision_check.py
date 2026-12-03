"""Verify the image clock and run one real CUDA CNN update without archiving pixels."""
import argparse
import json
from pathlib import Path
import numpy as np
import torch
from .env import config
from .parkour import DEFAULT, ParkourEnv
from .parkour_train import ParkourPPO
from .replay import Recorder


def check(port,directory):
    directory.mkdir(parents=True,exist_ok=False)
    settings=config(DEFAULT.with_name("parkour-vision.json"))
    recorder=Recorder(directory/"training.sqlite3")
    env=ParkourEnv(settings,port=port,recorder=recorder)
    try:
        obs,_=env.reset(seed=19)
        if obs.dtype!=np.uint8 or obs.shape!=(4,84,84) or not np.array_equal(obs[0],obs[3]):
            raise RuntimeError("Unexpected reset stack")
        differences=[]
        for _ in range(8):
            newer,*_=env.step([1,0,1,0,0,2])
            if not np.array_equal(obs[1:],newer[:-1]): raise RuntimeError("Frame stack clock mismatch")
            differences.append(int(np.count_nonzero(newer[-1]!=newer[-2])))
            obs=newer
        if not any(differences): raise RuntimeError("Camera motion did not change image")
        env.model="vision-smoke"
        model=ParkourPPO("CnnPolicy",env,device="cuda",seed=19,n_steps=64,batch_size=32,n_epochs=1,
                         tensorboard_log=str(directory/"tb"))
        before=[p.detach().clone() for p in model.policy.parameters()]
        model.learn(64)
        changed=any(not torch.equal(p,q) for p,q in zip(before,model.policy.parameters()))
        if not changed: raise RuntimeError("CNN weights did not change")
        restored=ParkourPPO.load(directory/"checkpoints"/"ppo-00000064.zip",device="cuda")
        np.testing.assert_equal(model.predict(obs,deterministic=True)[0],restored.predict(obs,deterministic=True)[0])
        report=dict(shape=list(obs.shape),confirmed_decisions=model.num_timesteps,changed_pixels=differences,
                    updated_weights=changed,gpu=torch.cuda.get_device_name(0))
        (directory/"vision-check.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
        return report
    finally:
        env.close()
        recorder.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",default=47183,type=int)
    parser.add_argument("--output",required=True,type=Path)
    args=parser.parse_args()
    print(json.dumps(check(args.port,args.output),indent=2))
