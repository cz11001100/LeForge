# AnyGrasp MS6MT Jog 依赖链（单臂迁移）

来源：`~/AnyGrasp_Robot_11.26/AnyGrasp_Robot/src/GraspGenX_Ms6mt/src/`。ROS 驱动源码已复制到 `leforge/ros2/src/ms6mt_robot_sdk/` 并完成离线构建；尚未接到页面。迁入副本修正了未请求连接时定时器仍自动重连的问题，原项目未改动。这里记录源码事实与尚需迁移的内容；不表示真机功能已验收。

## 入口到界面

- `ms6mt_calibration/launch/calibration_eyehand.launch.py` 的 `_ui_nodes` 默认启动 `calibration_web`，可选旧版 `real_jog_gui`。`_arm_bringup` 可启动 `ms6mt_real_driver` 和 robot_state_publisher，或者发现已有驱动时复用已有 ROS 话题。相机和标定节点属于同一启动文件，但不是 Jog 的最小依赖。
- `ms6mt_calibration/web/index.html` 和 `web/app.js` 提供关节/笛卡尔切换、连续/寸动、速度和距离、上/下电、按住目标角度以及停止。页面的 `bindJogHold` 连续发送 250 ms 心跳，释放时请求停止。
- `ms6mt_calibration/ms6mt_calibration/calibration_web.py` 的 `/api/jog` 把界面操作转为 `CalibrationNode` 调用；`calibration_core.py` 的 `jog_start`、`jog_stop`、`jog_to_target_start`、`jog_to_target_stop` 发送 ROS 消息并执行目标角度监视。该文件还包含大量相机和标定代码，不能只复制而不处理其依赖。

## ROS 控制和反馈

- `ms6mt_robot_sdk/ms6mt_robot_sdk/driver_node.py` 订阅 `/{side}/native_jog`，解析模式、方向、速度和距离；发布 `/joint_states`、`/diagnostics` 和 `/{side}/tcp_pose_native_raw`，提供 `/{side}/power_enable`、`/{side}/enable_motion`、`/{side}/stop` 等服务。`side` 对当前单台可配置为 `right`，以后可扩展多个实例。
- 原驱动关节状态定时器默认 30 Hz，但注释注明 SDK 请求可能降低实际频率。连续 Jog 的驱动看门狗在超过 1 秒未收到心跳后发停止，定时器每 0.5 秒检查一次；不能把该值当成硬实时停止时限。目标角度监视还依赖持续反馈，必须增加过期反馈拒绝/停止和失败时可见的错误。
- 驱动的 ROS/控制器关节值通过 `left_joint_position_offsets` / `right_joint_position_offsets` 换算；页面的目标角度需要去除偏移后与原生控制柜值比较，不能把 ROS 弧度直接当成原生角度。
- `ms6mt_robot_sdk/config/real_robot.yaml` 给出臂地址、机器人编号、反馈频率、关节偏移和速度相关参数。实际参数由 launch 覆盖；不要把示例的双臂地址或偏移默默应用到当前单臂。
- `ms6mt_robot_sdk/ms6mt_robot_sdk/pallas_backend.py` 管理 SDK 连接、登录、机器人绑定、模式、`set_jog_mode`、`set_jog_distance`、`move_along` 和 `move_stop_jog`。`ms6mt_robot_sdk/sdk/X86_Linux/module_python_V3.7+/PallasSDK/` 是 SDK Python 封装和 Linux 动态库。该目录里的 `libPallasSDK.so` 与当前 LeForge 内置 Linux 库 SHA-256 相同（`d06f10db00aa72245d392743aebe2e3fc0a135f97e289950c2f5099acd4b5c62`）。
- ROS 依赖包括 `rclpy`、`sensor_msgs`、`diagnostic_msgs`、`std_msgs`、`std_srvs`、`control_msgs`、`trajectory_msgs`、`geometry_msgs`。原工作区可由其 `install/setup.bash` 提供；本机 ROS Humble 使用系统 Python 3.10，而当前 LeForge 虚拟环境使用 Python 3.12。集成需要有明确的跨进程接口或独立兼容环境，不能直接在 3.12 中假定可导入当前 rclpy。

## 迁移前必须处理的差异

1. **唯一连接所有者**：LeForge 现有 `Panel` 直接连接 SDK；ROS 驱动也创建并持有 SDK 会话。两条路径不能同时连接同一控制柜，应由单个后端占有并向页面提供反馈和动作。
2. **启动行为**：launch 注释写“只读”，但原 `PallasControllerSession.connect()` 会登录和 attach，默认还会尝试 `emi_end`；驱动连接还可能更改残余模式。不能把启动原驱动等同于不改变控制柜状态。
3. **停止和错误**：原 `native_jog` 是 ROS topic，发送成功不等于控制柜接受或停止成功；原代码捕获部分配置异常后继续。迁移应有命令结果、反馈超时、客户端失联、进程退出和控制柜停止回读的完整验证。
4. **单位和位置**：SDK 头文件把 `set_jog_distance` 写为 mm，原网页标作 mm/deg，关节与旋转寸动单位未确认。原驱动注释还记录 `get_cartesian_pos` 的单位及姿态可能与文档不同、朝向可能忽略 J6；目前 LeForge 页面只能把它标为原始值，不能作为经校验的 TCP 位姿。
5. **速度**：原驱动要求 `movej_certified_tcp_speed_mps` 不超过上限，但不同 YAML/launch 有不同默认值；百分比本身不能证明实际末端速度，不能把默认值解释为设备已完成速度认证。
6. **作用范围**：LeForge Ubuntu 使用独立 SDK 会话实现持续模式连续 Jog（带心跳租约看门狗）、原生寸动和向目标角度移动，并不使用 ROS 驱动或其看门狗。目标角度使用持续 Jog 和位置反馈速度预测，并非原 ROS 高频目标算法；寸动步距单位和运动/停止行为均待实机确认。Windows 维持原有路径。仅凭离线测试不能证明任何真机运动功能可用。

相关原项目测试：`ms6mt_calibration/test/test_joint_feedback_freshness.py` 和 `test_web_ros_state.py`；应另外覆盖未连接、重复连接、命令拒绝、反馈过期、心跳丢失、ROS 进程死亡和停止/释放失败。
