"""Play fixed policies on identical held-out starts without updating their weights."""
import argparse
import json
from pathlib import Path
import time
from stable_baselines3 import PPO
from .curriculum import Curriculum
from .parkour import OBS_VERSION, action_version
from .parkour_train import evaluate
from .replay import Recorder
from .train import save_json


def watch(run,models,port,count,output=None):
    if count<1:
        raise ValueError("Choose at least one test start")
    settings=json.loads((run/"manifest.json").read_text())["config"]
    agents=[PPO.load(path,device="cpu") for path in models]
    track=settings["test_track"]
    courses=None
    if "curriculum" in settings:
        curriculum=Curriculum(settings)
        stage=min(model.mcrl["stage"] for model in agents)
        track=f"stage-{stage}"
        courses=curriculum.choices(stage,"test")[:count]
    results=[]
    for model in agents:
        metadata=model.mcrl
        if (metadata["obs_version"]!=OBS_VERSION or metadata["action_version"]!=action_version(metadata["config"]) or
                metadata["config"]["mode"]!=settings["mode"] or
                metadata["config"].get("target_vector")!=settings.get("target_vector")):
            raise ValueError("Selected model has incompatible observations or actions")
    archive=run/f"watch-{time.time_ns()}.sqlite3"
    recorder=Recorder(archive)
    try:
        for path,model in zip(models,agents):
            # Compare the same starts while keeping each policy's original steering.
            model_settings = {**settings,"action_version":model.mcrl["action_version"]}
            result=evaluate(path.stem,model,model_settings,port,track,len(courses) if courses else count,recorder,courses)
            results.append(dict(result,archive=str(archive)))
    finally:
        recorder.close()
    if output: save_json(output,results)
    return results


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    parser.add_argument("models",type=Path,nargs="+")
    parser.add_argument("--port",default=47183,type=int)
    parser.add_argument("--count",default=5,type=int)
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    print(json.dumps(watch(args.run,args.models,args.port,args.count,args.output),indent=2))
