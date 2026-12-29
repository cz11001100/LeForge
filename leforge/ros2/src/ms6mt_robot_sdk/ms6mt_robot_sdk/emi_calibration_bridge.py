#!/usr/bin/env python3
"""标定桥节点：保留旧ROS API，将FollowJointTrajectory动作转为真机move_j运动。"""

from __future__ import annotations

import math
import threading

import rclpy
from control_msgs.action import FollowJointTrajectory
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.node import Node
from sensor_msgs.msg import JointState
from std_srvs.srv import Empty

from ms6mt_robot_sdk.pallas_backend import PallasControllerSession, PallasRobot


class EmiCalibrationBridge(Node):
    """Read-only-by-default dual-arm calibration bridge."""

    def __init__(self):
        super().__init__('emi_calibration_bridge')
        self.declare_parameter('controller_ip', '')
        self.declare_parameter('controller_port', 2094)
        self.declare_parameter('left_robot_id', 1)
        self.declare_parameter('right_robot_id', 2)
        self.declare_parameter('enable_motion', False)
        # Legacy parameter, kept for launch compatibility; unused by move_j.
        self.declare_parameter('emi_period', 0.02)
        self.declare_parameter('movej_speed_percent', 5.0)
        self.declare_parameter('max_joint_velocity', 0.30)
        self.declare_parameter('joint_state_rate', 50.0)
        self.declare_parameter('sdk_python_path', '')
        self.declare_parameter('sdk_library_path', '')

        period = float(self.get_parameter('emi_period').value)
        if not 0.005 <= period <= 0.1:
            raise ValueError('emi_period must be within [0.005, 0.1] seconds')
        self._movej_speed = float(self.get_parameter('movej_speed_percent').value)
        if not 0.0 < self._movej_speed <= 100.0:
            raise ValueError('movej_speed_percent must be within (0, 100]')
        max_velocity = float(self.get_parameter('max_joint_velocity').value)
        if not 0.01 <= max_velocity <= 10.0:
            raise ValueError('max_joint_velocity must be within [0.01, 10.0] rad/s')
        controller_ip = str(self.get_parameter('controller_ip').value).strip()
        if not controller_ip:
            raise ValueError('controller_ip is required')

        self._period = period
        self._max_velocity = max_velocity
        self._motion_enabled = bool(self.get_parameter('enable_motion').value)
        self._lock = threading.RLock()
        self._active = {'left': False, 'right': False}
        self._goals = {'left': threading.Lock(), 'right': threading.Lock()}
        self._last = {'left': [0.0] * 6, 'right': [0.0] * 6}
        self._joint_names = {
            side: [f'{side}_J{i}_Joint' for i in range(1, 7)]
            for side in ('left', 'right')
        }

        sdk_python_path = str(self.get_parameter('sdk_python_path').value).strip()
        sdk_library_path = str(self.get_parameter('sdk_library_path').value).strip()
        self._session = PallasControllerSession(
            controller_ip,
            int(self.get_parameter('controller_port').value),
            [
                int(self.get_parameter('left_robot_id').value),
                int(self.get_parameter('right_robot_id').value),
            ],
            sdk_python_path or None,
            sdk_library_path or None,
            auto_power_on=False,
        )
        self._session.connect()
        self._robots = {
            'left': PallasRobot(
                self._session, int(self.get_parameter('left_robot_id').value)),
            'right': PallasRobot(
                self._session, int(self.get_parameter('right_robot_id').value)),
        }

        self._joint_pub = self.create_publisher(JointState, '/joint_states', 20)
        rate = float(self.get_parameter('joint_state_rate').value)
        self._state_timer = self.create_timer(1.0 / rate, self._publish_state)
        self._stop_service = self.create_service(
            Empty, '/calibration/emi_stop', self._stop_callback)
        self._servers = [
            ActionServer(
                self,
                FollowJointTrajectory,
                f'/{side}_joint_trajectory_controller/follow_joint_trajectory',
                execute_callback=lambda goal, arm=side: self._execute(goal, arm),
                goal_callback=lambda request, arm=side:
                self._goal_callback(request, arm),
                cancel_callback=lambda _goal: CancelResponse.ACCEPT,
            )
            for side in ('left', 'right')
        ]
        mode = 'ENABLED' if self._motion_enabled else 'READ-ONLY'
        self.get_logger().warn(
            f'EMI calibration bridge connected ({mode}); controller power is untouched')

    def _goal_callback(self, request, side):
        if not self._motion_enabled or self._goals[side].locked():
            return GoalResponse.REJECT
        try:
            self._validate(request.trajectory, side)
        except ValueError as exc:
            self.get_logger().error(f'Rejecting {side} trajectory: {exc}')
            return GoalResponse.REJECT
        return GoalResponse.ACCEPT

    def _validate(self, trajectory, side):
        if list(trajectory.joint_names) != self._joint_names[side]:
            raise ValueError(f'joint names must be {self._joint_names[side]}')
        previous_time = 0.0
        previous = list(self._last[side])
        for point in trajectory.points:
            if len(point.positions) != 6:
                raise ValueError('each point must contain six positions')
            positions = [float(value) for value in point.positions]
            if not all(math.isfinite(value) for value in positions):
                raise ValueError('trajectory contains a non-finite position')
            target_time = (point.time_from_start.sec +
                           point.time_from_start.nanosec * 1e-9)
            if target_time <= previous_time:
                raise ValueError('time_from_start must be strictly increasing')
            if any(abs(a - b) / (target_time - previous_time) > self._max_velocity
                   for a, b in zip(positions, previous)):
                raise ValueError(
                    f'max_joint_velocity={self._max_velocity:.3f} rad/s exceeded')
            previous_time, previous = target_time, positions
        if not trajectory.points:
            raise ValueError('trajectory is empty')

    def _publish_state(self):
        names, positions = [], []
        for side in ('left', 'right'):
            try:
                current = self._robots[side].get_joint_positions()[:6]
                self._last[side] = list(current)
            except Exception as exc:
                self.get_logger().error(f'Failed to read {side} joint state: {exc}')
                current = list(self._last[side])
            names.extend(self._joint_names[side])
            positions.extend(current)
        message = JointState()
        message.header.stamp = self.get_clock().now().to_msg()
        message.name = names
        message.position = positions
        self._joint_pub.publish(message)

    def _stop_arm(self, side):
        with self._lock:
            if self._active[side]:
                try:
                    self._robots[side].stop()
                finally:
                    self._active[side] = False

    def _stop_callback(self, _request, response):
        for side in ('left', 'right'):
            self._stop_arm(side)
        self.get_logger().warn('EMI stop requested for both arms')
        return response

    def _execute(self, goal_handle, side):
        result = FollowJointTrajectory.Result()
        if not self._goals[side].acquire(blocking=False):
            result.error_code = FollowJointTrajectory.Result.INVALID_GOAL
            result.error_string = 'another goal is active'
            goal_handle.abort()
            return result
        try:
            trajectory = goal_handle.request.trajectory
            self._validate(trajectory, side)
            if not self._motion_enabled:
                raise RuntimeError('enable_motion is false')
            start = list(self._last[side])
            self._active[side] = True
            previous_time = 0.0
            for point in trajectory.points:
                if goal_handle.is_cancel_requested:
                    self._stop_arm(side)
                    goal_handle.canceled()
                    return result
                target = [float(value) for value in point.positions]
                target_time = (point.time_from_start.sec +
                               point.time_from_start.nanosec * 1e-9)
                timeout_ms = int(max(30.0, target_time * 10.0) * 1000)
                self._robots[side].move_joints(
                    target, speed_percent=self._movej_speed,
                    timeout_ms=timeout_ms)
                self._last[side] = list(target)
                previous_time = target_time
            self._stop_arm(side)
            goal_handle.succeed()
            return result
        except Exception as exc:
            self.get_logger().error(f'{side} trajectory aborted: {exc}')
            self._stop_arm(side)
            result.error_code = FollowJointTrajectory.Result.INVALID_GOAL
            result.error_string = str(exc)
            goal_handle.abort()
            return result
        finally:
            self._goals[side].release()

    def destroy_node(self):
        for side in ('left', 'right'):
            self._stop_arm(side)
        try:
            self._session.disconnect(power_off=False)
        except Exception as exc:
            self.get_logger().error(f'Pallas disconnect failed: {exc}')
        return super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = EmiCalibrationBridge()
        rclpy.spin(node)
    except KeyboardInterrupt:
        pass
    finally:
        if node is not None:
            node.destroy_node()
        rclpy.shutdown()


if __name__ == '__main__':
    main()
