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

## Curriculum and model comparison

The curriculum starts with walking and progresses through single jumps, distance and precision, elevation, turns, combinations, obstacles and procedural layouts. The included catalog contains two training seeds, one validation seed and one test seed per stage. Every catalog entry has a successful witness from the local Minecraft client and a digest of its generated geometry. Promotion defaults to 16 finishes in the most recent 20 attempts at the current stage. The checkpoint stores the current stage, its success window and the random generator state. Use `mcrl.certify --per-split 10` to build a larger catalog in a separate run directory and point the training configuration to its `catalog.json`.

```powershell
python -m mcrl.supervise --config configs/parkour-curriculum.json --run $run --port 47185 --tick-rate 120
python -m mcrl.select_model $run --port 47185 --limit 9
python -m mcrl.transfer $run --port 47185 --output "$run\transfer-79073"
```

Use an unused run directory for each experiment. `parkour-curriculum.json` runs 8,192 decisions. `parkour-long.json` schedules 102,400 and includes validation-based checkpoint selection after training. The selector ranks checkpoints on the fixed validation starts and evaluates the winner on separate test starts. `mcrl.transfer` compares the frozen final and initial checkpoints, the geometric reference and random controls on additional seeds. Evaluation attempts receive their own replay archives.

The `configs/parkour-jump-chain.json` preset trains on three consecutive gaps from the first episode. Two one-block gaps lead to a two-block gap and a narrower landing. The test layout also widens the middle gap. The agent uses local sensors, observes a new state every two ticks and receives a checkpoint reward for each ordered intermediate landing. All training attempts use shared course geometry for ghost comparisons.

## Controls and observations

The parkour policy chooses six action factors. They control forward/backward, left/right strafe, sprint, jump, sneak, and horizontal camera movement. All factors have a neutral value. Action version 2 uses target turn rates of 0, −5, +5, −15 and +15 degrees per simulated tick. It limits angular acceleration to 2.5 degrees per tick squared and applies the turn through Minecraft's mouse-look input. The live view also interpolates between tick headings. Vision mode captures the heading at the confirmed simulation tick. Archived version 1 attempts and policies retain their recorded steering semantics. Auto-jump is disabled. Start placement happens between attempts. Velocity, jumping, gravity and collision response during the attempt come from Minecraft.

Telemetry mode supplies body-relative velocities and accelerations, relative heading, turn rate, ground/sprint/collision flags and two previous commands. Spatial mode adds a 5 × 7 × 3 collision grid, horizontal and downward rays, and four support-edge distances. All shipped spatial presets use 147 inputs and leave navigation to these local sensors. Earlier 150-input checkpoints with a relative target vector require their original run configuration. Course coordinates are used internally for scoring and replay.

Vision mode uses four consecutive 84 × 84 grayscale frames from the first-person framebuffer, a CNN and one game tick per decision. The frames stay in memory while the replay stores the same per-tick actions, poses and reward terms as the other modes. Use `configs/parkour-vision.json` with a CUDA-enabled PyTorch installation. The MLP presets use CPU.

Python computes reward components for each confirmed game tick. Forward progress accrues on a new closest approach to the target. An airborne player must land with actual platform support to receive a jump finish. Falls terminate the episode. The configured tick limit truncates it. The included movement track also supports reaching a goal on foot.

## Replay and verification

Every training attempt starts a local SQLite episode, including failed attempts. Reset metadata contains the course geometry, map seed, starting pose, configuration and model identity. Each tick records its decision and policy step, applied action, pose, velocity, contact flags, events and individual reward terms. Iceboat recordings include the rider's pose and velocity. Blocks of up to 64 ticks use lossless XOR deltas, DEFLATE and a SHA-256 digest of the original binary rows. Every tick returned by the recorder has committed to SQLite together with its episode totals. Following a process exit, recovery marks open episodes interrupted. Existing v1 archives remain readable.

List episodes with SQLite or play a selected attempt directly on its matching local client. Input playback compares the course and start state and checks movement, events and rewards every tick. It stops on a version or trajectory mismatch. The same archive can be inspected offline with `mcrl.replay.read_episode`. First successes and improved course times are indexed in the `highlights` table.

```powershell
.\.venv\Scripts\python -m mcrl.playback "$run\training.sqlite3" 1 --port 47182
.\.venv\Scripts\python -m pytest -q
.\.venv\Scripts\python -m mcrl.parkour_validate --output "$env:LOCALAPPDATA\MCRL\runs\parkour-check"
```

## Dashboard and Minecraft replay

Start the dashboard with a local run directory, or use **Start…** to select a JSON configuration and a decision budget. The Training tab reads live metrics, the latest trajectory, platform geometry and range sensors. It can pause or resume a run and copy the latest completed optimizer checkpoint. The Models tab compares saved policies on the same starts. To watch a policy, start another Parkour client on the dashboard's watch port.

```powershell
python -m mcrl.dashboard --run $run --port 47185 --watch-port 47183 --viewer-port 47186
.\scripts\start-client.ps1 -Discipline parkour -Port 47183
.\scripts\start-client.ps1 -Discipline replay -Port 47186
```

In the Replays tab, select one to four attempts with matching course surfaces. The spectator world shows the ghosts together. Use the slider to rewind or advance by individual ticks, or select a playback speed. MP4 export captures the Minecraft framebuffer and requires FFmpeg on PATH.

```powershell
python -m mcrl.viewer "$run\training.sqlite3"
python -m mcrl.viewer "$run\training.sqlite3" 90 --port 47186 --video "$run\episode-90.mp4"
```

### Replay Studio in a browser

Start a dedicated replay client and the local editor in separate PowerShell windows.

```powershell
.\scripts\start-client.ps1 -Discipline replay -Port 47186 -ReplayAddon iris
python -m mcrl.studio --archive "$run\training.sqlite3" --viewer-port 47186 --output "$env:LOCALAPPDATA\MCRL\exports"
```

Open [Replay Studio on this computer](http://127.0.0.1:8765). Repeat `--archive` to expose more local archives in the library. Optionally add `--episode 90` to open a specific attempt. Select an attempt, then mark the checkboxes beside compatible attempts to compare up to four ghosts on the same course. Ghosts share the timeline and retain their final pose when their attempt ends. Select a row by its title to return to a single attempt.

The Minecraft preview and MP4 export animate Parkour ghosts using the vanilla player gait, recorded movement and sneak input. The torso follows the direction of travel while the head follows the recorded view. Existing archives work without conversion. The tracking shot makes the player's limbs easiest to see. Playback, seeking and export all evaluate the animation at the requested replay time.

Scrub the timeline and set start and end times in seconds. Use **I** and **O** to set the boundaries at the playhead. The local browser remembers edits per replay. MP4 export uses 60 fps by default and offers 30 fps and the original 20 Hz sample rate. The higher frame rates interpolate replay positions and angles between the confirmed game ticks. The selected end tick is included. Export requires FFmpeg.

The scene controls set the camera shot and the actual Minecraft time of day. A 64 × 64 Minecraft skin PNG applies to the rendered ghost. Use **Armbreite** to choose the classic or slim model. The replay archive is read-only and the trajectory view works with the replay client closed.

The Iris profile installs the compatible renderer in an isolated runtime directory. Add a shaderpack to that profile's `shaderpacks` folder, or open the folder from the Iris menu in Minecraft. Select a pack in Minecraft first. The editor can then toggle it and capture the shaded framebuffer. The vanilla spectator profile also supports skins, time and MP4 export. [Iris release](https://modrinth.com/mod/iris/version/zsoi0dso) · [Sodium release](https://modrinth.com/mod/sodium/version/u1OEbNKx)

### Optional replay editors

The Windows launcher can start a separate spectator profile with [Flashback 0.35.2](https://modrinth.com/mod/flashback/version/nTEOqUP3) or [Replay Mod 1.21-2.6.28](https://modrinth.com/mod/replaymod/version/DKvQ3lQq). Both profiles show the archived poses as server-tracked entities for packet recording. Keep these profiles on their own ports.

```powershell
.\scripts\start-client.ps1 -Discipline replay -Port 47187 -ReplayAddon flashback
python -m mcrl.viewer "$run\training.sqlite3" 90 --port 47187 --flashback

.\scripts\start-client.ps1 -Discipline replay -Port 47188 -ReplayAddon replaymod
python -m mcrl.viewer "$run\training.sqlite3" 90 --port 47188
```

`--flashback` starts and saves a recording to Flashback's replay folder. With Replay Mod, finish and save the active single-player recording through its normal controls. Both editors record video-ready poses at their own playback clock. Use MCRL's SQLite archive and `mcrl.playback` to verify the original simulation.

## Iceboat Racing

Use `scripts/start-client.ps1 -Discipline iceboat -Port 47181` or the original `gradlew.bat runClient` entry point. The trainer still uses the two straight blue-ice tracks, nine discrete actions and either 17 telemetry values or 36 telemetry/LIDAR values.

```powershell
.\.venv\Scripts\python -m mcrl.validate --port 47181
.\.venv\Scripts\python -m mcrl.train --config configs/pilot.json --run "$env:LOCALAPPDATA\MCRL\runs\iceboat-pilot"
```

See the [iceboat measurements](docs/iceboat-validation.md) and [development history](docs/development.md). Worlds, recordings, model weights, user credentials and videos stay on the local machine. MCRL is distributed under the [MIT license](LICENSE).
