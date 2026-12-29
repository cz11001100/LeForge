#!/usr/bin/env python3
"""归位工具：将真机单臂/双臂通过FollowJointTrajectory回到init_poseture预定姿态。

常用接口: ros2 run ms6mt_robot_sdk reset_to_home --ros-args -p side:=right
"""

import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.action import ActionClient
from action_msgs.msg import GoalStatus
from action_msgs.srv import CancelGoal
from builtin_interfaces.msg import Duration
from control_msgs.action import FollowJointTrajectory
from control_msgs.msg import JointTolerance
from sensor_msgs.msg import JointState
from std_srvs.srv import SetBool
from trajectory_msgs.msg import JointTrajectory, JointTrajectoryPoint

from .home_pose_utils import load_init_poseture

LEFT_ACTION = '/left_joint_trajectory_controller/follow_joint_trajectory'
RIGHT_ACTION = '/right_joint_trajectory_controller/follow_joint_trajectory'

SIDE_ACTIONS = {
    'left': LEFT_ACTION,
    'right': RIGHT_ACTION,
}


def _build_goal(joint_names, positions, duration_sec) -> FollowJointTrajectory.Goal:
    trajectory = JointTrajectory()
    trajectory.joint_names = list(joint_names)
    point = JointTrajectoryPoint()
    point.positions = list(positions)
    point.time_from_start = Duration(
        sec=int(duration_sec),
        nanosec=int((duration_sec - int(duration_sec)) * 1e9))
    trajectory.points.append(point)

    goal = FollowJointTrajectory.Goal()
    goal.trajectory = trajectory
    for name in joint_names:
        tol = JointTolerance()
        tol.name = name
        tol.position = 0.01
        tol.velocity = 0.05
        goal.goal_tolerance.append(tol)
    goal.goal_time_tolerance = Duration(sec=30, nanosec=0)
    return goal


class ResetToHome(Node):
    def __init__(self):
        super().__init__('reset_to_home')
        self.declare_parameter('side', 'right')
        self.declare_parameter('power_on', False)
        self.declare_parameter('power_off_after', True)
        self.declare_parameter('enable_motion', False)
        self.declare_parameter('dry_run', False)
        self.declare_parameter('home_timeout', 60.0)
        self.declare_parameter('timeout', 60.0)
        self.declare_parameter('show_current', True)

        self._side = str(self.get_parameter('side').value).lower()
        self._sides = ['left', 'right'] if self._side == 'both' else [self._side]
        self._power_off_after = bool(
            self.get_parameter('power_off_after').value)
        self._home_timeout = float(self.get_parameter('home_timeout').value)
        self._timeout = float(self.get_parameter('timeout').value)
        self._dry_run = bool(self.get_parameter('dry_run').value)
        self._show_current = bool(self.get_parameter('show_current').value)

        self._action_clients = {}
        for side, action_name in SIDE_ACTIONS.items():
            self._action_clients[side] = ActionClient(
                self, FollowJointTrajectory, action_name)

        # Latest joint state, used only to report the current pose.
        self._current = None
        self._joint_state_sub = self.create_subscription(
            JointState, '/joint_states', self._on_joint_states, 10)

    def _on_joint_states(self, msg):
        self._current = msg

    def _spin_for_joint_state(self, timeout_sec=5.0):
        deadline = time.time() + timeout_sec
        while self._current is None and time.time() < deadline:
            rclpy.spin_once(self, timeout_sec=0.1)

    def _set_service(self, name, value) -> bool:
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

    def _cancel_goal(self, handle):
        if handle is None or not handle.accepted:
            return
        cancel = handle.cancel_goal_async()
        rclpy.spin_until_future_complete(self, cancel, timeout_sec=5.0)
        if cancel.done() and cancel.result() and \
                cancel.result().return_code == CancelGoal.Response.ERROR_NONE:
            self.get_logger().info('Cancelled accepted goal')

    def _send_goal(self, side, joint_names, positions, label):
        """Submit the goal and return the accepted handle without waiting
        for motion completion; returns the 'dry-run' sentinel in dry-run
        mode and None on failure."""
        if self._dry_run:
            self.get_logger().info(
                f'[dry-run] would move {side} to {label}: '
                f'{list(zip(joint_names, positions))}')
            return 'dry-run'
        client = self._action_clients[side]
        if not client.wait_for_server(timeout_sec=10.0):
            self.get_logger().error(
                f'Trajectory action server unavailable for {label}')
            return None
        goal = _build_goal(joint_names, positions, self._home_timeout)
        future = client.send_goal_async(goal)
        rclpy.spin_until_future_complete(self, future, timeout_sec=5.0)
        if not future.done():
            self.get_logger().error(f'Failed to send {side} goal')
            return None
        handle = future.result()
        if not handle.accepted:
            self.get_logger().error(f'{label} goal rejected by controller')
            return None
        return handle

    def _wait_result(self, side, handle, label) -> bool:
        if isinstance(handle, str):
            return True
        result = handle.get_result_async()
        deadline = time.time() + self._home_timeout + 10.0
        while time.time() < deadline and not result.done():
            rclpy.spin_until_future_complete(self, result, timeout_sec=0.1)
        ok = bool(result.done() and result.result()
                  and result.result().status == GoalStatus.STATUS_SUCCEEDED)
        if not ok:
            self._cancel_goal(handle)
        self.get_logger().info(f'Move {side} to {label}: {"OK" if ok else "FAIL"}')
        return ok

    def _move_to_pose(self, side, joint_names, positions, label) -> bool:
        handle = self._send_goal(side, joint_names, positions, label)
        if handle is None:
            return False
        return self._wait_result(side, handle, label)

    def _power_off(self) -> None:
        """Best-effort servo power-off before the helper exits."""
        if self._dry_run or not self._power_off_after:
            return
        for side in self._sides:
            if self._set_service(f'/{side}/power_enable', False):
                self.get_logger().info(f'{side} servo power turned off')

    def _report_current(self, joint_names):
        if not self._show_current:
            return
        self._spin_for_joint_state()
        if self._current is None:
            self.get_logger().warn(
                'No /joint_states received; cannot report current pose')
            return
        current_map = dict(zip(self._current.name, self._current.position))
        for name in joint_names:
            val = current_map.get(name)
            if val is None:
                self.get_logger().info(f'  {name}: <not in /joint_states>')
            else:
                self.get_logger().info(f'  {name}: {val:.4f} rad  (current)')

    def run(self) -> bool:
        try:
            pose = load_init_poseture()
        except Exception as exc:
            self.get_logger().error(
                f'Cannot load init_poseture from posetrue.yaml: {exc}')
            return False
        if not pose:
            self.get_logger().error('init_poseture is empty in posetrue.yaml')
            return False

        sides = self._sides
        unknown = [s for s in sides if s not in SIDE_ACTIONS]
        if unknown:
            self.get_logger().error(f'Unknown side(s): {unknown}')
            return False

        # init_poseture covers both arms; pick the joints for the requested side.
        targets = {}
        for side in sides:
            prefix = side + '_'
            joints = [k for k in pose if k.startswith(prefix)]
            if not joints:
                self.get_logger().error(
                    f'No "{prefix}*" joints found in init_poseture')
                return False
            targets[side] = (joints, [pose[j] for j in joints])

        for side in sides:
            joints, positions = targets[side]
            self.get_logger().info(
                f'--- Reset {side} to init_poseture (预定姿势) ---')
            self.get_logger().info(
                f'  targets: {list(zip(joints, [round(p, 4) for p in positions]))} rad')
            self._report_current(joints)

        if not self._dry_run:
            if self.get_parameter('enable_motion').value:
                for side in sides:
                    if not self._set_service(f'/{side}/enable_motion', True):
                        return False
            if self.get_parameter('power_on').value:
                for side in sides:
                    if not self._set_service(f'/{side}/power_enable', True):
                        return False

        # Move all requested arms concurrently: submit every goal first so
        # both arms start together, then wait for the results.
        handles = {}
        for side in sides:
            joints, positions = targets[side]
            handles[side] = self._send_goal(side, joints, positions, 'init_poseture')
            if handles[side] is None:
                for handle in handles.values():
                    if not isinstance(handle, str) and handle is not None:
                        self._cancel_goal(handle)
                return False

        for side in sides:
            if not self._wait_result(side, handles[side], 'init_poseture'):
                return False

        self.get_logger().info('Reset to init_poseture (预定姿势) completed successfully')
        return True


def main(args=None):
    rclpy.init(args=args)
    node = ResetToHome()
    try:
        success = node.run()
    except KeyboardInterrupt:
        node.get_logger().info('Interrupted by user')
        success = False
    except Exception as exc:
        import traceback
        node.get_logger().error(
            f'Unexpected failure: {exc}\n{traceback.format_exc()}')
        success = False
    finally:
        node._power_off()
        node.destroy_node()
        rclpy.shutdown()
    sys.exit(0 if success else 1)


if __name__ == '__main__':
    main()
