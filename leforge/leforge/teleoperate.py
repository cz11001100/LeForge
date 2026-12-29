# Copyright 2025 The HuggingFace Inc. team. All rights reserved.
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

import logging
import math
import queue
import threading
import time
from typing import Any, Literal

from pydantic import BaseModel

from lerobot.teleoperators.so_leader import SO101Leader, SO101LeaderConfig

from .joint_sliders import JointSliderTeleop, joint_control_payload
from .keyboard_ee import (
    TELEOP_MODE_JOINT_SLIDERS,
    TELEOP_MODE_KEYBOARD_EE,
    TELEOP_MODE_KEYBOARD_JOINT,
    TELEOP_MODE_LEADER,
    TELEOP_MODE_SIM_EXPERT,
    build_keyboard_ee_pipeline,
    make_keyboard_ee_teleop,
    normalize_teleop_mode,
)
from .keyboard_joint import build_keyboard_joint_pipeline, make_keyboard_joint_teleop
from .robot_factory import (
    ROBOT_BACKEND_HARDWARE,
    ROBOT_BACKEND_SIM,
    create_robot,
    normalize_robot_backend,
)
from .utils.config import (
    setup_calibration_files,
    setup_follower_calibration_file,
    setup_leader_calibration_file,
)
from .utils.devices import safe_disconnect_device

logger = logging.getLogger(__name__)

# Global variables for teleoperation state
teleoperation_active = False
teleoperation_thread: threading.Thread | None = None
current_robot = None
current_teleop = None
current_teleop_mode: str = TELEOP_MODE_LEADER
current_backend: Literal["hardware", "sim", "ms6mt"] = ROBOT_BACKEND_HARDWARE
# Last accepted request, so a mode switch can restart the same session.
_last_request: "TeleoperateRequest | None" = None
# Guards the start path; the worker owns disconnect so stop() does not race.
_state_lock = threading.Lock()
_session_generation = 0
_reset_requests: queue.Queue[int | None] = queue.Queue()
# Sim-only recovery: put the task balls back without resetting the arm.
_ball_reset_requests: queue.Queue[bool] = queue.Queue()
# The browser page blurs when the user switches windows; releases can be lost
# there, leaving a key stuck down. The page asks us to clear the held-key state.
_release_keys_requests: queue.Queue[bool] = queue.Queue()


class TeleoperateRequest(BaseModel):
    # Hardware fields are optional at the schema level because SimRobot has no
    # serial follower.  The handler validates the subset each backend needs.
    leader_port: str = ""
    follower_port: str = ""
    leader_config: str = ""
    follower_config: str = ""
    ema_alpha: float | None = None  # EMA low-pass filter for jitter reduction
    teleop_mode: str = TELEOP_MODE_LEADER
    backend: Literal["hardware", "sim", "ms6mt"] = ROBOT_BACKEND_HARDWARE
    robot_model: Literal["so101"] = "so101"  # Legacy API serves only SO-101.
    sim_env: str = ""  # empty/builtin resolves to the vendored SO-101 scene
    sim_task_id: int | None = None
    sim_task: str = ""
    # Interactive teleop must not freeze when the eval-oriented 400-step cap hits.
    sim_episode_length: int = 1_000_000


def get_joint_positions_from_robot(robot, observation: dict | None = None) -> dict[str, float]:
    """
    Extract current joint positions from the robot and convert to URDF joint format.

    lerobot drives the SO-101 with ``use_degrees=True`` by default, so each
    ``observation["<motor>.pos"]`` is already the joint angle in degrees relative
    to the calibration center — which is also the URDF's zero pose. The URDF
    joint value is therefore just that angle converted to radians, for every
    joint. (The gripper reports 0–100 rather than degrees, but that range lands
    inside the Jaw limit, matching the open/closed sweep.)

    Args:
        robot: The robot instance (SO101Follower)

    Returns:
        Dictionary mapping URDF joint names to radian values
    """
    motor_to_urdf_mapping = {
        "shoulder_pan": "Rotation",
        "shoulder_lift": "Pitch",
        "elbow_flex": "Elbow",
        "wrist_flex": "Wrist_Pitch",
        "wrist_roll": "Wrist_Roll",
        "gripper": "Jaw",
    }

    try:
        if observation is None:
            observation = robot.get_observation()

        joint_positions: dict[str, float] = {}
        debug_rows = []
        for motor_name, urdf_joint_name in motor_to_urdf_mapping.items():
            motor_key = f"{motor_name}.pos"
            if motor_key not in observation:
                logger.warning(f"Motor {motor_key} not found in observation")
                joint_positions[urdf_joint_name] = 0.0
                continue

            angle_degrees = observation[motor_key]
            joint_positions[urdf_joint_name] = angle_degrees * math.pi / 180.0
            debug_rows.append(f"{motor_name:14s} {angle_degrees:+8.2f}° → {urdf_joint_name:11s}")

        # Throttled debug print (~once per second at 20 Hz broadcast).
        now = time.time()
        if now - getattr(get_joint_positions_from_robot, "_last_log", 0) > 1.0:
            get_joint_positions_from_robot._last_log = now
            logger.info("[joint-debug]\n  " + "\n  ".join(debug_rows))

        return joint_positions

    except Exception as e:
        logger.error(f"Error getting joint positions: {e}")
        return dict.fromkeys(motor_to_urdf_mapping.values(), 0.0)


def _safe_disconnect(device) -> None:
    """Disconnect a robot/teleop device, swallowing (but logging) any error.

    Used on the connection-failure cleanup path so one device's failure can't
    leave the other holding its serial port open.
    """
    safe_disconnect_device(device, logger)


def _ordered_camera_names(robot) -> list[str]:
    """Keep the SO-101 preview order stable across hardware and EnvHub."""
    names = list(robot.cameras.keys())
    preferred = [name for name in ("up", "side", "wrist") if name in names]
    return preferred + sorted(set(names) - set(preferred))


def _validate_teleoperation_request(request: TeleoperateRequest, mode: str, backend: str) -> str | None:
    """Return a user-facing error when the selected backend lacks inputs."""
    if mode == TELEOP_MODE_JOINT_SLIDERS and backend != ROBOT_BACKEND_SIM:
        return "Joint slider control only drives the simulator."
    if mode == TELEOP_MODE_SIM_EXPERT:
        from .sim_runtime import resolve_robot_scene, scene_profile

        if backend != ROBOT_BACKEND_SIM:
            return "脚本专家仅可用于仿真。"
        try:
            profile = scene_profile(resolve_robot_scene(request.sim_env, request.sim_task))
        except ValueError as exc:
            return str(exc)
        if (request.sim_task or profile.default_task) not in profile.expert_tasks:
            return "脚本专家需要本地仿真场景的抓取任务。"
        return None
    if backend == ROBOT_BACKEND_HARDWARE:
        required = {
            "leader port": request.leader_port,
            "follower port": request.follower_port,
            "leader calibration": request.leader_config,
            "follower calibration": request.follower_config,
        }
        if mode != TELEOP_MODE_LEADER:
            required.pop("leader port")
            required.pop("leader calibration")
        missing = [name for name, value in required.items() if not value]
        if missing:
            return f"Hardware teleoperation requires: {', '.join(missing)}."
        return None

    if mode == TELEOP_MODE_LEADER and (not request.leader_port or not request.leader_config):
        return "Leader teleoperation of the simulator requires a leader port and calibration."
    return None


def _drain_ball_reset_requests() -> None:
    while True:
        try:
            _ball_reset_requests.get_nowait()
        except queue.Empty:
            break
    while True:
        try:
            _release_keys_requests.get_nowait()
        except queue.Empty:
            return


def _drain_reset_requests() -> None:
    while True:
        try:
            _reset_requests.get_nowait()
        except queue.Empty:
            return


def _is_current_session(session_id: int) -> bool:
    return _session_generation == session_id


def _clear_session_state(session_id: int) -> None:
    """Clear globals only if this worker still owns the active session."""
    global teleoperation_active, current_robot, current_teleop

    if not _is_current_session(session_id):
        return
    teleoperation_active = False
    current_robot = None
    current_teleop = None


def handle_start_teleoperation(request: TeleoperateRequest, websocket_manager=None) -> dict[str, Any]:
    """Start teleoperation and wait until the selected Robot is ready.

    Construction, connection and the control loop all run in the same worker.
    Besides keeping the API synchronous about startup failures, this matters for
    MuJoCo: offscreen render contexts are thread-affine, so the environment must
    not be created in the request thread and later stepped from another thread.
    """
    global teleoperation_active, teleoperation_thread, current_robot, current_teleop
    global current_teleop_mode, current_backend, _last_request, _session_generation

    from . import record as _record, replay as _replay, rollout as _rollout

    mode = normalize_teleop_mode(request.teleop_mode)
    backend = normalize_robot_backend(request.backend)
    if backend == "ms6mt":
        return {"success": False, "status_code": 400, "message": "MS6MT 请使用 原生机器人配置页，禁止通过 SO-101 工作流发送动作。"}

    with _state_lock:
        if teleoperation_active:
            return {"success": False, "message": "Teleoperation is already active"}
        if _record.recording_active:
            return {"success": False, "message": "Recording is currently active. Stop it first."}
        if _rollout.inference_active:
            return {"success": False, "message": "Inference is currently active. Stop it first."}
        if _replay.replay_active:
            return {"success": False, "message": "Dataset replay is currently active. Stop it first."}
        if teleoperation_thread is not None and teleoperation_thread.is_alive():
            return {"success": False, "message": "The previous teleoperation session is still stopping. Try again shortly."}
        _session_generation += 1
        session_id = _session_generation
        _drain_reset_requests()
        _drain_ball_reset_requests()
        teleoperation_active = True

    validation_error = _validate_teleoperation_request(request, mode, backend)
    if validation_error:
        _clear_session_state(session_id)
        return {"success": False, "message": validation_error}

    logger.info(
        "Starting teleoperation (backend=%s, mode=%s) with leader port: %s, follower port: %s",
        backend,
        mode,
        request.leader_port,
        request.follower_port,
    )
    logger.info("EMA alpha received from frontend: %s", request.ema_alpha)

    startup_done = threading.Event()
    startup_result: dict[str, Any] = {}

    def teleoperation_worker():
        global teleoperation_active, current_robot, current_teleop
        global current_teleop_mode, current_backend

        robot = None
        teleop_device = None
        try:
            # Simulation never requires follower calibration. A physical leader
            # can still drive it, so only that device needs calibration setup.
            if backend == ROBOT_BACKEND_SIM:
                follower_config_name = ""
                leader_config_name = (
                    setup_leader_calibration_file(request.leader_config)
                    if mode == TELEOP_MODE_LEADER
                    else ""
                )
            elif mode != TELEOP_MODE_LEADER:
                leader_config_name = ""
                follower_config_name = setup_follower_calibration_file(request.follower_config)
            else:
                leader_config_name, follower_config_name = setup_calibration_files(
                    request.leader_config, request.follower_config
                )

            logger.info("Initializing Robot backend %s...", backend)
            episode_length = request.sim_episode_length
            if mode == TELEOP_MODE_SIM_EXPERT and "sim_episode_length" not in request.model_fields_set:
                # Bound automatic retries on a missed grasp. Manual sessions
                # keep their long interactive horizon.
                episode_length = 400
            robot = create_robot(
                backend=backend,
                follower_port=request.follower_port,
                follower_config_name=follower_config_name,
                ema_alpha=request.ema_alpha,
                sim_env=request.sim_env,
                sim_task_id=request.sim_task_id,
                sim_task=request.sim_task,
                sim_episode_length=episode_length,
            )
            if mode == TELEOP_MODE_KEYBOARD_EE:
                teleop_device = make_keyboard_ee_teleop()
            elif mode == TELEOP_MODE_KEYBOARD_JOINT:
                teleop_device = make_keyboard_joint_teleop()
            elif mode == TELEOP_MODE_SIM_EXPERT:
                from .sim_expert_teleop import make_sim_expert_teleop

                teleop_device = make_sim_expert_teleop(robot)
            elif mode == TELEOP_MODE_JOINT_SLIDERS:
                teleop_device = JointSliderTeleop(robot)
            else:
                teleop_device = SO101Leader(
                    SO101LeaderConfig(port=request.leader_port, id=leader_config_name)
                )

            logger.info("Connecting Robot backend %s...", backend)
            try:
                robot.connect()
            except Exception as e:
                if backend == ROBOT_BACKEND_SIM:
                    raise RuntimeError(f"Could not start the simulation environment: {e}") from e
                raise RuntimeError(
                    f"Could not connect to the follower arm on {request.follower_port}. "
                    "Make sure it's plugged in and powered on, then try again."
                ) from e

            if mode == TELEOP_MODE_SIM_EXPERT:
                teleop_device.connect()
            elif mode == TELEOP_MODE_JOINT_SLIDERS:
                logger.info("Starting joint slider control...")
                teleop_device.connect()
                if not teleop_device.is_connected:
                    raise RuntimeError("Joint slider control could not read the simulated robot pose.")
            elif mode in (TELEOP_MODE_KEYBOARD_EE, TELEOP_MODE_KEYBOARD_JOINT):
                logger.info("Starting keyboard listener...")
                teleop_device.connect()
                if not teleop_device.is_connected:
                    raise RuntimeError(
                        "Keyboard teleoperation is unavailable: pynput needs an X11/Windows/macOS "
                        "desktop session (it cannot capture keys on Wayland or headless machines)."
                    )
            else:
                logger.info("Connecting to leader arm...")
                try:
                    teleop_device.bus.connect()
                except Exception as e:
                    raise RuntimeError(
                        f"Could not connect to the leader arm on {request.leader_port}. "
                        "Make sure it's plugged in and powered on, then try again."
                    ) from e
                teleop_device.bus.write_calibration(teleop_device.calibration)
                teleop_device.configure()

            action_pipeline = None
            if mode == TELEOP_MODE_KEYBOARD_EE:
                logger.info("Building keyboard -> IK pipeline...")
                action_pipeline = build_keyboard_ee_pipeline(robot)
            elif mode == TELEOP_MODE_KEYBOARD_JOINT:
                logger.info("Building keyboard -> joint pipeline...")
                action_pipeline = build_keyboard_joint_pipeline(robot)
            elif mode == TELEOP_MODE_SIM_EXPERT:
                from .sim_expert_teleop import build_sim_expert_pipeline

                action_pipeline = build_sim_expert_pipeline(robot)

            current_robot = robot
            current_teleop = teleop_device
            current_teleop_mode = mode
            current_backend = backend
            startup_result.update(
                success=True,
                cameras=_ordered_camera_names(robot),
            )
            startup_done.set()
            logger.info("Robot backend %s is ready", backend)

            def reset_sim_episode(seed: int | None = None) -> None:
                robot.start_episode(seed=seed)
                reset_pipeline = getattr(action_pipeline, "reset", None)
                if callable(reset_pipeline):
                    reset_pipeline()
                reset_teleop = getattr(teleop_device, "reset", None)
                if callable(reset_teleop):
                    reset_teleop()
                logger.info("SimRobot teleoperation episode reset (seed=%s)", seed)

        except Exception as e:
            _safe_disconnect(robot)
            _safe_disconnect(teleop_device)
            _clear_session_state(session_id)
            startup_result.update(success=False, message=str(e))
            startup_done.set()
            logger.error("Failed to start teleoperation: %s", e)
            return

        try:
            last_broadcast_time = 0
            broadcast_interval = 0.05  # 20 FPS
            # Simulation advances at its configured control rate; keyboard mode
            # also reads the follower every iteration for IK.
            loop_period = 1.0 / 30 if backend == ROBOT_BACKEND_SIM or action_pipeline is not None else 0.0

            while teleoperation_active and _is_current_session(session_id):
                loop_start = time.perf_counter()

                try:
                    _release_keys_requests.get_nowait()
                except queue.Empty:
                    pass
                else:
                    pressed = getattr(teleop_device, "current_pressed", None)
                    if isinstance(pressed, dict):
                        pressed.clear()
                        logger.info("Held keys cleared (page lost focus)")

                if backend == ROBOT_BACKEND_SIM:
                    try:
                        _ball_reset_requests.get_nowait()
                    except queue.Empty:
                        pass
                    else:
                        try:
                            reset_balls = getattr(robot, "reset_balls", None)
                            if callable(reset_balls):
                                reset_balls()
                                logger.info("SimRobot task balls respawned")
                        except Exception as e:
                            logger.warning("SimRobot ball recovery failed: %s", e)
                        continue
                    try:
                        seed = _reset_requests.get_nowait()
                    except queue.Empty:
                        seed = ...
                    if seed is not ...:
                        try:
                            reset_sim_episode(seed)
                        except Exception as e:
                            logger.warning("SimRobot teleoperation reset failed: %s", e)
                        continue
                    if robot.episode_ended:
                        try:
                            reset_sim_episode()
                            logger.info("SimRobot episode ended; interactive session auto-reset")
                        except Exception as e:
                            logger.warning("SimRobot automatic reset failed: %s", e)
                        continue

                if action_pipeline is not None:
                    obs = robot.get_observation()
                    action = action_pipeline((teleop_device.get_action(), obs))
                else:
                    obs = None
                    action = teleop_device.get_action()

                robot.send_action(action)

                current_time = time.time()
                if current_time - last_broadcast_time >= broadcast_interval:
                    try:
                        joint_positions = get_joint_positions_from_robot(robot, observation=obs)
                        joint_data = {
                            "type": "joint_update",
                            "joints": joint_positions,
                            "timestamp": current_time,
                        }
                        if websocket_manager and websocket_manager.active_connections:
                            websocket_manager.broadcast_joint_data_sync(joint_data)
                        last_broadcast_time = current_time
                    except Exception as e:
                        logger.error("Error broadcasting joint data: %s", e)

                if loop_period:
                    remaining = loop_period - (time.perf_counter() - loop_start)
                    if remaining > 0:
                        time.sleep(remaining)
                else:
                    time.sleep(0.001)
        except Exception as e:
            logger.error("Error during teleoperation loop: %s", e)
        finally:
            _safe_disconnect(robot)
            _safe_disconnect(teleop_device)
            logger.info("Teleoperation stopped")
            _clear_session_state(session_id)

    try:
        teleoperation_thread = threading.Thread(
            target=teleoperation_worker, name="teleoperation-worker", daemon=True
        )
        teleoperation_thread.start()
    except Exception as e:
        _clear_session_state(session_id)
        return {"success": False, "message": f"Could not start teleoperation worker: {e}"}

    if not startup_done.wait(timeout=60.0):
        teleoperation_active = False
        worker = teleoperation_thread
        if worker is not None:
            worker.join(timeout=5.0)
        _clear_session_state(session_id)
        return {
            "success": False,
            "message": "Teleoperation startup timed out. Check the device or simulation logs and try again.",
        }

    if not startup_result.get("success"):
        return {
            "success": False,
            "message": startup_result.get("message", "Teleoperation failed to start."),
        }

    _last_request = request.model_copy(update={"teleop_mode": mode, "backend": backend})

    return {
        "success": True,
        "message": "Teleoperation started successfully",
        "leader_port": request.leader_port,
        "follower_port": request.follower_port,
        "teleop_mode": mode,
        "backend": backend,
        "cameras": startup_result.get("cameras", []),
    }


def handle_stop_teleoperation() -> dict[str, Any]:
    """Handle stop teleoperation request.

    Signals the worker via `teleoperation_active = False` and waits for it to
    exit. The worker owns the disconnect call, so this avoids racing the
    serial bus from the request thread.
    """
    global teleoperation_active, teleoperation_thread

    with _state_lock:
        worker = teleoperation_thread
        if not teleoperation_active and not (worker is not None and worker.is_alive()):
            return {"success": False, "message": "No teleoperation session is active"}
        session_id = _session_generation
        teleoperation_active = False

    logger.info("Stop teleoperation triggered from web interface")
    if worker is not None and worker.is_alive():
        worker.join(timeout=5.0)
        if worker.is_alive():
            logger.warning("Teleoperation worker did not exit within 5s")
            return {
                "success": False,
                "status_code": 409,
                "message": "Teleoperation is still stopping. Wait a moment and retry.",
            }

    with _state_lock:
        if _is_current_session(session_id):
            teleoperation_thread = None
    return {"success": True, "message": "Teleoperation stopped successfully"}


def handle_teleoperation_status() -> dict[str, Any]:
    """Handle teleoperation status request."""
    cameras = _ordered_camera_names(current_robot) if current_robot is not None else []
    return {
        "teleoperation_active": teleoperation_active,
        "teleop_mode": current_teleop_mode,
        "backend": current_backend,
        "cameras": cameras,
        "available_controls": {
            "stop_teleoperation": teleoperation_active,
        },
        "message": "Teleoperation status retrieved successfully",
    }


def teleoperation_camera_feed_frames(cam_key: str, fps: float = 15.0):
    """Yield MJPEG frames from a SimRobot camera during teleoperation.

    ``SimRobot.get_observation()`` returns the latest rendered frames without
    advancing physics, so preview remains a passive observer of the control
    loop. Hardware previews continue to use their existing browser-camera path.
    """
    import cv2

    interval = 1.0 / fps
    while teleoperation_active:
        robot = current_robot
        if robot is None or current_backend != ROBOT_BACKEND_SIM:
            break
        if cam_key not in robot.cameras:
            break
        try:
            frame = robot.get_observation().get(cam_key)
            if frame is None:
                time.sleep(interval)
                continue
            bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)
            ok, buf = cv2.imencode(".jpg", bgr)
            if not ok:
                time.sleep(interval)
                continue
            yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + buf.tobytes() + b"\r\n"
        except Exception as e:
            logger.warning("teleoperation camera-feed %s: %s", cam_key, e)
            break
        time.sleep(interval)


class ResetTeleoperationRequest(BaseModel):
    seed: int | None = None


def handle_release_keys() -> dict[str, Any]:
    """Clear held keys after the page loses focus (stuck key recovery)."""
    if not teleoperation_active or current_teleop is None:
        return {"success": False, "message": "No active teleoperation session"}
    _release_keys_requests.put(True)
    return {"success": True, "message": "Held keys cleared"}


def handle_reset_ball() -> dict[str, Any]:
    """Recover balls knocked off the table without resetting the arm."""
    if not teleoperation_active or current_robot is None:
        return {"success": False, "message": "No active teleoperation session"}
    if current_backend != ROBOT_BACKEND_SIM:
        return {"success": False, "message": "Ball recovery is only available in simulation"}
    _ball_reset_requests.put(True)
    return {"success": True, "message": "Ball recovery requested"}


def handle_reset_teleoperation(request: ResetTeleoperationRequest) -> dict[str, Any]:
    """Request a SimRobot episode reset on the teleoperation worker thread."""
    if not teleoperation_active or current_robot is None:
        return {"success": False, "message": "No active teleoperation session"}
    if current_backend != ROBOT_BACKEND_SIM:
        return {"success": False, "message": "Episode reset is only available for SimRobot"}
    _reset_requests.put(request.seed)
    return {"success": True, "message": "Simulation reset requested", "seed": request.seed}


class JointTargetsRequest(BaseModel):
    joints: dict[str, float]


def handle_set_joint_targets(request: JointTargetsRequest) -> dict[str, Any]:
    """Apply absolute joint targets from the simulation page sliders."""
    if not teleoperation_active or current_robot is None:
        return {"success": False, "message": "No active teleoperation session."}
    if current_backend != ROBOT_BACKEND_SIM:
        return {"success": False, "message": "Joint targets are only available in simulation."}
    if current_teleop_mode != TELEOP_MODE_JOINT_SLIDERS or not isinstance(
        current_teleop, JointSliderTeleop
    ):
        return {"success": False, "message": "Switch the teleop mode to joint sliders first."}
    try:
        targets = current_teleop.set_targets(request.joints)
    except ValueError as exc:
        return {"success": False, "message": str(exc)}
    return {"success": True, "targets": targets}


def handle_joint_control_info() -> dict[str, Any]:
    """Expose slider bounds and home pose for the simulation control panel."""
    robot = current_robot if current_backend == ROBOT_BACKEND_SIM else None
    payload = joint_control_payload(robot)
    return {
        **payload,
        "teleop_mode": current_teleop_mode,
        "backend": current_backend,
        "active": bool(teleoperation_active and current_backend == ROBOT_BACKEND_SIM),
    }


class SetTeleopModeRequest(BaseModel):
    mode: str
    # Optional leader connection details so the simulation page can attach a
    # physical leader arm (or start in leader mode) without a saved robot record.
    leader_port: str | None = None
    leader_config: str | None = None


def handle_set_teleop_mode(
    request: SetTeleopModeRequest, websocket_manager=None
) -> dict[str, Any]:
    """Switch the global teleop mode.

    Both teleoperation and dataset recording read this setting. An active
    session is restarted in the new mode so the switch is not silently ignored
    until the next start; a stopped session only records the choice.
    """
    global current_teleop_mode

    mode = normalize_teleop_mode(request.mode)
    previous = current_teleop_mode
    if mode == TELEOP_MODE_SIM_EXPERT and teleoperation_active and current_backend != ROBOT_BACKEND_SIM:
        return {"success": False, "message": "请先切换到仿真环境，再启动脚本专家。"}

    def merged(base: "TeleoperateRequest") -> "TeleoperateRequest":
        updates: dict[str, Any] = {"teleop_mode": mode}
        if request.leader_port is not None:
            updates["leader_port"] = request.leader_port
        if request.leader_config is not None:
            updates["leader_config"] = request.leader_config
        return base.model_copy(update=updates)

    if not teleoperation_active:
        # The page that owns the switch is reachable only after a session
        # started, so a stopped session means a crashed/ended one: bring it
        # back in the new mode rather than leaving the user with a dead page.
        if _last_request is None:
            current_teleop_mode = mode
            return {
                "success": True,
                "mode": mode,
                "restarted": False,
                "message": "Teleop mode saved. It applies the next time teleoperation or recording starts.",
            }
        next_request = merged(_last_request)
        validation_error = _validate_teleoperation_request(
            next_request, mode, next_request.backend
        )
        if validation_error:
            return {
                "success": False,
                "mode": previous,
                "restarted": False,
                "message": validation_error,
            }
        result = handle_start_teleoperation(next_request, websocket_manager)
        if result.get("success"):
            current_teleop_mode = mode
        result["mode"] = mode if result.get("success") else previous
        result["restarted"] = bool(result.get("success"))
        return result

    if _last_request is None:
        return {"success": False, "message": "No previous teleoperation request to restart from."}

    params_changed = (
        request.leader_port is not None and request.leader_port != _last_request.leader_port
    ) or (
        request.leader_config is not None
        and request.leader_config != _last_request.leader_config
    )
    if mode == previous and not params_changed:
        return {"success": True, "mode": mode, "restarted": False, "message": "Teleop mode unchanged."}

    next_request = merged(_last_request)
    validation_error = _validate_teleoperation_request(
        next_request, mode, next_request.backend
    )
    if validation_error:
        return {
            "success": False,
            "mode": previous,
            "restarted": False,
            "message": validation_error,
        }

    previous_request = _last_request
    logger.info("Switching teleop mode %s -> %s; restarting session", previous, mode)
    stop_result = handle_stop_teleoperation()
    if not stop_result.get("success"):
        return {"success": False, "message": stop_result.get("message", "Could not stop the current session.")}

    result = handle_start_teleoperation(next_request, websocket_manager)
    if result.get("success"):
        current_teleop_mode = mode
        result["mode"] = mode
        result["restarted"] = True
        return result

    # A bad leader port must not leave the page dead: bring the previous input
    # back and report the new mode's error.
    logger.warning("Teleop mode switch to %s failed: %s", mode, result.get("message"))
    error_message = result.get("message", "")
    restore = handle_start_teleoperation(previous_request, websocket_manager)
    current_teleop_mode = previous
    result["mode"] = previous if restore.get("success") else mode
    result["restarted"] = False
    result["restored"] = bool(restore.get("success"))
    result["message"] = error_message or result.get("message", "")
    return result


class UpdateEmaRequest(BaseModel):
    ema_alpha: float | None = None


def handle_update_ema(request: UpdateEmaRequest) -> dict[str, Any]:
    """Update the EMA alpha for the active teleop session in real time."""
    if not teleoperation_active or current_robot is None:
        return {"success": False, "message": "No active teleoperation session"}

    if current_backend == ROBOT_BACKEND_SIM:
        logger.info("EMA alpha %s ignored for SimRobot", request.ema_alpha)
        return {
            "success": True,
            "ema_alpha": request.ema_alpha,
            "message": "SimRobot does not use hardware EMA; the environment's action smoothing remains unchanged.",
        }

    current_robot.set_ema_alpha(request.ema_alpha)
    logger.info("EMA alpha updated to %s", request.ema_alpha)
    return {"success": True, "ema_alpha": request.ema_alpha}


def handle_get_joint_positions() -> dict[str, Any]:
    """Handle get current robot joint positions request"""
    global current_robot

    if not teleoperation_active or current_robot is None:
        return {"success": False, "message": "No active teleoperation session"}

    try:
        joint_positions = get_joint_positions_from_robot(current_robot)
        return {"success": True, "joint_positions": joint_positions, "timestamp": time.time()}
    except Exception as e:
        logger.error(f"Error getting joint positions: {e}")
        return {"success": False, "message": f"Failed to get joint positions: {str(e)}"}
