#!/usr/bin/env python3
"""归位工具：统一从posetrue.yaml读取init_poseture预设姿态供复位流程使用。"""

import math
import os

import yaml
from ament_index_python.packages import get_package_share_directory

POSE_PACKAGE = 'ms6mt_description'
POSE_RELATIVE = os.path.join('config', 'posetrue.yaml')

# Joint name order used by the replay / reset pipelines (URDF joint names).
JOINT_NAMES = {
    'left': [f'left_J{i}_Joint' for i in range(1, 7)],
    'right': [f'right_J{i}_Joint' for i in range(1, 7)],
}


def load_named_pose(pose_name: str) -> dict:
    """Return a named preset as ``{URDF joint name: radians}``.

    Values in ``posetrue.yaml`` are expressed in degrees; they are converted to
    radians here so callers can feed them straight into a
    ``FollowJointTrajectory`` goal (radians, matching the real driver).
    """
    share = get_package_share_directory(POSE_PACKAGE)
    with open(os.path.join(share, POSE_RELATIVE), 'r', encoding='utf-8') as handle:
        data = yaml.safe_load(handle)
    pose = data['poses'][pose_name]
    return {name: math.radians(value) for name, value in pose.items()}


def load_init_poseture() -> dict:
    """Return the ``init_poseture`` preset in radians."""
    return load_named_pose('init_poseture')


def init_pose_for(side: str):
    """Return ``(joint_names, positions)`` for one arm, ordered J1..J6."""
    pose = load_init_poseture()
    names = JOINT_NAMES[side]
    missing = [name for name in names if name not in pose]
    if missing:
        raise KeyError(f'init_poseture missing {side} joint(s): {missing}')
    return names, [pose[name] for name in names]


def named_pose_for(pose_name: str, side: str):
    """Return ``(joint_names, positions)`` for a named preset and arm."""
    pose = load_named_pose(pose_name)
    names = JOINT_NAMES[side]
    missing = [name for name in names if name not in pose]
    if missing:
        raise KeyError(f'{pose_name} missing {side} joint(s): {missing}')
    return names, [pose[name] for name in names]
