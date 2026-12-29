#!/usr/bin/env python3
"""真机双臂驱动节点：PallasSDK后端，提供FollowJointTrajectory动作接口，默认只读。"""

from __future__ import annotations

import math
import json
import threading
import time
from dataclasses import dataclass
from typing import Optional

import rclpy
from control_msgs.action import FollowJointTrajectory
from diagnostic_msgs.msg import DiagnosticArray, DiagnosticStatus, KeyValue
from geometry_msgs.msg import PoseStamped, WrenchStamped
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.parameter import Parameter
from sensor_msgs.msg import JointState
from std_msgs.msg import Float64MultiArray, String, UInt16MultiArray
from std_srvs.srv import SetBool, Trigger

from ms6mt_robot_sdk.pallas_backend import (
    PallasControllerSession,
    PallasImportError,
    PallasRobot,
)


def _zyz_radians_to_quaternion(a: float, b: float, c: float):
    """Quaternion for R = Rz(a) @ Ry(b) @ Rz(c), matching Pallas ZYZ."""
    ca, sa = math.cos(a / 2.0), math.sin(a / 2.0)
    cb, sb = math.cos(b / 2.0), math.sin(b / 2.0)
    cc, sc = math.cos(c / 2.0), math.sin(c / 2.0)
    w = cb * (ca * cc - sa * sc)
    x = sb * (ca * sc - sa * cc)
    y = sb * (sa * sc + ca * cc)
    z = cb * (sa * cc + ca * sc)
    return x, y, z, w


def _rpy_radians_to_quaternion(roll: float, pitch: float, yaw: float):
    """Quaternion for R = Rz(yaw) @ Ry(pitch) @ Rx(roll)."""
    cr, sr = math.cos(roll / 2.0), math.sin(roll / 2.0)
    cp, sp = math.cos(pitch / 2.0), math.sin(pitch / 2.0)
    cy, sy = math.cos(yaw / 2.0), math.sin(yaw / 2.0)
    w = cr * cp * cy + sr * sp * sy
    x = sr * cp * cy - cr * sp * sy
    y = cr * sp * cy + sr * cp * sy
    z = cr * cp * sy - sr * sp * cy
    return x, y, z, w


@dataclass
class _ArmRuntime:
    side: str
    robot_id: int
    robot: Optional[PallasRobot] = None
    joints: list[float] = None
    velocities: list[float] = None
    connected: bool = False
    powered: bool = False
    emi_active: bool = False
    force_mode_active: bool = False
    jog_active: bool = False
    jog_mode: int = 0
    # Monotonic timestamp of the last native-Jog start (or stop); the jog
    # watchdog auto-stops continuous motion if no heartbeat arrives for 1 s,
    # so a crashed GUI can never leave the arm jogging forever.
    last_jog_ts: float = 0.0
    # Consecutive joint-state read failures before the arm is marked
    # disconnected; a single transient failure (e.g. the controller is busy
    # right after power-on) must not permanently lock the GUI out of jogging.
    read_failures: int = 0
    # Monotonic gate so auto-reconnect retries at most once per interval.
    reconnect_after: float = 0.0
    last_error: str = ''
    last_force_error: str = ''
    last_native_error: str = ''
    native_error_ts: float = 0.0

    def __post_init__(self):
        self.joints = [0.0] * 6
        self.velocities = [0.0] * 6


class MS6MTRealDriver(Node):
    """Expose Pallas controller state and trajectory endpoints to ROS 2."""

    JOINT_COUNT = 6
    DEFAULT_SIDES = ('left', 'right')
    ACTION_SUFFIX = '_joint_trajectory_controller/follow_joint_trajectory'
    # Consecutive joint-state read failures tolerated before an arm is
    # declared disconnected (see _publish_state); 3 misses at 30 Hz is 100 ms.
    READ_FAILURES_TO_DISCONNECT = 3

    def __init__(self):
        super().__init__('ms6mt_real_driver')
        self._declare_parameters()
        self._connection_requested = bool(self.get_parameter('connect_on_start').value)
        self._lock = threading.RLock()
        self._goal_locks: dict[str, threading.Lock] = {
            side: threading.Lock() for side in self._arms_from_parameters()
        }
        # Each arm must execute in its own callback group. Pallas move_j is a
        # blocking SDK call; sharing the node's default callback group would
        # serialize a supposedly coordinated dual-arm trajectory.
        self._action_callback_groups = {
            side: MutuallyExclusiveCallbackGroup()
            for side in self._arms_from_parameters()
        }
        # Controller reads may block for the SDK's synchronous timeout.  Keep
        # them out of the default callback group so safety services (power
        # off/stop) and reconnect requests cannot be starved by a stale state
        # poll after a macro-channel timeout.
        self._service_callback_group = MutuallyExclusiveCallbackGroup()
        self._state_callback_group = MutuallyExclusiveCallbackGroup()
        self._force_callback_group = MutuallyExclusiveCallbackGroup()
        self._native_callback_group = MutuallyExclusiveCallbackGroup()
        self._reconnect_callback_group = MutuallyExclusiveCallbackGroup()
        self._shutdown_requested = False
        # One independent controller session per arm, keyed by side.  Each arm
        # has its own IP and its own robot id, so the SDK sessions are fully
        # independent and a failure on one arm must not block the others.
        self._sessions: dict[str, PallasControllerSession] = {}
        self._runtimes: dict[str, _ArmRuntime] = {}
        self._action_servers = []
        # Do not use rclpy Node's private `_services`/`_subscriptions`
        # attributes for our own bookkeeping; Node.destroy_node() owns them.
        self._connection_services = []
        self._arm_services = []
        self._arm_subscriptions = []

        self._joint_pub = self.create_publisher(JointState, '/joint_states', 20)
        self._diagnostics_pub = self.create_publisher(
            DiagnosticArray, '/diagnostics', 10)
        self._wrench_pubs = {
            side: self.create_publisher(
                WrenchStamped, f'/{side}/wrench', 20)
            for side in self._arms_from_parameters()
        }
        # Controller-native Cartesian TCP pose.  The calibration workbench must
        # use this as its pose ground truth instead of TF/URDF FK, which carries
        # the model error (the hand-tuned J6 frame) into the hand-eye solve.
        self._native_pose_pubs = {
            side: self.create_publisher(
                PoseStamped, f'/{side}/tcp_pose_native', 20)
            for side in self._arms_from_parameters()
        }
        self._native_raw_pubs = {
            side: self.create_publisher(
                Float64MultiArray, f'/{side}/tcp_pose_native_raw', 20)
            for side in self._arms_from_parameters()
        }

        self._connection_services.extend([
            self.create_service(
                Trigger, '~/connect', self._connect_callback,
                callback_group=self._service_callback_group),
            self.create_service(
                Trigger, '~/disconnect', self._disconnect_callback,
                callback_group=self._service_callback_group),
        ])
        self._create_arm_endpoints()
        state_rate = float(self.get_parameter('joint_state_rate').value)
        if state_rate <= 0.0:
            raise ValueError('joint_state_rate must be greater than zero')
        # Velocity is a second SDK round trip per message (~18 ms).  Reading it
        # every tick doubled the channel load and held pose updates to ~6-10 Hz;
        # planning only needs a recent velocity, so sample it at ~5 Hz.
        self._state_tick = 0
        self._velocity_every = max(1, int(round(state_rate / 5.0)))
        self._state_timer = self.create_timer(
            1.0 / state_rate, self._publish_state,
            callback_group=self._state_callback_group)
        force_rate = float(self.get_parameter('force_feedback_rate').value)
        if force_rate < 0.0:
            raise ValueError('force_feedback_rate cannot be negative')
        self._force_timer = (
            self.create_timer(
                1.0 / force_rate, self._publish_force_feedback,
                callback_group=self._force_callback_group)
            if force_rate > 0.0 else None)
        native_rate = float(self.get_parameter('native_pose_rate').value)
        if native_rate < 0.0:
            raise ValueError('native_pose_rate cannot be negative')
        self._native_pose_timer = (
            self.create_timer(
                1.0 / native_rate, self._publish_native_pose,
                callback_group=self._native_callback_group)
            if native_rate > 0.0 else None)
        self._reconnect_timer = self.create_timer(
            2.0, self._auto_reconnect,
            callback_group=self._reconnect_callback_group)
        # Continuous jog relies on the GUI heartbeat; auto-stop any arm
        # whose heartbeats stop for more than 1 s (crashed GUI, lost
        # connection) so the arm can never keep jogging unattended.
        self._jog_watchdog_timer = self.create_timer(
            0.5, self._jog_watchdog,
            callback_group=self._reconnect_callback_group)
        self._connect_if_requested()

    def _declare_parameters(self):
        # One IP per arm, in the same order as ``arms``.  The number of IPs
        # given controls how many arms are connected.  The default must be a
        # string array (not an empty list, which rclpy would infer as a
        # BYTE_ARRAY and reject any real IP override with a type error).  Empty
        # strings mean "do not connect" and mirror the arms length.
        self.declare_parameter('controller_ips', ['', ''])
        self.declare_parameter('controller_port', 2094)
        # Vendor SDK file logger (logs/sdk_*.log): 0=Debug .. 5=Fatal.
        # Debug traces every SDK command round-trip, which is the fastest
        # way to tell whether a controller silently swallowed a motion
        # command (files rotate at the SDK's default 10 MB).
        self.declare_parameter('sdk_log_level', 0)
        self.declare_parameter('robot_ids', [1, 1])
        self.declare_parameter('arms', ['left', 'right'])
        self.declare_parameter('connect_on_start', True)
        self.declare_parameter('enable_motion', False)
        self.declare_parameter('auto_power_on', False)
        self.declare_parameter('power_off_on_shutdown', False)
        self.declare_parameter('joint_state_rate', 30.0)
        self.declare_parameter('force_feedback_rate', 10.0)
        # Native Cartesian TCP publish rate (0 disables).  The controller's
        # ``get_cartesian_pos`` returns mm + ZYZ radians under set_data_unit(0).
        # 5 Hz keeps the extra blocking SDK read off the 30 Hz joint loop.
        self.declare_parameter('native_pose_rate', 5.0)
        # Observed 2026-11-15 on this controller: get_cartesian_pos returns
        # x/y/z in METRES and a/b/c as ZYZ radians.  Keep all three units
        # configurable; the workbench logs the TF/native delta and flags a
        # wrong convention immediately.
        self.declare_parameter('native_pose_translation_unit', 'm')
        self.declare_parameter('native_pose_euler', 'zyz')
        self.declare_parameter('native_pose_angle_unit', 'rad')
        # TCP pose source for the hand-eye workbench.  'direct' reads
        # get_cartesian_pos (observed to ignore J6 in orientation); 'fk' reads
        # to_cartesian(measured joints), the controller-side FK that is the
        # candidate correct orientation source.  Default 'direct' keeps the
        # current behaviour; flip to 'fk' to switch the solver's pose source.
        self.declare_parameter('native_pose_source', 'direct')
        self.declare_parameter('force_feedback_timeout_ms', 200)
        self.declare_parameter('max_joint_velocity', [1.0] * 6)
        self.declare_parameter('joint_lower_limits', [-6.28] * 6)
        self.declare_parameter('joint_upper_limits', [6.28] * 6)
        self.declare_parameter('goal_tolerance', 0.05)
        self.declare_parameter('settle_time', 0.2)
        # ROS/URDF position = native Pallas position + calibrated offset.
        # Commands use the inverse mapping.  Keeping both directions here is
        # essential: robot_state_publisher must see the calibrated physical
        # zero while the controller continues to receive its native values.
        self.declare_parameter('left_joint_position_offsets', [0.0] * 6)
        self.declare_parameter('right_joint_position_offsets', [0.0] * 6)
        # The real driver permits exactly one motion backend: controller-
        # planned move_j. Host-timed ServoJ/EMI is intentionally absent.
        self.declare_parameter('motion_backend', 'movej')
        # ``move_j`` is a controller-side PTP primitive.  It does not consume
        # FollowJointTrajectory's time_from_start/velocity fields, therefore a
        # host trajectory must never be mistaken for a time-controlled stream.
        # Keep the physical default deliberately slow and cap it separately so
        # an accidental launch override cannot make a recovery move fast.
        self.declare_parameter('movej_speed_percent', 1.0)
        self.declare_parameter('movej_max_speed_percent', 1.0)
        self.declare_parameter('movej_max_points_per_goal', 1)
        # MoveIt hands over a densely time-parameterised path (8+ points), but
        # move_j is the controller's own interpolator: it takes a destination
        # and plans the motion itself. Collapsing to the final point is exactly
        # the "single endpoint MoveJ" the guard below asks for - the controller
        # still enforces movej_speed_percent / movej_max_speed_percent.
        self.declare_parameter('movej_collapse_to_endpoint', False)
        # A MoveJ speed is expressed as a controller-specific percentage, so
        # it cannot by itself prove a TCP m/s ceiling.  Keep it fail-closed
        # until the installed robot/controller has a measured certification.
        self.declare_parameter('max_tcp_speed_mps', 0.5)
        self.declare_parameter('movej_certified_tcp_speed_mps', 0.0)
        self.declare_parameter('collision_protection_required', True)
        self.declare_parameter('collision_sensitivity', 80)
        # Controller-owned real F/T impedance mode. It is disabled by default
        # and rejects all-zero placeholder profiles. Each arm needs its own
        # calibrated contact direction in its TCP frame.
        self.declare_parameter('force_mode_frame', 1)
        self.declare_parameter('force_mode_source', 1)
        self.declare_parameter('force_mode_method', 1)
        self.declare_parameter('force_mode_control_mode', 2)
        self.declare_parameter('force_mode_duration_sec', 0)
        self.declare_parameter('force_mode_distance_mm', 0.0)
        for side in self.DEFAULT_SIDES:
            self.declare_parameter(
                f'{side}_force_mode_selector', [False] * self.JOINT_COUNT)
            self.declare_parameter(
                f'{side}_force_mode_wrench', [0.0] * self.JOINT_COUNT)
            self.declare_parameter(
                f'{side}_force_mode_limit', [0.0] * self.JOINT_COUNT)
        self.declare_parameter('sdk_python_path', '')
        self.declare_parameter('sdk_library_path', '')

    def _arms_from_parameters(self) -> list[str]:
        arms = [str(value) for value in self.get_parameter('arms').value]
        if not arms:
            raise ValueError('arms must contain at least one arm')
        if len(set(arms)) != len(arms) or any(
                arm not in self.DEFAULT_SIDES for arm in arms):
            raise ValueError("arms must contain unique values from ['left', 'right']")
        return arms

    @staticmethod
    def _as_float_list(value, length: int, name: str) -> list[float]:
        values = [float(item) for item in value]
        if len(values) != length:
            raise ValueError(f'{name} must contain {length} values')
        if not all(math.isfinite(item) for item in values):
            raise ValueError(f'{name} contains a non-finite value')
        return values

    def _create_arm_endpoints(self):
        arms = self._arms_from_parameters()
        robot_ids = [int(value) for value in self.get_parameter('robot_ids').value]
        if len(robot_ids) != len(arms):
            raise ValueError('robot_ids and arms must have the same length')
        # Each arm owns an independent controller, so robot ids do not have to
        # be unique across arms (both arms are commonly robot id 1).

        for side, robot_id in zip(arms, robot_ids):
            runtime = _ArmRuntime(side, robot_id)
            self._runtimes[side] = runtime
            self._action_servers.append(ActionServer(
                self,
                FollowJointTrajectory,
                f'/{side}{self.ACTION_SUFFIX}',
                execute_callback=lambda goal, arm=side: self._execute_goal(goal, arm),
                goal_callback=lambda request, arm=side: self._goal_callback(request, arm),
                cancel_callback=self._cancel_callback,
                callback_group=self._action_callback_groups[side],
            ))

            self._arm_services.extend([
                self.create_service(
                    SetBool, f'/{side}/power_enable',
                    lambda request, response, arm=side:
                    self._power_callback(request, response, arm),
                    callback_group=self._service_callback_group),
                self.create_service(
                    SetBool, f'/{side}/enable_motion',
                    lambda request, response, arm=side:
                    self._motion_callback(request, response, arm),
                    callback_group=self._service_callback_group),
                self.create_service(
                    SetBool, f'/{side}/free_drive',
                    lambda request, response, arm=side:
                    self._free_drive_callback(request, response, arm),
                    callback_group=self._service_callback_group),
                self.create_service(
                    SetBool, f'/{side}/force_mode',
                    lambda request, response, arm=side:
                    self._force_mode_callback(request, response, arm),
                    callback_group=self._service_callback_group),
                self.create_service(
                    Trigger, f'/{side}/stop',
                    lambda request, response, arm=side:
                    self._stop_callback(request, response, arm),
                    callback_group=self._service_callback_group),
                self.create_service(
                    Trigger, f'/{side}/clear_alarm',
                    lambda request, response, arm=side:
                    self._clear_alarm_callback(request, response, arm),
                    callback_group=self._service_callback_group),
                # On-demand fresh controller TCP pose.  The calibration
                # workbench calls this at capture instead of relying on the
                # ~2 Hz stream, so the pose belongs to the capture instant.
                self.create_service(
                    Trigger, f'/{side}/get_native_pose',
                    lambda request, response, arm=side:
                    self._get_native_pose_callback(request, response, arm),
                    callback_group=self._service_callback_group),
                # Diagnostic: read the native pose once in the BASE frame,
                # then restore the operator's previous jog frame.
                self.create_service(
                    Trigger, f'/{side}/get_native_pose_base',
                    lambda request, response, arm=side:
                    self._get_native_pose_base_callback(request, response, arm),
                    callback_group=self._service_callback_group),
                # Controller-side FK (to_cartesian(measured joints)) diagnostic:
                # get_cartesian_pos was observed to report a wrong orientation.
                self.create_service(
                    Trigger, f'/{side}/get_native_pose_fk',
                    lambda request, response, arm=side:
                    self._get_native_pose_fk_callback(request, response, arm),
                    callback_group=self._service_callback_group),
            ])

            self._arm_subscriptions.extend([
                self.create_subscription(
                    String, f'/{side}/native_jog',
                    lambda msg, arm=side: self._native_jog_callback(msg, arm), 10),
                self.create_subscription(
                    UInt16MultiArray, f'/{side}/digital_output',
                    lambda msg, arm=side: self._digital_output_callback(msg, arm), 10),
            ])

    def _joint_position_offsets(self, side: str) -> list[float]:
        return self._as_float_list(
            self.get_parameter(f'{side}_joint_position_offsets').value,
            self.JOINT_COUNT,
            f'{side}_joint_position_offsets')

    def _controller_to_ros(self, side: str, values) -> list[float]:
        offsets = self._joint_position_offsets(side)
        return [float(value) + offset
                for value, offset in zip(values, offsets)]

    def _ros_to_controller(self, side: str, values) -> list[float]:
        offsets = self._joint_position_offsets(side)
        return [float(value) - offset
                for value, offset in zip(values, offsets)]

    def _controller_ips(self) -> dict[str, str]:
        """Return ``{side: ip}`` for every arm, keeping empty slots.

        The caller decides how many IPs to provide (one per arm).  If any IPs
        are supplied their count must match ``arms``; the driver only connects
        the arms for which a non-empty IP is given.
        """
        arms = self._arms_from_parameters()
        raw = [str(value).strip() for value in self.get_parameter('controller_ips').value]
        if raw and len(raw) != len(arms):
            raise ValueError('controller_ips and arms must have the same length')
        return {side: ip for side, ip in zip(arms, raw)}

    def _connect_if_requested(self):
        if not bool(self.get_parameter('connect_on_start').value):
            self.get_logger().warn('connect_on_start=false; driver is offline')
            return
        if not any(self._controller_ips().values()):
            self.get_logger().warn(
                'controller_ips is empty; driver is offline until configured with valid IPs')
            return
        try:
            self.connect()
        except Exception as exc:
            self.get_logger().error(f'Pallas controller connection failed: {exc}')
            for runtime in self._runtimes.values():
                runtime.last_error = str(exc)

    def connect(self):
        """Connect one independent controller session per arm.

        Each arm uses its own IP and its own robot id.  A failure on one arm is
        recorded on that arm only and does not prevent the other arms from
        connecting.
        """
        with self._lock:
            ips = self._controller_ips()
            if not ips:
                raise ValueError('controller_ips is empty')
            port = int(self.get_parameter('controller_port').value)
            python_path = str(
                self.get_parameter('sdk_python_path').value).strip() or None
            library_path = str(
                self.get_parameter('sdk_library_path').value).strip() or None
            auto_power_on = bool(self.get_parameter('auto_power_on').value)

            for side, runtime in self._runtimes.items():
                ip = ips.get(side)
                if not ip:
                    runtime.connected = False
                    runtime.last_error = 'no controller ip configured'
                    continue
                session = self._sessions.get(side)
                if session is not None and session.connected:
                    continue
                self._connect_side(
                    side, runtime, ip, port,
                    python_path, library_path, auto_power_on)

    def _connect_side(self, side, runtime, ip, port, python_path,
                      library_path, auto_power_on):
        """(Re)establish one arm's controller session."""
        session = None
        try:
            session = PallasControllerSession(
                ip,
                port,
                (runtime.robot_id,),
                python_path,
                library_path,
                auto_power_on,
            )
            session.connect()
            self._sessions[side] = session
            runtime.robot = PallasRobot(session, runtime.robot_id)
            runtime.connected = True
            runtime.read_failures = 0
            runtime.last_error = ''
            try:
                level = int(self.get_parameter('sdk_log_level').value)
                session.controller.set_logger_level(level)
            except Exception as log_exc:
                self.get_logger().warn(
                    f'{side} set sdk logger level failed: {log_exc}')
            # A previous session may have left the controller in
            # free-drive drag mode (e.g. the teach process was
            # killed mid-drag); move_j is then rejected with -5021
            # 'Not in Move mode'.  Free drive can only be switched
            # off while in Manual operate mode, so the cleanup
            # order is: Manual -> free_drive off -> Auto.
            try:
                if int(runtime.robot.get_mode()) != 0:
                    try:
                        runtime.robot.set_operate_mode(
                            self.OPERATE_MODE_MANUAL)
                    except Exception:
                        pass
                    try:
                        runtime.robot.set_free_drive(False)
                    except Exception:
                        pass
                    runtime.robot.set_operate_mode(
                        self.OPERATE_MODE_AUTO)
                    self.get_logger().info(
                        f'{side} controller cleared residual '
                        'free-drive state, back to Move mode')
            except Exception as mode_exc:
                self.get_logger().warn(
                    f'{side} could not ensure Move mode: '
                    f'{mode_exc}')
            if auto_power_on:
                runtime.powered = True
            self.get_logger().info(
                f'Connected {side} arm to controller {ip}; '
                f'robot_id={runtime.robot_id}')
        except Exception as exc:  # pragma: no cover - hardware dependent
            # A timeout can occur after the SDK has opened a partial socket or
            # created a controller object.  Leaving that object to GC keeps a
            # stale macro-channel session around and turns an otherwise clean
            # reconnect into another -20039 timeout.  Explicitly tear it down
            # before exposing this arm as disconnected.
            if session is not None:
                try:
                    session.disconnect(power_off=False)
                except Exception:
                    pass
            runtime.connected = False
            runtime.robot = None
            runtime.last_error = str(exc)
            self.get_logger().error(f'{side} connect failed: {exc}')

    def _reconnect_side(self, side) -> bool:
        """Rebuild the SDK session after the command channel jammed.

        A latched servo alarm can deadlock the macro channel so every
        command times out (-20039); tearing down the socket and
        reconnecting resets the channel.
        """
        runtime = self._runtimes[side]
        old = self._sessions.get(side)
        if old is not None:
            try:
                old.disconnect()
            except Exception:
                pass
        self._sessions[side] = None
        ip = self._controller_ips().get(side)
        if not ip:
            return False
        port = int(self.get_parameter('controller_port').value)
        python_path = str(
            self.get_parameter('sdk_python_path').value).strip() or None
        library_path = str(
            self.get_parameter('sdk_library_path').value).strip() or None
        auto_power_on = bool(self.get_parameter('auto_power_on').value)
        self.get_logger().warn(f'{side} reconnecting SDK session ...')
        self._connect_side(
            side, runtime, ip, port,
            python_path, library_path, auto_power_on)
        return runtime.connected

    @property
    def motion_enabled(self) -> bool:
        return bool(self.get_parameter('enable_motion').value)

    def _joint_names(self, side: str) -> list[str]:
        return [f'{side}_J{i}_Joint' for i in range(1, self.JOINT_COUNT + 1)]

    def _require_runtime(self, side: str) -> _ArmRuntime:
        runtime = self._runtimes[side]
        if not runtime.connected or runtime.robot is None:
            raise RuntimeError(f'{side} arm is not connected')
        return runtime

    def _goal_callback(self, request, side: str):
        if not self.motion_enabled:
            self.get_logger().error(
                f'Rejecting {side} trajectory: enable_motion is false')
            return GoalResponse.REJECT
        try:
            self._require_runtime(side)
        except Exception as exc:
            self.get_logger().error(str(exc))
            return GoalResponse.REJECT
        if self._goal_locks[side].locked():
            self.get_logger().warn(f'Rejecting {side} trajectory: another goal is active')
            return GoalResponse.REJECT
        try:
            self._normalise_trajectory(request.trajectory, side)
        except ValueError as exc:
            self.get_logger().error(f'Rejecting {side} trajectory: {exc}')
            return GoalResponse.REJECT
        return GoalResponse.ACCEPT

    @staticmethod
    def _cancel_callback(_goal_handle):
        return CancelResponse.ACCEPT

    def _normalise_trajectory(self, trajectory, side: str, start=None):
        expected = self._joint_names(side)
        actual = list(trajectory.joint_names)
        if len(actual) != self.JOINT_COUNT or set(actual) != set(expected):
            raise ValueError(f'joint names must be exactly {expected}')
        reorder = [actual.index(name) for name in expected]
        points = []
        # MoveIt trajectories conventionally begin with the measured start
        # waypoint at t=0.  That point is not a motion command; accepting it
        # as a strict positive-time target made every otherwise valid planned
        # real approach get rejected before any move_j was sent.
        previous_time = 0.0
        previous = list(start) if start is not None else None
        if previous is not None and len(previous) != self.JOINT_COUNT:
            raise ValueError('start position must contain six joints')
        max_velocity = self._as_float_list(
            self.get_parameter('max_joint_velocity').value,
            self.JOINT_COUNT, 'max_joint_velocity')
        lower = self._as_float_list(
            self.get_parameter('joint_lower_limits').value,
            self.JOINT_COUNT, 'joint_lower_limits')
        upper = self._as_float_list(
            self.get_parameter('joint_upper_limits').value,
            self.JOINT_COUNT, 'joint_upper_limits')
        if any(lo >= hi for lo, hi in zip(lower, upper)):
            raise ValueError('joint_lower_limits must be smaller than upper limits')

        for point_index, point in enumerate(trajectory.points):
            if len(point.positions) != self.JOINT_COUNT:
                raise ValueError('each point must contain six positions')
            positions = [float(point.positions[index]) for index in reorder]
            if not all(math.isfinite(value) for value in positions):
                raise ValueError('trajectory contains a non-finite position')
            if any(value < lo or value > hi
                   for value, lo, hi in zip(positions, lower, upper)):
                raise ValueError('trajectory exceeds configured joint limits')
            target_time = (point.time_from_start.sec +
                           point.time_from_start.nanosec * 1e-9)
            if point_index == 0 and target_time <= 0.0:
                if (previous is not None
                        and max(abs(current - before) for current, before in
                                zip(positions, previous)) <= 0.01):
                    # Drop only the no-op MoveIt start waypoint.  Preserve
                    # t=0 as the time base for all following points so their
                    # velocity checks retain the planner's intended timing.
                    previous_time = 0.0
                    previous = positions
                    continue
                # A non-no-op t=0 waypoint is not generated by MoveIt, but
                # keep the action protocol valid if a client supplies one.
                target_time = 1e-3
            if not math.isfinite(target_time) or target_time <= previous_time:
                raise ValueError('time_from_start must be strictly increasing')
            if previous is not None:
                delta_time = target_time - previous_time
                if any(abs(current - before) / delta_time > maximum
                       for current, before, maximum in zip(
                           positions, previous, max_velocity)):
                    raise ValueError('trajectory exceeds max_joint_velocity')
            previous_time = target_time
            previous = positions
            points.append((target_time, positions))
        if not points:
            raise ValueError('trajectory must contain at least one point')
        return points

    def _current_positions(self, runtime: _ArmRuntime) -> list[float]:
        if runtime.robot is None:
            return list(runtime.joints)
        native = runtime.robot.get_joint_positions()[:self.JOINT_COUNT]
        positions = self._controller_to_ros(runtime.side, native)
        runtime.joints = list(positions)
        return list(positions)

    def _execute_goal(self, goal_handle, side: str):
        result = FollowJointTrajectory.Result()
        runtime = self._runtimes[side]
        if not self._goal_locks[side].acquire(blocking=False):
            result.error_code = FollowJointTrajectory.Result.INVALID_GOAL
            result.error_string = 'another goal is active'
            goal_handle.abort()
            return result

        try:
            if not self.motion_enabled:
                raise RuntimeError('motion disabled')
            runtime = self._require_runtime(side)
            self._require_collision_protection(runtime)
            start = self._current_positions(runtime)
            points = self._normalise_trajectory(
                goal_handle.request.trajectory, side, start=start)
            backend = str(self.get_parameter('motion_backend').value).lower()
            if backend != 'movej':
                raise ValueError(
                    'motion_backend must be movej; ServoJ/EMI is not supported')
            cancel_result = self._execute_movej(goal_handle, side, points)
            if cancel_result is not None:
                return cancel_result

            # Give the controller one short window to settle, then read back
            # the actual position for the final tolerance check.
            settle_time = max(0.0, float(self.get_parameter('settle_time').value))
            if settle_time:
                time.sleep(settle_time)
            actual = self._current_positions(runtime)
            tolerance = float(self.get_parameter('goal_tolerance').value)
            final_target = points[-1][1]
            if max(abs(a - b) for a, b in zip(actual, final_target)) > tolerance:
                result.error_code = FollowJointTrajectory.Result.GOAL_TOLERANCE_VIOLATED
                result.error_string = (
                    f'final error exceeds goal_tolerance={tolerance:.4f} rad')
                self._stop_arm(side)
                goal_handle.abort()
                return result
            # A controller-side F/T impedance profile intentionally persists
            # through the low-speed move_j lift/carry phase. It is cleared by
            # the grasp coordinator on completion or by every stop/error path.
            if not runtime.force_mode_active:
                self._stop_arm(side)
            goal_handle.succeed()
            return result
        except Exception as exc:
            runtime.last_error = str(exc)
            self.get_logger().error(f'{side} trajectory aborted: {exc}')
            self._stop_arm(side)
            result.error_code = FollowJointTrajectory.Result.INVALID_GOAL
            result.error_string = str(exc)
            goal_handle.abort()
            return result
        finally:
            self._goal_locks[side].release()

    def _execute_movej(self, goal_handle, side: str, points):
        """Run trajectory points through controller-planned move_j.

        The controller interpolates internally at ``movej_speed_percent``,
        exactly like pendant jog/move, so there is no host-side timing
        requirement and no EMI servo-following risk.  Returns None on
        success, or the result message when the goal was canceled.
        """
        runtime = self._runtimes[side]
        result = FollowJointTrajectory.Result()
        if (len(points) > 1
                and bool(self.get_parameter('movej_collapse_to_endpoint').value)):
            self.get_logger().info(
                f'{side} collapsing {len(points)} MoveIt points to one move_j '
                'endpoint (controller-side interpolation)')
            points = points[-1:]
        max_points = int(self.get_parameter('movej_max_points_per_goal').value)
        if max_points < 1:
            raise ValueError('movej_max_points_per_goal must be at least 1')
        if len(points) > max_points:
            raise ValueError(
                'move_j cannot safely execute a time-parameterized multi-point '
                f'goal ({len(points)} points requested; limit={max_points}). '
                'Use a separately reviewed single endpoint MoveJ command.')
        speed = float(self.get_parameter('movej_speed_percent').value)
        max_speed = float(self.get_parameter('movej_max_speed_percent').value)
        if not 0.0 < max_speed <= 100.0:
            raise ValueError('movej_max_speed_percent must be within (0, 100]')
        if not 0.0 < speed <= max_speed:
            raise ValueError(
                f'movej_speed_percent must be within (0, {max_speed:g}] for '
                'real-hardware safety')
        self._require_certified_tcp_speed_bound('MoveJ')
        for target_time, target in points:
            if goal_handle.is_cancel_requested or self._shutdown_requested:
                self._stop_arm(side)
                goal_handle.canceled()
                return result
            timeout_ms = int(max(30.0, target_time * 10.0) * 1000)
            runtime.robot.move_joints(
                self._ros_to_controller(side, target),
                speed_percent=speed, timeout_ms=timeout_ms,
                preserve_force_mode=runtime.force_mode_active)
            runtime.joints = list(target)
            self._publish_feedback(goal_handle, side, target, target)
        return None

    def _require_certified_tcp_speed_bound(self, command_name: str) -> None:
        """Reject percentage-speed motion until it has a measured TCP bound."""
        max_tcp_speed = float(self.get_parameter('max_tcp_speed_mps').value)
        certified_tcp_speed = float(self.get_parameter(
            'movej_certified_tcp_speed_mps').value)
        if not 0.0 < max_tcp_speed <= 0.5:
            raise ValueError('max_tcp_speed_mps must be within (0, 0.5]')
        if not 0.0 < certified_tcp_speed <= max_tcp_speed:
            raise RuntimeError(
                f'{command_name} rejected: its percentage speed has no verified '
                f'TCP bound <= {max_tcp_speed:.3f} m/s.  Keep '
                'movej_certified_tcp_speed_mps at zero until a guarded '
                'controller measurement has established that bound.')

    def _require_collision_protection(self, runtime: _ArmRuntime) -> None:
        """Fail closed unless controller-level collision stop is verified."""
        if not bool(self.get_parameter('collision_protection_required').value):
            raise RuntimeError(
                'collision_protection_required must remain true for real motion')
        runtime.robot.require_collision_protection(
            int(self.get_parameter('collision_sensitivity').value))

    def _publish_feedback(self, goal_handle, side, desired, actual):
        feedback = FollowJointTrajectory.Feedback()
        stamp = self.get_clock().now().to_msg()
        feedback.header.stamp = stamp
        feedback.joint_names = self._joint_names(side)
        feedback.desired.positions = list(desired)
        feedback.actual.positions = list(actual)
        feedback.error.positions = [a - d for a, d in zip(actual, desired)]
        goal_handle.publish_feedback(feedback)

    def _stop_arm(self, side: str):
        runtime = self._runtimes[side]
        with self._lock:
            if runtime.robot is None:
                runtime.emi_active = False
                runtime.force_mode_active = False
                runtime.jog_active = False
                return
            try:
                native_jog_was_active = runtime.jog_active
                if runtime.force_mode_active:
                    runtime.robot.disable_force_mode()
                if runtime.jog_active:
                    runtime.robot.stop_jog(runtime.jog_mode)
                # Native Jog has its own controller stop command.  Do not
                # follow it with the legacy EMI shutdown path.
                if not native_jog_was_active:
                    runtime.robot.stop()
            except Exception as exc:
                runtime.last_error = str(exc)
            finally:
                runtime.emi_active = False
                runtime.force_mode_active = False
                runtime.jog_active = False

    def _publish_state(self):
        names, positions, velocities = [], [], []
        velocities_valid = True
        # One SDK command costs ~18 ms on the shared macro channel.  While the
        # arm is being moved (goal or native jog), the second read per tick
        # (velocities) would halve the visible pose rate; TF/RViz only need
        # positions, so skip it until the arm is released.
        motion_active = any(lock.locked()
                            for lock in self._goal_locks.values()) or any(
            runtime.jog_active for runtime in self._runtimes.values())
        read_velocity = (not motion_active
                         and self._state_tick % self._velocity_every == 0)
        self._state_tick += 1
        for side, runtime in self._runtimes.items():
            if runtime.connected and runtime.robot is not None:
                try:
                    current = self._current_positions(runtime)
                    runtime.last_error = ''
                    runtime.read_failures = 0
                except Exception as exc:
                    # A controller busy window (e.g. right after power-on)
                    # can make a single position read time out.  Tolerate a
                    # few consecutive misses before declaring the arm
                    # disconnected; a permanent drop is recovered by the
                    # auto-reconnect timer below.
                    runtime.last_error = str(exc)
                    runtime.read_failures += 1
                    if runtime.read_failures >= self.READ_FAILURES_TO_DISCONNECT:
                        runtime.connected = False
                    # Do not attach a fresh JointState/TF timestamp to cached
                    # positions after an SDK read failure.  Consumers must be
                    # able to observe that this arm's feedback has gone stale.
                    continue
                if not read_velocity:
                    velocities_valid = False
                else:
                    try:
                        runtime.velocities = list(
                            runtime.robot.get_joint_velocities()[:self.JOINT_COUNT])
                    except Exception:
                        # Do not present an old velocity as a fresh measurement.
                        velocities_valid = False
            else:
                # Never publish zero/last-known joints for a disconnected arm.
                # MoveIt would otherwise treat fabricated positions as live
                # hardware state and could plan from the wrong start pose.
                continue
            names.extend(self._joint_names(side))
            positions.extend(current)
            velocities.extend(runtime.velocities)

        # Optional extra joints owned by a subclass (e.g. the PGIA jaws). They
        # go into the same message on purpose: two publishers each carrying a
        # subset makes every message incomplete, and MoveIt then reports "the
        # complete state of the robot is not yet known" forever.
        extra = getattr(self, '_extra_joint_state', None)
        if extra:
            names.extend(extra[0])
            positions.extend(extra[1])
            if velocities:
                velocities.extend([0.0] * len(extra[0]))

        msg = JointState()
        msg.header.stamp = self.get_clock().now().to_msg()
        msg.name = names
        msg.position = positions
        msg.velocity = velocities if velocities_valid else []
        self._joint_pub.publish(msg)

        diagnostic = DiagnosticArray()
        diagnostic.header.stamp = msg.header.stamp
        for side, runtime in self._runtimes.items():
            status = DiagnosticStatus()
            status.name = f'ms6mt/{side}'
            status.hardware_id = f'pallas_robot_{runtime.robot_id}'
            if not runtime.connected:
                status.level = DiagnosticStatus.ERROR
                status.message = 'disconnected'
            elif runtime.read_failures:
                status.level = DiagnosticStatus.WARN
                status.message = 'joint read failed; stale position withheld'
            else:
                status.level = DiagnosticStatus.OK
                status.message = 'connected'
            status.values = [
                KeyValue(key='powered', value=str(runtime.powered).lower()),
                KeyValue(key='emi_active', value=str(runtime.emi_active).lower()),
                KeyValue(
                    key='force_mode_active',
                    value=str(runtime.force_mode_active).lower()),
                KeyValue(key='native_jog_active', value=str(runtime.jog_active).lower()),
                KeyValue(key='motion_enabled', value=str(self.motion_enabled).lower()),
                KeyValue(key='last_error', value=runtime.last_error),
                KeyValue(
                    key='force_feedback_ok',
                    value=str(not runtime.last_force_error).lower()),
                KeyValue(key='force_error', value=runtime.last_force_error),
            ]
            diagnostic.status.append(status)
        self._diagnostics_pub.publish(diagnostic)

    def _auto_reconnect(self):
        """Periodically rebuild lost SDK sessions.

        Once an arm is marked disconnected the state poll stops reading it;
        without this timer the GUI would stay permanently DISCONNECTED (and
        the jog buttons greyed out) until the whole launch is restarted.
        Retries are rate-limited; a missing IP simply stays offline.
        """
        with self._lock:
            if not self._connection_requested or self._shutdown_requested:
                return
            for side, runtime in self._runtimes.items():
                if runtime.connected:
                    continue
                now = time.monotonic()
                if now < runtime.reconnect_after:
                    continue
                runtime.reconnect_after = now + 5.0
                try:
                    if self._reconnect_side(side):
                        self.get_logger().info(
                            f'{side} SDK session auto-reconnected')
                except Exception as exc:  # pragma: no cover - hardware dependent
                    self.get_logger().warn(
                        f'{side} auto-reconnect attempt failed: {exc}')

    def _publish_force_feedback(self):
        """Publish the controller's measured Cartesian wrench for each arm."""
        stamp = self.get_clock().now().to_msg()
        for side, runtime in self._runtimes.items():
            if not runtime.connected or runtime.robot is None:
                continue
            try:
                values = runtime.robot.get_cartesian_force(timeout_ms=int(
                    self.get_parameter('force_feedback_timeout_ms').value))
                runtime.last_force_error = ''
            except Exception as exc:
                runtime.last_force_error = str(exc)
                continue
            msg = WrenchStamped()
            msg.header.stamp = stamp
            msg.header.frame_id = f'{side}_tcp_link'
            msg.wrench.force.x, msg.wrench.force.y, msg.wrench.force.z = values[:3]
            msg.wrench.torque.x, msg.wrench.torque.y, msg.wrench.torque.z = values[3:6]
            self._wrench_pubs[side].publish(msg)

    def _convert_native_values(self, values):
        x, y, z, a, b, c = (float(value) for value in values[:6])
        translation_unit = str(
            self.get_parameter('native_pose_translation_unit').value).lower()
        scale = 0.001 if translation_unit == 'mm' else 1.0
        pos = (x * scale, y * scale, z * scale)
        euler = str(self.get_parameter('native_pose_euler').value).lower()
        unit = str(self.get_parameter('native_pose_angle_unit').value).lower()
        angles = (math.radians(a), math.radians(b), math.radians(c)) \
            if unit == 'deg' else (a, b, c)
        if euler == 'rpy':
            quat = _rpy_radians_to_quaternion(*angles)
        else:
            quat = _zyz_radians_to_quaternion(*angles)
        return {
            'raw': [x, y, z, a, b, c],
            'raw_full': [float(value) for value in values],
            'xyz': list(pos),
            'quat_xyzw': list(quat),
            'translation_unit': translation_unit,
            'euler': euler,
            'angle_unit': unit,
        }

    def _read_native_pose(self, side, runtime):
        """Read and convert one controller TCP pose; returns (pose, error)."""
        try:
            values = runtime.robot.get_cartesian_position_full()
            runtime.last_native_error = ''
        except Exception as exc:
            runtime.last_native_error = str(exc)
            now = time.monotonic()
            if now - runtime.native_error_ts > 5.0:
                runtime.native_error_ts = now
                self.get_logger().warn(
                    f'{side} native TCP read failed: {exc}')
            return None, str(exc)
        if len(values) < 6:
            return None, f'controller returned {len(values)} values'
        return self._convert_native_values(values), ''

    def _read_native_pose_fk(self, side, runtime):
        """Controller FK from measured joints (to_cartesian)."""
        try:
            values = runtime.robot.get_cartesian_from_joints()
            runtime.last_native_error = ''
        except Exception as exc:
            runtime.last_native_error = str(exc)
            return None, str(exc)
        if len(values) < 6:
            return None, f'controller FK returned {len(values)} values'
        return self._convert_native_values(values), ''

    def _publish_native_pose_msg(self, side, pose, stamp=None):
        stamp = stamp or self.get_clock().now().to_msg()
        msg = PoseStamped()
        msg.header.stamp = stamp
        msg.header.frame_id = f'{side}_base_link'
        msg.pose.position.x, msg.pose.position.y, msg.pose.position.z = pose['xyz']
        (msg.pose.orientation.x, msg.pose.orientation.y,
         msg.pose.orientation.z, msg.pose.orientation.w) = pose['quat_xyzw']
        self._native_pose_pubs[side].publish(msg)
        raw = Float64MultiArray()
        raw.data = list(pose.get('raw_full') or pose['raw'])
        self._native_raw_pubs[side].publish(raw)

    def _publish_native_pose(self):
        """Publish the controller's own Cartesian TCP pose per arm.

        Observed on this controller: get_cartesian_pos returns metres and ZYZ
        radians (units configurable).  The hand-eye workbench uses this as its
        pose ground truth instead of the URDF/TF forward kinematics.

        Skipped while a goal owns the arm: every read shares the macro channel
        with /joint_states, and pose mirroring takes priority during motion.
        """
        if (any(lock.locked() for lock in self._goal_locks.values())
                or any(runtime.jog_active
                       for runtime in self._runtimes.values())):
            return
        for side, runtime in self._runtimes.items():
            if not runtime.connected or runtime.robot is None:
                continue
            pose, _ = self._read_native_pose(side, runtime)
            if pose is not None:
                self._publish_native_pose_msg(side, pose)

    def _get_native_pose_base_callback(self, _request, response, side):
        """Read the native pose in BASE, then restore the previous jog frame."""
        runtime = self._runtimes.get(side)
        if runtime is None or not runtime.connected or runtime.robot is None:
            response.success = False
            response.message = f'{side} arm not connected'
            return response
        try:
            previous = runtime.robot.get_frame_type()
        except Exception:
            previous = None
        used = None
        try:
            if previous != 5:
                for frame in (5, 2):
                    try:
                        runtime.robot.set_jog_frame(frame)
                        used = frame
                        break
                    except Exception:
                        continue
                if used is None:
                    response.success = False
                    response.message = 'failed to set BASE/WORLD jog frame'
                    return response
                time.sleep(0.1)
            pose, error = self._read_native_pose(side, runtime)
            if pose is None:
                response.success = False
                response.message = f'{side} native TCP read failed: {error}'
                return response
            after = runtime.robot.get_frame_type()
            debug = {}
            for key, reader in (
                    ('tool', runtime.robot.get_tool_frame),
                    ('userframe', runtime.robot.get_userframe)):
                try:
                    debug[key] = reader()
                except Exception as exc:
                    debug[f'{key}_error'] = str(exc)
            response.success = True
            response.message = json.dumps({
                'frame_type_before': previous,
                'frame_type_used': used,
                'frame_type_after': after,
                'xyz': pose['xyz'],
                'quat_xyzw': pose['quat_xyzw'],
                'raw': pose['raw'],
                'raw_full': pose.get('raw_full'),
                **debug,
            })
            return response
        finally:
            if previous is not None and used is not None:
                try:
                    runtime.robot.set_jog_frame(previous)
                except Exception:
                    pass

    def _get_native_pose_fk_callback(self, _request, response, side):
        """Compare get_cartesian_pos with to_cartesian(measured joints)."""
        runtime = self._runtimes.get(side)
        if runtime is None or not runtime.connected or runtime.robot is None:
            response.success = False
            response.message = f'{side} arm not connected'
            return response
        fk_pose, fk_error = self._read_native_pose_fk(side, runtime)
        direct, direct_error = self._read_native_pose(side, runtime)
        if fk_pose is None and direct is None:
            response.success = False
            response.message = f'both pose reads failed: {fk_error}; {direct_error}'
            return response
        response.success = True
        response.message = json.dumps({
            'fk': (None if fk_pose is None else {
                'raw': fk_pose['raw'], 'raw_full': fk_pose.get('raw_full'),
                'xyz': fk_pose['xyz'], 'quat_xyzw': fk_pose['quat_xyzw'],
            }),
            'fk_error': fk_error or None,
            'direct': (None if direct is None else {
                'raw': direct['raw'], 'raw_full': direct.get('raw_full'),
                'xyz': direct['xyz'], 'quat_xyzw': direct['quat_xyzw'],
            }),
            'direct_error': direct_error or None,
        })
        return response

    def _get_native_pose_callback(self, _request, response, side):
        """On-demand fresh controller TCP pose for one capture."""
        runtime = self._runtimes.get(side)
        if runtime is None or not runtime.connected or runtime.robot is None:
            response.success = False
            response.message = f'{side} arm not connected'
            return response
        pose, error = self._read_native_pose(side, runtime)
        if pose is None:
            response.success = False
            response.message = f'{side} native TCP read failed: {error}'
            return response
        stamp = self.get_clock().now()
        self._publish_native_pose_msg(side, pose, stamp.to_msg())
        debug = {}
        for key, reader in (
                ('tool', runtime.robot.get_tool_frame),
                ('frame_type', runtime.robot.get_frame_type),
                ('userframe', runtime.robot.get_userframe)):
            try:
                debug[key] = reader()
            except Exception as exc:
                debug[f'{key}_error'] = str(exc)
        response.success = True
        response.message = json.dumps({
            'xyz': pose['xyz'],
            'quat_xyzw': pose['quat_xyzw'],
            'raw': pose['raw'],
            'raw_full': pose.get('raw_full'),
            'stamp_ns': int(stamp.nanoseconds),
            'translation_unit': pose['translation_unit'],
            'euler': pose['euler'],
            'angle_unit': pose['angle_unit'],
            **debug,
        })
        return response

    def _connect_callback(self, _request, response):
        with self._lock:
            try:
                self._connection_requested = True
                self.connect()
                failed = [
                    f'{side}: {runtime.last_error or "not connected"}'
                    for side, runtime in self._runtimes.items()
                    if not runtime.connected or runtime.robot is None
                ]
                if failed:
                    # ``connect()`` deliberately attempts every independent arm
                    # and records a per-arm failure instead of raising at the
                    # first one.  Do not turn that partial failure into a
                    # successful Trigger response: callers use this service as a
                    # readiness gate before they inspect joint feedback or permit
                    # motion.
                    response.success = False
                    response.message = 'Pallas controller connection incomplete: ' + '; '.join(failed)
                else:
                    response.success = True
                    response.message = 'Pallas controllers connected'
            except Exception as exc:
                response.success = False
                response.message = str(exc)
        return response

    def _disconnect_callback(self, _request, response):
        with self._lock:
            try:
                self._connection_requested = False
                for side in self._runtimes:
                    self._stop_arm(side)
                for session in self._sessions.values():
                    try:
                        session.disconnect(power_off=False)
                    except Exception:
                        pass
                self._sessions.clear()
                for runtime in self._runtimes.values():
                    runtime.robot = None
                    runtime.connected = False
                    runtime.powered = False
                response.success = True
                response.message = 'Pallas controllers disconnected'
            except Exception as exc:
                response.success = False
                response.message = str(exc)
        return response

    def _power_callback(self, request, response, side):
        try:
            runtime = self._require_runtime(side)
            if request.data:
                # Pallas 在自动模式拒绝伺服上电(-5177)。教学/点动场景先把
                # 控制权切到手动；后续轨迹 MoveJ 会在 _ensure_move_mode 里切回自动。
                try:
                    runtime.robot.set_operate_mode(2)   # Manual
                except Exception as mode_exc:
                    self.get_logger().warn(
                        f'{side} switch to Manual before power failed: {mode_exc}')
            runtime.robot.set_power(request.data)
            runtime.powered = bool(request.data)
            response.success = True
            response.message = f'{side} power set to {request.data}'
        except Exception as exc:
            response.success = False
            response.message = str(exc)
        return response

    def _force_mode_callback(self, request, response, side):
        """Enable/disable calibrated controller-side F/T impedance mode."""
        try:
            runtime = self._require_runtime(side)
            if request.data:
                if not self.motion_enabled:
                    raise RuntimeError('enable_motion is false')
                self._require_collision_protection(runtime)
                selector = list(self.get_parameter(
                    f'{side}_force_mode_selector').value)
                wrench = self._as_float_list(
                    self.get_parameter(f'{side}_force_mode_wrench').value,
                    self.JOINT_COUNT, f'{side}_force_mode_wrench')
                limit = self._as_float_list(
                    self.get_parameter(f'{side}_force_mode_limit').value,
                    self.JOINT_COUNT, f'{side}_force_mode_limit')
                max_tcp_speed = float(self.get_parameter('max_tcp_speed_mps').value)
                if not 0.0 < max_tcp_speed <= 0.5:
                    raise ValueError('max_tcp_speed_mps must be within (0, 0.5]')
                for index, target_force in enumerate(wrench[:3]):
                    if target_force != 0.0:
                        if not selector[index]:
                            raise ValueError(
                                f'{side} force axis {index} must set selector=true '
                                'or its Cartesian speed limit is ineffective')
                        if not 0.0 < limit[index] <= max_tcp_speed * 1000.0:
                            raise ValueError(
                                f'{side} force axis {index} limit must be within '
                                f'(0, {max_tcp_speed * 1000.0:g}] mm/s')
                runtime.robot.enable_force_mode(
                    frame=int(self.get_parameter('force_mode_frame').value),
                    selector=selector,
                    wrench=wrench,
                    limit=limit,
                    source=int(self.get_parameter('force_mode_source').value),
                    duration_sec=int(self.get_parameter(
                        'force_mode_duration_sec').value),
                    method=int(self.get_parameter('force_mode_method').value),
                    distance_mm=float(self.get_parameter(
                        'force_mode_distance_mm').value),
                    control_mode=int(self.get_parameter(
                        'force_mode_control_mode').value))
                runtime.force_mode_active = True
            else:
                runtime.robot.disable_force_mode()
                runtime.force_mode_active = False
            response.success = True
            response.message = f'{side} force_mode={bool(request.data)}'
        except Exception as exc:
            response.success = False
            response.message = str(exc)
        return response

    def _motion_callback(self, request, response, _side):
        self.set_parameters([Parameter(
            'enable_motion', Parameter.Type.BOOL, bool(request.data))])
        response.success = True
        response.message = f'enable_motion={bool(request.data)}'
        return response

    # Vendor OperateMode values (PallasSDK _enums.OperateMode).
    OPERATE_MODE_AUTO = 1
    OPERATE_MODE_MANUAL = 2

    def _power_cycle(self, side):
        """Full servo power off/on; re-arms the drive stage after a
        latched servo alarm has jammed the command channel."""
        try:
            runtime = self._require_runtime(side)
            runtime.robot.set_power(False)
            time.sleep(1.0)
            runtime.robot.set_power(True)
            time.sleep(3.0)
            self.get_logger().info(f'{side} servo power cycled for recovery')
        except Exception as exc:
            self.get_logger().warn(f'{side} power cycle failed: {exc}')

    def _free_drive_callback(self, request, response, side):
        try:
            runtime = self._require_runtime(side)
            enable = bool(request.data)
            if enable:
                # Zero-force drag is rejected (-5200) while the controller
                # is in Auto operate mode or latched in an alarm state
                # (dragging too fast raises servo-following alarms that
                # also block mode switches).  Recovery order per attempt:
                # stop -> clear alarm -> Manual -> retry.
                last_exc = None
                for attempt in range(3):
                    try:
                        runtime.robot.set_free_drive(True)
                        last_exc = None
                        break
                    except Exception as exc:
                        last_exc = exc
                        self.get_logger().warn(
                            f'{side} free_drive enable attempt '
                            f'{attempt + 1} failed: {exc}; recovering')
                        self._stop_arm(side)
                        try:
                            runtime.robot.clear_alarm()
                        except Exception:
                            pass
                        time.sleep(0.5)
                        try:
                            if runtime.robot.get_operate_mode() != \
                                    self.OPERATE_MODE_MANUAL:
                                runtime.robot.set_operate_mode(
                                    self.OPERATE_MODE_MANUAL)
                        except Exception as mode_exc:
                            self.get_logger().warn(
                                f'{side} switch to Manual mode failed: '
                                f'{mode_exc}')
                            if '20039' in str(mode_exc):
                                # Command channel is jammed (usually a
                                # latched servo alarm); a power cycle is
                                # the only reliable recovery.
                                self._power_cycle(side)
                        time.sleep(0.3)
                if last_exc is not None:
                    # Last resort: a latched servo alarm jams the macro
                    # channel (every command times out with -20039).
                    # Power cycle first; if the channel stays jammed,
                    # rebuild the SDK session and try once more.
                    self._power_cycle(side)
                    for _ in range(2):
                        try:
                            runtime.robot.set_operate_mode(
                                self.OPERATE_MODE_MANUAL)
                            runtime.robot.set_free_drive(True)
                            last_exc = None
                            break
                        except Exception as final_exc:
                            last_exc = final_exc
                            if '20039' in str(final_exc) and \
                                    self._reconnect_side(side):
                                time.sleep(1.0)
                                continue
                            break
                if last_exc is not None:
                    raise last_exc
            else:
                # Same alarm-latch recovery for the disable direction.
                last_exc = None
                for attempt in range(3):
                    try:
                        runtime.robot.set_free_drive(False)
                        last_exc = None
                        break
                    except Exception as exc:
                        last_exc = exc
                        self.get_logger().warn(
                            f'{side} free_drive disable attempt '
                            f'{attempt + 1} failed: {exc}; clearing alarm')
                        try:
                            runtime.robot.clear_alarm()
                        except Exception:
                            pass
                        time.sleep(0.5)
                if last_exc is not None and '20039' in str(last_exc):
                    # Command channel jammed: rebuild the session; after
                    # a reconnect free drive is off anyway.
                    if self._reconnect_side(side):
                        last_exc = None
                if last_exc is not None:
                    raise last_exc
                # The controller rejects operate-mode changes while it is
                # still busy (-5021 'Not in Move mode'); give it a moment
                # to settle after leaving free drive, then restore Auto.
                restored = False
                for _ in range(5):
                    time.sleep(0.4)
                    try:
                        runtime.robot.set_operate_mode(
                            self.OPERATE_MODE_AUTO)
                        restored = True
                        break
                    except Exception as mode_exc:
                        self.get_logger().warn(
                            f'{side} restore Auto mode retry failed: '
                            f'{mode_exc}')
                if not restored:
                    self.get_logger().error(
                        f'{side} could not restore Auto mode; trajectory '
                        'execution may fail until it is restored')
            response.success = True
            response.message = f'{side} free_drive={request.data}'
        except Exception as exc:
            response.success = False
            response.message = str(exc)
        return response

    def _stop_callback(self, _request, response, side):
        try:
            self._stop_arm(side)
            runtime = self._require_runtime(side)
            runtime.robot.abort()
            response.success = True
            response.message = f'{side} motion stopped'
        except Exception as exc:
            response.success = False
            response.message = str(exc)
        return response

    def _native_jog_callback(self, message, side):
        """Accept GUI native-Jog JSON through this single SDK owner.

        Schema: ``{command:start|stop, mode:0|1, direction:J1..J6,
        speed:number, timeout_ms:int, step_distance_mm:number}``.  This is
        the only manual-Jog path; trajectory control remains move_j-only.
        """
        runtime = self._runtimes[side]
        try:
            payload = json.loads(message.data)
            command = payload.get('command')
            if command == 'stop':
                if runtime.robot is not None and runtime.jog_active:
                    runtime.robot.stop_jog(runtime.jog_mode)
                runtime.jog_active = False
                runtime.last_jog_ts = time.monotonic()
                self.get_logger().info(f'{side} native Jog: stop')
                return
            if command != 'start':
                raise ValueError('command must be start or stop')
            if not self.motion_enabled:
                raise RuntimeError('native Jog rejected: enable_motion is false')
            self._require_certified_tcp_speed_bound('native Jog')
            runtime = self._require_runtime(side)
            mode = int(payload['mode'])
            speed = float(payload['speed'])
            timeout_ms = int(payload['timeout_ms'])
            distance = float(payload.get('step_distance_mm', 1.0))
            if mode not in (0, 1):
                raise ValueError('mode must be 0 (continuous) or 1 (step)')
            if not 0 <= timeout_ms <= 1000:
                raise ValueError('timeout_ms must be within 0..1000 '
                                 '(0 = continuous jog without auto-stop)')
            if not runtime.jog_active or runtime.jog_mode != mode:
                if runtime.jog_active:
                    runtime.robot.stop_jog(runtime.jog_mode)
                # Jog is a manual-teach primitive: macro moves (move_j) require
                # Auto operate mode, jog requires Manual.  The pendant or a
                # previous move_j may have left the controller in Auto, which
                # silently swallows move_along; switch once per arming (not on
                # every start, to keep click-to-move latency low).
                try:
                    runtime.robot.set_operate_mode(2)   # Manual
                except Exception as mode_exc:
                    self.get_logger().warn(
                        f'{side} switch to Manual mode failed: {mode_exc}')
                # 笛卡尔方向默认用 World(2)，关节方向用 Joint(1)；
                # 也可由 payload['frame'] 指定 1..5。
                direction = str(payload['direction'])
                frame = int(payload.get(
                    'frame', 1 if direction.startswith('J') else 2))
                try:
                    runtime.robot.set_jog_frame(frame)
                except Exception as frame_exc:
                    self.get_logger().warn(
                        f'{side} set jog frame {frame} failed: {frame_exc}')
                # 速度倍率拉满，使点动% 映射到控制器允许的最大速度。
                try:
                    runtime.robot.set_speed_override(100.0)
                except Exception as speed_exc:
                    self.get_logger().warn(
                        f'{side} set speed override failed: {speed_exc}')
                runtime.robot.configure_jog(
                    mode, distance if mode == 1 else None)
                runtime.jog_active = True
                runtime.jog_mode = mode
            runtime.last_jog_ts = time.monotonic()
            # Step jog relies on the controller stopping after
            # set_jog_distance; give it a generous jogTimeout so a firmware
            # that treats 0 as "do not move" still performs the step.
            runtime.robot.move_along(
                str(payload['direction']), speed,
                5000 if mode == 1 else timeout_ms)
            try:
                operate = runtime.robot.get_operate_mode()
            except Exception:
                operate = -1
            self.get_logger().info(
                f'{side} native Jog: direction={payload["direction"]} '
                f'mode={mode} speed={speed} timeout_ms={timeout_ms} '
                f'step_distance_mm={distance} operate_mode={operate}')
        except Exception as exc:
            runtime.last_error = str(exc)
            runtime.jog_active = False
            self.get_logger().error(f'{side} native Jog rejected: {exc}')

    def _jog_watchdog(self):
        """Auto-stop continuous jog when the GUI heartbeat goes silent.

        The GUI re-sends the jog start every 300 ms while a button is
        held; with jogTimeout=0 the controller never auto-stops, so any
        arm whose heartbeats stop for more than 1 s (crashed GUI, lost
        topic) must be stopped here.
        """
        for side, runtime in self._runtimes.items():
            if not runtime.connected or runtime.robot is None:
                continue
            if not runtime.jog_active or runtime.jog_mode != 0:
                continue
            if time.monotonic() - runtime.last_jog_ts <= 1.0:
                continue
            try:
                runtime.robot.stop_jog(runtime.jog_mode)
            except Exception as exc:
                self.get_logger().warn(
                    f'{side} jog watchdog stop failed: {exc}')
                continue
            runtime.jog_active = False
            self.get_logger().warn(
                f'{side} native Jog auto-stopped: heartbeat lost')

    def _clear_alarm_callback(self, _request, response, side):
        try:
            runtime = self._require_runtime(side)
            try:
                runtime.robot.clear_alarm()
            except Exception as exc:
                # An E-stop/collision can leave the SDK macro channel with a
                # stale synchronous command.  Rebuild only this arm's session
                # and retry the non-motion alarm-clear once; never power on or
                # enable motion as part of recovery.
                if '20039' not in str(exc) or not self._reconnect_side(side):
                    raise
                runtime = self._require_runtime(side)
                runtime.robot.clear_alarm()
            response.success = True
            response.message = f'{side} alarm clear requested'
        except Exception as exc:
            response.success = False
            response.message = str(exc)
        return response

    def _digital_output_callback(self, message, side):
        if len(message.data) != 2:
            self.get_logger().warn(
                f'/{side}/digital_output expects [index, value]')
            return
        try:
            runtime = self._require_runtime(side)
            runtime.robot.set_do(int(message.data[0]), bool(message.data[1]))
        except Exception as exc:
            self.get_logger().error(f'{side} digital output failed: {exc}')

    def destroy_node(self):
        self._shutdown_requested = True
        for side in self._runtimes:
            self._stop_arm(side)
        power_off = bool(self.get_parameter('power_off_on_shutdown').value)
        for session in self._sessions.values():
            if session is None:
                continue
            try:
                session.disconnect(power_off=power_off)
            except Exception as exc:
                self.get_logger().error(f'Pallas disconnect failed: {exc}')
        self._sessions.clear()
        return super().destroy_node()


def main(args=None):
    rclpy.init(args=args)
    node = None
    try:
        node = MS6MTRealDriver()
        executor = MultiThreadedExecutor(num_threads=4)
        executor.add_node(node)
        executor.spin()
    except (KeyboardInterrupt, PallasImportError):
        pass
    finally:
        if node is not None:
            node.destroy_node()
            if 'executor' in locals():
                executor.shutdown()
        if rclpy.ok():
            rclpy.shutdown()


if __name__ == '__main__':
    main()
