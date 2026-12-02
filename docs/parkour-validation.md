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

A separate client launched with `-TickRate 120` replayed the original 20-TPS reference attempt with maximum difference 0.0. Its complete airborne acceptance and six replays also passed. Measured median throughput on the paired jumps was 19.90 decisions/s with recording and 20.05 without it. The launch parameter sets the requested vanilla tick rate. The measured decision rate includes the lockstep handshake.

## PPO pilot and recovery

The Stage 2 pilot started from commit `b91bd80`. Sixteen verified optimizer checkpoints contain 8,192 training decisions. The client closed after the archive reached decision 6,053. The supervisor resumed the last optimized checkpoint at 5,632. All 421 decisions from the discarded partial rollout remain readable. The complete training archive contains **8,613** decisions across 91 episodes. It occupies **888,832 bytes**, or **103,197 bytes per 1,000 decisions**, including the database index and geometry metadata.

The training attempts contained 689 takeoffs, five falls, 85 timeouts, one episode stopped at the training budget and zero finishes. SB3 acknowledged 89 terminal episodes in its callback log. Episode 64 had already saved its terminal tick when the following automatic reset lost the client. A separate Minecraft process replayed all 96 ticks of that episode with maximum trajectory difference 0.0. The archive validator checks this recovery boundary explicitly.

| Agent | Validation finishes | Final test finishes | Mean successful simulation time (validation / test) |
|---|---:|---:|---|
| Random controls | 0/5 | 0/5 | No finishes |
| Geometric reference | 5/5 | 5/5 | 1.70 s / 1.90 s |
| Initial PPO | 0/5 | 0/5 | No finishes |
| Trained PPO | 0/5 | 0/5 | No finishes |

The pilot validated the training pipeline. The policy has not demonstrated the held-out jump. Its 689 takeoffs suggest that jump discovery alone was insufficient. The next learning experiment should separately measure approach speed, takeoff location and grounded contacts on the destination while training on the simpler movement stage.

The timed continuation collected 2,560 decisions in 226.95 seconds, including optimizer time and resets, or 11.28 decisions/s. This timing covers the continuation only. Across 55 advancing hardware samples the median whole-machine CPU usage was 28%, GPU usage was 26%, and GPU memory usage was 1,277 MiB. The game used the GPU for rendering while PPO ran on CPU.

Iceboat passed two complete live checks after resetting the boat to its on-wire initial yaw and extending the stationary reset check. The original nine control measurements matched the published values, wall contact occurred at tick 24, and the paired trajectory difference was 0.0. A separate 55-tick recorded race reproduced both the boat and rider through the finish with maximum difference 0.0.

## CPU and CUDA comparison

The device benchmark collected one 512-decision rollout on the held-out Minecraft layout in 29.63 seconds. Both devices used the same observations, initial weights, rollout and minibatch permutation. Times below are medians of three repetitions using PyTorch 2.14.1+cu130 and two CPU threads.

| Device | 512 individual policy predictions | One complete PPO optimizer update |
|---|---:|---:|
| Ryzen 5 5600X | 0.405 s | 0.514 s |
| RTX 4060 | 2.234 s | 1.620 s |

CPU remains the default for this MLP. Run `python -m mcrl.device_benchmark <completed-run> --port <parkour-port>` from a CUDA-enabled environment to reproduce the comparison. The benchmark changes only temporary policy copies.

## Synthetic checks

`python -m pytest -q` covers action encoding, body-relative boat observations, reward events, anti-farming, terminal logging, multiblock replay fidelity, checksum failure, single-writer enforcement and PPO optimizer checkpoint recovery. Minecraft timing and trajectory figures above come from separate game runs.

## Implementation references

- The existing loopback bridge retains a client/server tick handshake. [CraftGround tick synchronizer](https://github.com/yhs0602/CraftGround/blob/1b3d12c87f0d7e83dad1692724141884b02441b6/minecraft/mc121/src/main/java/com/kyhsgeekcode/minecraftenv/TickSynchronizer.kt)
- Course-relative progress and compact local block observations inform the Python reward and Fabric sensors. [TMRL reward](https://github.com/trackmania-rl/tmrl/blob/10266a7d2351e727f51ab302b3dd6592895d1763/tmrl/custom/tm/utils/compute_reward.py) · [Minecraft-RL-env observations](https://github.com/K3YB04RD-w4rri0r/Minecraft-RL-env/blob/7febe96074cf9d1b2c40ab7f09e8df7b3ee53098/AI_RL_DISCRETE/environment.py)
- Small obstacle-course fixtures, frame stacking and saved curriculum state inform the staged design. [MineRL obstacle course](https://github.com/seantey/minerl_parkour/blob/aecc287281709e409eff6863c8d931e15dd32221/notebooks/level2/navigationDense.xml) · [Minecraft Diamond RL curriculum](https://github.com/parzivalchik/minecraft-diamond-rl/blob/a29548ba3a8d49f88fc324ba09a54f9b27df9079/python/mcrl/curriculum.py)
- SB3's PPO implementation supports the factorized MultiDiscrete policy and performs an optimizer update after each complete rollout. [SB3 PPO 2.6.0](https://github.com/DLR-RM/stable-baselines3/blob/v2.6.0/stable_baselines3/ppo/ppo.py)
