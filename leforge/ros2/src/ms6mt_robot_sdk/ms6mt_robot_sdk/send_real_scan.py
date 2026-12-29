#!/usr/bin/env python3
"""回放扫描轨迹：真机右臂按JSON路点逐点move_j并触发采集/保存服务。

常用接口: ros2 run ms6mt_robot_sdk send_real_scan --ros-args -p file:=xx.json -p enable_motion:=true
"""

import json
import math
import os
import sys
import tempfile
import time

import rclpy
import yaml
from ament_index_python.packages import get_package_share_directory
from rclpy.node import Node
from rclpy.action import ActionClient
from action_msgs.msg import GoalStatus
from action_msgs.srv import CancelGoal
from builtin_interfaces.msg import Duration
from control_msgs.action import FollowJointTrajectory
from control_msgs.msg import JointTolerance
from std_msgs.msg import Bool
from std_srvs.srv import SetBool, Trigger
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

from .home_pose_utils import named_pose_for, init_pose_for


def _shared_to_real_dir() -> str:
    """Resolve the installed package share directory of ms6mt_camera."""
    return get_package_share_directory('ms6mt_camera')


_SCAN_TO_REAL_DIR = os.path.join(_shared_to_real_dir(), 'to_real')

RIGHT_ACTION = '/right_joint_trajectory_controller/follow_joint_trajectory'
LEFT_ACTION = '/left_joint_trajectory_controller/follow_joint_trajectory'
RIGHT_JOINTS = [f'right_J{i}_Joint' for i in range(1, 7)]
LEFT_JOINTS = [f'left_J{i}_Joint' for i in range(1, 7)]
# Keep the conservative +/-180 degree replay envelope for J1..J5.  J6 is the
# optical-roll axis and the deployed robot/URDF explicitly permits almost one
# full turn in either direction; expanded scans may cross -180 continuously.
RIGHT_ABS_LIMITS = [3.14, 3.14, 3.14, 3.14, 3.14, 6.28]


def _build_arm_trajectory(arm_data: dict) -> JointTrajectory:
    """Build one controller-planned endpoint move from a scan phase.

    The simulator may export intermediate samples for visualisation and
    timing.  Sending all of them to Pallas as separate ``move_j`` macros can
    overrun the controller.  Each scan phase was qualified for its final
    target, so real replay sends exactly that endpoint and lets the controller
    plan the point-to-point motion internally.
    """
    trajectory = JointTrajectory()
    trajectory.joint_names = list(arm_data['joint_names'])
    point = arm_data['points'][-1]
    pt = JointTrajectoryPoint()
    # JSON permits integral spellings such as 0/-0, while rclpy's
    # sequence<double> setter requires every Python element to be float.
    pt.positions = [float(value) for value in point['positions']]
    t = float(point['t'])
    pt.time_from_start = Duration(
        sec=int(t), nanosec=int((t - int(t)) * 1e9))
    trajectory.points.append(pt)
    return trajectory


def _build_goal(trajectory: JointTrajectory) -> FollowJointTrajectory.Goal:
    goal = FollowJointTrajectory.Goal()
    goal.trajectory = trajectory
    for name in trajectory.joint_names:
        tol = JointTolerance()
        tol.name = name
        tol.position = 0.05
        tol.velocity = 0.1
        goal.goal_tolerance.append(tol)
    goal.goal_time_tolerance = Duration(sec=30, nanosec=0)
    return goal


class SendRealScan(Node):
    """Replay a recorded scan trajectory onto the real robot's right arm."""

    def __init__(self):
        super().__init__('send_real_scan')
        self.declare_parameter(
            'file',
            os.path.join(_SCAN_TO_REAL_DIR, 'ms6mt_scan_trajectories.json'))
        self.declare_parameter('allowed_root', _SCAN_TO_REAL_DIR)
        self.declare_parameter('power_on', False)
        self.declare_parameter('enable_motion', False)
        self.declare_parameter('timeout', 60.0)
        self.declare_parameter('dry_run', False)
        self.declare_parameter('capture_scan', True)
        # One second is enough for the D435 frame to settle after a stopped
        # MoveJ while avoiding an unnecessary two-second wait at every pose.
        self.declare_parameter('capture_delay', 1.0)
        self.declare_parameter('capture_retries', 2)
        self.declare_parameter('capture_retry_delay', 1.0)
        self.declare_parameter('save_scan', True)
        self.declare_parameter('reset_scan', True)
        self.declare_parameter('home_timeout', 30.0)
        self.declare_parameter('skip_home', False)
        self.declare_parameter('return_home', True)
        self.declare_parameter('max_phases', 0)
        self.declare_parameter('resample_pose_count', 0)
        self.declare_parameter('pose_output_file', '')
        self.declare_parameter('home_pose_source', 'trajectory')
        # A scan starts and finishes at scan_start. The left arm is static
        # during the right-arm scan phases, but it still needs power/motion
        # enabled so it can move to the shared start/end posture.
        self.declare_parameter('return_pose_source', 'trajectory')
        self.declare_parameter('return_via_scan_path', False)
        self.declare_parameter('max_joint_step', 0.8)
        self._file = str(self.get_parameter('file').value)
        self._allowed_root = os.path.realpath(os.path.expanduser(
            str(self.get_parameter('allowed_root').value)))
        self._home_timeout = float(self.get_parameter('home_timeout').value)
        self._skip_home = bool(self.get_parameter('skip_home').value)
        self._return_home = bool(self.get_parameter('return_home').value)
        self._max_phases = int(self.get_parameter('max_phases').value)
        self._resample_pose_count = int(
            self.get_parameter('resample_pose_count').value)
        self._pose_output_file = str(
            self.get_parameter('pose_output_file').value)
        self._home_pose_source = str(
            self.get_parameter('home_pose_source').value)
        self._return_pose_source = str(
            self.get_parameter('return_pose_source').value)
        self._return_via_scan_path = bool(
            self.get_parameter('return_via_scan_path').value)
        self._max_joint_step = float(
            self.get_parameter('max_joint_step').value)
        self._timeout = float(self.get_parameter('timeout').value)
        self._dry_run = bool(self.get_parameter('dry_run').value)
        self._capture_scan = bool(self.get_parameter('capture_scan').value)
        self._capture_delay = float(self.get_parameter('capture_delay').value)
        self._capture_retries = int(
            self.get_parameter('capture_retries').value)
        self._capture_retry_delay = float(
            self.get_parameter('capture_retry_delay').value)
        if self._capture_retries < 0 or self._capture_retry_delay < 0.0:
            raise ValueError(
                'capture_retries and capture_retry_delay must be non-negative')
        self._save_scan = bool(self.get_parameter('save_scan').value)
        self._reset_scan = bool(self.get_parameter('reset_scan').value)
        self._result_pub = self.create_publisher(
            Bool, '/scan/real_replay_success', 10)
        self._right_client = ActionClient(
            self, FollowJointTrajectory, RIGHT_ACTION)
        self._left_client = ActionClient(
            self, FollowJointTrajectory, LEFT_ACTION)
        self._capture_client = self.create_client(
            Trigger, '/capture_scan_checked')
        self._save_client = self.create_client(Trigger, '/save_scan_checked')
        self._reset_client = self.create_client(Trigger, '/reset_scan_checked')

    def _move_left_to_scan_start(self) -> bool:
        """Place the static left arm at the shared scan-start posture."""
        try:
            names, positions = named_pose_for('scan_start', 'left')
        except (KeyError, OSError, TypeError, ValueError) as exc:
            self.get_logger().error(f'Cannot resolve left scan_start pose: {exc}')
            return False
        return self._move_to_pose(
            self._left_client, names, positions, 'left scan_start')

    def _set_service(self, name: str, value: bool) -> bool:
        if self._dry_run:
            self.get_logger().info(f'[dry-run] would call {name}={value}')
            return True
        client = self.create_client(SetBool, name)
        if not client.wait_for_service(timeout_sec=5.0):
            self.get_logger().error(f'Service {name} unavailable')
            self.destroy_client(client)
            return False
        request = SetBool.Request()
        request.data = value
        future = client.call_async(request)
        rclpy.spin_until_future_complete(self, future, timeout_sec=5.0)
        ok = bool(future.done() and future.result() and future.result().success)
        if not ok:
            message = (future.result().message if future.done()
                       and future.result() else 'no response')
            self.get_logger().error(f'{name}={value} failed: {message}')
        self.destroy_client(client)
        return ok

    def _cancel_goal(self, handle) -> None:
        """Cancel an accepted goal on the controller so the arm stops moving."""
        if handle is None or not handle.accepted:
            return
        cancel = handle.cancel_goal_async()
        rclpy.spin_until_future_complete(self, cancel, timeout_sec=5.0)
        if cancel.done() and cancel.result() and \
                cancel.result().return_code == CancelGoal.Response.ERROR_NONE:
            self.get_logger().info('Cancelled accepted goal')

    def _call_checked(self, client, name: str) -> bool:
        """Call a checked scanner service and require success=True."""
        if self._dry_run:
            self.get_logger().info(f'[dry-run] would call {name}')
            return True
        if not client.wait_for_service(timeout_sec=5.0):
            self.get_logger().error(f'Service {name} unavailable')
            return False
        future = client.call_async(Trigger.Request())
        rclpy.spin_until_future_complete(self, future, timeout_sec=15.0)
        result = future.result() if future.done() else None
        ok = bool(result and result.success)
        if not ok:
            detail = result.message if result else 'no response'
            self.get_logger().error(f'{name} failed: {detail}')
        else:
            self.get_logger().info(f'{name} OK: {result.message}')
        return ok

    def _execute_phase(self, phase: dict) -> bool:
        """Send one right-arm waypoint move, then capture a scan frame."""
        name = phase.get('name', 'phase')
        right = phase['right']
        if self._dry_run:
            self.get_logger().info(
                f'[dry-run] would replay phase "{name}": '
                'one right endpoint')
            return True
        if not self._right_client.wait_for_server(timeout_sec=10.0):
            self.get_logger().error('Trajectory action server unavailable')
            return False
        future = self._right_client.send_goal_async(
            _build_goal(_build_arm_trajectory(right)))
        rclpy.spin_until_future_complete(self, future, timeout_sec=5.0)
        if not future.done():
            self.get_logger().error(f'Failed to send phase "{name}" goal')
            return False
        handle = future.result()
        if not handle.accepted:
            self.get_logger().error(f'Phase "{name}" goal rejected by controller')
            return False
        result = handle.get_result_async()
        deadline = time.time() + self._timeout
        while time.time() < deadline and not result.done():
            rclpy.spin_until_future_complete(self, result, timeout_sec=0.1)
        ok = bool(result.done() and result.result()
                  and result.result().status == GoalStatus.STATUS_SUCCEEDED)
        if not ok:
            self._cancel_goal(handle)
            self.get_logger().error(f'Phase "{name}": right=FAIL')
            return False
        self.get_logger().info(f'Phase "{name}": right=OK')
        # After reaching the waypoint, capture a scan frame (matching the sim).
        if self._capture_scan:
            time.sleep(self._capture_delay)
            for attempt in range(self._capture_retries + 1):
                if self._call_checked(
                        self._capture_client, '/capture_scan_checked'):
                    break
                if attempt >= self._capture_retries:
                    return False
                self.get_logger().warn(
                    'Capture unavailable at the stationary waypoint; '
                    f'retrying in {self._capture_retry_delay:.1f}s '
                    f'({attempt + 1}/{self._capture_retries})')
                time.sleep(self._capture_retry_delay)
        return True

    def _move_to_pose(self, client, joint_names, positions, label) -> bool:
        """Move to an absolute joint pose and wait for completion.

        Used for the sim2real hand-off: the real robot returns to the recorded
        home pose (the shared starting posture) before replaying any phase.
        """
        if self._dry_run:
            self.get_logger().info(f'[dry-run] would move to {label}')
            return True
        if not client.wait_for_server(timeout_sec=10.0):
            self.get_logger().error(
                f'Trajectory action server unavailable for {label}')
            return False
        trajectory = JointTrajectory()
        trajectory.joint_names = list(joint_names)
        point = JointTrajectoryPoint()
        point.positions = list(positions)
        point.time_from_start = Duration(
            sec=int(self._home_timeout),
            nanosec=int((self._home_timeout - int(self._home_timeout)) * 1e9))
        trajectory.points.append(point)
        future = client.send_goal_async(_build_goal(trajectory))
        rclpy.spin_until_future_complete(self, future, timeout_sec=5.0)
        if not future.done():
            self.get_logger().error(f'Failed to send {label} goal')
            return False
        handle = future.result()
        if not handle.accepted:
            self.get_logger().error(f'{label} goal rejected by controller')
            return False
        result = handle.get_result_async()
        # Pallas move_j may legitimately take longer than the trajectory's
        # nominal home duration when traversing a large J6 range.  Reuse the
        # normal action timeout as result grace instead of declaring failure
        # just as the measured joints reach home.
        deadline = time.time() + self._home_timeout + self._timeout
        while time.time() < deadline and not result.done():
            rclpy.spin_until_future_complete(self, result, timeout_sec=0.1)
        ok = bool(result.done() and result.result()
                  and result.result().status == GoalStatus.STATUS_SUCCEEDED)
        if not ok:
            self._cancel_goal(handle)
        self.get_logger().info(f'Move to {label}: {"OK" if ok else "FAIL"}')
        return ok

    def _validated_home_pose(self, payload: dict):
        """Resolve and validate the hand-off pose used by the exported path."""
        if self._home_pose_source == 'init_poseture':
            names, positions = init_pose_for('right')
            label = 'init_poseture (explicit override)'
        elif self._home_pose_source == 'trajectory':
            right = (payload.get('meta', {}).get('home_pose', {})
                     .get('right'))
            if not isinstance(right, dict):
                raise ValueError(
                    'Trajectory has no meta.home_pose.right; regenerate it or '
                    'set home_pose_source:=init_poseture explicitly')
            names = list(right.get('joint_names', []))
            positions = list(right.get('positions', []))
            label = 'trajectory home_pose'
        else:
            raise ValueError(
                'home_pose_source must be "trajectory" or "init_poseture"')

        if names != RIGHT_JOINTS:
            raise ValueError(
                f'Unsafe home joint ordering: expected {RIGHT_JOINTS}, got {names}')
        if len(positions) != 6 or not all(
                isinstance(value, (int, float)) and math.isfinite(value)
                for value in positions):
            raise ValueError('Home pose must contain six finite joint positions')
        if any(abs(float(value)) > limit
               for value, limit in zip(positions, RIGHT_ABS_LIMITS)):
            raise ValueError(
                f'Home pose exceeds configured joint limits: {positions}')
        return names, [float(value) for value in positions], label

    def _validated_return_pose(self):
        """Resolve the safe final pose without altering the scan hand-off."""
        if self._return_pose_source != 'init_poseture':
            raise ValueError(
                'return_pose_source must be "init_poseture" for real scan replay')
        names, positions = init_pose_for('right')
        if names != RIGHT_JOINTS:
            raise ValueError(
                f'Unsafe init_poseture return joint ordering: expected {RIGHT_JOINTS}, '
                f'got {names}')
        if len(positions) != 6 or not all(
                isinstance(value, (int, float)) and math.isfinite(value)
                for value in positions):
            raise ValueError('Init pose return pose must contain six finite joints')
        if any(abs(float(value)) > limit
               for value, limit in zip(positions, RIGHT_ABS_LIMITS)):
            raise ValueError(
                f'Init pose return pose exceeds configured joint limits: {positions}')
        return names, [float(value) for value in positions], 'init_poseture'

    def _return_to_scan_start(self, home_pose) -> bool:
        """Return directly to scan_start; never retrace the scan orbit."""
        if home_pose is None:
            return False
        try:
            left_names, left_positions = named_pose_for('scan_start', 'left')
        except (KeyError, OSError, TypeError, ValueError) as exc:
            self.get_logger().error(
                f'Cannot resolve left scan_start return pose: {exc}')
            return False
        if not self._move_to_pose(
                self._left_client, left_names, left_positions,
                'left scan_start (return)'):
            return False
        names, positions, label = home_pose
        return self._move_to_pose(
            self._right_client, names, positions, f'{label} (return)')

    def _validate_phases(self, phases: list, start_positions=None) -> None:
        """Reject malformed or discontinuous trajectories before enabling motion."""
        previous = start_positions
        for phase_index, phase in enumerate(phases, start=1):
            if not isinstance(phase, dict) or not isinstance(
                    phase.get('right'), dict):
                raise ValueError(f'Phase {phase_index} has no right-arm payload')
            arm = phase['right']
            names = list(arm.get('joint_names', []))
            if names != RIGHT_JOINTS:
                raise ValueError(
                    f'Phase {phase_index} joint ordering is unsafe: {names}')
            points = arm.get('points')
            if not isinstance(points, list) or not points:
                raise ValueError(f'Phase {phase_index} contains no points')
            previous_time = 0.0
            for point_index, point in enumerate(points, start=1):
                positions = point.get('positions', [])
                if len(positions) != 6 or not all(
                        isinstance(value, (int, float)) and math.isfinite(value)
                        for value in positions):
                    raise ValueError(
                        f'Phase {phase_index} point {point_index} must have '
                        'six finite positions')
                positions = [float(value) for value in positions]
                if any(abs(value) > limit
                       for value, limit in zip(positions, RIGHT_ABS_LIMITS)):
                    raise ValueError(
                        f'Phase {phase_index} point {point_index} exceeds '
                        f'configured joint limits: {positions}')
                timestamp = float(point.get('t', 0.0))
                if not math.isfinite(timestamp) or timestamp <= previous_time:
                    raise ValueError(
                        f'Phase {phase_index} timestamps must be finite and '
                        'strictly increasing')
                if previous is not None:
                    step = max(abs(a - b) for a, b in zip(positions, previous))
                    if step > self._max_joint_step:
                        raise ValueError(
                            f'Phase {phase_index} point {point_index} joint '
                            f'step {step:.3f} rad exceeds '
                            f'max_joint_step={self._max_joint_step:.3f}')
                previous = positions
                previous_time = timestamp

    def _resample_phases(self, phases: list, target_count: int) -> list:
        """Densify the already validated joint path without changing its route."""
        samples = []
        for phase in phases:
            for point in phase['right']['points']:
                samples.append([float(value) for value in point['positions']])
        if target_count < len(samples):
            raise ValueError(
                f'resample_pose_count={target_count} is smaller than the '
                f'{len(samples)} validated controller points')
        if len(samples) < 2:
            raise ValueError('At least two controller points are required')

        # Insert midpoints into the largest existing joint-space segments.
        # Each new pose therefore lies on a segment that the real controller
        # already traversed during the validated scan; no failed IK waypoint
        # or new Cartesian route is introduced.
        while len(samples) < target_count:
            segment = max(
                range(len(samples) - 1),
                key=lambda i: max(abs(a - b)
                                  for a, b in zip(samples[i], samples[i + 1])))
            midpoint = [(a + b) * 0.5
                        for a, b in zip(samples[segment], samples[segment + 1])]
            samples.insert(segment + 1, midpoint)

        result = []
        for index, positions in enumerate(samples, start=1):
            result.append({
                'name': f'calibration_pose_{index:02d}',
                'right': {
                    'joint_names': list(RIGHT_JOINTS),
                    'points': [{'t': 2.0, 'positions': positions}],
                },
            })
        return result

    def _write_pose_file(self, phases: list) -> bool:
        """Atomically save the stationary capture poses for later calibration."""
        if not self._pose_output_file:
            return True
        poses = []
        for index, phase in enumerate(phases, start=1):
            positions = [float(value) for value in
                         phase['right']['points'][-1]['positions']]
            poses.append({
                'index': index,
                'name': phase.get('name', f'pose_{index:02d}'),
                'joints_rad': [round(value, 9) for value in positions],
                'joints_deg': [round(math.degrees(value), 6)
                               for value in positions],
            })
        payload = {
            'schema_version': 1,
            'description': 'Real-robot validated D435 calibration capture poses',
            'source_trajectory': self._file,
            'joint_names': list(RIGHT_JOINTS),
            'pose_count': len(poses),
            'poses': poses,
        }
        try:
            destination = os.path.abspath(self._pose_output_file)
            os.makedirs(os.path.dirname(destination), exist_ok=True)
            fd, temporary = tempfile.mkstemp(
                prefix='.calibration_poses_', suffix='.yaml',
                dir=os.path.dirname(destination))
            with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                yaml.safe_dump(payload, handle, sort_keys=False,
                               allow_unicode=True)
            os.replace(temporary, destination)
        except Exception as exc:
            self.get_logger().error(f'Failed to save pose file: {exc}')
            return False
        self.get_logger().info(
            f'Saved {len(poses)} calibration poses to {destination}')
        return True

    def run(self) -> bool:
        source = os.path.realpath(os.path.expanduser(self._file))
        if os.path.commonpath((source, self._allowed_root)) != self._allowed_root:
            self.get_logger().error(
                f'Trajectory must come from {self._allowed_root}; got {source}')
            return False
        self._file = source
        try:
            with open(self._file, 'r', encoding='utf-8') as handle:
                payload = json.load(handle)
        except Exception as exc:
            self.get_logger().error(f'Cannot read {self._file}: {exc}')
            return False

        phases = payload.get('phases', [])
        if not phases:
            self.get_logger().error('Payload contains no phases')
            return False
        if self._max_phases < 0:
            self.get_logger().error('max_phases must be >= 0')
            return False
        if self._max_phases:
            phases = phases[:self._max_phases]
        home_pose = None
        return_pose = None
        try:
            if not self._skip_home:
                home_pose = self._validated_home_pose(payload)
            if self._return_home:
                return_pose = home_pose
            self._validate_phases(
                phases, home_pose[1] if home_pose is not None else None)
            if self._resample_pose_count:
                phases = self._resample_phases(
                    phases, self._resample_pose_count)
                self._validate_phases(
                    phases, home_pose[1] if home_pose is not None else None)
        except Exception as exc:
            self.get_logger().error(f'Unsafe trajectory payload: {exc}')
            return False
        self.get_logger().info(
            f'Loaded {len(phases)} phase(s) from {self._file}: '
            f'{[p.get("name") for p in phases]}')

        if self._dry_run:
            self.get_logger().info('Dry-run mode; no controller services called')
        else:
            if self.get_parameter('power_on').value:
                for side in ('left', 'right'):
                    if not self._set_service(f'/{side}/power_enable', True):
                        return False
            if self.get_parameter('enable_motion').value:
                for side in ('left', 'right'):
                    if not self._set_service(f'/{side}/enable_motion', True):
                        return False
            if self._reset_scan:
                if not self._call_checked(
                        self._reset_client, '/reset_scan_checked'):
                    return False

        # Sim2real hand-off: start from the pose against which the exported
        # waypoint path was actually planned. An init_poseture reset is
        # available only as an explicit override; silently substituting it
        # changes the first unvalidated motion segment.
        if not self._skip_home:
            if not self._move_left_to_scan_start():
                self._publish_result(False)
                return False
            names, positions, label = home_pose
            if not self._move_to_pose(
                    self._right_client, names, positions, label):
                self._publish_result(False)
                return False

        for index, phase in enumerate(phases, start=1):
            name = phase.get('name', f'phase_{index}')
            self.get_logger().info(f'--- Phase {index}/{len(phases)}: {name} ---')
            if not self._execute_phase(phase):
                self._publish_result(False)
                return False

        if self._save_scan:
            if not self._call_checked(
                    self._save_client, '/save_scan_checked'):
                self._publish_result(False)
                return False

        if not self._write_pose_file(phases):
            self._publish_result(False)
            return False

        if return_pose is not None:
            if not self._return_to_scan_start(return_pose):
                self._publish_result(False)
                return False

        self._publish_result(True)
        self.get_logger().info('Real scan replay completed successfully')
        return True

    def _publish_result(self, success: bool):
        self._result_pub.publish(Bool(data=success))

    def destroy(self):
        self._right_client.destroy()
        self._left_client.destroy()
        super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = SendRealScan()
    try:
        success = node.run()
    except KeyboardInterrupt:
        node.get_logger().info('Interrupted by user')
        success = False
    except Exception as exc:
        node.get_logger().error(f'Unexpected failure: {exc}')
        success = False
    finally:
        node.destroy()
        rclpy.shutdown()
    sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()
