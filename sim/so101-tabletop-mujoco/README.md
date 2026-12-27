---
license: apache-2.0
library_name: lerobot
tags: [lerobot, envhub, robotics, simulation, mujoco, so101]
---

# SO-101 tabletop (MuJoCo)

This local LeForge scene uses a white SO-101, one red ball, one blue ball and a fixed plate.
The default task is `grasp the red ball`. The four instructions in `layout.json` select a ball and
either a lift or a placement goal. See the [LeForge development guide](../../docs/next-phase.md)
for the validation procedure and the distinction between training and holdout variants.

| Setting | Local scene |
|---|---|
| Observation | `pixels` contains `up`, `side`, `wrist` at 480×640 RGB by default. `agent_pos` contains six joint positions |
| Action | Absolute targets for shoulder pan/lift, elbow flex, wrist flex/roll in degrees and gripper in 0–100 |
| Control rate | 30 fps |
| Unassisted lift | Both fingers must exert positive normal force on the target while it stays at least 5 cm above its reset height at no more than 0.02 m/s for 1.5 consecutive seconds |
| Placement | Lift, release, then maintain slow contact on top of the plate for five consecutive steps |
| Reward and end | 1 on success, 0 otherwise. Terminate on success or truncate at 400 steps by default |
| Reset | Seeded ball positions and joint noise. Optional camera, lighting, material, texture, physics and sensor overrides in `variants.json` |

## Unassisted grasp check

From the repository root, run `python sim/check_grasp.py --hold-seconds 4` to check both colours across
all five variants. See [the validation guide](../../docs/next-phase.md) for the full protocol. The
built-in `Sim expert` uses the initial top RGB image, camera calibration and a known ball diameter
of 52 mm. Only the scorer reads target contact forces and height. The expert refuses grasp assist.
The checker retains failed attempts, including missed detections and any run with a ball state correction.
Use a fresh episode after manually resetting the balls to obtain a valid score.

For the learned controller, see the [ACT collection, training and paired evaluation guide](../../docs/next-phase.md#从无辅助示教到-act-闭环评测).
The policy consumes the initial RGB target estimate, joint readings and a clock. Keep
`grasp_act.json` alongside the weights and ACT config for local SimRobot evaluation.
`sim/compare_grasp_act.py` checks matching images, initial joint readings and layouts
before counting a pair. Longer hold tests increase the episode length automatically.

## In-process

Use the **local directory** for this scene. A Hub repository with the same name may contain a different layout.
From the LeForge repository root, run the following in the LeForge Python environment.

```python
from pathlib import Path

from lerobot.envs.configs import HubEnvConfig

scene = Path("sim/so101-tabletop-mujoco").resolve()
envs = HubEnvConfig(
    hub_path=str(scene),
    trust_remote_code=True,
    make_env_kwargs={"instruction": "place the blue ball on the plate"},
).create_envs(n_envs=1)
env = envs["so101_tabletop"][0]
try:
    observation, info = env.reset(seed=1000)
    print(info["task"])
finally:
    env.close()
```

`make_env_kwargs` (`--env.make_env_kwargs` on the command line) override the defaults of `SO101Env` in `env.py` (episode length, image size, cameras, initial joints, reset randomization). Headless Linux needs `MUJOCO_GL=egl`; Windows uses `MUJOCO_GL=wgl` (LeForge sets this automatically), with `glfw` as the windowed fallback. Windows has no EGL/osmesa.

## Layout (`layout.json`)

The real tabletop will move. Keep the measured numbers in `layout.json` next to the MJCF instead of
editing code: plate, ball size, arm HOME, joint zero offsets, joint limits, camera poses/fov, ball
workspace and the image anchors used for calibration. `env.py` applies the file at build time; a
missing file keeps the XML and the constants in `env.py`.

After moving cameras, plate or balls, update the plate corners and camera positions in the file and
re-run the calibration on one episode:

```bash
python calibrate_layout.py --dataset /path/to/lerobot_v3_dataset --episode 0
```

It fits the three camera poses and the five arm joint offsets, then rewrites `layout.json`.
The ACT3 layout (dataset `zgx0920/common_1115_1`) is the current baseline; residual is ~7 px and the
up/side/wrist views still disagree on the balls by ~10 cm, so treat the absolute meters as
approximate until a checkerboard recording or the rig's URDF/calibration is available.

## Files

| File | Content |
|---|---|
| `env.py` | the EnvHub entry point (`make_env`), the Gymnasium env and `LEROBOT_SIM` |
| `layout.json` | per-scene real-world numbers: cameras, plate, balls, arm HOME/offsets/limits, workspace |
| `calibrate_layout.py` | refits `layout.json` from one LeRobot v3 episode (plate + ball anchors) |
| `so101_tabletop.xml` | the room, tabletop, two balls, plate, lights, cameras and arm mount |
| `robotstudio_so101/` | MuJoCo Menagerie's SO-101 model, attached at the mount site (`env.py` recolors its printed parts) |
| `textures/wood.png` | optional tabletop texture for domain randomization |

## Licenses

- This environment is Apache-2.0, including `textures/wood.png` (generated procedurally for it).
- `robotstudio_so101/` is MuJoCo Menagerie's SO-101 model (commit `0059d4335f8156206f63a35662313385f7ad6d74`), derived from TheRobotStudio's SO-ARM100, under the Apache-2.0 license in that folder.
