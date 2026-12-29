# MS6MT ROS 2 迁移目录

`src/ms6mt_robot_sdk` 是从 AnyGrasp 工作区复制的 ROS 2 驱动源码和配置；没有重复复制供应商 SDK。来源及完整链路见 `../../docs/ms6mt-anygrasp-jog-dependencies.md`。它尚未连接到 LeForge 遥操作页面，也不由 LeForge 自动启动。

当前 LeForge 页面已经有自己的 SDK 控制会话。**不要同时启动两个控制器连接**。原驱动在连接时会登录、绑定，并可能更改控制器模式；`connect_on_start=false` 的离线构建/启动测试不代表真机已验收。

ROS Humble 驱动使用系统 Python，LeForge 当前环境是 Python 3.12。需要完成进程桥接、独占控制、ROS 反馈新鲜度和动作确认后，才能使用该目录提供 LeForge Jog。
