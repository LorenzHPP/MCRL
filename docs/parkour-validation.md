# Parkour validation

The local Windows client used Minecraft Java 1.21.1, Fabric Loader 0.16.14 and JDK 21. The development machine has a Ryzen 5 5600X and an RTX 4060. The pilot configuration uses PyTorch 2.14.1 on CPU, Stable-Baselines3 2.6.0 and Gymnasium 1.1.1.

## Live acceptance

Run `python -m mcrl.parkour_validate --output <new-local-directory>` with the parkour client on port 47182. The acceptance archive includes six attempts. Each was reopened and its inputs played back in the real client. The reference controller has access to the measured edge distance. PPO selects its own actions.

| Decision interval | Reference finish tick | Pause on ascent | Pause on descent | Maximum paired trajectory difference |
|---|---:|---:|---:|---:|
| 1 tick | 31 | 0.8 s | 0.8 s | 0.0 |
| 2 ticks | 32 | 0.8 s | 0.8 s | 0.0 |

Paired trajectories compare the same interval and seed, 47181. World time, both tick counters and the player sample remained stationary during the pauses. Both pairs had identical contact and event ticks. A straight sprint without jumping fell on tick 31. Four idle ticks produced a timeout in the short time-limit fixture. Playback of all six attempts matched the recorded poses, velocities, contacts, events and reward components, with maximum movement difference 0.0.

Eight ticks of walking forward covered 1.4693 blocks. Sprinting covered 1.9101 and sneaking forward covered 0.5907. Four two-tick turns of +5 degrees/tick produced 40 degrees of yaw. The suite also checked backward movement, strafing in both directions, diagonal motion, wall contact, gap sensing and both observation modes using SB3's environment checker.

## Recorder throughput

Three paired, seeded reference jumps used the same 31 decisions each. The order alternated between recording enabled and disabled. Median throughput was 9.92 decisions/s with recording and 9.96 without it. Frozen-state OBSERVE round trips took about 16.6 ms. These measurements include client scheduling and finite-sample noise. They do not isolate network transit time.

## Synthetic checks

`python -m pytest -q` covers action encoding, body-relative boat observations, reward events, anti-farming, terminal logging, multiblock replay fidelity, checksum failure, single-writer enforcement and PPO optimizer checkpoint recovery. Minecraft timing and trajectory figures above come from separate game runs.

## Implementation references

- The existing loopback bridge retains a client/server tick handshake. [CraftGround tick synchronizer](https://github.com/yhs0602/CraftGround/blob/1b3d12c87f0d7e83dad1692724141884b02441b6/minecraft/mc121/src/main/java/com/kyhsgeekcode/minecraftenv/TickSynchronizer.kt)
- Course-relative progress and compact local block observations inform the Python reward and Fabric sensors. [TMRL reward](https://github.com/trackmania-rl/tmrl/blob/10266a7d2351e727f51ab302b3dd6592895d1763/tmrl/custom/tm/utils/compute_reward.py) · [Minecraft-RL-env observations](https://github.com/K3YB04RD-w4rri0r/Minecraft-RL-env/blob/7febe96074cf9d1b2c40ab7f09e8df7b3ee53098/AI_RL_DISCRETE/environment.py)
- Small obstacle-course fixtures, frame stacking and saved curriculum state inform the staged design. [MineRL obstacle course](https://github.com/seantey/minerl_parkour/blob/aecc287281709e409eff6863c8d931e15dd32221/notebooks/level2/navigationDense.xml) · [Minecraft Diamond RL curriculum](https://github.com/parzivalchik/minecraft-diamond-rl/blob/a29548ba3a8d49f88fc324ba09a54f9b27df9079/python/mcrl/curriculum.py)
- SB3's PPO implementation supports the factorized MultiDiscrete policy and performs an optimizer update after each complete rollout. [SB3 PPO 2.6.0](https://github.com/DLR-RM/stable-baselines3/blob/v2.6.0/stable_baselines3/ppo/ppo.py)
