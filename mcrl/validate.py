"""Run against the real Fabric bridge. Exits nonzero on any failed physical invariant."""
import argparse
import json
from pathlib import Path
import time
import numpy as np
from stable_baselines3.common.env_checker import check_env
from .bridge import Client, BridgeError
from .env import IceboatEnv, config


def verify(ok, message):
    if not ok:
        raise RuntimeError(message)


def validate(port):
    client = Client(port)
    measurements = {}
    def reset():
        return client.request("RESET", track="straight", seed=47181, limit=240)
    def step(state, action, ticks=2):
        reply = client.request("STEP", episode=state["episode"], action=action, ticks=ticks)
        verify(reply["start"] == state["tick"] and reply["tick"] == reply["server_tick"] ==
               state["tick"] + len(reply["frames"]), "Incorrect tick counters")
        verify(reply["world_time"] - state["world_time"] == len(reply["frames"]), "Server world-time drift")
        return reply
    try:
        verify(client.request("HEALTH_CHECK")["ready"], "Minecraft training world is not ready")
        for pause in (False, True):
            state = reset()
            initial = state["sample"]
            verify(np.linalg.norm(initial["vel"][:1] + initial["vel"][2:]) < 1e-6, "Reset speed")
            verify(3 < initial["lidar"][0] < 8 and 3 < initial["lidar"][-1] < 8, "Unexpected side walls")
            trace = []
            for i, action in enumerate([1]*9 + [0,5,0]):
                state = step(state,action)
                for f in state["frames"]:
                    trace.append([*f["pos"],*f["vel"],f["yaw"]])
                if i == 6 and pause:
                    verify(np.linalg.norm(state["sample"]["vel"]) > .1, "Boat not gliding")
                    time.sleep(.8)
                    now = client.request("OBSERVE", episode=state["episode"])
                    verify(now["sample"] == state["sample"] and now["tick"] == state["tick"] and
                           now["world_time"] == state["world_time"], "Boat advanced while trainer paused")
            if not pause:
                reference = trace
            else:
                drift = float(np.max(np.abs(np.asarray(trace) - reference)))
                measurements["max_trace_difference"] = drift
                differences = np.abs(np.asarray(trace)-reference)
                worst = np.unravel_index(differences.argmax(),differences.shape)
                verify(drift < 1e-5, f"Trajectory diverged after delay: {drift} at tick {worst[0]+1}, "
                       f"component {worst[1]} ({trace[worst[0]]} versus {reference[worst[0]]})")
        effects = {}
        for action in range(9):
            state = reset()
            initial = state["sample"]
            client.request("SET_ACTION", episode=state["episode"], action=action)
            result = client.request("STEP", episode=state["episode"], ticks=12)
            verify(result == client.exchange(dict(client.last)), "Duplicate request advanced physics")
            last = result["sample"]
            effects[action] = [round(last["along"]-initial["along"],5),round(last["yaw"]-initial["yaw"],5)]
        verify(effects[1][0] > effects[0][0] and effects[4][0] < 0, "Throttle direction")
        verify(effects[2][1]*effects[3][1] < 0 and effects[5][1]*effects[6][1] < 0 and
               effects[7][1]*effects[8][1] < 0, "Steering direction")
        measurements["action_effects_along_yaw"] = effects
        state = reset()
        for i in range(80):
            state = step(state, 5 if i < 7 else 1)
            if any(f["collision"] for f in state["frames"]):
                measurements["wall_contact_tick"] = state["tick"]
                break
            if state["end"]:
                break
        verify("wall_contact_tick" in measurements, "Wall contact not detected")
        episode = state["episode"]
    finally:
        client.close()
    with_client = Client(port)
    try:
        try:
            with_client.request("STEP", episode=episode, action=1)
        except BridgeError:
            pass
        else:
            raise RuntimeError("Stale session accepted")
    finally:
        with_client.close()
    env = IceboatEnv(config(),port=port)
    try:
        check_env(env, warn=True)
    finally:
        env.close()
    return measurements


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=47181)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = validate(args.port)
    print(json.dumps(result, indent=2))
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True)
        args.output.write_text(json.dumps(result,indent=2),encoding="utf-8")
