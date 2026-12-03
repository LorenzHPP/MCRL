# MCRL

MCRL trains reinforcement-learning agents in private Minecraft Java 1.21.1 worlds. A Fabric client applies ordinary player controls and advances its integrated server in lockstep with Python. Parkour is the primary discipline. Iceboat Racing remains available with its original actions, tracks and model interface.

The [parkour validation report](docs/parkour-validation.md) covers airborne pauses, verified playback, recorder throughput and synthetic test coverage.

## Run a parkour experiment on Windows

Install a JDK 21 and Python 3.10. Set `JAVA_HOME` to the JDK directory. From the repository root, create a Python environment and start the dedicated client.

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\scripts\start-client.ps1 -Discipline parkour -Port 47182
```

In another PowerShell window, select a new run directory. The launcher uses a per-user runtime directory and creates a separate world for each discipline. Use `-Runtime` to reuse a Gradle and asset cache and `-RepairAssets` to verify a previously downloaded asset index.

```powershell
$run = Join-Path $env:LOCALAPPDATA 'MCRL\runs\parkour-pilot'
.\.venv\Scripts\python -m mcrl.parkour_train --config configs/parkour-pilot.json --run $run
.\.venv\Scripts\python -m mcrl.audit_run $run
.\.venv\Scripts\tensorboard --logdir "$run\tb"
```

The pilot runs a live acceptance test, then 16 PPO rollouts of 512 decisions on a two-block gap. Each decision advances one vanilla tick. The trained and initial policies, a random agent and a separate geometric reference agent play the held-out layouts. Validation selects the best model by completion rate and then mean successful finish time. A second layout supplies the final test. Simulation times use 20 ticks per second.

Use `--resume` with the same run and configuration after interruption. Checkpoints are written after complete optimizer updates. `export.zip` contains the final SB3 policy. `best.zip` contains the validation winner. Use the model's configuration, action and observation versions when loading it. Local artifacts include the run manifest, TensorBoard events, checkpoints, per-episode logs, evaluation seeds, and the complete replay archive.

For unattended Windows runs, `python -m mcrl.supervise --run <directory>` starts a local client when needed and retries dropped connections from the last completed update. It accepts the same training configuration and optional `--jdk`, `--runtime`, and `--repair-assets` launcher settings. Restarts begin a fresh episode. Attempts collected since the last optimizer update remain in the replay archive.

## Controls and observations

The parkour policy chooses six action factors. They control forward/backward, left/right strafe, sprint, jump, sneak, and horizontal camera movement. All factors have a neutral value. Camera increments are 0, −5, +5, −15 and +15 degrees per simulated tick. Auto-jump is disabled. Start placement happens between attempts. Velocity, jumping, gravity and collision response during the attempt come from Minecraft.

Telemetry mode supplies body-relative velocities and accelerations, relative heading, turn rate, ground/sprint/collision flags and two previous commands. Spatial mode adds a 5 × 7 × 3 collision grid, horizontal and downward rays, and four support-edge distances. The optional target vector changes the input shape. The pilot uses spatial observations with the target vector disabled.

Python computes reward components for each confirmed game tick. Forward progress accrues on a new closest approach to the target. An airborne player must land with actual platform support to receive a jump finish. Falls terminate the episode. The configured tick limit truncates it. The included movement track also supports reaching a goal on foot.

## Replay and verification

Every training attempt starts a local SQLite episode, including failed attempts. Reset metadata contains the course geometry, map seed, starting pose, configuration and model identity. Each tick records its decision and policy step, applied action, pose, velocity, contact flags, events and individual reward terms. Iceboat recordings include the rider's pose and velocity. Blocks of up to 64 ticks use lossless XOR deltas, DEFLATE and a SHA-256 digest of the original binary rows. Every tick returned by the recorder has committed to SQLite together with its episode totals. Following a process exit, recovery marks open episodes interrupted. Existing v1 archives remain readable.

List episodes with SQLite or play a selected attempt directly on its matching local client. Input playback compares the course and start state and checks movement, events and rewards every tick. It stops on a version or trajectory mismatch. The same archive can be inspected offline with `mcrl.replay.read_episode`. First successes and improved course times are indexed in the `highlights` table.

```powershell
.\.venv\Scripts\python -m mcrl.playback "$run\training.sqlite3" 1 --port 47182
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m mcrl.parkour_validate --output "$env:LOCALAPPDATA\MCRL\runs\parkour-check"
```

## Iceboat Racing

Use `scripts/start-client.ps1 -Discipline iceboat -Port 47181` or the original `gradlew.bat runClient` entry point. The trainer still uses the two straight blue-ice tracks, nine discrete actions and either 17 telemetry values or 36 telemetry/LIDAR values.

```powershell
.\.venv\Scripts\python -m mcrl.validate --port 47181
.\.venv\Scripts\python -m mcrl.train --config configs/pilot.json --run "$env:LOCALAPPDATA\MCRL\runs\iceboat-pilot"
```

See the [iceboat measurements](docs/iceboat-validation.md) and [development history](docs/development.md). Worlds, recordings, model weights, user credentials and videos stay on the local machine. MCRL is distributed under the [MIT license](LICENSE).
