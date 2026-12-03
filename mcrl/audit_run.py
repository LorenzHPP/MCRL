"""Reconcile the independent SB3 episode log, optimizer checkpoints and tick archive."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import statistics
import zipfile

from . import replay


def audit_run(directory):
    settings = json.loads((directory/"manifest.json").read_text())["config"]
    rows = [json.loads(line) for line in (directory/"episodes.jsonl").read_text().splitlines()]
    path = directory/"training.sqlite3"
    outcomes = Counter()
    ticks = jumps = decisions = completed = 0
    last_decision = 0
    recovered = []
    unacknowledged = []
    with sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True) as db:
        if db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("SQLite integrity check failed")
        entries = list(db.execute("SELECT id,json_extract(header,'$.decision') FROM episodes ORDER BY id"))
        for index,(episode,_) in enumerate(entries):
            header,outcome,frames = replay.read_episode(db,episode)
            outcomes[outcome] += 1
            ticks += len(frames)
            jumps += sum(bool(f["events"] & replay.JUMP) for f in frames)
            previous = header["decision"]
            if previous != last_decision:
                if previous > last_decision or previous % settings["rollout"]:
                    raise ValueError(f"Unexpected decision gap before episode {episode}")
                recovered.append(dict(archived_through=last_decision,resumed_at=previous))
            for f in frames:
                if f["decision"] != previous:
                    if f["decision"] != previous+1:
                        raise ValueError(f"Discontinuous decisions in episode {episode}")
                    decisions += 1
                previous = f["decision"]
            last_decision = previous
            if outcome in ("fall","finish","timeout","invalid"):
                row = rows[completed] if completed < len(rows) else None
                # DummyVecEnv resets a completed game before calling the SB3 callback.
                # A disconnect in that reset leaves the full terminal tick in the archive.
                rewound_next = index+1<len(entries) and entries[index+1][1]<previous
                if rewound_next and (row is None or row["step"]!=previous):
                    unacknowledged.append(dict(episode=episode,step=previous,outcome=outcome))
                    continue
                if row is None:
                    raise ValueError(f"Missing trainer record for completed episode {episode}")
                completed += 1
                total = sum(sum(f["parts"].values()) for f in frames)
                if (row["outcome"]!=outcome or row["ticks"]!=len(frames) or
                        row["step"]!=previous or abs(row["reward"]-total)>1e-8):
                    raise ValueError(f"Trainer and replay disagree for episode {episode}")
    if completed != len(rows):
        raise ValueError("Trainer episode count differs")
    checkpoints = sorted((directory/"checkpoints").glob("ppo-*.zip"))
    expected_steps = list(range(settings["rollout"],settings["decisions"]+1,settings["rollout"]))
    if [int(p.stem.split("-")[1]) for p in checkpoints] != expected_steps:
        raise ValueError("Missing or unexpected optimizer checkpoint")
    for path_model in [*checkpoints,directory/"export.zip"]:
        with zipfile.ZipFile(path_model) as model:
            data = json.loads(model.read("data"))
            if model.testzip() is not None or data["num_timesteps"]!=data["mcrl"]["policy_step"]:
                raise ValueError(f"Incomplete optimizer archive: {path_model}")
    discarded = sum(item["archived_through"]-item["resumed_at"] for item in recovered)
    if last_decision!=expected_steps[-1] or decisions-discarded!=expected_steps[-1]:
        raise ValueError("Training budget differs from decisions recorded")
    segments = [json.loads(line) for line in (directory/"throughput.jsonl").read_text().splitlines()]
    timed_decisions = sum(part["decisions"] for part in segments)
    elapsed = sum(part["seconds"] for part in segments)
    report = dict(confirmed_model_decisions=expected_steps[-1],recorded_decisions=decisions,
        verified_checkpoints=len(checkpoints),ticks=ticks,jumps=jumps,outcomes=dict(outcomes),
        recoveries=recovered,decisions_from_discarded_rollouts=discarded,
        matched_completed_episodes=completed,terminal_before_failed_reset=unacknowledged,
        archive_bytes=path.stat().st_size,
        bytes_per_1000_decisions=path.stat().st_size*1000/decisions,timed_decisions=timed_decisions,
        timed_training_seconds=elapsed,measured_decisions_per_second=timed_decisions/elapsed)
    if timed_decisions==decisions:
        report["simulated_ticks_per_second"] = ticks/elapsed
    elif settings["ticks"]==1:
        report["simulated_ticks_per_second"] = timed_decisions/elapsed
    sample_path = directory/"hardware.jsonl"
    if sample_path.exists():
        raw = [json.loads(line) for line in sample_path.read_text(encoding="utf-8-sig").splitlines()]
        samples = [b for a,b in zip(raw,raw[1:]) if (b["decisions"] or 0)>(a["decisions"] or 0)]
        report["hardware_samples"] = len(samples)
        for name in ("cpu_percent","gpu_percent","gpu_memory_mib"):
            values = [row[name] for row in samples if row[name] is not None]
            if values:
                report[name+"_median"] = statistics.median(values)
    return report


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    args = parser.parse_args()
    print(json.dumps(audit_run(args.run),indent=2))
