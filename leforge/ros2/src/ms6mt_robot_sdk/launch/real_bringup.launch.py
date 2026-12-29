#!/usr/bin/env python3
"""真机系统启动：真机驱动(FollowJointTrajectory)+相机+TF+MoveIt全套ROS图。

常用接口: ros2 launch ms6mt_robot_sdk real_bringup.launch.py
（运动默认解锁：上电后即可 Jog，无需额外安全勾选；
 只读检查场景可显式加 enable_motion:=false）
"""

import os
import subprocess

# WSL2: Fast-DDS multicast discovery is unreliable inside the NAT network;
# every ROS2 link in this stack is loopback-only (SDK talks TCP, D435 is
# USB), so pin DDS to localhost to keep topics flowing.  Hard override (not
# setdefault): ros_environment's env hook forces ROS_LOCALHOST_ONLY=0 on
# every `source`, so a setdefault would silently keep multicast mode.
os.environ['ROS_LOCALHOST_ONLY'] = '1'

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction, TimerAction)
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue


def _setup(context, *args, **kwargs):
    # Resolve robot ids and per-arm IPs through the launch context so they are
    # passed as proper arrays, not concatenated into a single string by
    # substitution.  LaunchConfiguration elements inside a parameter list are
    # string-joined by the launch system, so the IP pair must be built here
    # as a real Python list of strings (STRING_ARRAY parameter).
    left_ip = context.perform_substitution(LaunchConfiguration('left_controller_ip'))
    right_ip = context.perform_substitution(LaunchConfiguration('right_controller_ip'))
    left_id = int(context.perform_substitution(LaunchConfiguration('left_robot_id')))
    right_id = int(context.perform_substitution(LaunchConfiguration('right_robot_id')))
    description_share = get_package_share_directory('ms6mt_description')
    moveit_share = get_package_share_directory('ms6mt_moveit_config')
    hardware_share = get_package_share_directory('ms6mt_robot_sdk')
    xacro_file = os.path.join(description_share, 'urdf', 'ms6mt_dual_arm.urdf.xacro')
    robot_description = subprocess.check_output([
        'xacro', xacro_file,
        'include_camera:=true',
        'use_nominal_camera_extrinsics:=false',
        'use_calibrated_camera_mount:=true',
    ], text=True)

    driver = Node(
        package='ms6mt_robot_sdk',
        executable='ms6mt_real_driver',
        name='ms6mt_real_driver',
        output='screen',
        parameters=[
            os.path.join(hardware_share, 'config', 'real_robot.yaml'),
            {
                'controller_ips': [left_ip, right_ip],
                'controller_port': ParameterValue(
                    LaunchConfiguration('controller_port'), value_type=int),
                'robot_ids': [left_id, right_id],
                'enable_motion': ParameterValue(
                    LaunchConfiguration('enable_motion'), value_type=bool),
                'auto_power_on': ParameterValue(
                    LaunchConfiguration('auto_power_on'), value_type=bool),
                'power_off_on_shutdown': ParameterValue(
                    LaunchConfiguration('power_off_on_shutdown'), value_type=bool),
                'motion_backend': LaunchConfiguration('motion_backend'),
                'movej_speed_percent': ParameterValue(
                    LaunchConfiguration('movej_speed_percent'), value_type=float),
                'movej_max_speed_percent': ParameterValue(
                    LaunchConfiguration('movej_max_speed_percent'), value_type=float),
                # Percentage-speed motion (MoveJ and native Jog) is rejected
                # until a measured TCP bound is configured; 0.1 is a
                # deliberately conservative floor for low-speed teach/jog.
                'movej_certified_tcp_speed_mps': ParameterValue(
                    LaunchConfiguration('movej_certified_tcp_speed_mps'), value_type=float),
                'sdk_python_path': LaunchConfiguration('sdk_python_path'),
                'sdk_library_path': LaunchConfiguration('sdk_library_path'),
                'sdk_log_level': ParameterValue(
                    LaunchConfiguration('sdk_log_level'), value_type=int),
            },
        ],
    )
    state_publisher = Node(
        package='robot_state_publisher',
        executable='robot_state_publisher',
        name='robot_state_publisher',
        output='screen',
        parameters=[{'robot_description': robot_description}, {'use_sim_time': False}],
    )

    # Inlined RealSense driver node (single real bringup entry per the
    # engineering spec).  A numeric-looking serial must remain a ROS
    # string parameter; otherwise the driver rejects it as an INTEGER before
    # opening the D435.
    camera = Node(
        package='realsense2_camera',
        executable='realsense2_camera_node',
        namespace='',
        name='camera',
        output='screen',
        parameters=[{
            'serial_no': ParameterValue(
                LaunchConfiguration('camera_serial'), value_type=str),
            'json_file_path': LaunchConfiguration('camera_json_file'),
            'enable_depth': ParameterValue(
                LaunchConfiguration('camera_depth'), value_type=bool),
            'enable_color': True,
            'enable_infra1': False,
            'enable_infra2': False,
            # These are the realsense-ros parameters declared by the
            # installed driver (v4.58).  The shorter ``*.profile`` aliases
            # are silently ignored, leaving a camera-dependent default mode.
            'depth_module.depth_profile': LaunchConfiguration('depth_profile'),
            'rgb_camera.color_profile': LaunchConfiguration('color_profile'),
            # IMU (gyro/accel) is disabled: the D435IF HID-IIO IIO device
            # requires root-writable sysfs scan_elements.  Without these
            # retries the whole device fails to start with
            # 'Failed to open scan_element ... Permission denied'.
            'enable_gyro': False,
            'enable_accel': False,
            # align_depth / pointcloud build on the depth stream; disable
            # them together so camera_depth:=false stays a clean color-only
            # startup.
            'align_depth.enable': ParameterValue(
                LaunchConfiguration('camera_depth'), value_type=bool),
            'pointcloud.enable': ParameterValue(
                LaunchConfiguration('camera_depth'), value_type=bool),
            # Match the upstream rs_launch.py default: texture the cloud from
            # the color stream. Starting the component directly leaves this
            # at RS2_STREAM_ANY (0), which publishes XYZ without RGB fields.
            'pointcloud.stream_filter': 2,
            'pointcloud.stream_index_filter': 0,
            # The raw D435 depth stream is too noisy to merge directly from
            # multiple arm viewpoints.  Keep the filters in the camera driver
            # so both the published depth image and the generated point cloud
            # use the same cleaned geometry.  Temporal filtering is safe here
            # because scan capture is explicitly delayed until the arm stops;
            # the arguments below remain available for tuning per workcell.
            'spatial_filter.enable': ParameterValue(
                LaunchConfiguration('spatial_filter'), value_type=bool),
            'temporal_filter.enable': ParameterValue(
                LaunchConfiguration('temporal_filter'), value_type=bool),
            'disparity_filter.enable': ParameterValue(
                LaunchConfiguration('disparity_filter'), value_type=bool),
            # Do not invent geometry across object edges.  The scanner can
            # fill only measured, small tabletop holes after world alignment.
            'hole_filling_filter.enable': False,
            # With a single (color) stream there is nothing to sync, and
            # leaving the inter-cam sync mode on throttles the color rate.
            'enable_sync': ParameterValue(
                LaunchConfiguration('camera_depth'), value_type=bool),
            'publish_tf': ParameterValue(
                LaunchConfiguration('publish_tf'), value_type=bool),
            # realsense2_camera defaults to tf_publish_rate=0, which only
            # emits each transform once at startup; the real scan/grasp TF
            # chain needs a live rate.
            'tf_publish_rate': ParameterValue(
                LaunchConfiguration('tf_publish_rate'), value_type=float),
            'use_sim_time': False,
        }],
        condition=IfCondition(LaunchConfiguration('start_camera')),
    )

    # Short-name bridge (spec: real hardware).  realsense2_camera hard-codes
    # its *_frame suffix frame names; the whole stack consumes the short
    # names (camera_depth, camera_depth_optical, camera_color,
    # camera_color_optical).  Publish identity bridges so every published
    # driver frame is reachable under its short name.  Wall-time TFs only.
    tf_bridge_pairs = [
        ('camera_depth_frame', 'camera_depth'),
        ('camera_depth_optical_frame', 'camera_depth_optical'),
        ('camera_color_frame', 'camera_color'),
        ('camera_color_optical_frame', 'camera_color_optical'),
    ]
    tf_bridges = [
        Node(
            package='tf2_ros',
            executable='static_transform_publisher',
            name='real_camera_%s_bridge' % child,
            output='screen',
            arguments=['0', '0', '0', '0', '0', '0', '1', parent, child],
            parameters=[{'use_sim_time': False}],
            condition=IfCondition(LaunchConfiguration('start_camera')),
        )
        for parent, child in tf_bridge_pairs
    ]

    move_group = IncludeLaunchDescription(
        PythonLaunchDescriptionSource(os.path.join(
            moveit_share, 'launch', 'moveit_dual.launch.py')),
        launch_arguments={
            'use_sim_time': 'false',
            'use_calibrated_camera_mount': 'true',
            # MoveIt's private robot model must contain the depth optical tip
            # from the SRDF chain.  robot_state_publisher keeps this false and
            # receives the physical internal frames from realsense2_camera.
            'use_nominal_camera_extrinsics': 'true',
            'sensors_3d': LaunchConfiguration('sensors_3d'),
            'point_cloud_topic': LaunchConfiguration('point_cloud_topic'),
        }.items(),
        condition=IfCondition(LaunchConfiguration('start_moveit')),
    )
    moveit_delay = float(context.perform_substitution(
        LaunchConfiguration('moveit_start_delay')))
    return [
        state_publisher,
        driver,
        camera,
        *tf_bridges,
        TimerAction(period=moveit_delay, actions=[move_group]),
    ]


def generate_launch_description():
    # Vendor PallasSDK lives inside this package's installed share tree
    # (sdk/ installed by setup.py, spec items 6/7); no workspace-root
    # traversal from the launch file location.
    robot_sdk_share = get_package_share_directory('ms6mt_robot_sdk')
    source_candidate = os.path.join(
        robot_sdk_share, 'sdk', 'X86_Linux', 'module_python_V3.7+')
    library_candidate = os.path.join(
        robot_sdk_share, 'sdk', 'X86_Linux', 'C_C++_Dynamic_lib',
        'libPallasSDK.so')
    source_default = source_candidate if os.path.isdir(source_candidate) else ''
    library_default = library_candidate if os.path.isfile(library_candidate) else ''
    return LaunchDescription([
        DeclareLaunchArgument('left_controller_ip', default_value='192.168.10.120',
                              description='Left arm controller IPv4 address'),
        DeclareLaunchArgument('right_controller_ip', default_value='192.168.10.123',
                              description='Right arm controller IPv4 address'),
        DeclareLaunchArgument('controller_port', default_value='2094'),
        DeclareLaunchArgument('left_robot_id', default_value='1'),
        DeclareLaunchArgument('right_robot_id', default_value='1'),
        DeclareLaunchArgument(
            'enable_motion', default_value='true',
            description='Unlock motion from start so the arm can jog as soon '
                        'as it is powered (no extra safety checkbox); set '
                        'false only for read-only checks'),
        DeclareLaunchArgument(
            'auto_power_on', default_value='false',
            description='Power both arms during driver connection'),
        DeclareLaunchArgument(
            'power_off_on_shutdown', default_value='false',
            description='Power both arms off when this launch shuts down'),
        DeclareLaunchArgument(
            'motion_backend', default_value='movej',
            description='Driver trajectory backend: movej only'),
        DeclareLaunchArgument(
            'movej_speed_percent', default_value='18.0',
            description='Controller MoveJ speed percentage'),
        DeclareLaunchArgument(
            'movej_max_speed_percent', default_value='18.0',
            description='Maximum controller MoveJ speed percentage'),
        DeclareLaunchArgument(
            'movej_certified_tcp_speed_mps', default_value='0.1',
            description='Measured TCP speed ceiling backing percentage-speed '
                        'motion (MoveJ and native Jog); 0 disables all motion '
                        '(fail-closed), update after a guarded measurement.'),
        DeclareLaunchArgument('sdk_python_path', default_value=source_default),
        DeclareLaunchArgument('sdk_library_path', default_value=library_default),
        DeclareLaunchArgument(
            'sdk_log_level', default_value='0',
            description='Vendor SDK file logger level: 0=Debug .. 5=Fatal. '
                        'Debug traces every command round-trip to '
                        'logs/sdk_*.log (10 MB rotating files).'),
        DeclareLaunchArgument('start_camera', default_value='true'),
        DeclareLaunchArgument(
            'camera_serial', default_value='',
            description='RealSense serial to bind; empty auto-matches the single connected camera'),
        DeclareLaunchArgument(
            'camera_json_file', default_value='',
            description='Optional RealSense JSON profile'),
        DeclareLaunchArgument(
            'camera_depth', default_value='true',
            description='Start the camera depth stream; set false for '
                        'color-only workflows (hand-eye teaching).'),
        DeclareLaunchArgument(
            'color_profile', default_value='640x480x30',
            description='RealSense Color stream profile; must match the selected intrinsics.'),
        DeclareLaunchArgument(
            'depth_profile', default_value='640x480x30',
            description='RealSense Depth stream profile; use a supported profile for this device.'),
        DeclareLaunchArgument(
            'spatial_filter', default_value='true',
            description='Enable RealSense spatial edge-preserving depth filter'),
        DeclareLaunchArgument(
            'temporal_filter', default_value='true',
            description='Enable RealSense temporal depth filter (capture only after settling)'),
        DeclareLaunchArgument(
            'disparity_filter', default_value='false',
            description='Filter in disparity space before spatial/temporal '
                        'cleanup. DISABLED by default: with the installed '
                        'realsense-ros v4.58 this filter publishes DISPARITY32 '
                        'frames the node cannot convert, starving downstream nodes.'),
        DeclareLaunchArgument('publish_tf', default_value='true'),
        DeclareLaunchArgument(
            'tf_publish_rate', default_value='30',
            description='Camera optical-frame TF publish rate (Hz); '
                        '0 means publish once at startup'),
        DeclareLaunchArgument('start_moveit', default_value='true'),
        DeclareLaunchArgument(
            'moveit_start_delay', default_value='55.0',
            description='Wait for blocking SDK connections and live joint state before MoveIt'),
        DeclareLaunchArgument('sensors_3d', default_value='false'),
        DeclareLaunchArgument(
            'point_cloud_topic', default_value='/camera/depth/color/points',
            description='Point cloud consumed by MoveIt when sensors_3d is enabled'),
        OpaqueFunction(function=_setup),
    ])
