#!/usr/bin/env python3
"""PallasSDK真机控制后端：安全适配器，管理控制器会话/上电/关节运动(move_j)。"""

from __future__ import annotations

import math
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

# The vendor SDK's first controller_connect() call can fail spuriously (the
# controller/network stack is not ready yet), but a retry reliably succeeds
# and the connection is then fully usable.  Do not treat a single failure as
# fatal.
CONNECT_RETRIES = 3
CONNECT_RETRY_DELAY = 0.5


class PallasImportError(RuntimeError):
    """Raised when the vendor Python package or shared library is unavailable."""


def _candidate_python_roots(explicit: Optional[str] = None) -> list[Path]:
    roots: list[Path] = []
    for value in (explicit, os.environ.get("PALLAS_SDK_PYTHON")):
        if value:
            roots.append(Path(value).expanduser())

    # Source workspace layout used by this repository.  Walk the ancestors so
    # this remains valid when this package is symlink-installed or copied
    # into a robot image.
    for parent in Path(__file__).resolve().parents:
        roots.append(parent / "X86_Linux" / "module_python_V3.7+")
        roots.append(
            parent / "ms6mt_robot_sdk" / "X86_Linux" /
            "module_python_V3.7+"
        )
        # The vendor SDK ships under ms6mt_robot_sdk/sdk/X86_Linux in this repo.
        roots.append(
            parent / "sdk" / "X86_Linux" / "module_python_V3.7+"
        )

    # Primary deployment layout: setup.py installs sdk/ into this package's
    # own share directory, resolved through the ament index (spec item 6).
    try:
        from ament_index_python.packages import get_package_share_directory
        share = Path(get_package_share_directory('ms6mt_robot_sdk'))
        roots.append(share / "sdk" / "X86_Linux" / "module_python_V3.7+")
    except Exception:
        pass
    return roots


def _candidate_libraries(
    explicit: Optional[str], python_roots: Iterable[Path]
) -> list[Path]:
    candidates: list[Path] = []
    if explicit:
        candidates.append(Path(explicit).expanduser())
    env_path = os.environ.get("PALLAS_SDK_LIB")
    if env_path:
        candidates.append(Path(env_path).expanduser())
    for root in python_roots:
        candidates.extend(
            (
                root / "PallasSDK" / "libPallasSDK.so",
                root / "libPallasSDK.so",
                root.parent / "C_C++_Dynamic_lib" / "libPallasSDK.so",
            )
        )
    return candidates


def load_pallas_sdk(
    python_path: Optional[str] = None,
    library_path: Optional[str] = None,
):
    """Load and return the vendor ``PallasSDK`` module.

    The import is deliberately lazy.  A simulation-only launch or a unit test
    can import the driver internals without loading the x86 shared library.
    """

    roots = _candidate_python_roots(python_path)
    package_root = next(
        (root for root in roots if (root / "PallasSDK" / "__init__.py").is_file()),
        None,
    )
    if package_root is None:
        raise PallasImportError(
            "PallasSDK Python bindings not found. Set PALLAS_SDK_PYTHON to the "
            "directory containing PallasSDK/.")

    library = next(
        (path for path in _candidate_libraries(library_path, roots) if path.is_file()),
        None,
    )
    if library is None:
        raise PallasImportError(
            "libPallasSDK.so not found. Set PALLAS_SDK_LIB to its absolute path.")

    # _lib.py reads this variable while importing the vendor package.
    os.environ["PALLAS_SDK_LIB"] = str(library)
    root_string = str(package_root)
    if root_string not in sys.path:
        sys.path.insert(0, root_string)

    try:
        import PallasSDK  # type: ignore[import-not-found]
    except Exception as exc:  # pragma: no cover - depends on target machine
        raise PallasImportError(f"Failed to import PallasSDK: {exc}") from exc
    return PallasSDK


def _location_j_to_list(location) -> list[float]:
    return [float(getattr(location, f"j{i}")) for i in range(1, 13)]


@dataclass
class RobotSnapshot:
    """Latest vendor state needed by ROS publishers and safety checks."""

    joints: list[float]
    velocities: list[float]
    cartesian: list[float]
    mode: int
    state: list[int]
    error_code: int = 0


class PallasControllerSession:
    """One SDK connection shared by one or more robot IDs."""

    def __init__(
        self,
        ip: str,
        port: int = 2094,
        robot_ids: Iterable[int] = (1,),
        python_path: Optional[str] = None,
        library_path: Optional[str] = None,
        auto_power_on: bool = False,
        clear_emi_on_connect: bool = True,
    ):
        self.ip = ip
        self.port = int(port)
        self.robot_ids = tuple(int(robot_id) for robot_id in robot_ids)
        self.python_path = python_path
        self.library_path = library_path
        self.auto_power_on = bool(auto_power_on)
        # Normal trajectory sessions clear a stale EMI session because it
        # blocks MoveJ.  Native Jog deliberately opts out: it must not issue
        # any EMI command at all.
        self.clear_emi_on_connect = bool(clear_emi_on_connect)
        self.controller = None
        self.robots = {}
        self._sdk = None
        self._lock = threading.RLock()
        # Read-only queries (joints/velocities/force/pose) take this lock
        # instead of the exclusive session lock.  MoveJ blocks on the shared
        # macro channel until the arm stops; without this split every state
        # read waits for the whole move and /joint_states freezes.  The
        # controller answers reads while a move is in flight (verified on
        # hardware: 50/50 reads during a move, 56 ms worst gap).
        self._read_lock = threading.Lock()
        self._connected = False
        self._powered_ids: set[int] = set()

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    @property
    def read_lock(self) -> threading.Lock:
        return self._read_lock

    def connect(self) -> None:
        if not self.ip:
            raise ValueError("Robot controller IP is required")
        with self._lock:
            if self._connected:
                return
            self._sdk = load_pallas_sdk(self.python_path, self.library_path)
            self.controller = self._sdk.Controller(auto_init=False)
            # The first connect() may report a negative error (e.g. -20035
            # net connect fail, -20039 timeout, or -20305 invalid parameter)
            # even though the connection becomes usable right after.  Retry
            # instead of giving up on the very first attempt.
            last_exc: Optional[Exception] = None
            for attempt in range(1, CONNECT_RETRIES + 1):
                try:
                    self.controller.connect(self.ip, self.port)
                    break
                except Exception as exc:  # pragma: no cover - hardware dependent
                    last_exc = exc
                    if attempt < CONNECT_RETRIES:
                        time.sleep(CONNECT_RETRY_DELAY)
            else:
                raise RuntimeError(
                    f"Failed to connect to controller {self.ip}:{self.port} "
                    f"after {CONNECT_RETRIES} attempts: {last_exc}"
                ) from last_exc
            self.controller.login()
            # ``False`` is the vendor SDK's radian/millimetre data-unit mode
            # (per the PallasSDK API doc: true = deg/mm, false = rad/mm).  All joint values
            # in this adapter are radians, so we must use the radian mode.
            self.controller.set_data_unit(False)
            self.robots = {
                robot_id: self.controller.add_robot(robot_id)
                for robot_id in self.robot_ids
            }
            # Per the EMI doc ("Robot.Attached 1" precedes PowerEnable and any
            # motion) and the PallasSDK API doc ("运动及相关指令执行前需要先绑
            # 定，否则会触发异常"), the robot must be attached before motion
            # commands; otherwise emi_start fails with -560 "Please attach the
            # robot ID correctly".
            for robot_id, robot in self.robots.items():
                robot.attach()
            # Per the PallasSDK API doc (emi_enable note): move_j/move_l are
            # rejected while EMI mode is active.  A session interrupted by
            # E-stop or a crash may leave EMI mode engaged on the controller,
            # silently blocking all subsequent move_j commands.  emi_end() =
            # emi_stop + buffer off + emi_enable(False); force it off here.
            if self.clear_emi_on_connect:
                for robot in self.robots.values():
                    try:
                        robot.emi_end(timeout=3000)
                    except Exception:
                        pass
            self._connected = True
            if self.auto_power_on:
                for robot_id in self.robot_ids:
                    self.set_power(robot_id, True)

    def robot(self, robot_id: int):
        if not self._connected or robot_id not in self.robots:
            raise RuntimeError(f"Robot {robot_id} is not connected")
        return self.robots[robot_id]

    def set_power(self, robot_id: int, enabled: bool) -> None:
        with self._lock:
            if not self._connected:
                raise RuntimeError("Robot controller is not connected")
            self.controller.set_power_enable(bool(enabled), int(robot_id))
            if enabled:
                self._powered_ids.add(int(robot_id))
            else:
                self._powered_ids.discard(int(robot_id))

    def stop(self, robot_id: int) -> None:
        with self._lock:
            robot = self.robot(robot_id)
            try:
                robot.emi_stop(timeout=0)
            except Exception:
                pass
            try:
                robot.emi_end(timeout=0)
            except Exception:
                pass
            try:
                robot.abort(timeout=0)
            except Exception:
                pass

    def disconnect(self, power_off: bool = False, stop_emi: bool = True) -> None:
        with self._lock:
            if self.controller is None:
                return
            # Readers use read_lock instead of this lock (so a move does not
            # stall /joint_states).  Take it before tearing the session down
            # so no read is in flight against a destroyed controller.
            with self._read_lock:
                for robot_id in tuple(self.robots):
                    try:
                        if stop_emi:
                            self.stop(robot_id)
                        else:
                            robot = self.robot(robot_id)
                            try:
                                robot.move_stop_jog(timeout=0)
                            except Exception:
                                pass
                            try:
                                robot.abort(timeout=0)
                            except Exception:
                                pass
                    except Exception:
                        pass
                if power_off:
                    for robot_id in tuple(self._powered_ids):
                        try:
                            self.set_power(robot_id, False)
                        except Exception:
                            pass
                # logout and disconnect must each run independently: if logout
                # raises (e.g. on a wedged session), skipping disconnect would
                # leave the TCP connection held open, blocking every future
                # reconnect to the controller (connect then fails with -20035).
                try:
                    self.controller.logout()
                except Exception:
                    pass
                try:
                    self.controller.disconnect()
                except Exception:
                    pass
                finally:
                    self._connected = False
                    self.robots = {}
                    self.controller = None

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *_args):
        self.disconnect()


class PallasRobot:
    """Radian-based high-level API for one robot in a session."""

    def __init__(self, session: PallasControllerSession, robot_id: int):
        self.session = session
        self.robot_id = int(robot_id)

    @property
    def vendor_robot(self):
        return self.session.robot(self.robot_id)

    def get_snapshot(self) -> RobotSnapshot:
        with self.session.read_lock:
            robot = self.vendor_robot
            joint_pos = _location_j_to_list(robot.get_joint_pos())
            velocities = list(robot.get_joint_speed())
            cartesian = list(robot.get_cartesian_pos().toList())
            try:
                state = list(robot.get_state())
            except Exception:
                state = []
            try:
                mode = int(robot.get_mode())
            except Exception:
                mode = 0
            return RobotSnapshot(
                joints=joint_pos,
                velocities=(velocities + [0.0] * 12)[:12],
                cartesian=(cartesian + [0.0] * 10)[:10],
                mode=mode,
                state=state,
            )

    def get_joint_positions(self) -> list[float]:
        with self.session.read_lock:
            return _location_j_to_list(self.vendor_robot.get_joint_pos())

    def get_cartesian_position(self) -> list[float]:
        """Return native TCP pose ``[X, Y, Z, Yaw, Pitch, Roll, ...]``.

        With the session's ``set_data_unit(False)`` configuration, the API
        documents Cartesian translations in millimetres and angles in radians.
        """
        with self.session.read_lock:
            values = list(self.vendor_robot.get_cartesian_pos().toList())
        if len(values) < 6:
            raise RuntimeError(
                f'controller returned {len(values)} Cartesian values; expected at least 6')
        return [float(value) for value in values[:6]]

    def get_cartesian_position_full(self) -> list[float]:
        """Return the full controller Location list (pose + config + ext axes)."""
        with self.session.read_lock:
            values = list(self.vendor_robot.get_cartesian_pos().toList())
        return [float(value) for value in values]

    def get_cartesian_from_joints(self) -> list[float]:
        """Controller-side forward kinematics: to_cartesian(current joints).

        The direct get_cartesian_pos read was observed to return a near-identity
        orientation that ignores J6; this separate SDK path is the candidate
        correct source for the flange/TCP orientation.
        """
        with self.session.read_lock:
            joints = self.vendor_robot.get_joint_pos()
            location = self.vendor_robot.to_cartesian(joints)
        return [float(value) for value in location.toList()]

    def get_tool_frame(self) -> dict:
        """Return the controller's active tool frame (read-only diagnostic)."""
        with self.session.lock:
            tool = self.vendor_robot.get_tool()
        return {
            'index': int(getattr(tool, 'index', -1)),
            'xyz': [float(tool.x), float(tool.y), float(tool.z)],
            'zyz_deg': [float(tool.yaw), float(tool.pitch), float(tool.roll)],
        }

    def get_frame_type(self) -> int:
        """Return the controller's active Cartesian frame type."""
        with self.session.lock:
            return int(self.vendor_robot.get_frame_type())

    def get_userframe(self) -> dict:
        """Return the controller's active user frame (read-only diagnostic)."""
        with self.session.lock:
            userframe = self.vendor_robot.get_userframe()
        return {
            'index': int(getattr(userframe, 'index', -1)),
            'xyz': [float(userframe.x), float(userframe.y), float(userframe.z)],
            'zyz_deg': [float(userframe.yaw), float(userframe.pitch),
                        float(userframe.roll)],
        }

    def get_joint_velocities(self) -> list[float]:
        with self.session.read_lock:
            return list(self.vendor_robot.get_joint_speed())

    def get_cartesian_force(self, timeout_ms: int = 200) -> list[float]:
        """Return tool Cartesian wrench as ``[Fx,Fy,Fz,Mx,My,Mz]``."""
        with self.session.read_lock:
            values = list(self.vendor_robot.get_cartesian_force(
                timeout=int(timeout_ms)))
        if len(values) < 6:
            raise RuntimeError(
                f'controller returned {len(values)} Cartesian-force values; expected 6')
        return [float(value) for value in values[:6]]

    @staticmethod
    def _force_vector(values, name: str) -> list[float]:
        result = [float(value) for value in values]
        if len(result) != 6:
            raise ValueError(f'{name} expects six values')
        if not all(math.isfinite(value) for value in result):
            raise ValueError(f'{name} contains a non-finite value')
        return result

    def enable_force_mode(
        self,
        *,
        frame: int,
        selector,
        wrench,
        limit,
        source: int = 1,
        duration_sec: int = 0,
        method: int = 1,
        distance_mm: float = 0.0,
        control_mode: int = 2,
    ) -> None:
        """Enable controller-owned force/impedance control.

        This is deliberately a controller-side mode, not a host-timed ServoJ
        loop.  ``source=1`` selects the robot's F/T feedback path and
        ``method=1`` selects the SDK's impedance implementation.
        """
        selectors = [bool(value) for value in selector]
        if len(selectors) != 6:
            raise ValueError('selector expects six values')
        wrench_values = self._force_vector(wrench, 'wrench')
        limit_values = self._force_vector(limit, 'limit')
        if frame not in (0, 1):
            raise ValueError('frame must be 0 (base) or 1 (tool)')
        if source != 1:
            raise ValueError('real force mode requires source=1 (F/T sensor)')
        if method != 1:
            raise ValueError('real force mode requires method=1 (impedance)')
        if control_mode not in (1, 2):
            raise ValueError('control_mode must be 1 (force) or 2 (hybrid)')
        if duration_sec <= 0:
            raise ValueError('duration_sec must be positive for real force mode')
        if not any(abs(value) > 1e-9 for value in wrench_values):
            raise ValueError('at least one force/torque target must be non-zero')
        if not any(value > 0.0 for value in limit_values):
            raise ValueError('at least one Cartesian speed limit must be positive')
        for index, force in enumerate(wrench_values[:3]):
            if force != 0.0 and not selectors[index]:
                raise ValueError(
                    'a force-controlled Cartesian axis must enable its selector '
                    'so the controller applies the configured speed limit')
        with self.session.lock:
            result = int(self.vendor_robot.set_force_mode_param(
                int(frame), selectors, wrench_values, limit_values,
                int(source), int(duration_sec), int(method),
                float(distance_mm)))
            if result != 0:
                raise RuntimeError(f'set_force_mode_param failed with error {result}')
            # Mode 1 is pure force control: the controller rejects later
            # MoveJ commands, so a contact-established grasp cannot execute
            # its collision-checked lift.  Mode 2 is the documented
            # force/position hybrid: the selected TCP axis remains force
            # controlled while the remaining axes accept the lift MoveJ.
            result = int(self.vendor_robot.set_force_mode(int(control_mode)))
        if result != 0:
            raise RuntimeError(f'set_force_mode(enable) failed with error {result}')

    def disable_force_mode(self) -> None:
        """Return the controller to normal motion mode after force control."""
        with self.session.lock:
            result = int(self.vendor_robot.set_force_mode(0))
        if result != 0:
            raise RuntimeError(f'set_force_mode(disable) failed with error {result}')

    def require_collision_protection(self, sensitivity: int) -> None:
        """Enable and verify the controller-side collision stop."""
        if not 1 <= int(sensitivity) <= 100:
            raise ValueError('collision sensitivity must be within 1..100')
        with self.session.lock:
            result = int(self.vendor_robot.set_collision_protection(1))
            if result != 0:
                raise RuntimeError(
                    f'set_collision_protection failed with error {result}')
            result = int(self.vendor_robot.set_collision_sensitivity(
                int(sensitivity)))
            if result != 0:
                raise RuntimeError(
                    f'set_collision_sensitivity failed with error {result}')
            enabled = bool(self.vendor_robot.get_collision_protection())
            actual_sensitivity = int(
                self.vendor_robot.get_collision_sensitivity())
        if not enabled or actual_sensitivity < int(sensitivity):
            raise RuntimeError(
                'controller collision protection verification failed: '
                f'enabled={enabled}, sensitivity={actual_sensitivity}')

    def set_power(self, enabled: bool) -> None:
        self.session.set_power(self.robot_id, enabled)

    def _ensure_move_mode(self) -> None:
        """Bring the controller back to normal Move mode if a previous
        session left it in free-drive (drag) or force mode.  Free drive
        can only be switched off while the operate mode is Manual."""
        if int(self.vendor_robot.get_mode()) == 0:
            return
        try:
            self.vendor_robot.set_operate_mode(2)   # Manual
        except Exception:
            pass
        try:
            self.vendor_robot.set_free_drive_mode(0)
        except Exception:
            pass
        self.vendor_robot.set_operate_mode(1)       # Auto

    def move_joints(
        self,
        joints: Iterable[float],
        speed_percent: Optional[float] = None,
        timeout_ms: int = 600000,
        preserve_force_mode: bool = False,
    ) -> None:
        """Controller-planned PTP move, the same motion path as the pendant.

        The controller interpolates internally, so unlike the EMI servo stream
        there is no host-side timing requirement and no servo-following risk
        from send-interval jitter.  Units follow ``set_data_unit`` (radians).
        """
        values = [float(value) for value in joints]
        if len(values) != 6:
            raise ValueError("move_joints expects six joint values")
        location_j = self.session._sdk.LocationJ(*values)
        with self.session.lock:
            if not preserve_force_mode:
                # Macro motion commands are only executed in auto mode; make
                # sure the controller is not left in manual/teach mode by the
                # pendant, then clear any residual free-drive/force state.
                if int(self.vendor_robot.get_operate_mode()) != 1:
                    self.vendor_robot.set_operate_mode(1)
                self._ensure_move_mode()
            if speed_percent is not None:
                self.vendor_robot.set_speed(float(speed_percent))
            try:
                result = int(
                    self.vendor_robot.move_j(
                        location_j, timeout=int(timeout_ms)))
            except Exception as exc:
                # One recovery attempt per known failure class, then retry.
                text = str(exc)
                if '5021' in text and not preserve_force_mode:
                    self._ensure_move_mode()
                elif '5176' in text:
                    # 'High power not ready': the servo stage was cut
                    # (typically after a drag-speed alarm); a full power
                    # cycle re-arms it.
                    self.session.set_power(self.robot_id, False)
                    time.sleep(1.0)
                    self.session.set_power(self.robot_id, True)
                    time.sleep(3.0)
                else:
                    raise
                result = int(
                    self.vendor_robot.move_j(
                        location_j, timeout=int(timeout_ms)))
        if result != 0:
            raise RuntimeError(f'move_j failed with error {result}')
        # ``move_j`` returning zero only means the controller accepted the
        # macro command.  It does *not* prove that the arm reached the target.
        # Submitting the next waypoint at that point floods the controller and
        # lets the two independent arms drift through different portions of a
        # nominally synchronized MoveIt trajectory.  Wait on the documented
        # controller-side end-of-motion primitive before releasing this
        # waypoint to the driver/action layer.
        #
        # This wait holds the exclusive session lock for the whole move.  It
        # must not block joint-state publishing: read-only queries use the
        # separate ``read_lock`` and keep streaming while the macro channel is
        # busy (verified on the controller: 50/50 concurrent reads during a
        # move, 56 ms worst gap).
        with self.session.lock:
            eom_result = int(self.vendor_robot.move_wait_for_eom())
        if eom_result != 0:
            raise RuntimeError(
                f'move_j end-of-motion wait failed with error {eom_result}')

    def stop(self) -> None:
        self.session.stop(self.robot_id)

    _JOG_DIRECTIONS = frozenset(
        ('X', 'Y', 'Z', 'Yaw', 'Pitch', 'Roll',
         'J1', 'J2', 'J3', 'J4', 'J5', 'J6'))

    def set_speed_override(self, percent: float) -> None:
        """Set the robot speed override (percent, <=100). Jog % scales on top."""
        value = float(percent)
        if not 0.0 < value <= 100.0:
            raise ValueError('speed override must be within (0, 100]')
        with self.session.lock:
            self.vendor_robot.set_speed(value)

    def set_jog_frame(self, frame: int) -> None:
        """Select the jog frame: 1=Joint,2=World,3=Tool,4=User,5=Base."""
        if frame not in (1, 2, 3, 4, 5):
            raise ValueError('jog frame must be 1..5')
        with self.session.lock:
            self.vendor_robot.set_frame_type(int(frame))

    def configure_jog(self, mode: int, step_distance_mm: Optional[float] = None) -> None:
        """Enable the controller's native Jog mode.

        ``mode`` is 0 for continuous and 1 for step Jog.  The SDK documents
        ``set_jog_distance`` in millimetres; consequently it is only sent for
        step mode and is primarily meaningful for Cartesian directions.
        """
        if mode not in (0, 1):
            raise ValueError('jog mode must be 0 (continuous) or 1 (step)')
        if step_distance_mm is not None:
            if mode != 1:
                raise ValueError('step_distance_mm is valid only in step Jog mode')
            if not math.isfinite(float(step_distance_mm)) or step_distance_mm <= 0.0:
                raise ValueError('step_distance_mm must be finite and greater than zero')
        with self.session.lock:
            self.vendor_robot.set_jog_mode(int(mode), True)
            if step_distance_mm is not None:
                self.vendor_robot.set_jog_distance(float(step_distance_mm))

    def move_along(self, direction: str, speed: float, timeout_ms: int) -> None:
        """Run native controller Jog in one documented direction (no EMI)."""
        if direction not in self._JOG_DIRECTIONS:
            raise ValueError(f'unsupported jog direction: {direction}')
        if not math.isfinite(float(speed)) or speed == 0.0:
            raise ValueError('jog speed must be finite and non-zero')
        if int(timeout_ms) < 0:
            raise ValueError('jog timeout_ms cannot be negative')
        with self.session.lock:
            self.vendor_robot.move_along(
                direction, float(speed), timeout_ms=int(timeout_ms))

    def stop_jog(self, mode: int = 0) -> None:
        """Stop native Jog and disable Jog mode without touching EMI."""
        if mode not in (0, 1):
            raise ValueError('jog mode must be 0 (continuous) or 1 (step)')
        with self.session.lock:
            try:
                self.vendor_robot.move_stop_jog(timeout=0)
            finally:
                self.vendor_robot.set_jog_mode(int(mode), False)

    def abort(self) -> None:
        with self.session.lock:
            self.vendor_robot.abort(timeout=0)

    def clear_alarm(self, axis: int = 0) -> None:
        with self.session.lock:
            self.session.controller.clear_alarm(self.robot_id, int(axis), 1)

    def set_free_drive(self, enabled: bool) -> None:
        with self.session.lock:
            self.vendor_robot.set_free_drive_mode(int(bool(enabled)))

    def get_mode(self) -> int:
        """Control mode: 0=normal Move, 1=free-drive drag, 2=force."""
        with self.session.read_lock:
            return int(self.vendor_robot.get_mode())

    def get_operate_mode(self) -> int:
        with self.session.read_lock:
            return int(self.vendor_robot.get_operate_mode())

    def set_operate_mode(self, mode: int) -> None:
        with self.session.lock:
            self.vendor_robot.set_operate_mode(int(mode))

    def set_do(self, index: int, value: bool) -> None:
        with self.session.lock:
            self.session.controller.set_do(int(index), bool(value))

    def get_dio(self, index: int) -> bool:
        with self.session.lock:
            return bool(self.session.controller.get_dio(int(index)))

    def set_ao(self, index: int, value: float) -> None:
        with self.session.lock:
            self.session.controller.set_ao(int(index), float(value))

    def get_aio(self, index: int) -> float:
        with self.session.lock:
            return float(self.session.controller.get_aio(int(index)))


class MockRobotBackend:
    """Small deterministic backend used by tests without a controller."""

    def __init__(self):
        self.connected = False
        self.powered = False
        self.joints = [0.0] * 6

    def connect(self):
        self.connected = True

    def disconnect(self, power_off: bool = False):
        self.connected = False
        self.powered = False

    def get_joint_positions(self):
        return list(self.joints)

    def set_power(self, enabled: bool):
        self.powered = bool(enabled)

    def get_joint_velocities(self):
        return [0.0] * 6

    def enable_force_mode(self, **_kwargs):
        if not self.connected:
            raise RuntimeError('mock backend is not connected')

    def disable_force_mode(self):
        if not self.connected:
            raise RuntimeError('mock backend is not connected')

    def move_joints(
        self, joints, speed_percent=None, timeout_ms=600000,
        preserve_force_mode=False,
    ):
        joints = [float(value) for value in joints]
        if len(joints) != 6:
            raise ValueError("move_joints expects six joint values")
        deltas = [abs(t - c) for t, c in zip(joints, self.joints)]
        duration = max(0.5, max(deltas) / 0.1) if max(deltas) else 0.5
        steps = max(2, int(duration / 0.05))
        start = list(self.joints)
        for index in range(1, steps + 1):
            self.joints = [
                c + (t - c) * index / steps for t, c in zip(joints, start)]
            time.sleep(min(0.05, duration / steps))
        self.joints = list(joints)

    def stop(self):
        pass
