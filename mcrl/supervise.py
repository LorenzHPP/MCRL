"""Own a local Fabric client and recover parkour training from confirmed optimizer updates."""
import argparse
import os
from pathlib import Path
import subprocess
import time

from .bridge import BridgeError,Client
from .env import config
from .parkour import DEFAULT
from .parkour_train import run


def ready(port):
    try:
        client = Client(port)
    except ConnectionError:
        return None
    try:
        health = client.request("HEALTH_CHECK")
        if health.get("discipline")!="parkour":
            raise RuntimeError(f"Port {port} is owned by a different discipline")
        return health["ready"]
    finally:
        client.close()


def supervise(args):
    settings = config(args.config)
    directory = args.run.resolve()
    if directory.exists() and not args.resume:
        raise FileExistsError(directory)
    process = None
    resume = args.resume
    failures = 0
    previous_step = -1
    while True:
        status = ready(args.port)
        if not status:
            if status is None and (process is None or process.poll() is not None):
                launcher = Path(__file__).resolve().parents[1]/"scripts"/"start-client.ps1"
                cmd = ["powershell.exe","-NoProfile","-ExecutionPolicy","RemoteSigned","-File",str(launcher),
                       "-Discipline","parkour","-Port",str(args.port),"-TickRate",str(args.tick_rate)]
                if args.runtime:
                    cmd.extend(["-Runtime",str(args.runtime)])
                if args.jdk:
                    cmd.extend(["-Jdk",str(args.jdk)])
                if args.repair_assets:
                    cmd.append("-RepairAssets")
                process = subprocess.Popen(cmd)
            deadline = time.monotonic()+300
            while not ready(args.port):
                if process is not None and process.poll() is not None:
                    raise RuntimeError(f"Fabric launcher exited with {process.returncode}")
                if time.monotonic()>deadline:
                    raise TimeoutError("Fabric did not open the training world")
                time.sleep(2)
        try:
            run(settings,directory,args.port,resume)
            return
        except (ConnectionError,TimeoutError,BridgeError) as error:
            # A schema or tick mismatch is a failed acceptance, not a transient outage.
            if isinstance(error,BridgeError) and not any(s in str(error) for s in
                    ("unavailable","deadline","Reset required","not ready","local MCRL world")):
                raise
            steps = sorted((directory/"checkpoints").glob("ppo-*.zip"))
            step = int(steps[-1].stem[4:]) if steps else 0
            failures = failures+1 if previous_step==step else 1
            previous_step = step
            if failures>args.retries:
                raise RuntimeError(f"Repeated loss of client at optimizer step {step}") from error
            resume = True
            print(f"Client disconnected at checkpoint {step}. Recovery {failures}/{args.retries}.",flush=True)
            time.sleep(min(2**failures,10))


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config",default=DEFAULT,type=Path)
    parser.add_argument("--run",type=Path,required=True)
    parser.add_argument("--port",default=47182,type=int)
    parser.add_argument("--tick-rate",default=20,type=int,choices=range(20,121),metavar="20..120")
    parser.add_argument("--resume",action="store_true")
    parser.add_argument("--jdk",default=os.environ.get("JAVA_HOME"),type=Path)
    parser.add_argument("--runtime",type=Path)
    parser.add_argument("--repair-assets",action="store_true")
    parser.add_argument("--retries",type=int,default=5)
    supervise(parser.parse_args())
