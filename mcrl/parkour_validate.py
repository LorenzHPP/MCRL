"""Live acceptance using the local client, including airborne pauses and replay after reopening."""
import argparse
import json
import sqlite3
import tempfile
import time
from pathlib import Path

import numpy as np
from stable_baselines3.common.env_checker import check_env
from . import replay
from .env import config
from .parkour import ACTION_VERSION, DEFAULT, LEGACY_ACTION_VERSION, ParkourEnv, action_version, reference_action
from .playback import play


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def camera_trace(port, settings, recorder, version, delay):
    commands = [4]*6 + [3]*12 + [0]*6
    env = ParkourEnv({**settings,"action_version":version,"ticks":1,"episode_ticks":len(commands)},
                     port=port,track="movement",recorder=recorder)
    try:
        env.reset(options={"map_seed":47181})
        episode = recorder.episode
        headings = [env.sample["yaw"]]
        for i,command in enumerate(commands,1):
            env.step([0,0,0,0,0,command])
            headings.append(env.sample["yaw"])
            if delay and i in (6,18):
                time.sleep(delay)
                state = env.client.request("OBSERVE",episode=env.episode)
                require(state["sample"]==env.sample and state["tick"]==state["server_tick"]==env.tick,
                        "A paused turn advanced the simulation")
        return episode,np.diff(headings)
    finally:
        env.close()


def validate(port, destination):
    destination = Path(destination)
    destination.mkdir(parents=True,exist_ok=True)
    archive = destination / "acceptance.sqlite3"
    if archive.exists():
        raise FileExistsError(archive)
    recorder = replay.Recorder(archive)
    settings = config(DEFAULT)
    measured = {}
    ids = []
    try:
        for ticks in (1,2):
            traces = []
            for delayed in (False,True):
                env = ParkourEnv({**settings,"ticks":ticks},port=port,recorder=recorder)
                try:
                    env.reset(options={"map_seed":47181})
                    health = env.client.request("HEALTH_CHECK")
                    require(health["ready"] and health["world"]=="MCRL-Parkour-v1","Wrong world")
                    require(env.sample["support"]==0 and 3 < env.sample["rays"][-2] < 4.5,
                            "Missing start platform or test wall")
                    ids.append(recorder.episode)
                    trace = []
                    paused = set()
                    saw_gap = False
                    while True:
                        _,_,done,timeout,info = env.step(reference_action(env))
                        for f,parts,events in env.last_ticks:
                            trace.append(([*f["pos"],*f["vel"],f["yaw"],f["pitch"]],events,f["support"],f["ground"]))
                            saw_gap |= f["ground"] and f["edges"][0] < 1 and f["rays"][5] > 4
                        f = env.sample
                        phase = "ascent" if f["vel"][1] > .05 else "descent" if f["vel"][1] < -.05 else ""
                        if delayed and not f["ground"] and phase and phase not in paused:
                            time.sleep(.8)
                            obs = env.client.request("OBSERVE",episode=env.episode)
                            require(obs["sample"]==f and obs["world_time"]==env.world_time and
                                    obs["tick"]==obs["server_tick"]==env.tick,"Player moved while paused")
                            paused.add(phase)
                        if done or timeout:
                            break
                    require(saw_gap and info["outcome"]=="finish","Reference did not sense gap and land on target")
                    require(not delayed or len(paused)==2,"Missed a flight phase")
                    traces.append(trace)
                finally:
                    env.close()
            require([r[1:] for r in traces[0]]==[r[1:] for r in traces[1]],"Contact/event drift")
            delta = float(np.max(np.abs(np.array([r[0] for r in traces[0]])-np.array([r[0] for r in traces[1]]))))
            require(delta <= 1e-5,"Trajectory drift")
            measured[f"interval_{ticks}"] = dict(finish_tick=len(traces[0]),max_trace_difference=delta,
                                                  paused_seconds_per_phase=.8)
        # A sprint without a jump must fall. An idle attempt must time out.
        for expected,action,limit in [("fall",[1,0,1,0,0,0],96),("timeout",[0]*6,4)]:
            env = ParkourEnv({**settings,"episode_ticks":limit},port=port,recorder=recorder)
            try:
                env.reset(options={"map_seed":47181})
                ids.append(recorder.episode)
                while True:
                    _,_,done,timeout,info = env.step(action)
                    if done or timeout:
                        break
                require(info["outcome"]==expected,"Wrong terminal event")
                measured[expected+"_tick"] = env.tick
            finally:
                env.close()
        effects = {}
        env = ParkourEnv({**settings,"ticks":2},port=port)
        try:
            for name,action in dict(idle=[0]*6,walk=[1,0,0,0,0,0],back=[2,0,0,0,0,0],
                    left=[0,1,0,0,0,0],right=[0,2,0,0,0,0],sprint=[1,0,1,0,0,0],
                    sneak=[1,0,0,0,1,0],diagonal=[1,1,0,0,0,0],turn=[0,0,0,0,0,2]).items():
                env.reset(options={"map_seed":47181})
                start = np.array(env.sample["pos"])
                for _ in range(4):
                    env.step(action)
                delta = np.array(env.sample["pos"])-start
                effects[name] = [*delta.tolist(),env.sample["yaw"]]
            expected_turn = 37.5 if action_version(settings)==ACTION_VERSION else 40.
            require(effects["sprint"][2]>effects["walk"][2]>effects["sneak"][2]>0 and effects["back"][2]<0 and
                    effects["left"][0]>0>effects["right"][0] and effects["diagonal"][0]>0 and
                    effects["diagonal"][2]>0 and abs(effects["turn"][3]-expected_turn)<1e-5,"Key effects mismatch")
            env.reset(options={"map_seed":47181})
            for _ in range(20):
                env.step([0,2,0,0,0,0])
                if env.sample["collision"]:
                    break
            require(env.sample["collision"],"Wall collision missing")
        finally:
            env.close()
        measured["controls"] = effects
        legacy_id,legacy = camera_trace(port,settings,recorder,LEGACY_ACTION_VERSION,0)
        smooth_id,smooth = camera_trace(port,settings,recorder,ACTION_VERSION,0)
        paused_id,paused = camera_trace(port,settings,recorder,ACTION_VERSION,.8)
        ids.extend((legacy_id,smooth_id,paused_id))
        expected = [2.5,5,7.5,10,12.5,15] + list(np.arange(12.5,-15.1,-2.5)) + [-12.5,-10,-7.5,-5,-2.5,0]
        np.testing.assert_allclose(smooth,expected,rtol=0,atol=1e-5)
        np.testing.assert_allclose(legacy,[15]*6+[-15]*12+[0]*6,rtol=0,atol=1e-5)
        np.testing.assert_array_equal(paused,smooth)
        measured["camera_turns"] = dict(legacy_rates=legacy.tolist(),smooth_rates=smooth.tolist(),
            legacy_max_rate_change=float(max(abs(np.diff(legacy,prepend=0)))),
            smooth_max_rate_change=float(max(abs(np.diff(smooth,prepend=0)))),
            max_paused_difference=float(max(abs(paused-smooth))))
    finally:
        recorder.close()
    measured["playback"] = [play(archive,i,port) for i in ids]
    for mode in ("telemetry","spatial"):
        env = ParkourEnv({**settings,"mode":mode},port=port)
        try:
            check_env(env,warn=True)
        finally:
            env.close()
    with sqlite3.connect(archive) as db:
        require(db.execute("PRAGMA integrity_check").fetchone()[0]=="ok","Archive integrity")
    (destination/"validation.json").write_text(json.dumps(measured,indent=2),encoding="utf-8")
    return measured


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,default=47182)
    parser.add_argument("--output",type=Path)
    args = parser.parse_args()
    print(json.dumps(validate(args.port,args.output or tempfile.mkdtemp()),indent=2))
