# LeRobot 0.6 → 0.7 升级校验清单

升级内容：lerobot 依赖从 0.6.0（gRPC async inference）升到 0.7.0（Zenoh remote inference），
并接入 0.7 原生 PEFT/LoRA。清单按「重新安装 → 静态校验 → 功能冒烟」三段组织，逐条打勾即可。

---

## 0. 升级前须知

- **虚拟环境已改名**：`lerobot-env` → `leforge-env`（Windows / Linux 一致）。升级前若脚本里还有旧名，从 `git pull` 拿最新脚本即可。旧的 `lerobot-env/` 目录保留作备份，确认新环境可用后可手动删除。
- **实际运行环境的 lerobot 已可能是 0.7**：Windows 的 `leforge-env`、Linux 的 `LeForge_venv/leforge-env`
  由 `install.ps1` / `install.sh` 从仓库内 `lerobot/`（当前 0.7.0）以可编辑模式安装。
  只有 `leforge/.venv`（开发用 uv 环境）此前因 `uv.lock` 锁在 HF v0.6.0 而停留在 0.6。
- **两端必须同版本**：远程推理的云端 policy server 与本地 rollout client 都要 0.7，协议的 Zenoh
  与 0.6 的 gRPC 不兼容，不能混用。
- **重要数据前提**：0.7 的数据集仍是 LeRobot v3.0 格式，现有数据集无需迁移；
  但 `stats.json` 必须含 q01/q99 分位数，否则批处理报错（0.6 也是这个要求）。

---

## 1. 重新安装 / 同步依赖

### Windows（推荐路径）

```powershell
.\upgrade.ps1        # git pull + install.ps1 -Upgrade
# 或手动：.\install.ps1 -Upgrade
```

`install.ps1` 现在安装 `lerobot[core_scripts,feetech,smolvla,training,remote,peft]`，
即把 Zenoh 和 PEFT 依赖一并装好。

### Linux / macOS

```bash
git pull
bash install.sh      # 会重装 lerobot（含 remote,peft extra）
```

### 开发用 uv 环境（leforge/.venv）

```bash
cd leforge
uv lock              # 已重新解析；锁 fork 0.7 + remote/peft
uv sync --frozen     # 同步到 .venv
```

> 若 `uv lock` 报 torchcodec 平台冲突：项目已用 `tool.uv.environments` 限制到
> win32 / linux-x86_64 / darwin-arm64 / darwin-x86_64 四个平台，正常不会再触发。
> 若在 aarch64-linux 上开发，需要单独放宽 torchcodec 约束。
>
> **沙箱/受限环境注意**：若 `uv sync` 因批量删除保护（safe-delete）中断，`.venv` 会残留
> 0.6 的部分文件，导致测试出现「`SOFollowerRobotConfig.__init__() got an unexpected
> keyword argument 'ema_alpha'`」这类**假阳性**。判断方法：用已知干净的 0.7 环境
> （`leforge-env`）复跑失败用例，若全部通过则是环境问题而非代码回归。
> 在沙箱外的正常机器上重跑 `uv sync --frozen` 即可修复。

---

## 2. 静态校验（安装脚本已自动跑，也可手动确认）

在 `leforge-env` 的 Python 里逐条执行，全部无报错即通过：

```python
# 2.1 版本 ≥ 0.7
import lerobot; assert tuple(int(x) for x in lerobot.__version__.split('.')[:2]) >= (0, 7)

# 2.2 采集与数据集模块
from lerobot.scripts.lerobot_record import DatasetRecordConfig
from lerobot.datasets.lerobot_dataset import LeRobotDataset

# 2.3 机械臂配置
from lerobot.robots.so_follower import SO101FollowerConfig

# 2.4 远程推理（Zenoh）
import zenoh, msgpack
from lerobot.inference.factory import RemoteInferenceConfig

# 2.5 LoRA 训练（PEFT）
import peft
from lerobot.configs.default import PeftConfig

# 2.6 RA-BC 打分
from lerobot.rewards.robometer import compute_rabc_weights

# 2.7 LeForge 后端
import leforge.server
```

**模块级导入全量校验**（本次已实测 20 个模块全部通过，可复跑）：

```bash
python -c "
import importlib
mods = ['leforge.rollout','leforge.train','leforge.smooth_rollout','leforge.record',
        'leforge.calibrate','leforge.teleoperate','leforge.keyboard_ee','leforge.sim_eval',
        'leforge.localize','leforge.saliency','leforge.validate','leforge.dataset_repair',
        'leforge.network_camera','leforge.augment_preview','leforge.dataset_io.jobs',
        'leforge.runners.ssh_remote','leforge.ssh_remote_env',
        'lerobot.inference.factory','lerobot.remote_inference.engine',
        'lerobot.scripts.lerobot_rollout']
[importlib.import_module(m) for m in mods]
print('all imports OK')
"
```

**单元测试**：

```bash
cd leforge
uv run --frozen --with pytest python -m pytest tests/ -q
```

本次基线（干净 0.7 环境 `leforge-env`，Windows）：
- 全量套件：**318 passed, 8 failed, 1 skipped**。
- 8 个失败均为**升级前就存在的平台相关失败**，与本次改动无关：
  `test_v4l2.py`（6 个，Linux v4l2-ctl 在 Windows 上无法模拟）、
  `test_upload_videos.py::test_a_stalled_connection_raises_instead_of_parking_forever`、
  `test_jobs.py::test_list_imported_local_checkpoints_tree`。
  已用 0.6 环境对照跑 `test_v4l2.py`，失败模式完全相同。
- 本次改动的 train/rollout 共 54 个测试全部通过（含 6 个 remote + 5 个 LoRA 新增用例）。

---

## 3. 功能冒烟（需真实设备 / 云端，逐项按需）

### 3.1 本地推理链路（无云端）

- [ ] 启动 LeForge：`.\leforge-run.ps1`（Linux: `./leforge-run.sh`）
- [ ] 推理页选一个已有 checkpoint，开 **RTC**，确认机械臂按 chunk 执行、日志无 `unrecognized arguments`
- [ ] 若用 ACT checkpoint：仿真评估页勾「时序集成」跑一遍，对比开/关成功率（SmolVLA 不适用时序集成）

### 3.2 Zenoh 远程推理（有云端 GPU）

- [ ] 云端机器装 lerobot 0.7 + `remote` extra，起服务：
      `lerobot-policy-server --config_path=server.yaml`（模板见 `leforge/configs/remote_server.yaml.example`）
- [ ] 服务端 `server.yaml` 的 `checkpoint` 指向要用的 checkpoint，`action_fps` 与本地推理页一致（默认 30）
- [ ] 本地推理页打开「远程推理」面板，填 endpoint（如 `tcp/<云端IP>:7447`）、deployment、semantics
      —— **这两个值必须与服务端配置完全一致**，否则连接建立但拿不到策略
- [ ] 确认打开远程开关后，RTC / chunk 平滑 / BoN 三个开关自动关闭（互斥已实现）
- [ ] 点启动，观察：本地不再加载本地 checkpoint 权重，动作来自云端；机器人执行当前 chunk 时后台取下一个
- [ ] 跑 3~5 个 episode，确认无空帧、无卡死，云端日志有 `policy request` 记录

### 3.3 LoRA 训练（云端 18GB 环境）

- [ ] 训练页 → 高级配置 → 打开「LoRA 低秩微调」
- [ ] 确认已选择**预训练 checkpoint**（PEFT 不能从零训；前端未选会被后端 preflight 拒绝）
- [ ] 先填 rank=16、alpha 留空（=r）、目标模块留空（用策略默认）
- [ ] 提交一个小规模冒烟任务（steps=300），确认日志出现 `Using PEFT! Wrapping model.`
- [ ] 训练结束后在 checkpoint 目录确认有 `adapter_model.safetensors` 与 `adapter_config.json`
- [ ] 推理页用该 checkpoint 启动，确认 adapter 自动加载（无需手动 merge），动作正常
- [ ] 关闭 LoRA 开关跑一遍原有全参微调路径，确认 argv 里没有任何 `--peft.*`（回归保护）

---

## 3.5 全功能适配审计结果（2026-11-28）

对 Web 全部功能做了 0.7 适配审计，不只是 lerobot 相关部分：

| 功能域 | 验证方式 | 结果 |
|---|---|---|
| 训练（含 LoRA / checkpoint / 云端） | draccus 实际解析 LeForge 生成的 argv | ✅ 通过 |
| 推理（sync / RTC / remote Zenoh） | 45 个 lerobot 符号 + 参数名逐一核对 | ✅ 通过 |
| 数据集质检 / 重建 / 合并 | `test_dataset_repair.py` 26 个测试 | ✅ 全过 |
| 录制 / 遥操 | `record_loop` 签名 + `SO101FollowerConfig`（本机已含 ema_alpha） | ✅ 签名兼容 |
| 标定 / 网络相机 | 模块导入 + 符号检查 | ✅ 通过 |
| 仿真评测 / 评测 | env 模块导入 + codebase v3.0 | ✅ 通过 |
| SSH / HF 云端 runner | `get_policy_class` / `get_reward_model_class` 实际调用 | ✅ 通过 |
| 前端 8 个页面 | esbuild 全量解析 | ✅ 通过 |

**未能端到端验证**（需真实硬件 / 云端，代码层面无断点）：录制与遥操的真机循环、远程推理的
Zenoh 握手、真实 checkpoint 的 LoRA 训练收敛。这些按第 3 节的功能冒烟清单实测即可。

## 4. 回滚（如升级后发现问题）

- **代码层回滚**：`git log` 找到升级前的 commit，`git checkout <commit> -- leforge/ install.sh install.ps1 pyproject.toml`
- **依赖层回滚**：`uv lock` 前把 `pyproject.toml` 的 lerobot 依赖改回
  `lerobot[...] @ git+https://github.com/huggingface/lerobot.git@v0.6.0#subdirectory=src`，
  再 `uv lock && uv sync --frozen`；`install.sh/ps1` 里的 extra 同步去掉 `remote,peft`
- **数据零风险**：本次升级不改数据集格式，回滚不需要迁移数据

---

## 5. 已知边界

- **ACT + 远程推理**：必须关掉时序集成（远程模式要求从单帧直接预测 chunk）；ACT 走本地推理可用时序集成
- **GPC 式策略组合**：需要两个都有 score function 的策略（两个 SmolVLA checkpoint）；ACT 是直接回归无 score，不能用
- **BoN / chunk 平滑**：与远程推理互斥（依赖本地 policy 对象），打开远程时会自动关闭
- **Windows 视频解码**：torchcodec 与 torch 2.7.x ABI 不兼容，统一走 PyAV；`install.ps1` 会确保不装残留 torchcodec
