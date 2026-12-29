#!/usr/bin/env python3
"""回放抓取轨迹：将仿真导出的JSON各阶段发送到真机FollowJointTrajectory执行。

常用接口: ros2 run ms6mt_robot_sdk send_real_grasp --ros-args -p file:=xx.json -p enable_motion:=true
"""

import json
import math
import os
import sys
import time

import rclpy
from ament_index_python.packages import get_package_share_directory
from rclpy.node import Node
from rclpy.action import ActionClient
from action_msgs.msg import GoalStatus
from action_msgs.srv import CancelGoal
from builtin_interfaces.msg import Duration
from control_msgs.action import FollowJointTrajectory
from control_msgs.msg import JointTolerance
from sensor_msgs.msg import JointState
from std_msgs.msg import Bool
from std_srvs.srv import SetBool
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

from .home_pose_utils import JOINT_NAMES, load_init_poseture


_GRASP_TO_REAL_DIR = os.path.join(
    get_package_share_directory('ms6mt_grasp_config'), 'to_real')

LEFT_ACTION = '/left_joint_trajectory_controller/follow_joint_trajectory'
RIGHT_ACTION = '/right_joint_trajectory_controller/follow_joint_trajectory'


def _build_arm_trajectory(
    arm_data: dict, endpoint_only: bool = False,
) -> JointTrajectory:
    """Rebuild a per-arm 6-joint trajectory from the recorded payload."""
    trajectory = JointTrajectory()
    trajectory.joint_names = list(arm_data['joint_names'])
    points = list(arm_data['points'])
    # Simulation trajectories commonly include their already-reached starting
    # state at t=0. FollowJointTrajectory requires every commanded point to be
    # strictly in the future, so omit that redundant sample during replay.
    if len(points) > 1 and float(points[0]['t']) == 0.0:
        points = points[1:]
    if endpoint_only and points:
        points = [points[-1]]
    for point in points:
        pt = JointTrajectoryPoint()
        pt.positions = list(point['positions'])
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
        tol.position = 0.01
        tol.velocity = 0.05
        goal.goal_tolerance.append(tol)
    goal.goal_time_tolerance = Duration(sec=30, nanosec=0)
    return goal


class SendRealGrasp(Node):
    """Return to init_poseture, then replay the recorded pre-contact approach."""

    def __init__(self):
        super().__init__('send_real_grasp')
        self.declare_parameter(
            'file',
            os.path.join(_GRASP_TO_REAL_DIR, 'ms6mt_grasp_trajectories.json'))
        self.declare_parameter('allowed_root', _GRASP_TO_REAL_DIR)
        self.declare_parameter('power_on', False)
        self.declare_parameter('power_off_after', True)
        self.declare_parameter('enable_motion', False)
        self.declare_parameter('timeout', 60.0)
        self.declare_parameter('dry_run', False)
        self.declare_parameter('home_timeout', 30.0)
        self.declare_parameter('skip_home', False)
        # Keep the declaration compatible with the Humble rclpy API shipped
        # on the robot host (it does not accept ``description=`` here).
        self.declare_parameter('home_source', 'init_poseture')
        self.declare_parameter('phase_names', ['approach'])
        self.declare_parameter('return_to_init_poseture', True)
        self.declare_parameter('endpoint_only', True)
        self.declare_parameter('checkpoint_replay', True)
        self.declare_parameter('checkpoint_duration_sec', 5.0)
        self.declare_parameter('server_wait_timeout', 90.0)
        self.declare_parameter('init_poseture_start_tolerance', 0.08)
        self.declare_parameter('joint_state_timeout', 5.0)
        self.declare_parameter('operator_confirmed_safe_home', False)
        self._file = str(self.get_parameter('file').value)
        self._allowed_root = os.path.realpath(os.path.expanduser(
            str(self.get_parameter('allowed_root').value)))
        self._home_timeout = float(self.get_parameter('home_timeout').value)
        self._skip_home = bool(self.get_parameter('skip_home').value)
        self._home_source = str(self.get_parameter('home_source').value).strip()
        self._phase_names = [
            str(name).strip() for name in self.get_parameter(
                'phase_names').value if str(name).strip()
        ]
        self._return_to_init_poseture = bool(self.get_parameter(
            'return_to_init_poseture').value)
        self._endpoint_only = bool(
            self.get_parameter('endpoint_only').value)
        self._checkpoint_replay = bool(
            self.get_parameter('checkpoint_replay').value)
        self._checkpoint_duration = float(self.get_parameter(
            'checkpoint_duration_sec').value)
        self._timeout = float(self.get_parameter('timeout').value)
        self._server_wait_timeout = float(
            self.get_parameter('server_wait_timeout').value)
        self._init_poseture_start_tolerance = float(
            self.get_parameter('init_poseture_start_tolerance').value)
        self._joint_state_timeout = float(
            self.get_parameter('joint_state_timeout').value)
        self._operator_confirmed_safe_home = bool(
            self.get_parameter('operator_confirmed_safe_home').value)
        # True only when the measured robot pose was verified against
        # init_poseture.  In that case sending the same home MoveJ again would
        # be a redundant command before the actual approach.
        self._init_poseture_start_verified = False
        self._dry_run = bool(self.get_parameter('dry_run').value)
        self._joint_positions = {}
        self._result_pub = self.create_publisher(
            Bool, '/grasp/real_replay_success', 10)
        self._joint_state_sub = self.create_subscription(
            JointState, '/joint_states', self._joint_state_callback, 10)
        self._left_client = ActionClient(
            self, FollowJointTrajectory, LEFT_ACTION)
        self._right_client = ActionClient(
            self, FollowJointTrajectory, RIGHT_ACTION)

    def _joint_state_callback(self, message: JointState) -> None:
        self._joint_positions.update({
            name: float(position)
            for name, position in zip(message.name, message.position)
            if math.isfinite(position)
        })

    def _verify_init_poseture_start(self, pose: dict) -> bool:
        """Require a measured init_poseture pose before any replay motion.

        A controller ``move_j`` is point-to-point and does not use MoveIt's
        collision scene.  Commanding it from an arbitrary post-stop posture to
        init_poseture would therefore bypass the simulation safety check.  The
        operator must first stage the physical robot at init_poseture through a
        verified safe recovery route; this replay then starts only from that
        same measured state.
        """
        if self._dry_run:
            return True
        if self._operator_confirmed_safe_home:
            self.get_logger().warn(
                'Operator confirmed both arms are clear for the explicit '
                'controller-side move to init_poseture; bypassing measured '
                'init start gate for this run only')
            return True
        if self._init_poseture_start_tolerance <= 0.0:
            self.get_logger().error('init_poseture_start_tolerance must be positive')
            return False
        required = [name for side in ('left', 'right') for name in JOINT_NAMES[side]]
        deadline = time.monotonic() + self._joint_state_timeout
        while time.monotonic() < deadline:
            if all(name in self._joint_positions for name in required):
                break
            rclpy.spin_once(self, timeout_sec=0.1)
        missing = [name for name in required if name not in self._joint_positions]
        if missing:
            self.get_logger().error(
                f'Cannot verify init_poseture: missing measured joints {missing}')
            return False
        errors = {}
        for side in ('left', 'right'):
            errors[side] = max(
                abs(self._joint_positions[name] - pose[name])
                for name in JOINT_NAMES[side])
        if any(error > self._init_poseture_start_tolerance for error in errors.values()):
            self.get_logger().error(
                'Refusing replay: measured pose is not init_poseture '
                f'(left max error={errors["left"]:.3f} rad, '
                f'right max error={errors["right"]:.3f} rad; '
                f'limit={self._init_poseture_start_tolerance:.3f} rad). '
                'Use a separately collision-checked recovery route first.')
            return False
        self.get_logger().info(
            'Measured dual-arm init_poseture start verified '
            f'(left={errors["left"]:.3f} rad, right={errors["right"]:.3f} rad)')
        self._init_poseture_start_verified = True
        return True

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

    def _move_to_pose(self, client, joint_names, positions, label) -> bool:
        """Move one arm to an absolute joint pose and wait for completion.

        Used for the sim2real hand-off: the real robot returns to the recorded
        home pose (the shared starting posture) before replaying any phase.
        """
        if self._dry_run:
            self.get_logger().info(f'[dry-run] would move to {label}')
            return True
        if not client.wait_for_server(timeout_sec=self._server_wait_timeout):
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
        if not future.done() or future.result() is None:
            self.get_logger().error(f'Failed to send {label} goal')
            return False
        handle = future.result()
        if not handle.accepted:
            self.get_logger().error(f'{label} goal rejected by controller')
            return False
        result = handle.get_result_async()
        deadline = time.time() + self._home_timeout + 10.0
        while time.time() < deadline and not result.done():
            rclpy.spin_until_future_complete(self, result, timeout_sec=0.1)
        ok = bool(result.done() and result.result()
                  and result.result().status == GoalStatus.STATUS_SUCCEEDED)
        if not ok:
            self._cancel_goal(handle)
        self.get_logger().info(f'Move to {label}: {"OK" if ok else "FAIL"}')
        return ok

    def _execute_phase_once(self, phase: dict) -> bool:
        """Send one phase to both arms concurrently and wait for both."""
        name = phase.get('name', 'phase')
        if self._dry_run:
            left = phase['left']
            right = phase['right']
            left_count = 1 if self._endpoint_only else len(left['points'])
            right_count = 1 if self._endpoint_only else len(right['points'])
            self.get_logger().info(
                f'[dry-run] would replay phase "{name}": '
                f'{left_count} left / {right_count} right controller pts')
            return True
        if not self._left_client.wait_for_server(
                timeout_sec=self._server_wait_timeout) \
                or not self._right_client.wait_for_server(
                    timeout_sec=self._server_wait_timeout):
            self.get_logger().error('Trajectory action server unavailable')
            return False
        left_future = self._left_client.send_goal_async(
            _build_goal(_build_arm_trajectory(
                phase['left'], endpoint_only=self._endpoint_only)))
        right_future = self._right_client.send_goal_async(
            _build_goal(_build_arm_trajectory(
                phase['right'], endpoint_only=self._endpoint_only)))
        rclpy.spin_until_future_complete(self, left_future, timeout_sec=5.0)
        rclpy.spin_until_future_complete(self, right_future, timeout_sec=5.0)
        if not left_future.done() or not right_future.done():
            self.get_logger().error(f'Failed to send phase "{name}" goals')
            # Cancel whichever side is already accepted to keep both arms in sync.
            for future in (left_future, right_future):
                if future.done() and future.result() is not None:
                    self._cancel_goal(future.result())
            return False
        left_handle = left_future.result()
        right_handle = right_future.result()
        if not left_handle.accepted or not right_handle.accepted:
            self.get_logger().error(f'Phase "{name}" goal rejected by controller')
            self._cancel_goal(left_handle)
            self._cancel_goal(right_handle)
            return False
        left_result = left_handle.get_result_async()
        right_result = right_handle.get_result_async()
        # Wait on a single shared deadline so the slowest arm bounds the total
        # phase time (not 2×timeout) and neither arm is left running longer
        # than necessary after the other finishes.
        deadline = time.time() + self._timeout
        while time.time() < deadline \
                and not (left_result.done() and right_result.done()):
            rclpy.spin_until_future_complete(self, left_result, timeout_sec=0.1)
            rclpy.spin_until_future_complete(self, right_result, timeout_sec=0.1)
            # Fail the coordinated phase immediately when either controller
            # reports a non-success result. Do not leave its peer moving until
            # the shared phase timeout expires.
            for result, peer in ((left_result, right_handle),
                                 (right_result, left_handle)):
                if (result.done() and result.result()
                        and result.result().status
                        != GoalStatus.STATUS_SUCCEEDED):
                    self._cancel_goal(peer)
                    break
            else:
                continue
            break
        left_ok = bool(left_result.done() and left_result.result()
                       and left_result.result().status == GoalStatus.STATUS_SUCCEEDED)
        right_ok = bool(right_result.done() and right_result.result()
                        and right_result.result().status == GoalStatus.STATUS_SUCCEEDED)
        # On timeout / failure, cancel any goal still running on the controller
        # so neither arm keeps moving after we exit.
        if not left_ok:
            self._cancel_goal(left_handle)
        if not right_ok:
            self._cancel_goal(right_handle)
        ok = left_ok and right_ok
        self.get_logger().info(
            f'Phase "{name}": left={"OK" if left_ok else "FAIL"}, '
            f'right={"OK" if right_ok else "FAIL"}')
        if not ok:
            self.get_logger().error(
                f'Phase "{name}" controller result: '
                f'left={self._result_summary(left_result)}, '
                f'right={self._result_summary(right_result)}')
        return ok

    @staticmethod
    def _result_summary(future) -> str:
        """Return the FollowJointTrajectory status and error text."""
        if not future.done() or future.result() is None:
            return 'no result (timeout or disconnected action server)'
        response = future.result()
        payload = getattr(response, 'result', None)
        if payload is None:
            return f'status={getattr(response, "status", "unknown")}'
        return (
            f'status={getattr(response, "status", "unknown")}, '
            f'error_code={getattr(payload, "error_code", "unknown")}, '
            f'error_string={getattr(payload, "error_string", "")!r}')

    def _execute_phase(self, phase: dict) -> bool:
        """Replay a phase without allowing either arm to run ahead.

        A MoveIt trajectory is a shared time-parameterized path.  Sending all
        points to two independent controller-side ``move_j`` loops loses that
        shared clock and allowed one arm to advance after the other stalled.
        For a multi-point replay, execute one bilateral checkpoint at a time:
        both arms must reach it before the next pair is sent.
        """
        if self._endpoint_only or not self._checkpoint_replay:
            return self._execute_phase_once(phase)
        if self._checkpoint_duration <= 0.0:
            self.get_logger().error('checkpoint_duration_sec must be positive')
            return False
        name = phase.get('name', 'phase')
        per_arm = {}
        for side in ('left', 'right'):
            points = list(phase[side]['points'])
            if len(points) > 1 and float(points[0]['t']) == 0.0:
                points = points[1:]
            per_arm[side] = points
        if len(per_arm['left']) != len(per_arm['right']):
            self.get_logger().error(
                f'Phase "{name}" has unequal left/right checkpoint counts')
            return False
        for index, (left_pt, right_pt) in enumerate(zip(
                per_arm['left'], per_arm['right']), start=1):
            checkpoint = {'name': f'{name}[{index}/{len(per_arm["left"])}]'}
            for side, point in (('left', left_pt), ('right', right_pt)):
                checkpoint[side] = {
                    'joint_names': phase[side]['joint_names'],
                    'points': [{
                        't': self._checkpoint_duration,
                        'positions': point['positions'],
                    }],
                }
            # (checkpoint re-arming removed: force mode is armed per phase
            # in run(), covering both endpoint and checkpoint branches)
            if not self._execute_phase_once(checkpoint):
                self.get_logger().error(
                    f'Phase "{name}" stopped at bilateral checkpoint {index}; '
                    'the next point will not be sent')
                return False
        return True

    @staticmethod
    def _validate_payload(payload: dict) -> tuple[bool, str]:
        """Reject stale/malformed data before any hardware service is called."""
        meta = payload.get('meta')
        if not isinstance(meta, dict) or meta.get('env') != 'sim':
            return False, 'trajectory must be exported by a successful sim run'
        phases = payload.get('phases')
        if not isinstance(phases, list) or not phases:
            return False, 'payload contains no phases'
        declared = meta.get('phases_recorded')
        actual = [phase.get('name') for phase in phases]
        if declared != actual:
            return False, 'phase list does not match meta.phases_recorded'
        for phase in phases:
            for side in ('left', 'right'):
                arm = phase.get(side)
                expected = JOINT_NAMES[side]
                if not isinstance(arm, dict) or arm.get('joint_names') != expected:
                    return False, f'{phase.get("name")}/{side} joint order is invalid'
                points = arm.get('points')
                if not isinstance(points, list) or not points:
                    return False, f'{phase.get("name")}/{side} has no points'
                previous_t = -1.0
                for point in points:
                    try:
                        stamp = float(point['t'])
                        positions = [float(v) for v in point['positions']]
                    except (KeyError, TypeError, ValueError):
                        return False, f'{phase.get("name")}/{side} point is malformed'
                    if (stamp < 0.0 or stamp <= previous_t
                            or len(positions) != 6
                            or not all(math.isfinite(v) for v in positions)):
                        return False, f'{phase.get("name")}/{side} point is invalid'
                    previous_t = stamp
                if previous_t <= 0.0:
                    return False, f'{phase.get("name")}/{side} has no future point'
        home = meta.get('home_pose')
        if not isinstance(home, dict):
            return False, 'meta.home_pose is missing'
        for side in ('left', 'right'):
            arm = home.get(side)
            try:
                positions = [float(v) for v in arm.get('positions', [])]
            except (AttributeError, TypeError, ValueError):
                positions = []
            if (not isinstance(arm, dict)
                    or arm.get('joint_names') != JOINT_NAMES[side]
                    or len(positions) != 6
                    or not all(math.isfinite(v) for v in positions)):
                return False, f'meta.home_pose.{side} is invalid'
        contract = meta.get('replay_contract')
        if isinstance(contract, dict) and contract.get('start_pose') == 'init_poseture':
            pose = load_init_poseture()
            first_phase = phases[0]
            for side in ('left', 'right'):
                first = first_phase[side]['points'][0]['positions']
                expected = [pose[name] for name in JOINT_NAMES[side]]
                if max(abs(a - b) for a, b in zip(first, expected)) > 0.01:
                    return False, (
                        f'{first_phase.get("name")}/{side} does not start at init_poseture')
        return True, ''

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

        valid, reason = self._validate_payload(payload)
        if not valid:
            self.get_logger().error(f'Unsafe trajectory payload: {reason}')
            return False
        phases = payload['phases']
        if self._phase_names:
            by_name = {str(phase.get('name')): phase for phase in phases}
            missing = [name for name in self._phase_names if name not in by_name]
            if missing:
                self.get_logger().error(
                    f'Requested replay phase(s) not present: {missing}')
                return False
            phases = [by_name[name] for name in self._phase_names]
        if self._return_to_init_poseture:
            required_return_phases = {
                'lower', 'ungrasp', 'return_to_init_poseture'}
            missing = sorted(required_return_phases - {
                str(phase.get('name')) for phase in phases})
            if missing:
                self.get_logger().error(
                    'Simulation export has no recorded return phases: '
                    f'{missing}. Re-run the simulation grasp first.')
                return False
        self.get_logger().info(
            f'Loaded {len(phases)} phase(s) from {self._file}: '
            f'{[p.get("name") for p in phases]}')

        home_source = 'skip' if self._skip_home else self._home_source
        pose = None
        if home_source == 'init_poseture':
            try:
                pose = load_init_poseture()
            except Exception as exc:
                self.get_logger().error(
                    f'Cannot load init_poseture hand-off pose: {exc}')
                self._publish_result(False)
                return False
            # This check must happen *before* enable_motion/power_on and
            # before constructing the controller-side home MoveJ.  It blocks
            # an unsafe direct PTP transition from an arbitrary recovered or
            # post-collision posture to init_poseture.
            if not self._verify_init_poseture_start(pose):
                self._publish_result(False)
                return False

        if self._dry_run:
            self.get_logger().info('Dry-run mode; no controller services called')
        else:
            if self.get_parameter('enable_motion').value:
                for side in ('left', 'right'):
                    if not self._set_service(f'/{side}/enable_motion', True):
                        return False
            if self.get_parameter('power_on').value:
                for side in ('left', 'right'):
                    if not self._set_service(f'/{side}/power_enable', True):
                        return False

        # Drive both arms together to the requested, explicit hand-off pose
        # before replay.  ``init_poseture`` is the operator-approved safe start
        # for a real scan/grasp; the old export-home option remains available
        # for historic trajectories whose first sample was intentionally
        # verified from another pose.
        skip_verified_init_home = (
            home_source == 'init_poseture' and self._init_poseture_start_verified)
        if home_source != 'skip' and not skip_verified_init_home:
            home_phase = {'name': home_source}
            if home_source == 'init_poseture':
                for side in ('left', 'right'):
                    home_phase[side] = {
                        'joint_names': list(JOINT_NAMES[side]),
                        'points': [{
                            't': self._home_timeout,
                            'positions': [pose[name] for name in JOINT_NAMES[side]],
                        }],
                    }
            elif home_source == 'exported_home':
                home = payload['meta']['home_pose']
                for side in ('left', 'right'):
                    home_phase[side] = {
                        'joint_names': home[side]['joint_names'],
                        'points': [{
                            't': self._home_timeout,
                            'positions': home[side]['positions'],
                        }],
                    }
            else:
                self.get_logger().error(
                    f'Unknown home_source "{home_source}"')
                self._publish_result(False)
                return False
            # Home is a single bilateral target and has its own long timeout;
            # do not turn it into a short trajectory checkpoint.
            if not self._execute_phase_once(home_phase):
                self._publish_result(False)
                return False
        elif skip_verified_init_home:
            self.get_logger().info(
                'Measured init_poseture start already verified; skipping '
                'redundant home MoveJ')

        for index, phase in enumerate(phases, start=1):
            name = phase.get('name', f'phase_{index}')
            self.get_logger().info(f'--- Phase {index}/{len(phases)}: {name} ---')
            # Pure position replay: no force mode.  The closing depth is
            # fixed by the exported trajectory itself (the sim export uses a
            # small controlled preload), so the real arms must reproduce the
            # recorded joint path exactly instead of modulating it with an
            # F/T impedance profile.
            if not self._execute_phase(phase):
                self._publish_result(False)
                return False

        self._publish_result(True)
        self.get_logger().info('Real grasp replay completed successfully')
        return True

    def _publish_result(self, success: bool):
        self._result_pub.publish(Bool(data=success))

    def destroy(self):
        self._left_client.destroy()
        self._right_client.destroy()
        super().destroy_node()

    def power_off(self) -> None:
        """Best-effort servo power-off before this replay process exits."""
        if self._dry_run or not bool(self.get_parameter('power_off_after').value):
            return
        for side in ('left', 'right'):
            if self._set_service(f'/{side}/power_enable', False):
                self.get_logger().info(f'{side} servo power turned off')


def main(args=None):
    rclpy.init(args=args)
    node = SendRealGrasp()
    try:
        success = node.run()
    except KeyboardInterrupt:
        node.get_logger().info('Interrupted by user')
        success = False
    except Exception as exc:
        node.get_logger().error(f'Unexpected failure: {exc}')
        success = False
    finally:
        node.power_off()
        node.destroy()
        if rclpy.ok():
            rclpy.shutdown()
    sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()
