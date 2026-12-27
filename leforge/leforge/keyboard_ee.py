"""Keyboard end-effector teleoperation.

Turns the ``keyboard_ee`` teleoperator's Cartesian deltas into joint targets
through the same IK steps the upstream ``so100_to_so100_EE`` example uses, so
teleoperation and dataset recording can both drive the follower without a
leader arm.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from lerobot.model.kinematics import RobotKinematics
from lerobot.processor import (
    ProcessorStepRegistry,
    RobotAction,
    RobotActionProcessorStep,
    RobotObservation,
    RobotProcessorPipeline,
)
from lerobot.processor.converters import (
    robot_action_observation_to_transition,
    transition_to_robot_action,
)
from lerobot.robots.so_follower.robot_kinematic_processor import (
    EEBoundsAndSafety,
    EEReferenceAndDelta,
    GripperVelocityToJoint,
    InverseKinematicsEEToJoints,
)
from lerobot.teleoperators.keyboard import KeyboardEndEffectorTeleop, KeyboardEndEffectorTeleopConfig

TELEOP_MODE_LEADER = "leader"
TELEOP_MODE_KEYBOARD_EE = "keyboard_ee"
TELEOP_MODE_KEYBOARD_JOINT = "keyboard_joint"
TELEOP_MODE_SIM_EXPERT = "sim_expert"
TELEOP_MODE_JOINT_SLIDERS = "joint_sliders"
SO101_MOTOR_NAMES = (
    "shoulder_pan",
    "shoulder_lift",
    "elbow_flex",
    "wrist_flex",
    "wrist_roll",
    "gripper",
)


def normalize_teleop_mode(value: str | None) -> str:
    """Map an incoming mode string onto a known mode; anything else is leader."""
    if value in (
        TELEOP_MODE_KEYBOARD_EE,
        TELEOP_MODE_KEYBOARD_JOINT,
        TELEOP_MODE_SIM_EXPERT,
        TELEOP_MODE_JOINT_SLIDERS,
    ):
        return value
    return TELEOP_MODE_LEADER


def so101_urdf_path() -> Path:
    """Official SO101 URDF (motor joint names + ``gripper_frame_link``)."""
    return Path(__file__).resolve().parent / "assets" / "so101_new_calib.urdf"


class LeForgeKeyboardEE(KeyboardEndEffectorTeleop):
    """Keyboard EE teleoperator with ESC left to the web UI.

    The upstream ``_on_release`` disconnects on ESC. In LeForge ESC is the
    stop-recording shortcut, so disconnecting the listener there would kill the
    active session; the page already owns shutdown.
    """

    def _on_release(self, key):
        char = getattr(key, "char", None)
        self.event_queue.put((char if isinstance(char, str) else key, False))

    def get_action(self):
        action = super().get_action()
        # Upstream's left-Ctrl release path computes 0-1 = -1. Normalize any
        # released/invalid value to "stay" before the IK pipeline sees it.
        if action.get("gripper") not in (0, 1, 2):
            action["gripper"] = 1.0
        return action


def make_keyboard_ee_teleop() -> LeForgeKeyboardEE:
    return LeForgeKeyboardEE(KeyboardEndEffectorTeleopConfig(id="leforge_keyboard"))


@ProcessorStepRegistry.register("leforge_keyboard_ee_to_target")
@dataclass
class KeyboardEEToTarget(RobotActionProcessorStep):
    """Adapt ``{delta_x, delta_y, delta_z, gripper}`` to the EE-target schema.

    ``EEReferenceAndDelta`` expects an enabled flag, absolute-frame deltas and
    a discrete gripper velocity (0 close, 1 stay, 2 open).
    """

    def action(self, action: RobotAction) -> RobotAction:
        dx = float(action.pop("delta_x", 0.0))
        dy = float(action.pop("delta_y", 0.0))
        dz = float(action.pop("delta_z", 0.0))
        gripper = float(action.pop("gripper", 1.0))

        out = dict(action)
        out["enabled"] = bool(dx or dy or dz)
        out["target_x"] = dx
        out["target_y"] = dy
        out["target_z"] = dz
        # Keep orientation fixed: the parallel jaw only needs translation.
        out["target_wx"] = 0.0
        out["target_wy"] = 0.0
        out["target_wz"] = 0.0
        # GripperVelocityToJoint uses SO100's sign convention (larger joint
        # position = closed). SO101 uses 0=closed, 100=open, so swap the two
        # discrete endpoints before that processor integrates them.
        out["gripper_vel"] = {0.0: 2.0, 2.0: 0.0}.get(gripper, gripper)
        return out

    def transform_features(self, features):
        return features


def build_keyboard_ee_pipeline(
    robot,
    *,
    step_m: float = 0.005,
    max_step_m: float = 0.05,
) -> RobotProcessorPipeline[tuple[RobotAction, RobotObservation], RobotAction]:
    """Deltas -> EE target -> bounds -> gripper -> IK -> ``<motor>.pos`` joints."""
    # Both SO101Follower and SimRobot expose the same ``<motor>.pos`` action
    # schema, but a custom EnvHub may order them differently. FK/IK and the
    # gripper processor must use the URDF order, not dictionary insertion order.
    available = {name.removesuffix(".pos") for name in robot.action_features}
    if available != set(SO101_MOTOR_NAMES):
        raise ValueError(f"Keyboard EE requires SO101 motors {SO101_MOTOR_NAMES}, got {sorted(available)}")
    motor_names = list(SO101_MOTOR_NAMES)
    kinematics = RobotKinematics(
        urdf_path=str(so101_urdf_path()),
        target_frame_name="gripper_frame_link",
        joint_names=motor_names,
    )

    return RobotProcessorPipeline[tuple[RobotAction, RobotObservation], RobotAction](
        steps=[
            KeyboardEEToTarget(),
            EEReferenceAndDelta(
                kinematics=kinematics,
                end_effector_step_sizes={"x": step_m, "y": step_m, "z": step_m},
                motor_names=motor_names,
                use_latched_reference=False,
            ),
            EEBoundsAndSafety(
                end_effector_bounds={"min": [-1.0, -1.0, -1.0], "max": [1.0, 1.0, 1.0]},
                max_ee_step_m=max_step_m,
            ),
            GripperVelocityToJoint(discrete_gripper=True, motor_names=motor_names),
            InverseKinematicsEEToJoints(
                kinematics=kinematics,
                motor_names=motor_names,
                initial_guess_current_joints=False,
            ),
        ],
        to_transition=robot_action_observation_to_transition,
        to_output=transition_to_robot_action,
    )
