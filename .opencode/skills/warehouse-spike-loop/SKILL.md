---
name: warehouse-spike-loop
description: Run, loop, verify, or stop the scripted dual-Panda warehouse spike in the local CoppeliaSim GUI (src/backend/spikes/dual_arm_warehouse_spike.py). Use whenever the user asks to "run the spikes", put the spike/arm on a non-stop loop, restart it, check whether it is still looping, or stop it — even if they only say "loop it", "run the warehouse arms", or "stop the arm" while the spike is the thing running. Covers launching the warehouse GUI scene if CoppeliaSim is not up, the detached loop launcher and its PID/log files, per-iteration verification, and the safe stop procedure. This is a scripted visual spike only: no LLM, no SAM — never present a spike run as model-controlled.
license: MIT
metadata:
  author: local
  source: distilled from the 2027-01-02/03 CoppeliaSim deployment and warehouse-spike sessions (artifacts/deploy/spike/)
---

# Warehouse Spike Loop — RoboArm dual-Panda CoppeliaSim spike

Run the throwaway scripted warehouse spike (`src/backend/spikes/dual_arm_warehouse_spike.py`)
in the local CoppeliaSim Edu GUI, either once or as a non-stop loop, verify each
iteration honestly, and stop it safely on request. A fresh agent with no other
context should be able to follow this file verbatim. `AGENTS.md` (repo root) is
the binding repo policy; this skill operationalizes the spike workflow only.

## What the spike is (and is not)

- Two Franka Pandas on a shared table in the pre-made AWS warehouse scene
  (`aws_robomaker_warehouse.ttt`): left arm picks a cube onto a central puck,
  right arm picks from the puck and places toward a green target marker
  (`PLACE_XY = (0.92, -3.24)`). Kinematic/IK scripted moves, force-sensor
  grasp emulation, GUI screenshots at keyframes via `capture_gui.py`.
- **Scripted only.** No LLM decides positions and no SAM/perception is
  involved. The single-arm LLM pipeline remains `roboarm.cli --model`. Never
  report a spike result as model success.
- Created Coppelia objects use the `spike2_` alias prefix, so re-runs clean up
  exactly what the previous run created — looping is the intended use.
- Outputs stay local and git-ignored: frames in
  `artifacts/deploy/spike/frames/`, result JSON at
  `artifacts/deploy/spike/spike_result.json`, loop log at
  `artifacts/deploy/spike/loop-forever.log`.

## Prerequisites

- CoppeliaSim Edu 4.10.0 rev0 at `~/CoppeliaSim_Edu_V4_10_0_rev0_Ubuntu22_04`
  (override with `COPPELIASIM_DIR`), GUI running on the GNOME/XWayland
  display with the warehouse scene loaded and the ZMQ remote API on port 23000.
- Repo `.venv` (Python 3.12) with `coppeliasim-zmqremoteapi-client`, numpy,
  pillow, python-xlib (for `capture_gui.py`).
- Exactly **one** Coppelia GUI instance and **one** spike loop at a time. Two
  loops fight over the same scene, port, and arms.

## Step 0 — Check current state first

Before launching anything, establish what is actually running:

```sh
pgrep -af '[c]oppeliaSim -G' | head -1
(exec 3<>/dev/tcp/127.0.0.1/23000) 2>/dev/null && echo "port 23000 OPEN" || echo "port 23000 CLOSED"
pgrep -af '[s]pike_loop.sh|[d]ual_arm_warehouse_spike.py' | head -5
```

- GUI up + port open → go to Step 2 (or Step 3 if looping).
- A loop already running → do not start a second one; report its PID and the
  iteration count from the log tail.
- Port closed / no GUI → Step 1.

## Step 1 — Launch the warehouse GUI (only if not already up)

CoppeliaSim 4.10 is a Qt5 app; the verified path here is XWayland (`:0`),
with stdin held open via a `sleep` pipe (a detached shell otherwise reaches
EOF right after ZMQ startup and the app exits). Launch detached and record
the launcher PID so the process group can be signalled later:

```sh
mkdir -p /tmp/opencode/roboarm-deploy
rm -f /tmp/qipc_*coppeliaSim* 2>/dev/null || true
setsid nohup bash -c '
  export DISPLAY=:0 XAUTHORITY=/run/user/1000/.mutter-Xwaylandauth.AKWZ03 \
         XDG_RUNTIME_DIR=/run/user/1000 WAYLAND_DISPLAY=wayland-0 QT_QPA_PLATFORM=xcb
  cd /home/devansh/CoppeliaSim_Edu_V4_10_0_rev0_Ubuntu22_04 &&
  (sleep 86400) | exec ./coppeliaSim.sh -GzmqRemoteApi.rpcPort=23000 \
      ./scenes/awsRobomaker/aws_robomaker_warehouse.ttt
' </dev/null >/tmp/opencode/roboarm-deploy/spike_gui.log 2>&1 &
echo $! > /tmp/opencode/roboarm-deploy/spike_gui.pid
```

Notes:

- `/run/user/1000/...` is this host's uid; derive the uid and XAUTHORITY
  path from the live session (`id -u`, `$XAUTHORITY`, `$DISPLAY`) on other
  hosts instead of copying blindly.
- The port may flicker during startup; wait in a bounded loop (up to ~60 s),
  then verify over ZMQ rather than trusting the port check alone:

```sh
.venv/bin/python - <<'PY'
from coppeliasim_zmqremoteapi_client import RemoteAPIClient
c = RemoteAPIClient("127.0.0.1", 23000); c.socket.RCVTIMEO = 20000
sim = c.require("sim")
print("state", sim.getSimulationState(), "time", sim.getSimulationTime())
PY
```

Healthy idle warehouse scene: `state 0 time 0.0` (stopped, at origin).

## Step 2 — Single run

```sh
DISPLAY=:0 XAUTHORITY=/run/user/1000/.mutter-Xwaylandauth.AKWZ03 \
XDG_RUNTIME_DIR=/run/user/1000 \
.venv/bin/python -u src/backend/spikes/dual_arm_warehouse_spike.py 2>&1 | tee \
  /tmp/opencode/roboarm-deploy/spike_run.log
```

`--probe` builds + homes + captures only (no relay) — use it to smoke-test
the GUI/capture path quickly. A full run ends with `FINAL cube pos ...` and a
`RESULT {...}` line, exit 0 when `failures` is empty, 1 otherwise. It stops
the simulation itself (`stop_and_wait`) when done.

## Step 3 — Non-stop loop

Write the loop launcher to `/tmp/opencode/roboarm-deploy/spike_loop.sh`
(recreate it if missing; do not commit it — `/tmp` only):

```bash
#!/usr/bin/env bash
set -u
cd /home/devansh/Code/robo-arm || exit 2
export DISPLAY=:0
export XAUTHORITY=/run/user/1000/.mutter-Xwaylandauth.AKWZ03
export XDG_RUNTIME_DIR=/run/user/1000
LOG=artifacts/deploy/spike/loop-forever.log
mkdir -p artifacts/deploy/spike
n=0
while true; do
  n=$((n+1))
  echo "LOOP $n $(date +%H:%M:%S)" >> "$LOG"
  .venv/bin/python -u src/backend/spikes/dual_arm_warehouse_spike.py >> "$LOG" 2>&1
  echo "LOOP $n exit=$?" >> "$LOG"
done
```

Launch detached and record the PID (with `setsid`, this is also the process
group id used to stop the loop):

```sh
chmod +x /tmp/opencode/roboarm-deploy/spike_loop.sh
setsid nohup /tmp/opencode/roboarm-deploy/spike_loop.sh </dev/null \
  >/tmp/opencode/roboarm-deploy/spike_loop.launcher.log 2>&1 &
echo $! > /tmp/opencode/roboarm-deploy/spike_loop.pid
disown 2>/dev/null || true
```

Verify within ~30 s that iteration 1 is actually progressing (the python
child exists and the log tail shows `CAPTURE`/`MOVE ... OK` lines):

```sh
pgrep -af '[s]pike_loop.sh|[d]ual_arm_warehouse_spike.py' | head -5
tail -n 12 artifacts/deploy/spike/loop-forever.log
```

Do not poll repeatedly afterwards; report the launch and let the loop run.

## Step 4 — Verify an iteration (report honestly)

Per iteration, evidence lives in three places:

- `artifacts/deploy/spike/loop-forever.log`: `LOOP n exit=0` lines and the
  move/grasp lines (`MOVE L/R ... OK`, `ATTACH cube -> ... grasp sensor`,
  `DETACH cube world pos ...`).
- `artifacts/deploy/spike/spike_result.json`: `failures` list (empty = script
  completed every step), `final_cube_pos`, `place_xy`, frame paths.
- `artifacts/deploy/spike/frames/001-...` … `019-999-final-home.png`: GUI
  screenshots. Eyeball the final frame when placement is in question.

Known placement caveat (observed repeatedly, e.g. 2027-01-03 run): the right
arm's release detach lands essentially on target — (0.932, −3.236, 0.835)
vs place (0.92, −3.24) — but the cube then settles/nudges during retreat and
homing, ending ~14 cm off in Y: final (0.924, −3.099, 0.835). Report both
numbers; a clean `exit=0` / empty `failures` means the *choreography*
completed, not that the cube rests exactly on the marker.

Also confirm afterwards that the simulation stopped itself:
`sim.getSimulationState()` returns `0` and time is frozen between reads.

## Step 5 — Stop the loop (and freeze the arm)

On "stop the arm/spike" (or before any other Coppelia work that would fight
the loop for the scene):

1. Terminate the recorded process group — never kill by bare process name,
   and verify the recorded PID is really the loop launcher first:

```sh
kill -TERM -$(cat /tmp/opencode/roboarm-deploy/spike_loop.pid) 2>/dev/null || true
sleep 3
kill -KILL -$(cat /tmp/opencode/roboarm-deploy/spike_loop.pid) 2>/dev/null || true
pgrep -af '[d]ual_arm_warehouse_spike.py' || echo "spike loop stopped"
```

2. Freeze the simulation over ZMQ in case it was mid-run, and confirm:

```sh
.venv/bin/python - <<'PY'
import time
from coppeliasim_zmqremoteapi_client import RemoteAPIClient
c = RemoteAPIClient("127.0.0.1", 23000); c.socket.RCVTIMEO = 20000
sim = c.require("sim")
sim.stopSimulation()
for _ in range(100):
    if int(sim.getSimulationState()) == int(sim.simulation_stopped):
        break
    time.sleep(0.05)
print("state", sim.getSimulationState(), "time", sim.getSimulationTime())
PY
```

3. Leave the GUI open on the warehouse scene unless the user asks to close
   it. If closing: signal the GUI launcher process group from
   `spike_gui.pid` (TERM, then KILL), and confirm port 23000 is closed.

## Troubleshooting

- **Port opens then closes immediately:** stale Qt IPC locks —
  `rm -f /tmp/qipc_*coppeliaSim*` before relaunch; also check
  `/tmp/opencode/roboarm-deploy/spike_gui.log` for library errors
  (e.g. missing `libvpx.so.7` only disables video compression, not ZMQ).
- **Captures fail / black frames:** `capture_gui.py` needs the X11 display
  env (`DISPLAY`, `XAUTHORITY`) inside the spike process — the loop launcher
  exports them; a bare `.venv/bin/python` invocation may not inherit them.
- **Spike fails to find the warehouse/table:** the GUI must have the
  warehouse scene loaded (Step 1); the spike does **not** load a scene
  itself. Confirm via the screenshot window title / a ZMQ object query.
- **Two loops or a loop + an LLM episode:** stop one (Step 5) before
  starting the other; both drive the same arms through port 23000.
- **Port taken by a stale Coppelia:** identify the owner by PID
  (`pgrep -af '[c]oppeliaSim -G'`), signal that specific process group, and
  re-verify the port is closed before launching fresh.

## Reporting (every run/loop request)

State, with evidence: GUI scene and sim state; loop PID/PGID if looping;
iterations completed and last `exit=` per iteration; per-leg detach
positions; final cube position vs `PLACE_XY` (including the known
post-release Y drift); result JSON and frame/log paths; whether the sim
stopped cleanly. End with the scripted-spike disclaimer — no LLM/SAM was
involved, so nothing here is a model-capability result.
