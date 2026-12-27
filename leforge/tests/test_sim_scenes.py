"""Scene discovery, evaluation planning and goals. No GL context or hardware needed."""

import importlib.util
import json
import sys
from unittest.mock import Mock

import numpy as np
import pytest

from leforge import sim_eval
from leforge.sim_runtime import builtin_scene_dir, scene_profile, scene_variants, sim_env_kwargs

PLACE = "place the blue ball on the plate"


def test_builtin_and_renamed_scene_use_the_same_profile(tmp_path):
    builtin = builtin_scene_dir()
    (tmp_path / "layout.json").write_bytes((builtin / "layout.json").read_bytes())
    profile = scene_profile(str(tmp_path))
    assert profile == scene_profile(str(builtin))
    assert PLACE in profile.tasks and PLACE not in profile.expert_tasks
    assert sim_env_kwargs(str(tmp_path), PLACE) == sim_env_kwargs("", PLACE)
    assert sim_env_kwargs("some/other-scene", "pick") == {"instruction": "pick"}
    option = sim_eval.available_environments()[0]
    assert option["default_task"] == "grasp the red ball"
    assert option["tasks"] == list(profile.tasks)


@pytest.mark.parametrize("name", ["../escape", "outside/dir", ".", "", "TRAIN"])
def test_variants_reject_invalid_or_duplicate_output_names(tmp_path, name):
    spec = {"train": [{"name": "train"}], "holdout": [{"name": name}]}
    (tmp_path / "variants.json").write_text(json.dumps(spec))
    with pytest.raises(ValueError):
        scene_variants(tmp_path, "all")


def test_variants_preserve_task_seed_and_group_scores(tmp_path, monkeypatch):
    run = sim_eval.run_sim_eval
    calls = []

    def child(**kwargs):
        calls.append(kwargs)
        passed = len(calls) <= 3
        return {
            "success": True,
            "overall": {
                "n_episodes": 2 if passed else 1,
                "n_success": 2 if passed else 0,
                "avg_max_reward": float(passed),
            },
        }

    monkeypatch.setattr(sim_eval, "run_sim_eval", child)
    result = run(
        checkpoint_path="offline",
        run_dir=str(tmp_path / "eval"),
        job_dir=tmp_path,
        task=PLACE,
        variants="all",
        seed=11,
        env_extra={"randomize": {"joints": 0.25}},
    )
    assert len(calls) == 5
    assert all(c["seed"] == 11 and c["env_extra"]["instruction"] == PLACE for c in calls)
    assert all(c["env_extra"]["randomize"]["joints"] == 0.25 for c in calls)
    assert "textures" in calls[-1]["env_extra"]["randomize"]
    assert result["by_split"]["train"]["pc_success"] == 100
    assert result["by_split"]["holdout"]["pc_success"] == 0
    assert result["overall"]["avg_max_reward"] == 0.75
    with pytest.raises(ValueError, match="没有任务"):
        run(checkpoint_path="offline", run_dir=str(tmp_path), task="unknown")


def test_tdmpc_checkpoint_camera_resolution(tmp_path):
    features = {"observation.images.up": {"shape": [3, 128, 128]}}
    (tmp_path / "config.json").write_text(json.dumps({"type": "tdmpc", "input_features": features}))
    kwargs = sim_eval._make_env_kwargs(str(tmp_path), str(builtin_scene_dir()))
    assert kwargs == {"cameras": {"up": "top"}, "observation_height": 128, "observation_width": 128}


@pytest.fixture
def scene(monkeypatch):
    mujoco = pytest.importorskip("mujoco")
    spec = importlib.util.spec_from_file_location("test_so101_scene", builtin_scene_dir() / "env.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    # Keep the actual physics including collision detection. Only stub GL.
    renderer = Mock()
    renderer.render.return_value = np.zeros((16, 16, 3), np.uint8)
    monkeypatch.setattr(mujoco, "Renderer", lambda *_: renderer)
    env = module.SO101Env(
        instruction=PLACE,
        observation_width=16,
        observation_height=16,
        randomize=scene_variants(builtin_scene_dir(), "holdout")[-1]["randomize"],
    )
    try:
        yield env
    finally:
        env.close()


def test_place_requires_lift_then_release_and_stable_plate_contact(scene):
    scene.reset(seed=3)
    world = scene._world
    adr = world._free_qadr(world.ball_bodies["blue_ball"])
    plate = world.data.xpos[scene._plate].copy()

    def position(z):
        world.data.qpos[adr : adr + 3] = plate + [0, 0, z]
        world.data.qvel[:] = 0

    position(world.ball_radius + 0.0035)
    for _ in range(6):
        assert not scene.step(scene.initial_joints)[2]
    position(0.11)
    assert not scene.step(scene.initial_joints)[2]
    position(world.ball_radius + 0.0035)
    for i in range(5):
        _, reward, done, _, info = scene.step(scene.initial_joints)
        assert info["metrics"]["placement_stable_steps"] == i + 1
        assert done == (i == 4)
        assert reward == float(done)
    scene.instruction = "grasp the blue ball"
    scene.reset(seed=3)
    assert scene._placement_steps == 0
    position(0.11)
    _, reward, done, _, info = scene.step(scene.initial_joints)
    assert info["lift"] > 0.05  # A ball in free flight must never score.
    assert not done and not reward and not info["metrics"]["stable_grasp"]


def test_balls_use_calibrated_collision_bounds_and_inertia(scene):
    scene.reset(seed=12)
    world = scene._world
    model = world.model
    radius = scene.layout["balls"]["radius_cm"] / 100
    for body in world.ball_bodies.values():
        geom = model.body_geomadr[body]
        assert model.geom_rbound[geom] == pytest.approx(radius)
        np.testing.assert_allclose(model.geom_aabb[geom, 3:], radius)
        np.testing.assert_allclose(model.body_inertia[body], 0.4 * model.body_mass[body] * radius**2)
    for _ in range(30):
        scene.step(scene.initial_joints)
        for name in world.ball_bodies:
            assert world.ball_height(name) == pytest.approx(radius, abs=0.0005)


def test_tight_plate_workspace_resamples_both_balls(scene):
    scene.randomize.update(scene_variants(builtin_scene_dir(), "train")[1]["randomize"])
    for seed in range(2000, 2010):
        _, first = scene.reset(seed=seed)
        positions = first["ball_positions_cm"]
        for x, y in positions.values():
            assert 8 <= x <= 13 and 18 <= y <= 28
        assert np.linalg.norm(np.subtract(*positions.values())) >= 5.98  # rounded to 0.01 cm
        assert scene.reset(seed=seed)[1] == first


def test_expert_never_uses_assist_or_falls_back_to_a_hidden_ball(scene, monkeypatch):
    from leforge.sim_expert_teleop import SimGraspExpert

    scene.instruction = "grasp the red ball"
    scene.reset(seed=14)
    expert = SimGraspExpert(scene)
    assert expert.use_top_rgb
    monkeypatch.setattr(expert, "_ball_position", Mock(side_effect=AssertionError))
    np.testing.assert_array_equal(expert.act(), scene._world.joint_state())  # black camera
    assert expert.phase == "miss"
    scene.grasp_assist = True
    with pytest.raises(ValueError, match="grasp_assist=False"):
        expert.act()


@pytest.mark.parametrize(
    "variant, color, seed, seconds",
    [
        ("right_front", "red", 30055, 4),
        ("right_front", "red", 3043, 4),
        ("right_front", "blue", 3044, 4),
        ("right_front", "blue", 3047, 4),
        ("far_edge", "blue", 3031, 4),
        ("center", "red", 50019, 10),
        ("center", "red", 111010, 20),
        ("center", "blue", 115470, 20),
        ("center", "red", 80041, 20),
        ("center", "red", 921417, 20),
        ("center", "red", 923826, 20),
        ("center", "blue", 928700, 20),
    ],
)
def test_grasp_holds_with_neighbours_and_at_far_reach(scene, variant, color, seed, seconds, monkeypatch):
    from leforge.sim_expert_teleop import SimGraspExpert

    variants = {v["name"]: v["randomize"] for v in scene_variants(builtin_scene_dir(), "all")}
    scene = type(scene)(
        cameras={},
        instruction=f"grasp the {color} ball",
        randomize=variants[variant],
        grasp_hold_seconds=seconds,
        episode_length=280 + 30 * seconds,
    )
    scene.reset(seed=seed)
    world = scene._world
    forward = seed in (921417, 923826, 928700)
    expert = SimGraspExpert(scene, forward_grasps=forward)
    # In CI use a synthetic camera silhouette. The joint control, both balls,
    # gravity, collision response and all success checks use real MuJoCo.
    camera = world.model.camera("top").id
    y, x = np.mgrid[:480, :640]
    focal = 240 / np.tan(np.deg2rad(world.model.cam_fovy[camera] / 2))
    rays = np.stack((x - 319.5, 239.5 - y, np.full_like(x, -focal, dtype=float)), axis=-1)
    rays /= np.linalg.norm(rays, axis=-1, keepdims=True)
    image = np.zeros((480, 640, 3), dtype=np.uint8)
    for name, channel in (("red_ball", 0), ("blue_ball", 2)):
        relative = world.data.body(name).xpos - world.data.cam_xpos[camera]
        center = world.data.cam_xmat[camera].reshape(3, 3).T @ relative
        image[np.linalg.norm(np.cross(rays, center), axis=2) <= world.ball_radius, channel] = 200
    monkeypatch.setattr(world, "render", lambda _: image)
    monkeypatch.setattr(expert, "_ball_position", Mock(side_effect=AssertionError))
    before = world.data.qpos.copy()
    other_name = "blue_ball" if color == "red" else "red_ball"
    other_start = world.data.body(other_name).xpos[:2].copy()
    action = expert.act()
    np.testing.assert_array_equal(before, world.data.qpos)
    if forward:
        assert expert.pose_id in (1, 4)
        assert min(command[4] for _, command in expert._trajectory) < -100
    if forward or seed in (111010, 115470, 80041):
        assert expert.pose_id > 0 and expert.clearance_m >= 0.001
        lift = np.stack([cmd for phase,cmd in expert._trajectory if phase == "lift"])
        assert np.max(np.abs(np.diff(lift[:, :5], axis=0))) <= 3
        assert np.all(lift[:, 5] == lift[0, 5])
        assert abs(lift[-1, 4]) < 0.001
        assert lift[-1, 3] == pytest.approx(lift[0, 3] - 105, abs=0.001)
    consecutive = 0
    for _ in range(280 + 30 * seconds):
        _, reward, done, timeout, info = scene.step(action)
        metrics = info["metrics"]
        if forward or seed in (30055, 111010, 115470, 80041):
            # The moving jaw used to push the neighbouring blue ball off the table.
            assert np.linalg.norm(world.data.body(other_name).xpos[:2] - other_start) < 0.001
        if forward:
            assert not metrics["other_ball_contact_steps"]
        assert not timeout and not info["grasp_assist"]
        assert not metrics["grasp_assist_used"] and not metrics["ball_state_corrections"]
        if metrics["grasp_stable_steps"]:
            assert metrics["bilateral_grip"] and info["lift"] >= 0.05
            if seconds == 20:
                position = world.data.body(f"{color}_ball").xpos
                if not consecutive:
                    hold_origin = position.copy()
                assert np.linalg.norm(position - hold_origin) <= 0.005
                assert not metrics["collisions"] and not metrics["limit_violations"]
            consecutive += 1
        else:
            consecutive = 0
        assert metrics["grasp_stable_steps"] == consecutive
        assert done == bool(reward) == (consecutive >= 30 * seconds)
        if done:
            break
        action = expert.act()
    assert consecutive == 30 * seconds and not world.data.warning.number.any()
    if seed == 111010:
        monkeypatch.setattr("leforge.sim_ball_grasp.MIN_CLEARANCE_M", 0.030)
        scene.reset(seed=seed)
        expert.reset()
        np.testing.assert_array_equal(expert.act(), world.joint_state())
        assert expert.pose_id == -1 and expert.phase == "miss"
    scene.reset(seed=seed)
    assert scene._grasp_steps == 0 and scene._max_grasp_steps == 0
    scene.close()


def test_domain_randomization_is_seeded_and_does_not_accumulate(scene):
    def snapshot(seed):
        obs, info = scene.reset(seed=seed)
        world = scene._world
        model = world.model
        return (
            info,
            model.body_mass.tolist(),
            model.body_inertia.tolist(),
            model.geom_friction.tolist(),
            model.mat_texid.tolist(),
            model.mat_rgba.tolist(),
            obs["pixels"]["up"].tolist(),
        )

    start = snapshot(0)
    other = snapshot(33)
    assert start[1] != other[1] and start[4] != other[4]
    assert snapshot(0) == start


def test_recording_place_uses_manual_teleop():
    from leforge.record import RecordingRequest, create_record_config

    request = RecordingRequest(
        backend="sim",
        teleop_mode="keyboard_joint",
        sim_task=PLACE,
        dataset_repo_id="test/place",
        single_task=PLACE,
    )
    config = create_record_config(request)
    assert config.robot.env.make_env_kwargs["instruction"] == PLACE
    with pytest.raises(ValueError, match="脚本专家"):
        create_record_config(request.model_copy(update={"teleop_mode": "sim_expert"}))


def test_bin_geometry_release_and_task_routing():
    from leforge.sim_runtime import bin_scene_dir, resolve_robot_scene

    task = "put the red ball in the bin"
    folder = bin_scene_dir()
    assert resolve_robot_scene("", task) == str(folder)
    spec = importlib.util.spec_from_file_location("test_bin_scene", folder / "env.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    env = module.SO101Env(cameras={})
    try:
        env.reset(seed=1000)
        world = env._world
        body = world.ball_bodies["red_ball"]
        adr = world._free_qadr(body)
        center = world.data.site_xpos[env._bin_interior].copy()

        def place(offset):
            world.data.qpos[adr:adr + 3] = center + offset
            world.data.qvel[:] = 0
            module.tabletop.mujoco.mj_forward(world.model, world.data)

        place([0, 0, 0.14])
        assert not env.step(env.initial_joints)[2]  # lifted, still above the bin
        place([0.12, 0, -0.012])
        assert not env.step(env.initial_joints)[2]  # outside the walls
        place([0, 0, -0.004])
        assert all(not env.step(env.initial_joints)[2] for _ in range(4))
        assert env.step(env.initial_joints)[2]
    finally:
        env.close()


def test_lift_streak_breaks_on_lost_contact_motion_and_correction(scene):
    scene.instruction = "grasp the red ball"
    scene.reset(seed=301)
    world = scene._world
    dof = world.model.body_dofadr[world.ball_bodies["red_ball"]]
    assert scene.grasp_hold_steps == 45
    scene._bilateral_grip = True
    for _ in range(44):
        assert not scene._goal_reached(world, 0.08)
    scene._bilateral_grip = False
    assert not scene._goal_reached(world, 0.08) and scene._grasp_steps == 0
    scene._bilateral_grip = True
    world.data.qvel[dof] = 0.1
    assert not scene._goal_reached(world, 0.08) and scene._grasp_steps == 0
    world.data.qvel[dof] = 0
    assert not scene._goal_reached(world, 0.049) and scene._grasp_steps == 0
    assert not scene._goal_reached(world, 0.06) and scene._grasp_steps == 1
    scene.reset_balls()
    assert not scene._goal_reached(world, 0.06) and scene._grasp_steps == 0


def test_interactive_expert_needs_a_simulated_grasp():
    from leforge.teleoperate import TeleoperateRequest, _validate_teleoperation_request

    request = TeleoperateRequest(backend="sim", teleop_mode="sim_expert")
    assert _validate_teleoperation_request(request, request.teleop_mode, "sim") is None
    assert _validate_teleoperation_request(request, request.teleop_mode, "hardware")
    request.sim_task = PLACE
    assert _validate_teleoperation_request(request, request.teleop_mode, "sim")


def test_eval_cannot_enable_unlabelled_grasp_assist(tmp_path):
    with pytest.raises(ValueError, match="grasp_assist"):
        sim_eval.run_sim_eval(
            checkpoint_path="offline",
            run_dir=str(tmp_path / "eval"),
            job_dir=tmp_path,
            env_extra={"grasp_assist": True},
        )


def test_evaluation_summary_does_not_count_a_toss(tmp_path, monkeypatch):
    run_dir = tmp_path / "eval"
    run_dir.mkdir()
    rows = [
        {"max_lift_m": 0.70, "gripper_ball_contact_steps": 2, "stable_grasp": 0},
        {"max_lift_m": 0.08, "gripper_ball_contact_steps": 64, "stable_grasp": 1},
        {"max_lift_m": 0.06, "gripper_ball_contact_steps": 2},  # older height-only scene
    ]
    info = {"overall": {}, "per_task": [{"metrics": {"env_metrics": rows}}]}
    (run_dir / "eval_info.json").write_text(json.dumps(info))
    process = Mock(pid=123, returncode=0)
    process.poll.return_value = 0
    monkeypatch.setattr(sim_eval.subprocess, "Popen", Mock(return_value=process))
    monkeypatch.setattr(sim_eval, "diagnose_recordings", lambda *_: {})
    result = sim_eval.run_sim_eval(
        checkpoint_path=str(tmp_path), run_dir=str(run_dir), job_dir=tmp_path, n_episodes=len(rows)
    )
    assert result["grasp_summary"]["lifted"] == 2
    assert result["grasp_summary"]["slipped"] == 1
