# 机械臂型号边界

SO-ARM101 与 MS6MT 使用不同的配置、连接和控制实现。新增型号功能时，应将它放在该型号自己的模块中，公共入口仅负责按型号选择，不应将某型号的控制操作接到另一型号的工作流上。例如，MS6MT 的拖拽示教属于该型号专属能力，不应作为 SO-ARM101 的通用功能暴露；此处的隔离不代表已经实现或验证了拖拽功能。

- 默认仅启用 SO-101。MS6MT 的适配资料随软件提供，但需要在新建型号对话框中主动添加；旧版本已有 MS6MT 设备记录时会自动显示，无需迁移。元数据分别位于 `leforge/leforge/builtin_models/so101.json` 和 `ms6mt.json`，启用状态存于用户缓存。其他导入型号存于 `robot_models/<id>/`，设备实例按名称保存在 `robots/<name>.json`。
- SO-ARM101 的驱动配置位于 `lerobot/src/lerobot/robots/so_follower/`，MS6MT 位于 `lerobot/src/lerobot/robots/ms6mt/`。MS6MT 的连接页面、会话、点动和仿真分别使用 `MS6MTConnection.tsx`、`ms6mt_panel.py`、`ms6mt_jog.py` 和 `ms6mt_sim*.py`。
- 型号工厂、服务、设备记录和部分页面仍是共享基础设施。修改它们时须运行两种型号的回归测试；独立文件并不能保证所有改动互不影响。MS6MT 模块加载失败时，服务记录异常并跳过对应路由，其他型号仍可启动；MS6MT 功能在错误修复并重启服务前不可用。
- LeRobot 的 MS6MT 配置按需导入：直接使用 Python 配置时先导入 `lerobot.robots.ms6mt`。CLI 若要通过配置解析使用 MS6MT，调用方也必须先加载该模块以注册型号；SO-101 不再依赖它。

可执行的隔离回归包括 `leforge/tests/test_robot_isolation.py`、`test_robot_models.py` 和相应型号测试。实际连接和动作仍需分别在各自的硬件上验证。

REAL 的 SO-101 和 MS6MT 适配器分别位于 `leforge/leforge/robot_backends/so101.py`、`ms6mt.py`；SO-101 的 SIM 适配器位于 `so101_sim.py`，MS6MT 的 SIM 仍使用自己的会话和场景。共享工厂仅选择已明确支持的后端，未知后端不再回退到 SO-101。导入型号的元数据和标定用途不等于已接入控制：在实现专属运行时之前，首页不会把该型号送进 SO-101 的遥操、采集、部署或仿真工作流。

`/move-arm`、`/start-recording`、`/start-replay`、`/start-inference` 是原有 SO-101 工作流，支持省略 `robot_model` 的旧请求（默认为 `so101`）；显式指定其他 `robot_model` 或未知 `backend` 会被拒绝。调用方仍须正确传递真实型号，旧请求没有设备身份，服务无法自动识别串口另一端的机械臂。
