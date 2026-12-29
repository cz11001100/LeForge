# 更新日志

本文件记录 LeLabPro 的所有重要变更。

格式遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
日期倒序排列（最新在前）。每条变更按类型归类到：

| 类型 | 含义 |
|---|---|
| `新增` | 新功能 |
| `变更` | 对已有功能的修改与改进 |
| `修复` | 缺陷修复 |
| `移除` | 删掉的功能 |

尚未发布版本标签，故以日期作小节标题；将来开始打 tag 后改为 `## [x.y.z] - YYYY-MM-DD`，日期小节保留在对应版本之下。

---

## [2026-12-29]

### 平台隔离

- **MS6MT 点动平台分流**：根据 LeForge 后端运行系统分别加载 Ubuntu 与 Windows 的控制页面和点动协议。保留 Ubuntu 的连续 Jog、负载辨识等功能，以及 Windows 的长按确认、回零和控制柜绑定流程；不支持的系统不会启用点动。

### 修复

- **MS6MT 小幅目标移动**：Linux 连续 Jog 接近目标时设置最低减速速度，同时不超过用户设定速度，避免低速小幅移动停滞；增加对应离线测试。
- **MS6MT 控制权获取**：Linux 连续 Jog 流程中把「获取控制权」从「上电」按钮拆出；已上电状态下不再因「上电」按钮禁用而无法获取控制权，未获取控制权时 Jog 原因明确提示「请先获取控制权」。

### 新增

- **MS6MT 负载辨识（只读）**：新增 `ms6mt_payload` 模块与 `/ws/ms6mt-payload/{name}` 会话，按 URDF 裸臂质量/质心计算重力力矩与 6×4 负载回归矩阵，从多个静态姿态的关节角与力矩最小二乘辨识 J6 法兰上负载的质量和质心。包含姿态充分性（奇异值比）、残差 RMS、拟合度、留一关节质量变化与力矩方向相关性检查；只读连接，不写入控制柜负载参数。MS6MT 遥操作页新增「负载辨识 · 重力模型拟合（只读）」面板，报告保存到 `~/.config/leforge/ms6mt_payload/`。离线测试见 `leforge/tests/test_ms6mt_payload.py`。详见[适配进度](docs/ms6mt.md)。
- **MS6MT 负载辨识增强**：以控制柜当前 `get_payload` 为基准拟合增量负载并输出总质量/质心；同时估计每关节常值力矩偏置；支持同姿态双侧逼近采集取平均抵消静摩擦；按关节残差噪声加权并给出质量/质心标准差；提供 D-最优下一姿态建议与条件数；用 PGIA 夹爪参考质量/质心做量级校验，并用 `get_joint_current` 交叉核对力矩符号与语义。负载辨识面板改为三步式交互，显示采集进度、已采集姿态列表、最新姿态反馈与拟合结论，新增撤销上一个姿态；面板改为复用已连接的机械臂 Jog 会话（`payload_*` 指令），解决单独连接占用真机导致无法连接/点动机械臂的问题。
- **MS6MT 绝对关节移动与采集对侧快捷移动**：Jog 页新增 6 轴绝对关节目标输入、读取当前姿态、按住移动到目标姿态（松开即停）与停止移动，复用连续 Jog 目标逻辑逐轴移动（速度上限 10%、接近目标自动减速）；删除重复的单关节「按住移动到关节目标」；Jog 模式为控制柜原生寸动时速度控件切换为 0.1°/0.2°/0.5° 步长选择（速度固定 5%）；负载辨识面板在单侧采集后提供「离开一点（J2 +1.5°）」和「回到该姿态」，便于从另一侧回到同一姿态完成双侧采集。

### 新增

- **MS6MT 回零**。伺服电源区新增「回零」按钮，沿用 `prepare → confirm` 一次性确认流程。已上电且静止时允许回零；若当前为自动模式会先切换到手动模式再执行 `set_home()`，执行期间临时绑定机器人、结束或失败时自动解绑。控制柜已回零时按钮显示「重新回零」，可再次确认回零。

### 变更

- **MS6MT 连续 Jog 去掉 5 秒上限**。`HOLD_MAX` 由 5 秒改为 600 秒（对应 ARM 的 600000 ms 常量），`move_along` 的 `jogTimeout` 预算按剩余按住时间计算，前端移除 5 秒自动松开计时与相关文案。
- **启动脚本补充 MS6MT 环境**。`leforge-run.ps1` 与 `启动MS6MT.cmd` 增加 `PALLAS_SDK_PYTHON`、`LEFORGE_MS6MT_JOG=1`、`LEFORGE_MS6MT_CONTROL=0` 默认值，避免再次出现 `Set PALLAS_SDK_PYTHON ...` 报错。

### 修复

- **MS6MT 回零按钮在已回零或运动中时无提示且点不了**。按钮禁用时始终显示「回零不可用：…」具体原因；页头加入界面版本标记（`home-ui-5 · 2026-12-29`），便于确认加载的是最新前端。
- **MS6MT 静止时报 `moving=1` 被误判为运动中**。回零判断改为只拦截 `moving == 2`（真正运动中），允许 `moving in (0, 1)`。
- **MS6MT 回零报 `[Error] -560`**。回零前先 `attach()` 机器人并在结束时 `detach()`；`friendly()` 增加 −560 的中文说明（控制柜提示未绑定机器人）。

## [2026-12-28]

### 新增

- **QKM MS6MT 单臂接入**。在 REAL 页创建或选择 MS6MT，通过以太网读取控制柜状态和 J1–J6 关节角度。夹爪开度单独以 J7 显示，单位为毫米。真机连接需在本机安装 Pallas SDK 并设置 `PALLAS_SDK_PYTHON`。
- **单向数字孪生**。在 REAL 的 Teleoperation 页面点击「连接并读取状态」，三维模型跟随真机关节反馈。默认只读六个关节，不申请控制权。勾选夹爪监测后临时申请控制权，断开时释放。开度无效时隐藏夹指，避免把未知状态显示为闭合。
- **MS6MT 离线仿真**。在 SIM 选择 MS6MT 后点击 Teleoperation，可在 MuJoCo 中用键盘或滑块调整姿态、运行桌面抓取演示，无需连接控制柜。详见[仿真操作说明](leforge/sim/ms6mt-tabletop-mujoco/README.md)。
- **遥操作与示教**。新增关节点动接口和反馈采样、保存功能。真机动作默认锁定，点动、夹爪开度和动态跟随仍待实机验证。合并时通过 42 项 MS6MT 离线测试和 51 项原项目回归测试。详见[适配进度与验证范围](docs/ms6mt.md)。
- **机械臂型号注册表与导入接口**：`GET /robot-models`、`POST /robot-models/import`（manifest + 可选 URDF/网格）、`DELETE /robot-models/{id}`；内置 so101 / ms6mt，自定义型号存 `~/.cache/huggingface/lerobot/robot_models/<id>/`，支持关节电机表 `motors`、`calibration_targets` 与 3D 资产
- **标定页机械臂型号选择**：标定页新增「机械臂型号」下拉 + 「新建型号…」导入弹窗；机器人记录 `model` 可切换并按注册表校验，`RobotSelector` 新建机型列表同样改读 `/robot-models`

### 变更

- **MS6MT 统一首页与标定页**。REAL 沿用机器人、数据集、续录、模型、部署、评估六个模块，标定与连接沿用原版配置和状态卡片。续录沿用任务并另存片段，部署入口仅提供离线验证。
- **REAL 遥操作**。数字孪生并入 Teleoperation，左侧模型和右侧关节读数来自同一次采样。右侧保留状态监测和关节点动，断开或反馈过期时清空姿态。选择 J7 监测时禁用点动。未连接时的提示文字改为黑色。
- **三视角预览**。REAL 和 SIM 分别在右栏显示工作台、俯视、腕部三个视角，点击可切换主画面。REAL 依据真机反馈绘制，SIM 使用独立的 MuJoCo 场景。两者均为三维渲染画面，不调用实体摄像头。
- **仓库结构整理**：`sim/`（内置 MuJoCo 场景 + 被测试引用的脚本 + `view_sim.py`）整体挪入 `leforge/sim/`，根目录不再散落实验目录；`sim_runtime/sim_eval/ms6mt_sim/tests/install.sh` 与界面"内置场景"标签同步改路径
- **SO-101 网格去重**：`frontend/dist` 不再重复入库 `public/so-101-urdf` 的 57MB STL 副本，服务器以 `/so-101-urdf` 路由直接指向 `frontend/public`（前端 URL 不变）
- **ms6mt_leader 拆仓**：双臂主臂的 CAD/BOM/URDF 硬件资料迁至 `cz11001100/ms6mt-leader`（私有），与 LeForge 产品树隔离，为后续多机型导入铺路；`MS6MT.md` 移入 `docs/ms6mt.md`
- **docs 整理**：`工作计划书及应用场景猜想.docx` 转为 `docs/work-plan.md`（Word 不可 diff，中文名在 Windows 检出易出问题）
- **SIM 板型号统一到 `/robot-models`**：`SimRobotTile` 型号选项改读接口（`so101` / `ms6mt` + 导入型号），旧 localStorage 的 `SO-ARM101` / `MS6MT_TH6` 自动迁移
- **机型连接类型标注更名**：导入弹窗的「串口舵机」改成「USB TTL 串口（舵机总线，可标定）」，并新增第三类 `other`（CAN / ROS2 等，仅登记，不做网页标定）
- **升级脚本回显当前版本**：`install.sh` 的 pull 成功/失败都打印当前 commit 短哈希与标题，非 main 分支给出提示；`upgrade.ps1` pull 后回显当前版本；`install.ps1` 内置场景检查文案同步为 `leforge/sim/`

### 修复

- **SIM 选择 MS6MT 后仍启动 SO-101**。按所选机型进入对应仿真，MS6MT 使用独立的物理会话，支持关节滑块、键盘、自动抓取、暂停和重置。旧仿真链接可继续使用。尚未支持的仿真流程会显示提示。

### 移除

- 零引用的实验脚本 `sim/eval_policy.py`、`sim/run_demo.py`、`sim/online_training.py` 与 `sim/chunk_transition/`（历史可找回）
- `leforge/CLAUDE.md`、`leforge/UPGRADE_0.7_CHECKLIST.md`（AI 工具遗留与已完成的 0.7 升级清单）

## [2026-12-11]

### 变更

- **PEFT 训练预检**：新增 `preflight_peft`，提交前校验 LoRA 必须选预训练 checkpoint（lerobot 不允许从零训 adapter）、rank ≥ 1；`jobs.JobRegistry` 对远端任务同样预检，避免起了 pod 才在配置校验阶段失败。`resume` 场景放行（可从已有 adapter checkpoint 续训）
- **部署路径按实际安装位置解析**：`server.py` 的 `LEROBOT_PATH` 不再按相对层级硬编码，改用 `importlib.util.find_spec("lerobot")` 解析（editable 安装取仓库根，普通安装取包目录），仓库放在任意路径都能对上
- **新增回归测试**：`test_dataset_io_jobs.py`、`test_dataset_merge.py`、`test_model_push.py`，并扩充 `test_jobs.py` / `test_rollout.py` / `test_server.py` / `test_train.py`（覆盖远程推理参数、启动取消、PEFT 预检、并发占位等）
- **文档**：新增 `leforge/UPGRADE_0.7_CHECKLIST.md`（0.7 升级与双环境对照清单）；`TROUBLESHOOTING.md` 同步 `leforge-env` 新名与旧环境清理方式
- **开发环境统一**：本地只保留运行时环境 `leforge-env`，移除开发用的 `leforge/.venv`；需要跑测试时 `cd leforge && uv sync --frozen` 重建，或把 pytest 装进 `leforge-env`

### 修复

- **远程推理启动过程中点「停止」无效**：slot 已被占用、Popen 尚未返回时，stop 看到进程句柄为空直接返回 409，启动线程随后照旧拉起一个无法停止的子进程。现新增启动取消标志，stop 置位后启动线程在 Popen 前中止；状态接口暴露 `starting`，此时停止返回 202
- **推理自动重启冷启动期间停止被忽略**：停止请求同样取消待执行的重启
- **停止录制失败仍被标记完成**：只有 stop 真正被接受才把任务置为 done，否则标记 failed 并带出原因，避免残留的「运行中」任务被误标为已完成
- **SSH 远端安装 LeForge 的流中断后任务永久卡在运行中**：新增 `_stream_install_events` 统一收尾，客户端断开（`GeneratorExit`）、异常、未正常结束三条路径都把任务落到终态，不再阻塞同一目标后续安装（409）
- **数据集导入 / 导出、数据集合并可被双击并发**：原先「检查是否占用」与「置占用」是两个临界区，两次点击都能通过检查，两个 worker 竞争同一目标目录。现改为同一把锁内原子占位（`_claim`），失败路径用 `_abort` 释放，参数非法时先校验再占位，直接返回 400
- **SSH 远端评测命令拼接未做转义**：`job_id` / `dataset_repo_id` 校验字符白名单（`user/dataset` 形式），插入命令串的自由文本改用 `shlex.quote`，PID 强制转 int，避免经由仓储名或 checkpoint 路径注入额外命令

## [2026-11-28]

### 变更

- **虚拟环境改名 `lerobot-env` → `leforge-env`**：全仓库脚本/文档/启动器同步更新（`install.sh`、`install.ps1`、`upgrade.ps1` 间接、`leforge-run.sh/ps1`、`install-ssh-env.sh`、`TROUBLESHOOTING.md`、`sim/eval_policy.py`）。上游 `lerobot/` 里的 `lerobot-env-server`（env server 名）与 CHANGELOG 历史条目保持不变。已复制旧环境到新名并做了 Scripts 路径的等长字节替换，CLI entry points 验证可用；旧目录暂留作备份，确认无误后可手动删除。

### 新增

- **Zenoh 远程推理（LeRobot 0.7 `--inference.type=remote`）**：推理弹窗新增「远程推理」面板（端点 / deployment / semantics / 模式 / Zenoh 配置路径），与 RTC / chunk 平滑 / BoN 互斥；`rollout.py` 新增 remote 分支，省略本地 `--policy.*` 参数并透传 Zenoh 参数；云端需起 `lerobot-policy-server`，配置模板见 `leforge/configs/remote_server.yaml.example`
- **LoRA 训练开关（PEFT）**：训练高级配置新增 LoRA 面板（开关 / rank / alpha / 目标模块），透传给 0.7 原生 `--peft.*`；关闭时全参微调路径完全不变。适配器随 checkpoint 保存（`adapter_model.safetensors`），推理时自动加载，无需手动 merge；PEFT 必须从预训练 checkpoint 开始，提交前会校验

### 变更

- **lerobot 依赖 0.6 → 0.7**：`uv.lock` 重新解析并锁定 fork 的 0.7.0（含 `remote` / `peft` extra），torch 对齐 2.7.1；`install.sh` / `install.ps1` 安装 extra 增加 `remote,peft`，自检新增 lerobot 版本 ≥0.7、Zenoh、PEFT 三项；`pyproject.toml` 加 `tool.uv.environments` 限制 lock 平台，规避非目标平台的 torchcodec 版本冲突

## [2026-11-21]

### 新增

- **标定页端口权限修复**：机械臂重新插拔后串口常回到 `root:dialout 0660`，标定 / 遥操 / 录制都只报权限错误、要用户自己开终端。标定页状态区新增「端口权限 Port permission」区块，显示 `sudo chmod 666 <端口>` 并留一个 sudo 密码框，执行后回显设备实际权限（`/fix-port-permission`）。密码只用于当次请求，不写日志、成功后清空；设备路径先按 `/dev/ttyACM|ttyUSB|ttyS<编号>` 严格校验，再作为单个 argv 传给 sudo（不经 shell）

### 移除

- **标定页演示视频**：状态区里的外链标定演示 mp4 删除，腾出的位置给端口权限修复；"电机不连续"告警文案同步去掉"见下方演示视频"的指引

## [2026-11-18]

### 新增

- **Windows 原生支持**：主流程（工作台、标定、遥操、采集、回放、数据集、本地训练、评估、仿真评测、SSH / HF 云训练）在 Windows 10/11 上直接可用，无需 WSL2
- **Windows 本地解压包安装**：`install.ps1` 检测到完整仓库时改为从本地代码装进 `lerobot-env\`（不需要 git），并新增 `leforge-run.ps1` 启动器与 `leforge.cmd` 入口；支持残缺虚拟环境自动重建、可选 `pyrealsense2`、显式屏蔽 torchcodec
- **Windows 一键安装 / 一键升级命令**：README 给出可直接粘贴的 `irm ... install.ps1 | iex` 与 `irm ... upgrade.ps1 | iex`；安装会把代码落到 `%USERPROFILE%\LeForge`（缺 git/uv 自动装），升级用 `git pull` + `install.ps1 -Upgrade` 同步脚本、Python 依赖与前端产物
- **从 Hub 拉取数据集**：界面里直接把 HuggingFace Hub 上的数据集拉到本地，带拉取进度（`/datasets/pull-hub` 与进度接口）

### 变更

- **依赖按平台拆分**：Windows 不安装 `placo`（`cmeel` 无 Windows 轮子，源码编译必然失败），`lerobot` 的 `placo-dep` extra 带 `sys_platform != 'win32'` 标记，因此 `keyboard_ee` 键盘 IK 末端遥操在 Windows 不可用
- **Windows 不装 torchcodec**：win_amd64 轮子要求 torch≥2.8，与本项目的 torch 2.7.x 不兼容（`WinError 127`），视频统一走 PyAV；`install.ps1` 会卸载残留版本
- **安装自检覆盖视频解码**：新增 PyAV 编解码往返、内置仿真场景、摄像头枚举三项检查
- **MuJoCo 渲染后端自适应**：Windows 默认 `MUJOCO_GL=wgl`，Linux 仍为 `egl`
- **评测与仿真评测合并到一个弹窗**：移除独立的仿真评测弹窗，仿真评测并入评测弹窗统一进入
- **弹窗标题统一**：抽出 `DialogHeading` 组件，导入模型 / HF 登录 / 端口检测 / 评测等弹窗统一标题与描述样式
- **暗色主题次要文字提亮**：slate 500/600 提到 `#8fa1b6` / `#a3b3c6`，暗色下次要文字更清晰

### 修复

- **Windows 上检测任务存活会误杀进程**：`jobs._pid_alive` 用 `os.kill(pid, 0)` 探测，在 Windows 上等于 `TerminateProcess`，改为 psutil
- **Windows 上仿真评测与本地训练的进程管理**：`os.killpg` / `signal.SIGKILL` 不存在、`start_new_session` 是 POSIX 专有、日志写死 `/tmp`、无 `DISPLAY` 检查，全部按平台分支；停止任务时改为结束整棵进程树
- **Windows 未开开发者模式时训练中断**：保存 `checkpoints/last` 的符号链接报 `WinError 1314`，改为回退到目录联接（junction），都失败时只告警不中断训练
- **非 Linux 平台反复刷 `v4l2-ctl` 报错**：`apply_camera_controls` 在非 Linux 直接短路
- **PyAV 解码遇到 tensor 时间戳报错**：`decode_video_frames_pyav` 对 `min/max(timestamps)` 取 `float()`（0 维 tensor 无法与 `av` 的 Fraction time_base 相除），查询时间戳改用 `torch.as_tensor`
- **仿真场景查看器找不到脚本**：`open_scene_in_viewer` 同时在本仓库与打包安装的 `sim/` 下查找 `view_sim.py`，路径解析失败时返回错误而不是抛异常

## [2026-11-17]

### 新增

- **SSH 远端环境一键安装**：新增 `install-ssh-env.sh`，绑定 SSH 主机后一键装好远端 LeForge 环境（依赖与自检一并跑），不再逐条手工执行
- **增广预览给出放大差异图与像素差**：预览在原图旁叠加"放大差异（琥珀色）"与 mean / max 像素差，细微增广也看得出效果
- **界面文案中英双语**：各面板标题与关键提示统一为"中文 English"（如"机器人 Robot""训练健康度 Training Health""检测到数据集损坏 Dataset Corruption Detected"）

### 变更

- **训练提速与远程环境修复**：训练任务调度、SSH 远端与 SmolVLA 专家层、Trackio 记录的若干优化
- **推理平滑状态更清楚**：RTC 与 Chunk EMA 两种防抖互斥，运行状态里明确显示当前用的是哪一路
- **页脚不再固定悬浮**：随页面滚动
- **界面改为深蓝暗色主题**：整体从浅蓝换成"深蓝锻造玻璃"暗色风格，配新 Logo、SVG favicon 与深色壁纸背景，并清理模板残留的 lovable 图片
- **增广强度调宽**：亮度 / 对比度 / 饱和度 / 锐化范围放宽（色相与仿射保持保守），预览与训练里增广效果才看得出来

### 修复

- **HF 登录在代理环境下失败**：自动剔除 httpx 用不了的代理，token / whoami 检测更稳，此前失败的 hf_auth 测试现已通过

## [2026-11-14]

### 新增

- **BoN 数据飞轮**：推理时每次重规划采样 N 个扰动动作块，aim verifier 选最优执行前 k 步；目标框在画面上拖拽绘制，连续 K 帧命中自动判成，失败集保留并可一键合并进源训练集回灌续训。运行页可实时调 N / k / σ、切换 BoN / greedy / alternate 对照，附候选分数日志；verifier 用 demo 数据集一键拟合校准（held-out R² 低于 0.5 自动退回 greedy），另提供离线预检脚本 `bon_probe.py`
- **仿真评测增强**：本地场景可新建、可在 MuJoCo 中打开；环境仓库下拉选择；三视角录像与步级录制诊断；轨迹平滑滑杆与阴影柔化；时序集成按模型 / 策略能力自适应显隐
- **仿真评测录像的内存自适应**：开启录像时按 步数 × 相机数 × 分辨率 估算每个环境的缓冲占用，按可用内存自动下调 batch，避免录像缓冲把 RAM 撑爆
- **相机手动曝光 / 增益**：录制与推理页可为每个相机设定曝光、增益（V4L2），同一套设备在录制与推理时画面保持一致
- **键盘末端遥操**：无需主臂（leader），键盘给末端笛卡尔增量、经 IK 换成 SO-101 关节目标，遥操与采集都能驱动从臂（`teleop_mode=keyboard_ee`）
- **数据集导入 / 导出**：HDF5（ALOHA / ACT 布局）与 Zarr ↔ LeRobotDataset v3 互转；界面里选格式、检查数据源、导入导出并查看进度
- **遥操模式切换**：遥操页可切换 leader / keyboard_ee（无主臂），全局生效、刷新后保留，录制使用同一模式

### 变更

- **LeLab → LeForge 更名**：包名、命令、路径与安装地址全量重构（`lelab` → `leforge`、`lelab-run.sh` → `leforge-run.sh`、CLI 前缀 `--lelab.` → `--leforge.`），界面统一浅蓝主题；BoN 启动参数与运行面板同步适配新命名
- **键盘末端遥操依赖**：一键安装的 lerobot extras 增加 `placo-dep`（IK 求解依赖），否则键盘末端遥操无法工作

### 修复

- **新装环境 torchcodec ABI 不匹配**：torchcodec 按 torch 版本发行但不声明 torch 依赖，新安装会解析到 0.17（需 torch≥2.11），与 torch 2.7.1 不匹配（`undefined symbol: torch_list_size`），视频解码退回 pyav。现钉到开发机实测的 0.5，安装时发现版本漂移自动自愈；自检与启动脚本一致注入 FFmpeg shim 路径，无系统 FFmpeg 时不再误报 torchcodec 不可用

## [2026-11-12]

### 新增

- **数据集查看器**：界面里直接查看数据集各 episode 的视频与动作 / 状态曲线，无需先下载到本地
- **图像增广预览**：训练配置里预览增广的实际效果，再决定是否启用
- **仿真评测**：模型卡内启动 / 停止 EnvHub 闭环仿真评测，查看成功率、日志与产物

### 变更

- **训练可选策略大幅扩充**：随 lerobot 0.7 接入 Cosmos3（Nano / Edge）、DM05、EO1 / EVO1、FastWAM、FLUX.3、LingBot-VA / VLA v2、LongWAM、LaWAM、FineART、G05、MolmoAct2、VLA-JEPA、Wall-OSS、XVLA 等新策略；训练页按所选策略自动带出所需依赖，SSH 远端装环境时一并安装

### 修复

- **模型卡“已上传”状态**：上传完成后直接把状态标签显示为“已上传”，与“已导入”同一套样式；不再显示“已上传 Hub：{repo}”这类冗长文案，也不再另加一个灰徽章（原先等于同时显示“已完成”和“已上传”两行）

## [2026-11-10]

### 新增

- **模型推送 Hub**：导出的 checkpoint 可一键推到 HuggingFace Hub，云端训练按 repo id 走镜像拉取，不再每次开训前从本机 SFTP 上传 1.2GB 权重
- **SARM 进度头训练**：任务卡里选数据集与 SSH 主机，直接在 pod 上训练该任务的 SARM 进度头，供打分卡使用
- **远端任务发现**：绑定 SSH 主机后列出该机上已有任务，接回本地任务列表
- **检查点上传进度**：显示速率与剩余时间，状态落盘，刷新页面能接回，可中途取消
- **模型导入反馈**：导入时显示进度条与已耗时（Hub 模型需联网读取，可能几十秒），完成后先给绿色确认再关闭，支持回车提交，导入中锁定输入与关闭按钮

### 变更

- **模型评测入口**：模型卡的评测按钮改为打开评测弹窗，启动 / 停止移进弹窗内，并可切换同一训练 run 的其他 checkpoint
- **lerobot 升级到 0.7.0**：评测可加载官方 EnvHub 仿真环境跑闭环成功率，训练跟踪由 W&B 换成 Trackio；转角防抖、连接时写入校准、DAgger 只按自主时长计时三项本地改动已随新版移植
- **训练页的 W&B 面板换成 Trackio**：项目名、Space（远端训练必填）、私有与产物开关；任务卡的运行链接改指 Trackio Space；SSH 主机里的 wandb API key 换成 HF token，留空则自动用 LeLab 已登录的 HF 账号，旧配置里失效的 wandb key 会被清理

### 修复

- **批量视频编码后 episode 元数据错位**：原先按 data 分片推算 meta 分片，且在 ParquetWriter 尚未关闭时回读，跨分片或重复 flush 后可能把视频时间戳写进错误的 episode，出现第 44 集起索引整体平移。现先关闭写入器并回读完整 episode 表，逐集按真实 meta 分片与 `episode_index` 精确更新；写入前校验索引连续唯一、编码返回序号与目标一致，分片采用临时文件原子替换
- **episode 元数据与数据行数不一致时漏检**：分析与健康检查现在逐集比对 meta `length` 和 data 实际行数，并核对 `info.json` 的总集数；即使数据集还能打开、总帧数与编号跨度碰巧相同也会报异常。续录前同样检查并自动重建，修复后再次验证，仍不一致则明确阻止续录或训练，避免继续写入损坏的数据集
- **缺失 `info.json` 后无法重建数据集**：纯数值数据集现在可从 parquet 的 schema 与时间戳推断 features、fps，重建 `info.json`、episode 表与统计信息；已有视频时不再贸然重建并丢弃视频元数据，而是明确提示无法安全恢复
- **SSH 远端 Ubuntu 软件源替换失效**：`sed` 原先使用 `|` 作分隔符，与正则里的 `(archive|security)` 分组冲突；现改用 `#`，官方 archive / security 源可正确替换为阿里云镜像
- **遥操 EMA 防抖没有效果**：滤波原先按每个 tick 衰减一次，在千赫兹级的遥操循环里时间常数只有几毫秒，肉眼可见的抖动根本滤不到；现改为按实测 tick 间隔换算，滑杆数值统一表示 30fps 下的权重（0.5 约 48ms、0.8 约 21ms），遥操与录制共用同一套实现
- **24GB 卡 batch 8 OOM**：远端训练加 `PYTORCH_ALLOC_CONF=expandable_segments:True`，让分配器重映射已保留的显存块，不必找一整段连续的 5–6GB
- **打分进度滞后**：远端日志尾部被每个 batch 的告警占满，进度与 ETA 取不到真实行；改为单独抽出 `Episodes` 行供进度条使用
- **一键升级失效 / 克隆出多份**：旧升级指令里的 `git pull` 直连 GitHub，国内超时后就悄悄沿用旧版；换个目录重跑安装还会再克隆一份。现升级即重跑安装命令，自动从启动器记录的路径找回已有目录，`--ff-only` 拉取且直连失败自动换镜像加速

## [2026-10-28]

本次更新整合了首页的任务与模型管理，完善了评估与部署的 checkpoint 选择，并改善了页面切换和长任务的可控性。

### 安装与分发

- **一条命令装完**：Linux / Windows 均可一条命令完成环境准备、依赖安装与启动命令配置
- **轻量安装档**：只装 CPU 依赖，环境体积明显减小；遥操、采集、回放、评估和自检保持可用
- **安装源按实测吞吐选**：pip 包、CPU 版 torch、Python 解释器都分别比对官方源与国内镜像后取快的；HuggingFace 模型下载同样按吞吐在官方与镜像之间选，选中镜像时自动关闭会绕过端点的 Xet 传输
- **修复**：无独显的机器不再下载 CUDA 版依赖；GitHub / Cloudflare 连不通时自动改用镜像或代理

### 任务与模型

- 「本地任务」与「云端任务」合并为「任务」，与「模型」板块统一为宽屏一行四个
- 同一次训练的多个 checkpoint 归到同一张卡片，用下拉切换步骤，不再为每个 step 单独出一张卡
- 云端任务未连接时操作按钮仍显示但置灰，检测到 checkpoint 后恢复可用；下拉提示 "no SSH..."
- 云端模型下载到本地后保留「已下载」状态，可随时重新下载
- 模型信息 / 训练配置改为可折叠并默认收起；任务卡去掉「结束于 N 天前」小字
- 「导入模型」更名为「模型」，部署入口只保留在模型卡片

### 评估

- 评估结果改为语义 / 视觉 / 动作三维度评分，按五档给出等级与综合分，问题逐条列出，点击可展开指标明细
- 补充损失、MSE、MAE、推理耗时、批次数等基础指标与「评估结论」
- 评估页可选择 checkpoint，参数会自动记住并在下次沿用
- **叠图取样改为跨回合、跨时刻**：显著性热区图与指向反演图原先取的是排好序的全局行号，N 张全落在第 0 集开头一秒、机械臂还停在起始姿态，指标只能说明一个时刻；现在在整批采样帧上均匀取，且只取「已开始伸手」的帧，标题也从全局行号改成 `ep55·f122`，并修正 `aim_N` 与 `saliency_N` 的编号错位
- 移除「逐集 × 逐关节误差」热力图

### 部署

- 部署选择器按训练分组，选中训练后在弹窗中选择具体 checkpoint，切换即切换模型

### 采集与推理

- DAgger 的试次时长只计策略自主驾驶的时间：暂停接管、示范纠正、走回原位都不再吃掉配置的时长
- RTC 推理的延迟估计改为直接信动作队列（原先按名义 fps 折算，实际跑在 22Hz 而配置 30fps 时会高估延迟，表现为每次重规划跳一下的周期性抖动）
- 网络摄像头读取前缩短 cv2 内部队列，取最新帧而不是积压帧；旋转按 90° 四档吸附

### 评估与数据集

- 评估加入每回合的进度曲线；数据集卡上可直接打开打分，不必先进入数据集页
- 数据集元信息列出全部 task 描述及各自集数（原先只报第一条，中途切换目标后标注是错的）
- **合并前清除 `stats/<feature>` 孤儿**：lerobot 的 `remove_feature` 只删列和 `info.json`，残留的 stats 会被一起并入结果，导致合并后的数据集无法编辑
- **重建索引时对齐分片**：每个 episode 行改为指向真正持有它的 meta 分片，修 data/meta 编号分叉
- 打分任务状态落盘：LeLab 重启后卡片仍显示"仍在跑 12/29"这类进度，不用重开任务

### 录制与连接

- 「录制」更名为「数据集」，「续录」英文名调整为 Resuming
- SSH 连接支持自定义服务器名称

### 体验

- 评测与模型下载支持中途停止：再次点击同一按钮即可停止正在进行的进程
- 从子页面返回主页不再整页重新加载，直接显示上次内容并在后台刷新
- 首页问候语按 HuggingFace 用户名轮换

### 文档

- 排查表把环境路径与重装指令改成实际名称（`lerobot/` → `lerobot-env/`）：旧写法照抄会报找不到文件，而 `rm -rf lerobot` 那条还会把仓库里的 `lerobot/` 源码目录当成环境删掉

## [2026-10-27]

### 新增

- 部署与推理页「结束本回合」：优雅收尾当前试次（数据落盘、机械臂回 home）并自动开始下一回合，是录制页「提前退出」在 rollout 场景的对应功能
- 安装完成后自动配置全局 `lelab` 命令：写入 `~/.local/bin/lelab` 与 `~/.bashrc` 中的同名函数，输入 `lelab` 即自动准备环境并启动，不必再记启动器路径。`.bashrc` 采用标记块、可重复执行不叠加，覆盖已有同名命令前会先备份

### 修复

- **torchcodec 找不到 FFmpeg 共享库**：torchcodec 按 FFmpeg 7→6→5→4 依次加载，每个都要求对应大版本的普通 soname（如 `libavcodec.so.61`），没有系统 FFmpeg 的机器安装后直接报 `Could not load libtorchcodec`。现改为复用 PyAV 自带的 FFmpeg 7 —— 其轮子内的库文件名被 hash 过且互相按 hash 名引用，故同时建立普通 soname 与原始名两类软链后交由加载器解析，无需 root 即可恢复硬解
- **SSH 远端装环境卡在 FFmpeg 步骤**：`apt-get` 此前裸调用且无权限探测，普通用户必然撞上 dpkg 锁；现先探测 root / 免密 sudo，无权限时直接给出 conda-forge 或静态二进制的替代方案。权限、锁、缺工具类错误不再盲目重试 3 次（原先白耗约 15 分钟且只报一句 `install failed`）
- **SSH 连接在长命令期间被切断**：远端环境安装的连接未设 keepalive 心跳，`apt-get` 数分钟无数据往来时被防火墙/NAT 静默断开，表现为"测试连接正常，装环境到第 2 步就断"。现每 30 秒发一次心跳
- **大依赖包下载超时**：国内镜像下 `torch`、`rerun-sdk` 等数百 MB 的包超过 uv 默认 30s HTTP 超时导致安装中断，放宽至 300s
- **若干指向不存在模块的 import**：`lerobot.configs.dataset` → `lerobot.scripts.lerobot_record`、`lerobot.datasets` → `lerobot.datasets.lerobot_dataset`
- **一键升级在 monorepo 下必然失败**：解析安装来源时未剥离 URL 的 `#subdirectory=lelab` 片段，仓库名被识别成 `LeLabPro.git#subdirectory=lelab`，重建安装地址时又在其后追加 `.git`，得到不存在的子目录 `lelab.git`。凡是通过 `uv tool install` 安装的人点"升级"都会失败。现正确拆分仓库名与子目录并在生成命令时重新拼接，同时补 6 项回归测试（单仓库安装路径行为不变）
- **一键升级未固定 Python 版本**：`uv tool install` 那条升级命令没带 `--python`，uv 会挑机器默认解释器 —— 在默认是 3.14 的机器上，torch 没有 cp314 轮子，升级在解析阶段即失败。现固定为 `--python 3.12`，与安装命令一致
- **SARM / RA-BC 训练命令用错配置节点**：此前按 policy 传参（`--policy.type=sarm` 等），但 lerobot 0.6 里 SARM 属于 reward model、并不在 policy 注册表中，训练必然失败。现改为 `--reward_model.*`，`repo_id` 与 `push_to_hub` 同样归到该节点
- **RA-BC 权重参数层级错误**：`sample_weighting` 是 `TrainPipelineConfig` 的顶层字段，此前误加了 `--training.` 前缀，配置不被识别；现改为 `--sample_weighting.*`
- **推理自动重启后偶发秒退**：连续运行时上一进程的串口、相机与显存尚未释放，新进程在原生初始化阶段即被杀，留下 0 字节日志且没有任何报错。现增加重启冷却时间，并对「非零退出 + 空日志」给出明确原因说明
- **升级会改写受版本控制的启动器**：`install.sh` 无条件重新生成 `lelab-run.sh`，把仓库里的版本覆盖成另一份内容（少一个虚拟环境候选路径），且该文件受 git 跟踪 —— 于是升级后仓库变脏、下次 `git pull` 可能冲突，在把环境放在仓库之外的机器上启动器还会直接失效。现改为仅在文件缺失时才生成

### 变更

- 任务卡片与检查点交互：下载状态区分「未下载 / 下载中可取消 / 已下载可重下」，并支持从最新 checkpoint 续训；评测进行中可停止
- `lelab-run.sh` 查找虚拟环境的顺序新增同级目录 `LeLabPro_venv`，便于把环境放在仓库之外（避免备份、打包等递归操作展开整个 8GB 环境）
- 仓库内 `lerobot/` 的基准改为**实际运行版本**（上游 tag `v0.6.0`），此前误用了旧检出
- 依赖版本收窄到开发机实测档位，避免解析器取到未验证的新版本组合
- 安装命令统一加 `--python 3.12`：不指定时 uv 会挑系统默认的 Python 3.14，而 torch 2.7.1 无对应轮子导致解析失败

## [2026-10-26]

### 变更

- 界面焕新：LeLabPro 新界面，标定 → 遥操 → 采集 → 训练 → 评估 → 部署全流程齐备

## [2026-10-25]

### 新增

- 后训练与部署板块：部署页加入摄像头预览与纠正采集（纠正采集本身即后训练数据来源之一）
- SARM 算法与 RA-BC 权重接入
- 数据集合并功能

## [2026-10-24]

### 新增

- 网络摄像头（RTSP / URL）：面向无法多路摄像头并发的设备。填 URL 后自动探测真实分辨率与帧率，录制、推理、评估均可使用该来源；断流时后台线程重连，期间持续喂最后一帧

## [2026-10-20]

### 变更

- 云端连接大幅精简：现在只需填地址、账号、密码或密钥

### 修复

- 云端评测现在能正确列出服务器上的模型

## [2026-10-18]

### 新增

- 评估板块：通过算法评估模型性能，可获取实机部署观察不到的信息；一轮完整的训练与验证在网页上跑通

## [2026-10-13]

### 新增

- 数据集整理：自动标记有问题的数据集，支持删除单个数据集

### 修复

- 删除数据集后视频与序号自动对齐，不再出现编号断裂

## [2026-10-12]

### 新增

- 相机体检：逐个测量每只相机的帧率，并全开验证哪只抢不到带宽
- 开录前自动检查相机，设备异常直接阻止录制并说明原因

### 变更

- 针对不同电脑优化摄像头预览；不开录制也能随时预览任意一路画面

## [2026-09-30]

### 新增

- 部署板块，并对部署流程做可视化

## [2026-09-28]

### 新增

- 训练图像增强

## [2026-09-27]

### 新增

- SSH 服务器连接与远程环境安装，补齐云端训练板块：连接逻辑与本地训练一致，连上服务器装好环境即可训练
- loss 与学习率曲线监控
- 针对云端服务器断连的自我补救机制

## [2026-09-25]

### 新增

- 续录功能：采集中断后接着录，不必整批重录
- 录制过程中边录边上传数据的补丁

### 修复

- 开始录制后内存无法释放导致 OOM 中断的问题

## [2026-09-21]

### 变更

- 优化数据采集

### 修复

- 开始录制后机械臂与摄像头容易丢失的问题，增加重试保险机制

## [2026-09-18]

### 变更

- 优化遥操界面可视化与摄像头预览

### 修复

- 摄像头画面偏绿与频闪问题

## [2026-09-14]

### 新增

- 官方 LeLab 本地化起点。官方 LeLab 是 Hugging Face 依据 LeRobot 开发的可视化界面，但功能仅有遥操作机械臂、采集数据和本地 GPU 训练，为满足日常开发需要开始本地化升级
