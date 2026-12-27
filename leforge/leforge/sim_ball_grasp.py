"""Single-frame RGB planner for the calibrated tabletop SO-101 and 52 mm balls.

The inputs are a colour image, calibration, arm geometry and measured joints.
All kinematics run on scratch data. The only output is joint position targets.
"""

from __future__ import annotations

from dataclasses import dataclass
from math import acos, atan2, ceil, cos, degrees, hypot, pi, radians, sin, sqrt

import numpy as np

# The fixed finger is about 20 mm from gripperframe. An 8 mm lateral
# offset clears the 26 mm sphere on descent. Seat it 12 mm behind the
# tips so that the moving finger closes around, not above, the equator.
# Offset the approach by 4 mm along the pad. During lift the tilted
# fingers let the sphere settle toward the lower edge of the pad.
GRASP_OFFSET = (0.008, 0.004, 0.012)
PAN_ORIGIN = (0.0388353, 0.0)  # shoulder_pan in robotstudio_so101/so101.xml
# Leave only a few millimetres of clearance on descent. Opening wider
# can wedge the moving jaw against the adjacent ball at 60 mm spacing.
OPEN, PINCH = 35.0, 32.0  # LeRobot units, 0 fully closed and 100 fully open
Trajectory = list[tuple[str, np.ndarray]]


@dataclass(frozen=True)
class GraspPose:
    """Pad offset (m), joint angles (degrees) and gripper command (0–100)."""

    pad: tuple[float, float, float] = GRASP_OFFSET
    twist: float = 0
    bend: float = 20
    pinch: float = PINCH
    reverse: bool = False
    lift_flex_deg: float = 0.0


DEFAULT_POSE = GraspPose()
REVERSE_POSE = GraspPose(reverse=True)
# Calibrated for the 52 mm tabletop balls. Prefer broad finger contact.
# The last two grasps use shallower contact and are fallbacks only.
FAR_POSES = (
    GraspPose((0.008, 0.008, 0.005), -12, 20, 33, lift_flex_deg=-105),
    GraspPose((0.008, 0.007, 0.003), -24, 8, 33, True, lift_flex_deg=-105),
    GraspPose((0.009, 0.007, 0.003), -26, 8, 33, True, lift_flex_deg=-105),
    GraspPose((0.008, 0.008, 0.003), -16, 14, 33, lift_flex_deg=-105),
    GraspPose((0.011, 0.006, 0.0015), -34, 6, 32.75, True, lift_flex_deg=-105),
)
# Shallow forward approaches keep the offset camera mount above the
# neighbouring ball. Use the existing two forward-facing ACT labels.
FORWARD_POSES = {
    1: GraspPose((0.005, 0.008, 0.0), -25, 6, 32.5, lift_flex_deg=-105),
    4: GraspPose((0.005, 0.008, 0.0), -34, 6, 32.5, lift_flex_deg=-105),
}
REACH_POSES = {
    1: GraspPose((0.005, 0.008, 0.005), -24, 12, 33.5, lift_flex_deg=-105),
    4: GraspPose((0.007, 0.008, 0.005), 22, 12, 33.5, lift_flex_deg=-105),
}
MIN_CLEARANCE_M = 0.001


def relative_neighbor(ball, other):
    """Reach, radial and lateral displacement in the shoulder frame, in metres."""
    dx, dy = np.asarray(ball)[:2] - PAN_ORIGIN
    reach = hypot(dx, dy)
    if reach < 1e-6:
        raise ValueError("Invalid visual target")
    ox, oy = np.asarray(other)[:2] - np.asarray(ball)[:2]
    return reach, (dx * ox + dy * oy) / reach, (dx * oy - dy * ox) / reach


def far_pair(relative, radius):
    reach, radial, lateral = relative
    return (
        reach >= 0.372
        and radial < -0.014
        and 0.012 < lateral < 0.070
        and hypot(radial, lateral) < 2 * radius + 0.034
    )


def open_reach(ball, other):
    """Use the shallow forward grasp only when the adjacent ball is well clear."""
    if other is None:
        return False
    reach, radial, lateral = relative_neighbor(ball, other)
    return reach >= 0.310 and hypot(radial, lateral) >= 0.086


def extended_reach(relative, radius):
    """Long reaches outside the narrow far-pair specialist's training domain."""
    return relative[0] >= 0.285 and not far_pair(relative, radius)


def locate_neighbor(rgb, target, camera, radius):
    return locate_ball(rgb, "blue_ball" if target == "red_ball" else "red_ball", camera, radius)


def locate_ball(rgb, target, camera, radius):
    """Intersect the axis of the sphere's apparent cone with the ball-centre plane."""
    import cv2
    import mujoco

    height, width = rgb.shape[:2]
    if camera.get("hflip"):
        rgb = rgb[:, ::-1]
    red, green, blue = rgb.astype(np.int16).transpose(2, 0, 1)
    if target == "red_ball":
        contrast = red - np.maximum(green, blue)
    elif target == "blue_ball":
        contrast = blue - np.maximum(red, green)
    else:
        raise ValueError(f"Unsupported tabletop target {target!r}")
    # Keep the dark rim on the unlit side of a ball. A single high
    # contrast threshold biases the centre towards the light.
    mask = (contrast > 18) | ((red + green + blue < 100) & (contrast > 2))
    contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    outline = max(contours, key=cv2.contourArea)
    if cv2.contourArea(outline) < 60:
        return None

    # Discard edges introduced by clipping at the image border. The unit
    # rays tangent to a sphere lie on a plane normal to its centre ray.
    x, y = outline[:, 0].T
    keep = (x > 0) & (x < width - 1) & (y > 0) & (y < height - 1)
    if keep.sum() < 20:
        return None
    focal = 0.5 * height / np.tan(np.deg2rad(camera["fovy"] / 2))
    rays = np.column_stack(
        (x[keep] + 0.5 - width / 2, height / 2 - y[keep] - 0.5, np.full(keep.sum(), -focal))
    )
    rays /= np.linalg.norm(rays, axis=1, keepdims=True)
    axis = np.linalg.svd(rays - rays.mean(axis=0), full_matrices=False)[2][-1]
    if axis[2] > 0:
        axis = -axis
    rotation = np.empty(9)
    mujoco.mju_quat2Mat(rotation, np.asarray(camera["quat"], dtype=float))
    direction = rotation.reshape(3, 3) @ axis
    origin = np.asarray(camera["pos"], dtype=float)
    if direction[2] >= -1e-6:
        return None
    distance = (radius - origin[2]) / direction[2]
    # Reject a badly occluded arc or colour patch of the wrong apparent size.
    apparent_radius = distance * np.median(np.linalg.norm(np.cross(rays, axis), axis=1))
    if abs(apparent_radius - radius) > 0.2 * radius:
        return None
    return origin + direction * distance


def neighbor_side(rgb, target, camera, radius, xy):
    """Choose a wrist orientation from the second colour's visual clearance."""
    return visual_side(xy, locate_neighbor(rgb, target, camera, radius), radius)


def visual_side(xy, point, radius):
    if point is None:
        return 0
    dx, dy = np.asarray(xy)[:2] - PAN_ORIGIN
    ox, oy = point[:2] - np.asarray(xy)[:2]
    return approach_side(dx, dy, ox, oy, radius)


def approach_side(dx, dy, ox, oy, radius):
    """Reverse only if the other ball is in the fixed finger's sweep.

    The offset wrist camera swings down on the reversed branch at long
    reach. Keep that branch away from the table and the radial corridor
    between the arm and target. Distances refer to the SO-101 in metres.
    """
    reach = hypot(dx, dy)
    lateral = (dx * oy - dy * ox) / reach if reach else 0.0
    if reach < 0.372 and lateral > radius + 0.015 and hypot(ox, oy) < 2 * radius + 0.024:
        return 1
    return -1


def _link(delta):
    """Link length and initial angle in the shoulder's forward/down plane."""
    return hypot(delta[0], delta[2]), atan2(-delta[2], delta[0])


def _waypoints(model, ball, offsets, pose):
    """Solve the SO-101 shoulder/elbow triangle for the desired tool orientation."""
    import mujoco

    data = mujoco.MjData(model)
    joints = ("shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll")
    ids = [model.joint(name).id for name in joints]
    ctrl = [model.actuator(name).id for name in joints]
    low, high = np.rad2deg(model.actuator_ctrlrange[ctrl].T)
    data.qpos[model.jnt_qposadr[ids]] = 0
    mujoco.mj_forward(model, data)
    base, shoulder, elbow, wrist = data.xanchor[ids[:4]]
    a, a0 = _link(elbow - shoulder)
    b, b0 = _link(wrist - elbow)

    # Put the narrower moving finger on the side of the neighbour. Both
    # roll branches preserve the pad offset.
    frame = data.body("gripper").xmat.reshape(3, 3)
    roll = atan2(frame[2, 1], frame[2, 0]) - pi / 2 + radians(pose.twist)
    if pose.reverse:
        roll += pi
    data.qpos[model.jnt_qposadr[ids[-1]]] = roll
    mujoco.mj_forward(model, data)
    pad = np.array(pose.pad)
    if pose.reverse:
        pad[1] *= -1
    tip = data.site("gripperframe").xpos + frame @ pad
    tool = tip - wrist
    dx, dy, _ = ball - base
    lateral = tip[1] - base[1]
    reach_sq = dx**2 + dy**2 - lateral**2
    if reach_sq <= 0:
        return None
    reach = sqrt(reach_sq)
    pan = atan2(lateral, reach) - atan2(dy, dx)
    lever = reach - (shoulder[0] - base[0])
    if lever <= 0:
        return None

    def solve(p):
        x = lever - tool[0] * cos(p) - tool[2] * sin(p)
        down = shoulder[2] - ball[2] - tool[0] * sin(p) + tool[2] * cos(p)
        cosine = (x * x + down * down - a * a - b * b) / (2 * a * b)
        # Leave elbow bend instead of operating at the extension singularity.
        if not -1 < cosine <= cos(radians(pose.bend)):
            return None
        angle = acos(cosine)
        lift = atan2(down, x) - atan2(b * sin(angle), a + b * cosine) - a0
        flex = angle - (b0 - a0)
        grasp = np.rad2deg([pan, lift, flex, p - lift - flex, roll])
        hover = grasp.copy()
        hover[1] -= degrees(0.09 / lever)
        if np.all(hover > low + 3) and np.all(grasp < high - 3):
            return hover - offsets[:5], grasp - offsets[:5]
        return None

    # Refine the upper feasible pitch. A two-degree grid alone can cause
    # a 20 degree elbow jump between neighbouring sub-millimetre targets.
    for pitch in range(90, 10, -2):
        lower = radians(pitch)
        result = solve(lower)
        if result is None:
            continue
        if pitch == 90:
            return result
        upper = radians(pitch + 2)
        for _ in range(10):
            middle = (lower + upper) / 2
            candidate = solve(middle)
            if candidate is None:
                upper = middle
            else:
                result, lower = candidate, middle
        return result
    return None


def plan_grasp(model, offsets, state, ball, fps, *, side=0, pose=None) -> Trajectory:
    if pose is None:
        pose = REVERSE_POSE if side > 0 else DEFAULT_POSE
    waypoints = _waypoints(model, ball, offsets, pose)
    if waypoints is None:
        return []
    hover, grasp = waypoints
    actions: Trajectory = []
    start = state.astype(float)

    def segment(phase, arm, gripper, ticks):
        nonlocal start
        end = np.append(arm, gripper)
        # Synchronized cosine ramps start and stop at zero velocity. The
        # specified tick counts are for the scene's nominal 30 Hz controller.
        n = max(1, ceil(ticks * fps / 30))
        for i in range(1, n + 1):
            command = start + (end - start) * (0.5 - 0.5 * cos(pi * i / n))
            actions.append((phase, command.astype(np.float32)))
        start = end

    approach = ceil(pi / 2 * np.max(np.abs(hover - start[:5])) / 3.0)
    segment("approach", hover, OPEN, approach)
    segment("descend", grasp, OPEN, 32)
    segment("close", grasp, pose.pinch, 24)
    segment("close", grasp, pose.pinch, 8)
    first_lift = len(actions)
    segment("lift", hover, pose.pinch, 32)
    if pose.lift_flex_deg:
        # The shallow pinch at full extension slips towards the tips during
        # a long static hold. After breaking table contact, turn the wrist
        # upwards and bring roll to neutral, keeping the same jaw command.
        start_turn = first_lift + ceil(7 * fps / 30)
        # Match the approach's 3 degree per nominal tick peak on long rolls.
        turn_ticks = max(60, ceil(pi / 2 * max(abs(hover[4]), abs(pose.lift_flex_deg)) / 3))
        n = ceil(turn_ticks * fps / 30)
        while len(actions) < start_turn + n:
            actions.append(("lift", start.copy()))
        for i in range(n):
            command = actions[start_turn + i][1]
            weight = 0.5 - 0.5 * cos(pi * (i + 1) / n)
            command[3] += pose.lift_flex_deg * weight
            command[4] *= 1 - weight
            actions[start_turn + i] = ("lift", command.astype(np.float32, copy=False))
    return actions


def _clearance(world, scratch, obstacles, jaws, trajectory):
    """Minimum sampled clearance. Only forward kinematics, no physics rollout."""
    import mujoco

    closest = 0.02
    for _, command in trajectory:
        scratch.qpos[world.qadr] = world.to_ctrl(command)
        mujoco.mj_fwdPosition(world.model, scratch)
        for obstacle in obstacles:
            for jaw in jaws:
                distance = mujoco.mj_geomDistance(world.model, scratch, jaw, obstacle, closest, None)
                closest = min(closest, distance)
                if closest < MIN_CLEARANCE_M:
                    return closest
    return closest


def plan_with_clearance(
    world,
    state,
    ball,
    other,
    target,
    fps,
    *,
    poses=FAR_POSES,
    open_space=False,
    forward_grasps=False,
    extended=False,
):
    """Choose a trajectory and pose ID, using only initial RGB-derived centres.

    Zero denotes the ordinary approach. A rejected plan has ID -1. The IDs are
    labels for offline learning and never supplied to a deployed policy.
    """
    import mujoco

    side = visual_side(ball, other, world.ball_radius)
    model = world.model
    if open_space and open_reach(ball, other):
        return plan_grasp(model, world.joint_offsets, state, ball, fps, pose=poses[0]), 0, None
    relative = relative_neighbor(ball, other) if other is not None else None
    use_reach = extended and relative is not None and extended_reach(relative, world.ball_radius)
    if relative is None or not (use_reach or far_pair(relative, world.ball_radius)):
        return plan_grasp(model, world.joint_offsets, state, ball, fps, side=side), 0, None

    # Use a new data object, never the environment's live positions or contacts.
    scratch = mujoco.MjData(model)
    neighbor = world.ball_bodies["blue_ball" if target == "red_ball" else "red_ball"]
    address = world._free_qadr(neighbor)
    if address is None:
        raise ValueError("The neighboring ball must have a free joint")
    scratch.qpos[address : address + 3] = other
    obstacles = (model.body_geomadr[neighbor], model.geom("table").id)
    fingers = {model.body(name).id for name in ("gripper", "moving_jaw_so101_v1", "camera_mount")}
    jaws = [g for g in range(model.ngeom) if model.geom_bodyid[g] in fingers and model.geom_contype[g]]
    if not jaws:
        raise ValueError("No collision geometry for gripper")
    best = ([], -1, None)
    if use_reach or forward_grasps:
        _, radial, lateral = relative
        angle = degrees(atan2(lateral, -radial))
        if use_reach:
            approaches = REACH_POSES
            prefer_first = hypot(radial, lateral) >= 0.086 or angle < -110 or 1 <= angle < 80
        else:
            approaches = FORWARD_POSES
            prefer_first = angle < 40
        candidates = [(i, approaches[i]) for i in ((1, 4) if prefer_first else (4, 1))]
    else:
        candidates = list(enumerate(poses, 1))
    for index, pose in candidates:
        # Maximize the gap among the three primary poses. Only try the
        # remaining shallow grasps, in order, if all three were blocked.
        if (use_reach or forward_grasps or index > 3) and best[0]:
            break
        trajectory = plan_grasp(model, world.joint_offsets, state, ball, fps, pose=pose)
        if not trajectory:
            continue
        gap = _clearance(world, scratch, obstacles, jaws, trajectory)
        if gap >= MIN_CLEARANCE_M and (best[2] is None or gap > best[2]):
            best = (trajectory, index, gap)
    return best
