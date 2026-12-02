"""Paired recorder benchmark on identical live validation trajectories."""
import argparse
import json
from pathlib import Path
import statistics
import time

from .parkour import ParkourEnv, reference_action
from .replay import Recorder


def benchmark(port, directory):
    directory.mkdir(parents=True,exist_ok=False)
    rows = []
    for pair in range(3):
        for enabled in ([False,True] if pair%2==0 else [True,False]):
            rec = Recorder(directory/f"pair-{pair}.sqlite3") if enabled else None
            env = ParkourEnv(port=port,recorder=rec)
            calls = []
            try:
                env.reset(options={"map_seed":47181})
                for _ in range(5):
                    start = time.perf_counter()
                    env.client.request("OBSERVE",episode=env.episode)
                    calls.append(time.perf_counter()-start)
                cpu = time.process_time()
                start = time.perf_counter()
                while True:
                    _,_,done,truncated,info = env.step(reference_action(env))
                    if done or truncated:
                        break
                elapsed = time.perf_counter()-start
                rows.append(dict(pair=pair,recorded=enabled,decisions=env.decisions,ticks=env.tick,
                    outcome=info["outcome"],seconds=elapsed,trainer_cpu_seconds=time.process_time()-cpu,
                    observe_rtt_ms=1000*statistics.median(calls)))
            finally:
                env.close()
                if rec:
                    rec.close()
    if any(r["ticks"]!=rows[0]["ticks"] or r["outcome"]!="finish" for r in rows):
        raise ValueError("Benchmark trajectories differ")
    rates = {str(enabled):statistics.median(r["decisions"]/r["seconds"] for r in rows if r["recorded"]==enabled)
             for enabled in (False,True)}
    report = dict(pairs=rows,median_decisions_per_second=rates)
    (directory/"benchmark.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    return report


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--port",type=int,default=47182)
    args = parser.parse_args()
    print(json.dumps(benchmark(args.port,args.output),indent=2))
