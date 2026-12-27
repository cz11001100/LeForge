"""Scripted expert for the SO-101 tabletop simulator.

The calibrated tabletop uses the initial top RGB image and joint readings.
The legacy state-based numeric IK remains available for other layouts. Both
paths emit ordinary joint targets through the same pipeline as teleoperation.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

from lerobot.processor import (
    ProcessorStepRegistry,
    RobotAction,
    RobotActionProcessorStep,
    RobotObservation,
    RobotProcessorPipeline,
    TransitionKey,
)
from lerobot.processor.converters import (
    robot_action_observation_to_transition,
    transition_to_robot_action,
)
from lerobot.teleoperators.config import TeleoperatorConfig
from lerobot.teleoperators.teleoperator import Teleoperator

from .keyboard_ee import SO101_MOTOR_NAMES, TELEOP_MODE_SIM_EXPERT
from .sim_ball_grasp import FAR_POSES, Trajectory, locate_ball, locate_neighbor, plan_with_clearance

logger = logging.getLogger(__name__)

ARM_JOINTS = SO101_MOTOR_NAMES[:5]
GRIPPER = SO101_MOTOR_NAMES[5]
GRIPPER_OPEN = 100.0
GRIPPER_CLOSED = 0.0
# The MJCF frame between the jaws; aiming it at the ball centre straddles it.
GRASP_SITE = "gripperframe"
# The wrist body that carries the jaws; its local -Z points at the jaw tips.
JAW_BODY = "gripper"


@dataclass
class ExpertTuning:
    """Parameters for the legacy numeric planner on non-RGB scenes."""

    # Height of the grasp point above the ball centre before descending.
    hover_height: float = 0.09
    # Height above the ball centre the grasp point is driven to while closing.
    grasp_height: float = 0.0
    # Height above the ball centre for the lift phase (success needs 5 cm).
    lift_height: float = 0.13
    # Offset of the point between the jaw tips from the ``gripperframe`` site,
    # in the gripper body's frame (X = jaw opening direction, -Z = toward the
    # tips). The fixed jaw tip sits 2.0 cm from the site, so aiming the site
    # at the ball centre puts that jaw 6 mm inside a 2.6 cm ball; shifting the
    # controlled point 1.1 cm toward the moving jaw leaves the fixed jaw 5 mm
    # clear and lets the moving jaw close onto the far side.
    grasp_offset_m: tuple[float, float, float] = (0.007, 0.0, 0.0)
    # Per-tick cap; the position servos cannot follow a faster ramp.
    max_joint_step_deg: float = 2.5
    gripper_step: float = 10.0
    # Gripper target while closing/lifting. 0 drives the jaws fully shut and
    # squeezes the ball hard, which can pop it out of the tips; a partial
    # target leaves the servo pressing without crushing.
    close_target: float = 20.0
    # A waypoint counts as reached when every joint is this close (measured).
    waypoint_tolerance_deg: float = 1.5
    # Jaw tilt beyond this is penalised in the IK: a steep jaw puts one tip
    # into the table before the frame reaches the ball centre.
    max_tilt_deg: float = 25.0
    # Extra cost per degree of jaw tilt above ``max_tilt_deg``. A steep jaw
    # barely holds the ball, so a pose that needs it is worth less than a
    # missed attempt that gets discarded and re-recorded.
    over_tilt_weight: float = 2.0
    # How hard the IK pushes the jaw opening axis toward level.
    level_weight: float = 40.0
    # Extra cost per degree of wrist-roll change away from the preferred
    # configuration; without it the IK flips the roll 180° between waypoints.
    roll_weight: float = 1.5
    # Random restarts for the numeric IK; each restart is cheap (kinematics
    # only) and the scene's workspace is small enough that this converges.
    ik_restarts: int = 250
    # A waypoint further than this from its target is not a usable plan.
    plan_tolerance_m: float = 0.005
    # The jaws only close on the ball if the frame is centred on it.
    close_tolerance_m: float = 0.012
    # Keep the joints this far inside their limits where possible: an arm
    # parked on a limit cannot lift without tilting the wrist, and a tilting
    # jaw squeezes the ball out.
    limit_margin_deg: float = 20.0
    limit_margin_weight: float = 0.05
    # Minimum clearance between the jaws and the ball along the descent path.
    path_clearance_m: float = 0.001
    path_samples: int = 5
    # If the ball is knocked before the jaws close, replan and try again.
    ball_disturb_m: float = 0.02
    max_retries: int = 5
    # During the lift the ball must still be between the jaws after this many
    # ticks, otherwise the grasp failed and the attempt restarts.
    lift_check_ticks: int = 20
    held_distance_m: float = 0.06
    # Phase timeouts: a blocked arm replans instead of stalling the episode.
    approach_timeout: int = 150
    descend_timeout: int = 150
    segment_timeout: int = 45
    close_ticks: int = 25
    lift_timeout: int = 150


class SimGraspExpert:
    """Scripted grasp controller for ``SO101Env``.

    ``act()`` returns one action in the environment's own units: real-robot
    degrees for the five arm joints and 0-100 for the gripper.
    """

    def __init__(
        self, env, tuning: ExpertTuning | None = None, *,
        far_poses=FAR_POSES, open_space=False, forward_grasps=False, extended=False,
    ):
        self.env = env
        self.far_poses = far_poses
        self.open_space = open_space
        self.forward_grasps = forward_grasps
        self.extended = extended
        task = getattr(env, "layout", {}).get("task") or {}
        self.use_top_rgb = task.get("expert") == "top_rgb"
        self._trajectory: Trajectory = []
        self._start_step = 0
        self.tuning = tuning or ExpertTuning()
        self._phase = "approach"
        self._ticks = 0
        self._retries = 0
        self._last_env_steps: int | None = None
        self._site_id: int | None = None
        self._jaw_body_id: int | None = None
        self._limits: tuple[np.ndarray, np.ndarray] | None = None
        self._dof_columns: list[int] | None = None
        self._ik_model = None
        self._ik_data = None
        self._ball_geom_id: int | None = None
        self._gripper_geom_ids: list[int] | None = None
        self._fromto = np.zeros(6)
        self._rng = np.random.default_rng(0)
        # Planned waypoints (action units) and the ball pose they were solved for.
        self._plan_ball: np.ndarray | None = None
        self._q_hover: np.ndarray | None = None
        self._q_grasp: np.ndarray | None = None
        self._q_lift: np.ndarray | None = None
        self._descend: list[np.ndarray] = []
        self._segment = 0
        self._segment_ticks = 0
        # The commanded target; it persists between ticks so the arm never
        # sags back toward the measured state while it is left alone.
        self._q_cmd: np.ndarray | None = None
        self._gripper_cmd: float = GRIPPER_OPEN

    # ── simulator access ────────────────────────────────────────────────
    def _world(self):
        world = getattr(self.env, "_world", None)
        return world if world is not None else self.env._ensure_world()

    def _site(self, model) -> int:
        if self._site_id is None:
            import mujoco

            site = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_SITE, GRASP_SITE)
            if site < 0:
                raise RuntimeError(f"This scene has no {GRASP_SITE!r} site to aim at")
            self._site_id = int(site)
        return self._site_id

    def _jaw_body(self, model) -> int:
        """The body whose local -Z runs from the wrist down to the jaw tips."""
        if self._jaw_body_id is None:
            import mujoco

            body = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, JAW_BODY)
            if body < 0:
                raise RuntimeError(f"This scene has no {JAW_BODY!r} body to align")
            self._jaw_body_id = int(body)
        return self._jaw_body_id

    def _joint_limits(self, world) -> tuple[np.ndarray, np.ndarray]:
        """Actuator ranges in the action units (sim degrees minus layout offsets)."""
        if self._limits is None:
            actuators = world.actuators[:5]
            low = np.rad2deg(world.model.actuator_ctrlrange[actuators, 0]) - world.joint_offsets[:5]
            high = np.rad2deg(world.model.actuator_ctrlrange[actuators, 1]) - world.joint_offsets[:5]
            self._limits = (np.asarray(low, dtype=float), np.asarray(high, dtype=float))
        return self._limits

    def _ball_position(self, world) -> np.ndarray:
        target = getattr(self.env, "_target_ball", None)
        if not target:
            raise RuntimeError("The environment has no target ball yet; call reset() first")
        return np.asarray(world.data.xpos[world.ball_bodies[target]], dtype=float)

    # ── numeric IK ──────────────────────────────────────────────────────
    def _ik_data_for(self, model):
        import mujoco

        if self._ik_data is None or self._ik_model is not model:
            self._ik_data = mujoco.MjData(model)
            self._ik_model = model
        return self._ik_data

    def _solve(
        self,
        world,
        target,
        *,
        axis=None,
        prefer=None,
        prefer_weight: float = 0.02,
        tilt_weight: float = 1.0,
        keep: int = 1,
    ):
        """Joint angles (action units) that put the grasp point on ``target``.

        The controlled point is not the ``gripperframe`` site but the point
        between the two jaw tips (see :meth:`_grasp_point`): aiming the site at
        the ball centre drives the fixed jaw 2 cm from that centre, which is
        inside a 2.6 cm ball.

        With ``axis`` the jaw direction is held to that vector; otherwise the
        tilt away from straight down is minimised. ``prefer`` biases the search
        toward a configuration, which keeps consecutive waypoints close enough
        that the straight line between them stays clear of the table.
        ``keep`` returns that many distinct refined solutions, best first.
        """
        import mujoco

        model = world.model
        data = self._ik_data_for(model)
        site = self._site(model)
        jaw = self._jaw_body(model)
        qadr = np.asarray(world.qadr[:5], dtype=int)
        offsets = np.asarray(world.joint_offsets[:5], dtype=float)
        low, high = self._joint_limits(world)
        target = np.asarray(target, dtype=float)
        max_tilt = self.tuning.max_tilt_deg
        grasp_offset = np.asarray(self.tuning.grasp_offset_m, dtype=float)
        margin = self.tuning.limit_margin_deg
        margin_weight = self.tuning.limit_margin_weight

        def evaluate(q):
            data.qpos[qadr] = np.deg2rad(q + offsets)
            mujoco.mj_kinematics(model, data)
            rotation = np.asarray(data.xmat[jaw], dtype=float).reshape(3, 3)
            jaw_axis = -rotation[:, 2]
            point = (
                np.asarray(data.site_xpos[site], dtype=float)
                + rotation[:, 0] * grasp_offset[0]
                + rotation[:, 1] * grasp_offset[1]
                + jaw_axis * grasp_offset[2]
            )
            error = float(np.linalg.norm(point - target))
            tilt = float(np.degrees(np.arccos(np.clip(-jaw_axis[2], -1.0, 1.0))))
            cost = 1000.0 * error
            if axis is None:
                cost += tilt_weight * (tilt + self.tuning.over_tilt_weight * max(0.0, tilt - max_tilt))
            else:
                cost += 400.0 * float(np.linalg.norm(jaw_axis - np.asarray(axis, dtype=float)))
            # The jaws close along the body's local X; if that axis is not
            # level the lower jaw digs into the table before it reaches the ball.
            cost += self.tuning.level_weight * abs(float(rotation[2, 0]))
            # Joints parked on a limit leave no room for the lift.
            cost += margin_weight * float(np.sum(np.maximum(0.0, margin - np.minimum(q - low, high - q))))
            if prefer is not None:
                delta = q - np.asarray(prefer, dtype=float)
                # Wrist roll is free (the jaws only need their direction and a
                # level opening axis), and the IK happily flips it 180° between
                # waypoints. Following such a plan spins the wrist through the
                # ball, so roll changes are penalised hard.
                cost += prefer_weight * float(np.linalg.norm(delta))
                cost += self.tuning.roll_weight * abs(float(delta[4]))
            return cost, error, tilt

        candidates = [self._rng.uniform(low, high) for _ in range(max(1, self.tuning.ik_restarts))]
        if prefer is not None:
            base = np.asarray(prefer, dtype=float)
            candidates.append(base.copy())
            for _ in range(24):
                candidates.append(np.clip(base + self._rng.normal(0.0, 12.0, size=5), low, high))
        scored = [(evaluate(q), q) for q in candidates]
        scored.sort(key=lambda item: item[0][0])
        refined: list[tuple[float, np.ndarray, float, float]] = []
        for (cost, error, tilt), q in scored[: max(4, keep * 2)]:
            q = q.copy()
            step = 5.0
            for _ in range(80):
                improved = False
                for index in range(5):
                    for sign in (1.0, -1.0):
                        trial = q.copy()
                        trial[index] = float(np.clip(trial[index] + sign * step, low[index], high[index]))
                        result = evaluate(trial)
                        if result[0] < cost:
                            cost, error, tilt = result
                            q = trial
                            improved = True
                if not improved:
                    step *= 0.5
                if step < 0.02:
                    break
            refined.append((cost, q, error, tilt))
        refined.sort(key=lambda item: item[0])
        solutions = [(np.clip(q, low, high), error, tilt) for _, q, error, tilt in refined[:keep]]
        if keep == 1:
            return solutions[0]
        return solutions

    def _pose(self, world, q):
        """Grasp point and jaw direction at joint angles ``q``."""
        import mujoco

        data = self._ik_data_for(world.model)
        qadr = np.asarray(world.qadr[:5], dtype=int)
        offsets = np.asarray(world.joint_offsets[:5], dtype=float)
        data.qpos[qadr] = np.deg2rad(np.asarray(q, dtype=float) + offsets)
        mujoco.mj_kinematics(world.model, data)
        rotation = np.asarray(data.xmat[self._jaw_body(world.model)], dtype=float).reshape(3, 3)
        jaw_axis = -rotation[:, 2]
        grasp_offset = np.asarray(self.tuning.grasp_offset_m, dtype=float)
        point = (
            np.asarray(data.site_xpos[self._site(world.model)], dtype=float)
            + rotation[:, 0] * grasp_offset[0]
            + rotation[:, 1] * grasp_offset[1]
            + jaw_axis * grasp_offset[2]
        )
        return point, jaw_axis

    def _grasp_point(self, world):
        """Live grasp point and jaw direction of the simulated arm."""
        site = self._site(world.model)
        rotation = np.asarray(world.data.xmat[self._jaw_body(world.model)], dtype=float).reshape(3, 3)
        jaw_axis = -rotation[:, 2]
        grasp_offset = np.asarray(self.tuning.grasp_offset_m, dtype=float)
        point = (
            np.asarray(world.data.site_xpos[site], dtype=float)
            + rotation[:, 0] * grasp_offset[0]
            + rotation[:, 1] * grasp_offset[1]
            + jaw_axis * grasp_offset[2]
        )
        return point, jaw_axis

    def _dof_cols(self, world) -> list[int]:
        """Velocity-space columns of the five arm joints."""
        import mujoco

        if self._dof_columns is None:
            model = world.model
            columns = []
            for name in ARM_JOINTS:
                jid = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, name)
                if jid < 0:
                    raise RuntimeError(f"This scene has no {name!r} joint")
                columns.append(int(model.jnt_dofadr[jid]))
            self._dof_columns = columns
        return self._dof_columns

    def _correct(self, world, q_base, ball) -> np.ndarray:
        """Nudge ``q_base`` so the measured grasp point lands on the ball.

        The IK plan is exact but the position servos droop a few millimetres
        under load, and the fixed jaw only clears the ball by about that much.
        A damped least-squares step on the measured state takes up the slack
        without leaving the planned configuration.
        """
        import mujoco

        model, data = world.model, world.data
        site = self._site(model)
        cols = self._dof_cols(world)
        jacp = np.zeros((3, model.nv))
        jacr = np.zeros((3, model.nv))
        mujoco.mj_jacSite(model, data, jacp, jacr, site)
        jacobian = jacp[:, cols]
        grasp_point, _ = self._grasp_point(world)
        error = np.asarray(ball, dtype=float) - grasp_point
        if float(np.linalg.norm(error)) < 0.0005:
            return np.asarray(q_base, dtype=float)
        gram = jacobian @ jacobian.T + 0.02**2 * np.eye(3)
        delta = jacobian.T @ np.linalg.solve(gram, error)
        delta = np.clip(np.rad2deg(delta), -3.0, 3.0)
        low, high = self._joint_limits(world)
        return np.clip(np.asarray(q_base, dtype=float) + delta, low, high)

    def _solve_along(
        self,
        world,
        origin,
        direction,
        height: float,
        *,
        axis,
        prefer,
        prefer_weight: float,
    ) -> tuple[np.ndarray, float, float, float]:
        """Highest reachable point along ``direction`` that keeps the jaw axis.

        The workspace is tight at full arm extension, so the requested height
        is shortened rather than accepted with an error: a lift that misses its
        target also tilts the wrist, and a tilting jaw squeezes the ball out.
        """
        tuning = self.tuning
        best: tuple[np.ndarray, float, float, float] | None = None
        for scale in (1.0, 0.8, 0.65, 0.5):
            target = np.asarray(origin, dtype=float) + np.asarray(direction, dtype=float) * (
                height * scale
            )
            q, error, tilt = self._solve(
                world, target, axis=axis, prefer=prefer, prefer_weight=prefer_weight
            )
            if best is None or error < best[1]:
                best = (q, error, tilt, height * scale)
            if error <= tuning.plan_tolerance_m:
                break
        assert best is not None
        return best

    def _ball_geom(self, world) -> int:
        """Collision geom of the target ball."""

        if self._ball_geom_id is None:
            body = world.ball_bodies[self.env._target_ball]
            self._ball_geom_id = int(world.model.body_geomadr[body])
        return self._ball_geom_id

    def _gripper_geoms(self, world) -> list[int]:
        """Collision geoms of the wrist body and its moving jaw."""
        import mujoco

        if self._gripper_geom_ids is None:
            model = world.model
            bodies = {
                mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, name)
                for name in ("gripper", "moving_jaw_so101_v1")
            }
            self._gripper_geom_ids = [
                int(g)
                for g in range(model.ngeom)
                if model.geom_bodyid[g] in bodies
                and model.geom_contype[g]
                and model.geom_conaffinity[g]
            ]
        return self._gripper_geom_ids

    def _clearance(self, world, q, gripper_action: float = GRIPPER_OPEN) -> float:
        """Signed distance from the open jaws to the ball at joint angles ``q``."""
        import mujoco

        model = world.model
        data = self._ik_data_for(model)
        data.qpos[:] = world.data.qpos
        data.qpos[np.asarray(world.qadr[:5], dtype=int)] = np.deg2rad(
            np.asarray(q, dtype=float) + np.asarray(world.joint_offsets[:5], dtype=float)
        )
        data.qpos[world.qadr[5]] = world.lo[5] + gripper_action / 100.0 * (world.hi[5] - world.lo[5])
        mujoco.mj_forward(model, data)
        ball_geom = self._ball_geom(world)
        return min(
            float(mujoco.mj_geomDistance(model, data, geom, ball_geom, 1.0, self._fromto))
            for geom in self._gripper_geoms(world)
        )

    def _descend_path(self, world, q_hover, q_grasp, hover_point, grasp_point, axis) -> list[np.ndarray]:
        """Waypoints from the hover pose down to the grasp pose.

        A straight line in joint space between the two poses is not a straight
        line for the jaws, and the fixed jaw only clears the ball by a few
        millimetres, so each segment is checked against the ball and split
        until it is clear.
        """
        tuning = self.tuning
        path = [np.asarray(q_hover, dtype=float)]
        queue = [(np.asarray(q_hover, dtype=float), np.asarray(hover_point, dtype=float),
                  np.asarray(q_grasp, dtype=float), np.asarray(grasp_point, dtype=float), 0)]
        while queue:
            q_a, point_a, q_b, point_b, depth = queue.pop(0)
            blocked = False
            for index in range(1, tuning.path_samples):
                blend = index / tuning.path_samples
                q = q_a + (q_b - q_a) * blend
                if self._clearance(world, q) < tuning.path_clearance_m:
                    blocked = True
                    break
            if not blocked or depth >= 3:
                path.append(q_b)
                continue
            q_mid, error, _ = self._solve(
                world,
                (point_a + point_b) / 2.0,
                axis=axis,
                prefer=(q_a + q_b) / 2.0,
                prefer_weight=0.05,
            )
            if error > tuning.plan_tolerance_m:
                # The midpoint is not reachable with this orientation; keep the
                # straight segment rather than adding a waypoint that is wrong.
                path.append(q_b)
                continue
            queue.append((q_a, point_a, q_mid, (point_a + point_b) / 2.0, depth + 1))
            queue.insert(0, (q_mid, (point_a + point_b) / 2.0, q_b, point_b, depth + 1))
        return path[1:]

    def _plan(self, world, ball: np.ndarray) -> None:
        """Solve the hover / grasp / lift waypoints for the current ball pose.

        The grasp pose is chosen together with its lift: a pose that reaches the
        ball but leaves the wrist on its limit cannot lift without tilting, and
        a tilting jaw squeezes the ball out. The hover point sits *along the jaw
        axis* above the ball, so the descent slides the jaws down their own axis
        instead of sweeping them sideways through the ball.
        """
        tuning = self.tuning
        ball = np.asarray(ball, dtype=float)
        # A stable seed per ball pose keeps a plan reproducible across runs.
        seed = (int(round(ball[0] * 1e4)) * 73856093) ^ (int(round(ball[1] * 1e4)) * 19349663)
        self._rng = np.random.default_rng(seed & 0xFFFFFFFF)

        grasp_target = ball + np.array([0.0, 0.0, tuning.grasp_height])
        best = None
        for q_grasp, error, tilt in self._solve(world, grasp_target, keep=6):
            grasp_position, grasp_axis = self._pose(world, q_grasp)
            q_lift, lift_error, lift_tilt, lift_height = self._solve_along(
                world,
                grasp_position,
                np.array([0.0, 0.0, 1.0]),
                tuning.lift_height,
                axis=grasp_axis,
                prefer=q_grasp,
                prefer_weight=0.05,
            )
            score = 1000.0 * error + tilt + 1000.0 * lift_error
            if best is None or score < best[0]:
                best = (score, q_grasp, error, tilt, q_lift, lift_error, lift_tilt, lift_height)
        assert best is not None
        _, q_grasp, error, tilt, q_lift, lift_error, lift_tilt, lift_height = best
        grasp_position, grasp_axis = self._pose(world, q_grasp)

        q_hover, hover_error, hover_tilt, hover_height = self._solve_along(
            world,
            grasp_position,
            -grasp_axis,
            tuning.hover_height,
            axis=grasp_axis,
            prefer=q_grasp,
            prefer_weight=0.05,
        )
        if hover_error > tuning.plan_tolerance_m:
            # Even a shortened axis-aligned hover is out of reach: fall back to
            # a straight-up hover and accept a tilted approach.
            q_hover, hover_error, hover_tilt = self._solve(
                world,
                ball + np.array([0.0, 0.0, tuning.hover_height]),
                prefer=q_grasp,
                prefer_weight=0.05,
                tilt_weight=0.4,
            )
            hover_height = tuning.hover_height
        hover_point, _ = self._pose(world, q_hover)
        descend = self._descend_path(
            world, q_hover, q_grasp, hover_point, grasp_position, grasp_axis
        )

        self._plan_ball = ball.copy()
        self._q_hover, self._q_grasp, self._q_lift = q_hover, q_grasp, q_lift
        self._descend = descend
        logger.info(
            "Sim expert: planned ball=%s grasp(err=%.4f tilt=%.1f) "
            "hover(h=%.3f err=%.4f tilt=%.1f) lift(h=%.3f err=%.4f tilt=%.1f) path=%d",
            np.round(ball, 3).tolist(),
            error,
            tilt,
            hover_height,
            hover_error,
            hover_tilt,
            lift_height,
            lift_error,
            lift_tilt,
            len(descend),
        )

    # ── episode handling ────────────────────────────────────────────────
    def reset(self) -> None:
        """Start a new grasp attempt."""
        self._phase = "approach"
        self._ticks = 0
        self._retries = 0
        self._segment = 0
        self._segment_ticks = 0
        self._plan_ball = None
        self._trajectory = []
        self.pose_id = -1
        self.clearance_m = None
        self.neighbor = None
        self._q_cmd = None
        logger.info("Sim expert: new episode, target ball %s", getattr(self.env, "_target_ball", "?"))

    def _new_episode(self) -> bool:
        steps = int(getattr(self.env, "_steps", 0))
        if self._last_env_steps is None or steps < self._last_env_steps:
            self._last_env_steps = steps
            return True
        self._last_env_steps = steps
        return False

    # ── control ─────────────────────────────────────────────────────────
    def _waypoint(self) -> np.ndarray:
        if self._phase == "approach":
            return self._q_hover
        if self._phase == "descend":
            index = min(self._segment, len(self._descend) - 1)
            return self._descend[index] if self._descend else self._q_grasp
        if self._phase == "close":
            return self._q_grasp
        return self._q_lift

    def _gripper_goal(self) -> float:
        return GRIPPER_OPEN if self._phase in ("approach", "descend") else self.tuning.close_target

    def _retry(self, world, ball, reason: str) -> None:
        self._retries += 1
        logger.info("Sim expert: %s, replanning (retry %d)", reason, self._retries)
        self._plan(world, ball)
        self._phase, self._ticks = "approach", 0
        self._segment, self._segment_ticks = 0, 0

    def _rgb_action(self, world, top_rgb: np.ndarray | None = None) -> np.ndarray:
        if not self._trajectory:
            self._start_step = self.env._steps
            camera = self.env.layout["cameras"]["top"]
            image = world.render("top") if top_rgb is None else top_rgb
            ball = locate_ball(image, self.env._target_ball, camera, world.ball_radius)
            state = world.joint_state()
            if ball is not None:
                self.neighbor = locate_neighbor(image, self.env._target_ball, camera, world.ball_radius)
                self._trajectory, self.pose_id, self.clearance_m = plan_with_clearance(
                    world, state, ball, self.neighbor, self.env._target_ball, self.env.fps,
                    poses=self.far_poses, open_space=self.open_space,
                    forward_grasps=self.forward_grasps,
                    extended=self.extended,
                )
            if not self._trajectory:
                # A miss is a failed demonstration. Never substitute the
                # simulator's object pose when the camera cannot locate it.
                logger.warning("Sim expert: target not visible, out of reach or obstructed")
                self._trajectory = [("miss", state)]
        index = self.env._steps - self._start_step
        if index >= len(self._trajectory) and self._phase != "miss":
            self._phase = "hold"
            return self._trajectory[-1][1].copy()
        self._phase, command = self._trajectory[min(index, len(self._trajectory) - 1)]
        return command.copy()

    def act(self, *, top_rgb: np.ndarray | None = None) -> np.ndarray:
        if getattr(self.env, "grasp_assist", False):
            raise ValueError("SimGraspExpert requires grasp_assist=False")
        if self._new_episode():
            self.reset()
        world = self._world()
        if self.use_top_rgb:
            return self._rgb_action(world, top_rgb)
        tuning = self.tuning

        state = np.asarray(world.joint_state(), dtype=float)
        ball = self._ball_position(world)
        low, high = self._joint_limits(world)

        if self._q_cmd is None:
            self._q_cmd = np.clip(state[:5], low, high)
            self._gripper_cmd = float(state[5])
        if self._plan_ball is None:
            self._plan(world, ball)

        grasp_point, _ = self._grasp_point(world)
        site_error = float(np.linalg.norm(grasp_point - ball))
        disturbed = float(np.linalg.norm(ball - self._plan_ball))
        can_retry = self._retries < tuning.max_retries

        # The ball was knocked before the jaws closed: replan around where it
        # is now instead of closing on empty table (or flinging it further).
        if self._phase in ("approach", "descend") and disturbed > tuning.ball_disturb_m and can_retry:
            self._retry(world, ball, f"ball moved {disturbed:.3f} m before the grasp")

        waypoint = self._waypoint()
        step = np.clip(waypoint - self._q_cmd, -tuning.max_joint_step_deg, tuning.max_joint_step_deg)
        self._q_cmd = np.clip(self._q_cmd + step, low, high)
        gripper_goal = self._gripper_goal()
        self._gripper_cmd += float(
            np.clip(gripper_goal - self._gripper_cmd, -tuning.gripper_step, tuning.gripper_step)
        )

        reached = bool(np.max(np.abs(state[:5] - waypoint)) <= tuning.waypoint_tolerance_deg)
        self._ticks += 1
        self._segment_ticks += 1
        if self._phase == "approach":
            if reached or self._ticks > tuning.approach_timeout:
                self._phase, self._ticks = "descend", 0
                self._segment, self._segment_ticks = 0, 0
        elif self._phase == "descend":
            last = self._segment >= len(self._descend) - 1
            if not last and (reached or self._segment_ticks > tuning.segment_timeout):
                self._segment, self._segment_ticks = self._segment + 1, 0
            elif last and (reached or self._ticks > tuning.descend_timeout):
                # Closing off-centre shoves the ball away, so back off and
                # replan rather than recording a bad demonstration.
                if site_error > tuning.close_tolerance_m and can_retry:
                    self._retry(world, ball, f"frame is {site_error:.3f} m off the ball")
                else:
                    self._phase, self._ticks = "close", 0
        elif self._phase == "close" and self._ticks >= tuning.close_ticks:
            self._phase, self._ticks = "lift", 0
        elif (
            self._phase == "lift"
            and self._ticks > tuning.lift_check_ticks
            and float(np.linalg.norm(grasp_point - ball)) > tuning.held_distance_m
            and can_retry
        ):
            self._retry(world, ball, "the jaws came up empty")
        return np.concatenate([self._q_cmd, [float(np.clip(self._gripper_cmd, 0.0, 100.0))]])

    @property
    def phase(self) -> str:
        return self._phase


def _first_env(robot):
    """The single ``SO101Env`` behind a local SimRobot."""
    envs = getattr(getattr(robot, "_env", None), "_envs", None)
    if not envs:
        raise RuntimeError("The scripted expert needs a locally simulated robot")
    return envs[0]


@TeleoperatorConfig.register_subclass(TELEOP_MODE_SIM_EXPERT)
@dataclass(kw_only=True)
class SimExpertTeleopConfig(TeleoperatorConfig):
    """Scripted expert; no device, no calibration."""


class SimExpertTeleop(Teleoperator):
    """Teleoperator that runs :class:`SimGraspExpert` against the live sim."""

    config_class = SimExpertTeleopConfig
    name = TELEOP_MODE_SIM_EXPERT

    def __init__(self, config: SimExpertTeleopConfig, robot):
        super().__init__(config)
        self._robot = robot
        self._expert: SimGraspExpert | None = None
        self._connected = False

    @property
    def action_features(self) -> dict:
        return {f"{name}.pos": float for name in SO101_MOTOR_NAMES}

    @property
    def feedback_features(self) -> dict:
        return {}

    @property
    def is_connected(self) -> bool:
        return self._connected

    @property
    def is_calibrated(self) -> bool:
        return True

    def connect(self, calibrate: bool = True) -> None:
        self._connected = True

    def calibrate(self) -> None:
        pass

    def configure(self) -> None:
        pass

    def disconnect(self) -> None:
        self._connected = False

    def send_feedback(self, feedback) -> None:
        pass

    def reset(self) -> None:
        if self._expert is not None:
            self._expert.reset()

    def get_action(self) -> RobotAction:
        if self._expert is None:
            self._expert = SimGraspExpert(_first_env(self._robot))
        values = self._expert.act()
        return {f"{name}.pos": float(value) for name, value in zip(SO101_MOTOR_NAMES, values, strict=True)}


def make_sim_expert_teleop(robot) -> SimExpertTeleop:
    return SimExpertTeleop(SimExpertTeleopConfig(id="leforge_sim_expert"), robot)


@ProcessorStepRegistry.register("leforge_sim_expert_targets")
@dataclass
class SimExpertTargets(RobotActionProcessorStep):
    """Pass absolute joint targets through, clamped to the scene's limits.

    The controller already clamps, but a pipeline step keeps the guarantee in
    one place and mirrors how the keyboard modes are wired.
    """

    joint_limits: dict[str, tuple[float, float]] | None = None

    def action(self, action: RobotAction) -> RobotAction:
        observation = self.transition.get(TransitionKey.OBSERVATION)
        if observation is None:
            raise ValueError("The scripted expert needs a robot observation")
        targets: dict[str, float] = {}
        for name in SO101_MOTOR_NAMES:
            key = f"{name}.pos"
            if key not in action:
                raise ValueError(f"The scripted expert did not produce {key}")
            value = float(action[key])
            if self.joint_limits and name in self.joint_limits:
                low, high = self.joint_limits[name]
                value = min(high, max(low, value))
            targets[key] = value
        return targets

    def transform_features(self, features):
        return features


def build_sim_expert_pipeline(robot) -> RobotProcessorPipeline:
    from .keyboard_joint import _scene_joint_limits

    return RobotProcessorPipeline[tuple[RobotAction, RobotObservation], RobotAction](
        steps=[SimExpertTargets(joint_limits=_scene_joint_limits(robot))],
        to_transition=robot_action_observation_to_transition,
        to_output=transition_to_robot_action,
    )
