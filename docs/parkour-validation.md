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

### Camera steering

A 24-tick input sequence in the 20 TPS client requested a fast turn, reversed direction, and then returned to neutral. The largest change in turn rate between two consecutive ticks fell from 30 degrees/tick in action version 1 to 2.5 degrees/tick in version 2. Two 0.8-second pauses produced a maximum difference of 0.0 degrees across the recorded turns. Both steering versions and the paused version reproduced with zero measured trajectory difference. The airborne pause checks also reproduced unchanged jump trajectories at both decision intervals.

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

## Curriculum experiment and transfer

A second 8,192-decision run used spatial sensors, the relative target vector, two ticks per decision and the Stage 1 curriculum start. Those results describe the original 150-input experiment. Its run manifest and the configuration at commit `606fe31` preserve the settings. The current curriculum and long-run presets use 147 inputs with the target vector disabled. The catalog contains 36 seeds whose reference attempts finished in Minecraft. Each stage has two training seeds, a validation seed and a test seed. The included Stage 9 entries have a single route. Alternate checkpoint ordering and illegal skips are covered by synthetic tests.

| Training stage | Finishes | Falls | Timeouts |
|---|---:|---:|---:|
| 1 | 56 | 12 | 16 |
| 2 | 140 | 84 | 8 |
| 3 | 1 | 12 | 0 |

Audit confirmed all 16 optimizer checkpoints, 8,192 decisions, 16,281 ticks, 1,155 takeoffs and all 329 terminal attempts. One additional episode stopped at the decision budget. The archive uses 1,998,848 bytes, or 244,000 bytes per 1,000 decisions. Including resets and optimization, the training segment averaged 7.90 decisions/s and 15.70 simulated ticks/s over 1,036.84 seconds.

The final policy finished neither of the two reserved catalog starts on Stage 3. The rule-based reference finished both, in 1.10 s and 1.30 s. The following evaluation used ten additional fixed starts per course and evaluated the frozen final checkpoint. Every attempt was recorded. The Stage 2 course has a one-block gap and a start near the edge. The original pilot test has a two-block gap and a longer approach.

| Course | Initial PPO | Trained PPO | Random | Geometric reference |
|---|---:|---:|---:|---:|
| Stage 2 | 0/10 | 10/10 (0.60 s) | 1/10 (0.80 s) | 10/10 (0.70 s) |
| Stage 3 | 0/10 | 4/10 (3.00 s) | 0/10 | 10/10 (1.14 s) |
| Pilot test | 0/10 | 0/10 | 0/10 | 10/10 (1.90 s) |

Times are means over successful attempts. The command `python -m mcrl.transfer <run> --output <new-directory> --port <parkour-port>` reproduces the inputs. The archived training episode 90 shows the learned Stage 2 takeoff on tick 1 and the supported landing on tick 12. The results establish repeatable performance on the short jump. Longer approaches and more complex tracks remain open training targets.

The checkpoint selector compared nine policies, including the initial and final policies, on the validation starts from stages 3, 2 and 1. The 2,048-decision checkpoint won after finishing those three starts. It finished the separate Stage 1 and Stage 2 test starts in 0.60 s each and failed the Stage 3 test start. The transfer table reports the 8,192-decision checkpoint.

## Replay durability, rendering and vision

The recorder now commits each confirmed tick to SQLite. A synthetic hard process exit at tick 71 recovered all 71 ticks and marked the open attempt interrupted. A concurrent reader uses a single SQLite snapshot for the episode counters and compressed rows. The live paired benchmark with the durable recorder measured 19.93 decisions/s with recording and 20.04 without, at the requested vanilla tick rate of 120. Airborne pause and playback regression checks still gave maximum trajectory difference 0.0.

The Tk dashboard loaded the 91 original pilot attempts and could load two ghosts, seek backward and play or pause in a dedicated Minecraft world. Native export encoded a 32-frame H.264 recording at 640 × 360 and 20 fps. The same renderer exported the learned jump from episode 90 in 13 frames, including the reset pose.

The local Replay Studio served the curriculum and local-sensor archives in a browser. The browser test uploaded a 64 × 64 test skin, changed the lighting to evening, and exported episode 90 from 0.10 to 0.45 seconds. The MP4 contains eight frames at 640 × 360 and 20 fps. A separate framebuffer check confirmed that the skin was visible in the tracking shot, that the day and night frames differed, and that Iris could switch the example shader on and off. [Complementary Reimagined test pack](https://modrinth.com/shader/complementary-reimagined/version/sAAjYvFB)

The multi-ghost browser test selected four compatible attempts in one scene, then exported attempts 90 and 91 together from ticks 2 through 9. FFprobe confirmed 24 H.264 frames at 60 fps. The rendered image at tick 5⅓ differed from the image at tick 5. The longer attempt kept playing after the shorter attempt reached its final recorded pose.

Replay Mod 1.21-2.6.28 and Flashback 0.35.2 both captured all 13 exact archived positions from episode 90. The test read the recorded game packets and compared their positions against the independent SQLite archive. Replay Mod's development profile emits a ViaVersion warning for an older protocol. The session exported a readable MCPR with protocol 767. Flashback 0.35.2 is pinned for the current Loom 1.10.5 development build. Flashback 0.39.10's static mixin remapping requires a newer Loom. [Replay Mod release](https://modrinth.com/mod/replaymod/version/DKvQ3lQq) · [Flashback release](https://modrinth.com/mod/flashback/version/nTEOqUP3)

The first-person CUDA smoke test consumed four 84 × 84 grayscale frames per observation, checked frame continuity and completed 64 PPO decisions in Minecraft on the RTX 4060. The optimizer changed the CNN weights and a saved checkpoint reloaded with the same deterministic action. This run measures integration and checkpoint fidelity. The longer vision configuration is available for skill training.

## Three-jump course and PPO results

The `parkour-jump-chain.json` preset starts on a four-platform course with gaps of one, one and two blocks. The last platform is narrower. The validation variant shifts that platform laterally and the test variant also widens the middle gap. Each pristine start jitters the player's position while retaining the geometry for that variant.

Before PPO started, the geometric reference played two seeds from each variant at two ticks per decision in the local Minecraft client. All six attempts landed on platforms 1, 2 and 3 in order. The training and validation attempts finished in 48 simulation ticks and the test attempts finished in 52. The feasibility archive was recorded independently from the PPO training and evaluation archives.

The local-sensor policy completed 8,192 training decisions and 16 optimizer updates across 161 recorded attempts. The replay audit reconciled all 16,294 ticks with the trainer and verified the checksums. The 1,622,016-byte archive contains 81 attempts with zero valid target landings, 73 with one, six with two and one with all three. Episode 124 landed on the platforms at ticks 30, 54 and 152 and finished in 7.60 simulation seconds. Input playback in a fresh Minecraft process reproduced all 152 ticks with maximum trajectory difference 0.0. The browser studio opened this episode and exported a 459-frame H.264 clip at 60 fps.

| Agent | Validation finishes | Test finishes | Mean successful simulation time (validation / test) |
|---|---:|---:|---|
| Random controls | 0/5 | 0/5 | No finishes |
| Geometric reference | 5/5 | 5/5 | 2.40 s / 2.58 s |
| Initial PPO | 0/5 | 0/5 | No finishes |
| Trained PPO | 2/5 | 0/5 | 3.00 s / no finishes |

Validation selected the final trained checkpoint. The two validation finishes establish transfer to the shifted final platform in those starts. The harder test route also widens the middle gap. The policy's success rate on that sampled route was zero.

## Replay player animation

The spectator client reconstructs the vanilla gait and torso heading from horizontal movement. The head follows the recorded view. The vanilla player model carries the same movement cycle through takeoff and landing. Sneak input selects the crouched player pose. The animation uses archived time for preview, seeking and MP4 export. Existing v1 episode archives supply all required data.

Synthetic tests check gait interpolation, stationary jumps, reverse seeking, backward travel, the heading wraparound and the final pose of a completed attempt.

In the Minecraft 1.21.1 Iris viewer, replay episode 124 rendered separate head and torso headings on the ground and in the air. In four framebuffer comparisons with shaders disabled, the player region returned to identical pixels after switching back to the same pose. The shaded Studio preview also rendered two simultaneous ghosts at a fractional tick.

## Implementation references

- The existing loopback bridge retains a client/server tick handshake. [CraftGround tick synchronizer](https://github.com/yhs0602/CraftGround/blob/1b3d12c87f0d7e83dad1692724141884b02441b6/minecraft/mc121/src/main/java/com/kyhsgeekcode/minecraftenv/TickSynchronizer.kt)
- Course-relative progress and compact local block observations inform the Python reward and Fabric sensors. [TMRL reward](https://github.com/trackmania-rl/tmrl/blob/10266a7d2351e727f51ab302b3dd6592895d1763/tmrl/custom/tm/utils/compute_reward.py) · [Minecraft-RL-env observations](https://github.com/K3YB04RD-w4rri0r/Minecraft-RL-env/blob/7febe96074cf9d1b2c40ab7f09e8df7b3ee53098/AI_RL_DISCRETE/environment.py)
- Small obstacle-course fixtures, frame stacking and saved curriculum state inform the staged design. [MineRL obstacle course](https://github.com/seantey/minerl_parkour/blob/aecc287281709e409eff6863c8d931e15dd32221/notebooks/level2/navigationDense.xml) · [Minecraft Diamond RL curriculum](https://github.com/parzivalchik/minecraft-diamond-rl/blob/a29548ba3a8d49f88fc324ba09a54f9b27df9079/python/mcrl/curriculum.py)
- SB3's PPO implementation supports the factorized MultiDiscrete policy and performs an optimizer update after each complete rollout. [SB3 PPO 2.6.0](https://github.com/DLR-RM/stable-baselines3/blob/v2.6.0/stable_baselines3/ppo/ppo.py)
