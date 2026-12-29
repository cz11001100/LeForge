#!/usr/bin/env python3
"""真机初始化：启动驱动，双臂复位到 init_poseture 后下电退出。"""

import os

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    IncludeLaunchDescription,
    RegisterEventHandler,
    Shutdown,
    TimerAction,
)
from launch.event_handlers import OnProcessExit
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def generate_launch_description():
    sdk_share = get_package_share_directory('ms6mt_robot_sdk')

    real_bringup = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(
            sdk_share, 'launch', 'real_bringup.launch.py')),
        launch_arguments={
            'left_controller_ip': LaunchConfiguration('left_controller_ip'),
            'right_controller_ip': LaunchConfiguration('right_controller_ip'),
            'enable_motion': LaunchConfiguration('enable_motion'),
            # reset_to_home explicitly controls power_on after the driver is
            # connected, so do not power on during SDK startup.
            'auto_power_on': 'false',
            'start_camera': 'false',
            'start_moveit': 'false',
            'power_off_on_shutdown': 'true',
        }.items(),
    )

    reset_node = Node(
        package='ms6mt_robot_sdk',
        executable='reset_to_home',
        name='reset_to_home',
        output='screen',
        parameters=[{
            'side': LaunchConfiguration('side'),
            'enable_motion': ParameterValue(
                LaunchConfiguration('enable_motion'), value_type=bool),
            'power_on': ParameterValue(
                LaunchConfiguration('power_on'), value_type=bool),
            'power_off_after': ParameterValue(
                LaunchConfiguration('power_off_after'), value_type=bool),
            'home_timeout': ParameterValue(
                LaunchConfiguration('home_timeout'), value_type=float),
            'timeout': ParameterValue(
                LaunchConfiguration('timeout'), value_type=float),
        }],
    )

    # Once reset_to_home returns (success or failure), stop the driver too.
    # real_bringup has power_off_on_shutdown=true as a second shutdown guard.
    stop_bringup = RegisterEventHandler(
        OnProcessExit(
            target_action=reset_node,
            on_exit=[Shutdown(reason='reset_to_home finished')],
        )
    )

    return LaunchDescription([
        DeclareLaunchArgument(
            'left_controller_ip', default_value='192.168.10.120'),
        DeclareLaunchArgument(
            'right_controller_ip', default_value='192.168.10.123'),
        DeclareLaunchArgument(
            'side', default_value='both',
            description='Arm to reset: left, right, or both'),
        DeclareLaunchArgument(
            'enable_motion', default_value='false',
            description='Permit physical motion'),
        DeclareLaunchArgument(
            'power_on', default_value='false',
            description='Enable servo power before the reset'),
        DeclareLaunchArgument(
            'power_off_after', default_value='true',
            description='Turn servo power off after reset exits'),
        DeclareLaunchArgument('home_timeout', default_value='60.0'),
        DeclareLaunchArgument('timeout', default_value='90.0'),
        DeclareLaunchArgument(
            'replay_start_delay', default_value='10.0',
            description='Wait for SDK controller connections'),
        real_bringup,
        stop_bringup,
        TimerAction(
            period=LaunchConfiguration('replay_start_delay'),
            actions=[reset_node],
        ),
    ])

