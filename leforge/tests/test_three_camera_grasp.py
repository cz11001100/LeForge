"""Instruction and frame checks. No weights, training, or robot hardware."""

import json
import os
import threading
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import torch

from leforge.grasp_task import (
    LIFT_CAMERAS,
    LIFT_SCHEMA,
    TASK_SCHEMA,
    TASKS,
    checkpoint_task_inputs,
    task_feature,
    task_values,
)
from leforge.robot_factory import create_robot_config
from leforge.sim_eval_runtime import _RolloutController
from leforge.sim_runtime import DEFAULT_TABLETOP_CAMERAS, sim_scene_kwargs
from lerobot.policies.act.configuration_act import ACTConfig
from lerobot.utils.constants import ACTION, OBS_ENV_STATE, OBS_IMAGES, OBS_STATE
from lerobot.utils.feature_utils import dataset_to_policy_features


def act_config():
    data = {
        OBS_STATE: {"dtype": "float32", "shape": [6]},
        OBS_ENV_STATE: task_feature(),
        ACTION: {"dtype": "float32", "shape": [6]},
    }
    for cam in DEFAULT_TABLETOP_CAMERAS:
        data[f"{OBS_IMAGES}.{cam}"] = {
            "dtype": "video",
            "shape": [480, 640, 3],
            "names": ["height", "width", "channels"],
        }
    specs = dataset_to_policy_features(data)
    return ACTConfig(
        output_features={ACTION: specs.pop(ACTION)},
        input_features=specs,
        device="cpu",
        pretrained_backbone_weights=None,
        chunk_size=1,
        n_action_steps=1,
    )


def test_grasp_task_opt_in_and_validation(tmp_path):
    cfg = act_config()
    kw = sim_scene_kwargs(instruction=TASKS[0])
    assert checkpoint_task_inputs(tmp_path, cfg, kw, TASKS[0]) == {}
    marker = tmp_path / "grasp_task.json"
    marker.write_text(json.dumps({**TASK_SCHEMA, "tasks": list(reversed(TASKS))}))
    with pytest.raises(ValueError, match="schema"):
        checkpoint_task_inputs(tmp_path, cfg, kw, TASKS[0])
    marker.write_text(json.dumps(TASK_SCHEMA))
    for bad in (
        {"instruction": TASKS[1]},
        {"grasp_assist": True},
        {"cameras": {**kw["cameras"], "side": "top"}},
    ):
        with pytest.raises(ValueError, match="three-camera"):
            checkpoint_task_inputs(tmp_path, cfg, {**kw, **bad}, TASKS[0])
    with pytest.raises(ValueError, match="Unsupported"):
        task_values("place the ball")
    del cfg.input_features[OBS_ENV_STATE]
    with pytest.raises(ValueError, match="three-camera"):
        checkpoint_task_inputs(tmp_path, cfg, kw, TASKS[0])


def test_shifted_frames_and_wrong_length_rejected(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "leforge" / "sim"))
    from verify_three_camera import check_alignment

    frames = np.arange(10, dtype=np.uint8)[:, None, None, None]
    assert check_alignment(frames, frames) == [1, 0, 1]
    for shift in (-1, 1):
        with pytest.raises(ValueError, match="mismatch"):
            check_alignment(np.roll(frames, shift, axis=0), frames)
    with pytest.raises(ValueError, match="length"):
        check_alignment(frames[:-1], frames)


@pytest.mark.skipif(not os.environ.get("MUJOCO_GL"), reason="Requires a MuJoCo rendering backend")
@pytest.mark.parametrize(("task", "code"), [(TASKS[0], [1.0, 0.0]), (TASKS[1], [0.0, 1.0])])
@pytest.mark.parametrize("schema", [TASK_SCHEMA, LIFT_SCHEMA])
def test_workbench_delivers_named_rgb_and_instruction(tmp_path, monkeypatch, task, code, schema):
    from leforge.sim_expert_teleop import _first_env
    from lerobot.policies.act import modeling_act
    from lerobot.policies.act.processor_act import make_act_pre_post_processors
    from lerobot.rollout import context

    # Keep the real simulation, checkpoint schema validation, processors, and
    # ACT image-list assembly. Replace just the expensive network with a probe.
    seen = []

    class Probe(torch.nn.Module):
        def __init__(self, config):
            super().__init__()

        def forward(self, batch):
            seen.append(batch)
            return (batch[OBS_STATE].unsqueeze(1),)

    config = act_config()
    config.save_pretrained(tmp_path)
    (tmp_path / "grasp_task.json").write_text(json.dumps(schema))
    monkeypatch.setattr(modeling_act, "ACT", Probe)
    monkeypatch.setattr(context, "_load_pretrained_policy", modeling_act.ACTPolicy)
    monkeypatch.setattr(
        context, "make_pre_post_processors", lambda policy_cfg, **_: make_act_pre_post_processors(policy_cfg)
    )
    robot = create_robot_config(backend="sim", sim_env="builtin", sim_task=task)
    args = SimpleNamespace(policy_path=str(tmp_path), device="cpu", temporal_ensemble=None, replan_steps=1)
    ctl = _RolloutController(args, robot, task, threading.Event())
    try:
        ctl.robot.start_episode(seed=1400000)
        assert _first_env(ctl.sim).cameras == schema.get("cameras", DEFAULT_TABLETOP_CAMERAS)
        ctl.reset()
        for _ in range(2):
            raw = ctl.robot.get_observation()
            processed, step = ctl.step(raw)
            assert step is not None
            assert [processed[k] for k in task_feature()["names"]] == code
            batch = seen[-1]
            assert batch[OBS_ENV_STATE].tolist() == [code]
            assert batch[OBS_STATE].shape == (1, 6)
            for key, image in zip(
                ctl.ctx.policy.policy.config.image_features, batch[OBS_IMAGES], strict=True
            ):
                expected = torch.from_numpy(raw[key.split(".")[-1]]).permute(2, 0, 1).float() / 255
                torch.testing.assert_close(image[0], expected, atol=0, rtol=0)
        assert len(seen) == 2
    finally:
        ctl.close()


def test_lift_camera_contract_and_splits(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "leforge" / "sim"))
    from batch_three_camera import plan

    cfg = act_config()
    marker = tmp_path / "grasp_task.json"
    marker.write_text(json.dumps(LIFT_SCHEMA))
    kw = sim_scene_kwargs(instruction=TASKS[0])
    assert checkpoint_task_inputs(tmp_path, cfg, kw, TASKS[0]) == task_values(TASKS[0])
    assert kw["cameras"] == LIFT_CAMERAS
    assert DEFAULT_TABLETOP_CAMERAS["side"] == "front"
    with pytest.raises(ValueError, match="three-camera"):
        checkpoint_task_inputs(tmp_path, cfg, {**kw, "camera_fovy": {"front_lift": 42}}, TASKS[0])
    marker.write_text(json.dumps(TASK_SCHEMA))
    with pytest.raises(ValueError, match="three-camera"):
        checkpoint_task_inputs(tmp_path, cfg, kw, TASKS[0])
    entries = plan()
    assert len({e["seed"] for e in entries}) == len(entries) == 100
    assert sum(e["split"] == "train" for e in entries) == 90
    assert sum(e["split"] == "validation" for e in entries) == 10
    assert all(e["seed"] > 1400011 for e in entries)


def test_action_round_trip_and_target_identity(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "leforge" / "sim"))
    from verify_three_camera import audit_normalization

    cfg = act_config()
    stats = {k: {"mean": [4.0] * 6, "std": [2.0] * 6} for k in (OBS_STATE, ACTION)}
    stats[OBS_ENV_STATE] = {"mean": [0.5, 0.5], "std": [0.5, 0.5]}
    batch = {
        OBS_ENV_STATE: torch.eye(2),
        OBS_STATE: torch.ones(2, 6),
        ACTION: torch.arange(12.0).reshape(2, 6),
    }
    assert audit_normalization(cfg, stats, batch) < 3e-5
    stats[ACTION]["std"][0] = 0
    with pytest.raises(ValueError, match="Degenerate"):
        audit_normalization(cfg, stats, batch)
