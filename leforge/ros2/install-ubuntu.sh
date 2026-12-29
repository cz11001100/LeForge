#!/usr/bin/env bash
# Build the Linux ROS workspace separately from LeForge's Python 3.12 venv.
set -eo pipefail
ROS_WORKSPACE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROS_SETUP="${LEFORGE_ROS_SETUP:-/opt/ros/${ROS_DISTRO:-humble}/setup.bash}"
if [[ "$(uname -s)" != Linux ]]; then
    printf '%s\n' 'MS6MT ROS 安装仅适用于 Linux。' >&2
    exit 1
fi
if [[ ! -r "$ROS_SETUP" ]]; then
    printf '未找到 ROS 2 环境：%s\n' "$ROS_SETUP" >&2
    exit 1
fi
if ! command -v colcon >/dev/null; then
    printf '%s\n' '未找到 colcon，无法构建 MS6MT ROS 驱动。' >&2
    exit 1
fi
# ROS Humble's rclpy is built for the system Python, not LeForge's venv.
env -u PYTHONPATH -u VIRTUAL_ENV -u CONDA_PREFIX PATH=/usr/local/bin:/usr/bin:/bin \
    bash -c 'source "$1"; shift; exec colcon --log-base "$1/log" build --base-paths "$1/src" --build-base "$1/build" --install-base "$1/install" --packages-select ms6mt_robot_sdk' \
    bash "$ROS_SETUP" "$ROS_WORKSPACE"
printf '%s\n' 'MS6MT ROS 驱动已构建；尚未接入 LeForge 遥操作页面。'
