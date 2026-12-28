"""Regression checks for the unassisted RGB ACT collection and evaluation path."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
import torch

from leforge import grasp_act
from leforge.sim_eval_runtime import _GraspController
from lerobot.utils.constants import OBS_ENV_STATE, OBS_STATE


@pytest.fixture
def demos(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "leforge" / "sim"))
    rows = []
    for i, length in enumerate((135, 139)):
        action = np.zeros((length, 6), dtype=np.float32)
        action[:, 4] = np.linspace(-2, -87, length)
        state = action.copy()
        name = f"{i}.npz"
        np.savez(tmp_path / name, action=action, state=state, xy=np.array([0.28, -0.12]))
        rows.append(
            {
                "seed": i,
                "steps": length,
                "file": name,
                "variant": "center",
                "outcome": "held",
                "assisted": False,
                "warnings": 0,
                "required_steps": 120,
                "metrics": {
                    "stable_grasp": 1,
                    "bilateral_grip": 1,
                    "max_lift_m": 0.08,
                    "grasp_stable_steps": 120,
                    "ball_state_corrections": 0,
                    "grasp_assist_used": 0,
                },
            }
        )
    manifest = {
        "rows": rows,
        "split": "train",
        "fps": 30,
        "hold_seconds": 4,
        "layout": {"cameras": {"top": {}}, "balls": {"radius_cm": 2.6}},
        "variants": [{"name": "center", "split": "train"}],
        "frames": 274,
        "accepted": 2,
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return tmp_path, manifest


def test_chunk_windows_and_holdout_are_disjoint(demos):
    from compare_grasp_act import compare
    from train_grasp_act import samples

    path, _ = demos
    meta, _, env, _, starts, _ = samples(path, 12)
    np.testing.assert_array_equal(starts, [*range(124), *range(135, 263)])
    np.testing.assert_array_equal(env[0], env[135])
    (path / "grasp_act.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="overlap"):
        compare(path, range(1, 3), "all", 1, path / "out.json")


@pytest.mark.parametrize(
    "flag, value",
    [
        ("grasp_assist_used", 1),
        ("ball_state_corrections", 1),
        ("grasp_stable_steps", 1),
        ("bilateral_grip", 0),
        ("max_lift_m", 0.049),
    ],
)
def test_unverified_samples_are_rejected(demos, flag, value):
    from collect_grasp import verified_rows

    _, manifest = demos
    manifest["rows"][0]["metrics"][flag] = value
    with pytest.raises(ValueError, match="Unverified"):
        list(verified_rows(manifest))


def test_verify_grasp_export_rejects_one_frame_shift(demos):
    from export_grasp import export
    from verify_grasp_export import verify

    data, manifest = demos
    for i, row in enumerate(manifest["rows"]):
        row.update(task=f"grasp the {('red', 'blue')[i]} ball", pose_id=1)
        path = data / row["file"]
        with np.load(path) as sample:
            arrays = dict(sample)
        arrays.update(
            xy=arrays["xy"].astype(np.float32),
            neighbor_xy=np.array([0.33, -0.04], np.float32),
            neighbor_side=-1,
            pose_id=1,
        )
        np.savez(path, **arrays)
    (data / "manifest.json").write_text(json.dumps(manifest))
    dataset = data / "export"
    export(data, dataset)
    assert verify(data, dataset) == {"episodes": 2, "frames": 274}
    arrays["state"] = np.roll(arrays["state"], 1, axis=0)
    np.savez(path, **arrays)
    with pytest.raises(AssertionError, match="episode 1, field observation.state"):
        verify(data, dataset)


def test_actor_decodes_bearing_and_resets_without_a_target(monkeypatch):
    policy = grasp_act.GraspACT.__new__(grasp_act.GraspACT)
    policy.meta = {"camera": {}, "radius_m": 0.026}
    policy.mean = np.zeros(6, dtype=np.float32)
    policy.scale = np.ones(6, dtype=np.float32)
    policy.model = Mock()
    policy.model.select_action.return_value = torch.zeros(1, 6)
    xyz = np.array([0.25, -0.12, 0.026])
    monkeypatch.setattr(grasp_act, "locate_ball", Mock(side_effect=[xyz, None]))
    rgb = np.zeros((4, 6, 3), dtype=np.uint8)
    assert policy.reset(rgb, "red_ball")
    joints = np.arange(6, dtype=np.float32)
    action = policy.act(joints)
    yaw, env = grasp_act.target_features(xyz[:2], 0)
    obs = policy.model.select_action.call_args.args[0]
    np.testing.assert_allclose(obs[OBS_ENV_STATE][0], env)
    assert obs[OBS_STATE][0, 0] == pytest.approx(-yaw)
    assert action[0] == pytest.approx(yaw)
    np.testing.assert_array_equal(joints, np.arange(6))
    assert not policy.reset(rgb, "blue_ball")
    assert policy.model.reset.call_count == 2
    with pytest.raises(RuntimeError, match="No visual target"):
        policy.act(joints)
    policy.model.select_action.assert_called_once()


@pytest.mark.parametrize("assist,extra", [(True, False), (False, True)])
def test_no_assist_even_through_eval_overrides(assist, extra):
    cfg = SimpleNamespace(env=SimpleNamespace(make_env_kwargs={"grasp_assist": extra}))
    with pytest.raises(ValueError, match="关闭抓取辅助"):
        _GraspController(SimpleNamespace(grasp_assist=assist), cfg, "grasp the red ball")


def add_side(file, side):
    with np.load(file) as demo:
        values = dict(demo)
    np.savez(file, **{**values, "neighbor_side": np.asarray(side)})


def test_wrist_switch_requires_clearance_and_close_neighbour():
    from leforge.sim_ball_grasp import approach_side

    assert approach_side(0.28, 0, 0, 0.062, 0.026) == 1
    assert approach_side(0.28, 0, 0, -0.062, 0.026) == -1
    assert approach_side(0.28, 0, 0, 0.09, 0.026) == -1
    assert approach_side(0.39, 0, 0, 0.062, 0.026) == -1


def test_mixed_or_invalid_visual_observations_rejected(demos):
    from train_grasp_act import samples

    path, _ = demos
    add_side(path / "0.npz", 1)
    with pytest.raises(ValueError, match="Mixed observation"):
        samples(path, 12)
    add_side(path / "1.npz", 0.5)
    with pytest.raises(ValueError, match="neighbor_side"):
        samples(path, 12)


@pytest.mark.parametrize("aware", [False, True])
def test_trained_checkpoint_round_trip_and_reset(demos, monkeypatch, aware):
    from train_grasp_act import train

    path, _ = demos
    if aware:
        add_side(path / "0.npz", 1)
        add_side(path / "1.npz", -1)
        monkeypatch.setattr(grasp_act, "neighbor_side", lambda *_: 1)
    out = path / "model"
    train(
        SimpleNamespace(
            data=path,
            out=out,
            steps=2,
            seed=7,
            batch_size=4,
            lr=0.0006,
            noise=0.045,
            yaw_range=35,
            device="cpu",
        )
    )
    actor = grasp_act.GraspACT(out)
    assert actor.model.config.n_action_steps == 1
    assert actor.model.config.temporal_ensemble_coeff == pytest.approx(0.01)
    monkeypatch.setattr(grasp_act, "locate_ball", lambda *_: np.array([0.28, -0.12, 0.026]))
    state = np.zeros(6, dtype=np.float32)
    assert actor.reset(None, "red_ball")
    initial = actor.act(state)
    assert initial.shape == (6,) and np.isfinite(initial).all()
    actor.act(state + 1)
    assert actor.reset(None, "red_ball")
    np.testing.assert_array_equal(actor.act(state), initial)
    meta = json.loads((out / "grasp_act.json").read_text())
    meta["neighbor_aware"] = not aware
    (out / "grasp_act.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="observation size"):
        grasp_act.GraspACT(out)
    meta["neighbor_aware"] = aware
    meta["scale"][0] = 0
    (out / "grasp_act.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="normalization"):
        grasp_act.GraspACT(out)


def test_replan_uses_live_state_only_at_chunk_boundaries(demos):
    from diagnose_grasp_act import Replan

    state = np.zeros(6, np.float32)
    env = SimpleNamespace(_steps=0, _world=SimpleNamespace(joint_state=lambda: state.copy()), render=Mock())
    actor = Mock()
    actor.model.config.chunk_size = 4
    actor.predict.side_effect = lambda joints, _: joints + np.arange(4)[:, None]
    trial = Replan(env, actor, 2)
    trial.reset()
    for t, expected in enumerate([0, 1, 20, 21]):
        state.fill(10 * t)
        env._steps = t
        np.testing.assert_equal(trial.act(), expected)
    assert actor.predict.call_count == 2 and env.render.call_count == 6
    trial.reset()
    np.testing.assert_equal(trial.act(), 30)
    with pytest.raises(ValueError):
        Replan(env, actor, 5)


def test_open_loop_never_scores_padding_or_next_episode(demos, monkeypatch):
    import audit_grasp_demos as audit

    path, _ = demos
    args = SimpleNamespace(model=[path], device="cpu")
    fake = SimpleNamespace(predict=lambda state, _: np.full((100, 6), state[0]))
    monkeypatch.setattr(audit, "ImageACT", lambda *_: fake)
    monkeypatch.setattr(audit, "check_stats", lambda *_: {})
    commands = np.repeat([1.0, 5.0], [12, 15])[:, None] * np.ones((1, 6))
    dataset = SimpleNamespace(
        action=commands,
        state=commands,
        episodes=[
            {"dataset_from_index": 0, "dataset_to_index": 12, "episode_index": 0},
            {"dataset_from_index": 12, "dataset_to_index": 27, "episode_index": 1},
        ],
        frames=lambda _, indices: ((t, {}) for t in indices),
    )
    report = audit.open_loop(dataset, args)
    assert report["anchors"] == 4
    assert [r["0:10"]["n"] for r in report["rows"]] == [10, 2, 10, 5]
    assert [r["10:30"]["n"] for r in report["rows"] if "10:30" in r] == [2, 5]
    for metrics in next(iter(report["summary"].values())).values():
        assert metrics["arm_mae_deg"] == metrics["jaw_mae"] == 0


def test_explicit_cases_are_disjoint_and_within_split(demos):
    from compare_grasp_act import compare
    from grasp_cases import groups

    path, manifest = demos
    cases = path / "cases.json"
    cases.write_text(json.dumps([["center", "blue", 1]]))
    (path / "grasp_act.json").write_text(json.dumps({"training_seeds": [1]}))
    with pytest.raises(ValueError, match="overlap"):
        compare(path, [8], "all", 1, path / "result.json", cases=cases)
    cases.write_text(json.dumps([["center", "red", 0]] * 2))
    with pytest.raises(ValueError, match="Duplicate"):
        groups(cases, manifest["variants"])
    cases.write_text(json.dumps([["far_edge", "blue", 0]]))
    with pytest.raises(ValueError, match="Invalid case"):
        groups(cases, manifest["variants"])


def test_held_is_distinct_from_clean_hold(demos):
    from collect_grasp import verified_rows

    _, manifest = demos
    manifest["clean_only"] = True
    for row in manifest["rows"]:
        row.update(hold_drift_m=0.005, max_other_ball_xy_shift_m=0.005)
        row["metrics"]["collisions"] = 0
    assert len(list(verified_rows(manifest))) == 2
    for metric in ("hold_drift_m", "max_other_ball_xy_shift_m"):
        row[metric] = 0.0051
        with pytest.raises(ValueError, match="Unverified"):
            list(verified_rows(manifest))
        row[metric] = 0.005
    row["metrics"]["collisions"] = 1
    with pytest.raises(ValueError, match="Unverified"):
        list(verified_rows(manifest))


def test_close_pair_pose_learned_from_rgb_and_reset(demos, monkeypatch):
    from train_grasp_act import train

    path, manifest = demos
    target = np.array([0.422, 0, 0.026])
    other = np.array([0.371, 0.041, 0.026])
    for row in manifest["rows"]:
        file = path / row["file"]
        with np.load(file) as demo:
            values = dict(demo)
        row["pose_id"] = 2
        values.update(xy=target[:2], neighbor_side=-1, neighbor_xy=other[:2], pose_id=2)
        np.savez(file, **values)
    (path / "manifest.json").write_text(json.dumps(manifest))
    out = path / "model"
    train(
        SimpleNamespace(
            data=path,
            out=out,
            steps=2,
            seed=7,
            batch_size=4,
            lr=0.0006,
            noise=0.045,
            yaw_range=35,
            device="cpu",
        )
    )
    actor = grasp_act.GraspACT(out)
    monkeypatch.setattr(grasp_act, "locate_ball", lambda *_: target)
    monkeypatch.setattr(grasp_act, "locate_neighbor", Mock(side_effect=[other, None]))
    assert actor.reset(None, "blue_ball")
    assert actor.pose_id == 2 and actor.side == 1
    assert np.isfinite(actor.act(np.zeros(6))).all()
    assert actor.reset(None, "red_ball")
    assert actor.pose_id == 0 and actor.side == 0 and not actor.extra.any()


def test_bundle_routes_once_and_preserves_both_seed_lists(demos, monkeypatch):
    from bundle_grasp_act import bundle
    from train_grasp_act import train

    path, manifest = demos
    ordinary, specialist, combined = (path / name for name in ("ordinary", "specialist", "combined"))
    target = np.array([0.422, 0, 0.026])
    other = np.array([0.371, 0.041, 0.026])
    for row in manifest["rows"]:
        add_side(path / row["file"], -1)
    args = SimpleNamespace(
        data=path,
        out=ordinary,
        steps=2,
        seed=8,
        batch_size=4,
        lr=0.0006,
        noise=0.035,
        yaw_range=35,
        device="cpu",
    )
    train(args)
    for row in manifest["rows"]:
        file = path / row["file"]
        with np.load(file) as demo:
            values = dict(demo)
        row["pose_id"] = 2
        row["seed"] += 42
        values.update(xy=target[:2], neighbor_xy=other[:2], pose_id=2)
        np.savez(file, **values)
    (path / "manifest.json").write_text(json.dumps(manifest))
    args.out = specialist
    train(args)
    bundle(specialist, ordinary, combined)
    actor = grasp_act.GraspACT(combined)
    assert actor.meta["training_seeds"] == [0, 1, 42, 43]
    monkeypatch.setattr(grasp_act, "locate_ball", lambda *_: target)
    monkeypatch.setattr(grasp_act, "neighbor_side", lambda *_: 0)
    for neighbor, model in [(None, ordinary), (other, specialist), (None, ordinary)]:
        monkeypatch.setattr(grasp_act, "locate_neighbor", lambda *_, value=neighbor: value)
        expected = grasp_act.GraspACT(model)
        assert actor.reset(None, "red_ball") and expected.reset(None, "red_ball")
        for state in (np.zeros(6), np.ones(6)):
            np.testing.assert_array_equal(actor.act(state), expected.act(state))
    # A third, optional checkpoint must be ignored for missing, near, and
    # close-pair targets, even after an open-space episode.
    from shutil import copytree

    spaced = path / "spaced"
    copytree(ordinary, spaced)
    meta = json.loads((spaced / "grasp_act.json").read_text())
    meta.update(open_space=True, motion_steps=224, training_seeds=[100])
    (spaced / "grasp_act.json").write_text(json.dumps(meta))
    extended = path / "extended"
    bundle(specialist, ordinary, extended, spaced)
    controller = grasp_act.GraspACT(extended)
    assert controller.meta["training_seeds"] == [0, 1, 42, 43, 100]
    far = np.array([0.32, -0.1, 0.026])
    for neighbor, role, checkpoint in [
        (far, "open_space", spaced),
        (None, "ordinary", ordinary),
        (other, "main", specialist),
        (far, "open_space", spaced),
    ]:
        monkeypatch.setattr(grasp_act, "locate_neighbor", lambda *_, value=neighbor: value)
        expected = grasp_act.GraspACT(checkpoint)
        assert controller.reset(None, "red_ball") and expected.reset(None, "red_ball")
        assert controller.branch == role
        for state in (np.zeros(6), np.ones(6)):
            np.testing.assert_array_equal(controller.act(state), expected.act(state))
    with pytest.raises(ValueError, match="Incompatible"):
        bundle(specialist, ordinary, path / "bad", ordinary)
    # The extended model learns its own direction labels and uses a different
    # normalisation. Switching back and forth must reset each ACT's history.
    manifest.update(extended=True, far_poses=[{"lift_flex_deg": -105}])
    for row in manifest["rows"]:
        row["metrics"]["other_ball_contact_steps"] = 0
        file = path / row["file"]
        with np.load(file) as demo:
            values = dict(demo)
        row.update(seed=row["seed"] + 100, pose_id=4)
        values.update(neighbor_xy=far[:2], pose_id=4)
        np.savez(file, **values)
    (path / "manifest.json").write_text(json.dumps(manifest))
    args.out = path / "reach"
    train(args)
    updated = path / "updated"
    bundle(specialist, ordinary, updated, extended=args.out)
    controller = grasp_act.GraspACT(updated)
    assert controller.meta["training_seeds"] == [0, 1, 42, 43, 142, 143]
    for neighbor, role, checkpoint, pose in [
        (far, "extended", args.out, 4),
        (other, "main", specialist, 2),
        (None, "ordinary", ordinary, 0),
        (far, "extended", args.out, 4),
    ]:
        monkeypatch.setattr(grasp_act, "locate_neighbor", lambda *_, value=neighbor: value)
        expected = grasp_act.GraspACT(checkpoint)
        assert controller.reset(None, "red_ball") and expected.reset(None, "red_ball")
        assert (controller.branch, controller.pose_id) == (role, pose)
        for state in (np.zeros(6), np.ones(6)):
            np.testing.assert_array_equal(controller.act(state), expected.act(state))
    with pytest.raises(ValueError, match="single"):
        bundle(specialist, ordinary, path / "ambiguous", spaced, extended=args.out)
    with pytest.raises(ValueError, match="extended"):
        bundle(specialist, ordinary, path / "missing", lateral_clearance=True)
    lateral = path / "lateral"
    bundle(specialist, ordinary, lateral, extended=args.out, lateral_clearance=True)
    routed = grasp_act.GraspACT(lateral)
    close_target = np.array([0.35, 0.0, 0.026])
    monkeypatch.setattr(grasp_act, "locate_ball", lambda *_: close_target)
    monkeypatch.setattr(grasp_act, "locate_neighbor", lambda *_: close_target + [0, 0.061, 0])
    assert controller.reset(None, "red_ball") and controller.branch == "extended"
    assert routed.reset(None, "red_ball") and routed.branch == "ordinary"
    assert routed.side == 1 and routed.extra is None
    monkeypatch.setattr(grasp_act, "locate_neighbor", lambda *_: close_target + [0, 0.080, 0])
    assert routed.reset(None, "blue_ball") and routed.branch == "extended"
    (combined / "ordinary" / "grasp_act.json").write_text("{}")
    with pytest.raises(ValueError, match="checkpoint mismatch"):
        grasp_act.GraspACT(combined)


@pytest.mark.parametrize("angle", [-1.2, 0.0, 0.7])
def test_lateral_routing_uses_the_shoulder_frame(angle):
    radial = np.array([np.cos(angle), np.sin(angle)])
    lateral = np.array([-radial[1], radial[0]])
    xy = grasp_act.PAN_ORIGIN + radial * 0.310
    gate = grasp_act.tight_lateral_pair
    for direction in (-1, 1):
        assert gate(xy, xy + direction * 0.062 * lateral, 0.026)
        assert not gate(xy, xy + direction * 0.070 * lateral, 0.026)
        assert not gate(xy, xy + direction * 0.062 * radial, 0.026)
    far = xy + 0.05 * radial
    assert not gate(far, far + 0.062 * lateral, 0.026)
    assert not gate(xy, None, 0.026)


def test_extended_demos_reject_neighbour_contact_even_without_motion(demos):
    from collect_grasp import verified_rows

    _, manifest = demos
    manifest["extended"] = True
    for row in manifest["rows"]:
        row["metrics"]["other_ball_contact_steps"] = 0
    assert len(list(verified_rows(manifest))) == 2
    manifest["rows"][1]["metrics"]["other_ball_contact_steps"] = 1
    with pytest.raises(ValueError, match="Unverified"):
        list(verified_rows(manifest))


def test_ten_second_verdict_survives_a_later_drop(demos):
    from check_grasp import episode

    data = SimpleNamespace(xpos=np.zeros((2, 3)), warning=SimpleNamespace(number=np.zeros(1)))
    world = SimpleNamespace(
        ball_bodies={"red_ball": 0, "blue_ball": 1}, data=data, joint_state=lambda: np.zeros(6)
    )
    env = SimpleNamespace(
        fps=30,
        grasp_hold_steps=600,
        _steps=0,
        _world=world,
        reset=lambda seed: (None, {"target_ball": "red_ball", "ball_positions_cm": {}}),
    )
    actor = SimpleNamespace(reset=lambda: None, act=world.joint_state, phase="hold")

    def step(_):
        env._steps += 1
        slipped = env._steps > 300
        metrics = {
            "grasp_stable_steps": 0 if slipped else env._steps,
            "grasp_assist_used": 0,
            "ball_state_corrections": 0,
            "collisions": 0,
            "gripper_ball_contact_steps": 300,
            "max_lift_m": 0.1,
        }
        info = {
            "metrics": metrics,
            "lift": 0 if slipped else 0.1,
            "grasp_assist": False,
            "grasp_assist_attached": False,
        }
        return None, 0, False, slipped, info

    env.step = step
    result = episode(env, actor, 42)
    assert result["ten_second"] == {"step": 300, "clean": True}
    assert result["outcome"] == "lost_hold"
    assert result["hold_drift_m"] is None


def test_matched_grasp_changes_reject_different_frames(demos):
    from copy import deepcopy

    from compare_grasp_act import paired_changes

    row = {
        "variant": "center",
        "target": "red_ball",
        "seed": 0,
        "rgb_sha256": "abc",
        "act": {"positions_cm": {}, "outcome": "lost_hold"},
    }
    before = {
        "mujoco": "4.2",
        "hold_seconds": 10,
        "grasp_assist": False,
        "model_sha256": "model",
        "adapter_sha256": "adapter",
        "rows": [row],
    }
    after = deepcopy(before)
    after["rows"][0]["act"].update(
        outcome="held", hold_drift_m=0.001, max_other_ball_xy_shift_m=0.006, metrics={"collisions": 0}
    )
    paired = paired_changes(before, after)
    assert paired["held"]["gained"] == 1
    assert paired["held_clean"]["neither"] == 1
    after["rows"][0]["rgb_sha256"] = "def"
    with pytest.raises(ValueError, match="observations"):
        paired_changes(before, after)


def test_pan_augmentation_cannot_restart_on_lift(demos):
    from train_grasp_act import yaw_weights

    actions = np.zeros((8, 6), np.float32)
    actions[:, 4] = [-20, -60, -100, -100, -100, -60, -20, 0]
    state = np.vstack((np.zeros((1, 6), np.float32), actions[:-1]))
    w = yaw_weights(state, actions)
    np.testing.assert_allclose(w[:3], [[1, 0.8], [0.8, 0.4], [0.4, 0]])
    assert not w[3:].any()
    actions[3:, 4] = -100
    state[1:] = actions[:-1]
    np.testing.assert_array_equal(w, yaw_weights(state, actions))


def test_lift_duration_is_part_of_the_checkpoint():
    xy = [0.4, 0.02]
    steps = np.array([192, 208, 224, 512])
    _, legacy = grasp_act.target_features(xy, steps)
    _, turned = grasp_act.target_features(xy, steps, motion_steps=224)
    np.testing.assert_array_equal(legacy[0], legacy[-1])
    np.testing.assert_array_equal(turned[2], turned[3])
    assert turned[0, 2] < turned[1, 2] < turned[2, 2]
    with pytest.raises(ValueError, match="motion duration"):
        grasp_act.target_features(xy, steps, motion_steps=0)


def test_visual_offset_does_not_move_original_target(demos):
    from stress_grasp import shifted_center

    from leforge.sim_ball_grasp import PAN_ORIGIN

    xyz = np.array([PAN_ORIGIN[0], 0.384, 0.026])
    original = xyz.copy()
    for direction, delta in (("in", [0, -0.0005, 0]), ("right", [0.0005, 0, 0]), ("nominal", [0, 0, 0])):
        np.testing.assert_allclose(shifted_center(xyz, direction, 0.5), original + delta)
    np.testing.assert_array_equal(xyz, original)
    assert shifted_center(None, "in", 0.5) is None


def test_open_reach_requires_separation_and_two_visible_objects():
    from leforge.sim_ball_grasp import PAN_ORIGIN, open_reach

    target = np.array(PAN_ORIGIN) + [0.35, 0.0]
    assert open_reach(target, target + [0, 0.09])
    assert not open_reach(target, None)
    assert not open_reach(target, target + [0, 0.08])
    assert not open_reach(target - [0.05, 0], target + [0, 0.10])
