# VLA 动作块衔接波动抑制复现

复现于志鹏等《机器人 VLA 模型动作块衔接波动抑制方法研究》的执行层算法、单关节算例和抓取评测流程。代码独立于 LeForge 现有部署流程，不控制实机。

**可直接核对的是表 3 及图 2、3、4、7。** 论文第 4.1 节及表注说明，表 4–6 使用作者设定的汇总值，未提供逐回合日志。附件也没有 Psi 策略权重、机器人模型和完整控制器参数。这里用两种本地环境采集新数据，不能把成功率或 Jerk 数字视为原论文 Psi 结果。

| 入口 | 用途 | 数据来源 |
|---|---|---|
| `analytic` | 表 3、固定窗口扫描和绘图 | 第 4.2 节解析输入 |
| `grasp` | 论文参数下的闭环对比与消融 | 自建六旋转关节、平行夹爪、位置 PD 与脚本策略 |
| `grasp --checkpoint` | 检查训练好的策略能否稳定衔接 | 仓库 SO-101 红球场景与本地 ACT 权重 |
| `report` | 从已完成的实验生成中文报告 | 指定目录的配置与实测汇总 |

## 在本机运行

在 LeForge 仓库根目录执行。现有 `lerobot-env` 可运行计算和仿真，系统 Python 已有 Matplotlib 可绘图。两套环境通过 CSV 共享结果，复现单关节算例只需 NumPy。

```bash
lerobot-env/bin/python -m sim.chunk_transition analytic
lerobot-env/bin/python -m unittest sim.chunk_transition.test_reproduction -v
lerobot-env/bin/python -m sim.chunk_transition grasp --out sim/out/chunk_smoke
/usr/bin/python3 -m sim.chunk_transition analytic --plot
/usr/bin/python3 -m sim.chunk_transition report sim/out/chunk_smoke --plot
```

默认抓取测试为 raw、full 各 2 回合。省略 `--out` 时抓取实验自动创建带时间戳的目录。显式指定目录时使用新目录或空目录，避免混入旧结果。单关节结果默认写入 `sim/out/chunk_transition/analytic/`。所有实验产物在 Git 忽略的 `sim/out/` 下。

新环境可用 Python 3.10+ 创建虚拟环境并运行 `python -m pip install -r sim/chunk_transition/requirements.txt`，随后统一使用该环境的 Python。单独使用 ACT 还需要本仓库配套的 LeRobot、PyTorch、Gymnasium 和图形渲染环境。此次六轴实验使用 NumPy 2.2.6 和 MuJoCo 3.17.0，系统绘图使用 Matplotlib 3.5.1。

## 核对单关节算例

[analytic.py](analytic.py) 使用 0.02 s 采样，旧指令为 `0.4t`，覆盖 −0.40 到 0 s，新指令为 `0.16 + 0.55t`，覆盖 0.02 到 0.80 s。首个边界差为 0.171 rad，按式（11）向下取整得到 K = 5。单关节窗口上限为 10，抓取实验为 8。峰值取完整区间的最大绝对值，平均偏移只对 40 个新指令求均值。

| 方法 | 首步变化 rad | 峰值加速度 rad/s² | 峰值 Jerk rad/s³ | 平均指令偏移 rad |
|---|---:|---:|---:|---:|
| raw | 0.1710 | 407.50 | 40375 | 0.00000 |
| linear | 0.0342 | 102.00 | 5650 | 0.00910 |
| cubic | 0.0178 | 71.24 | 2778 | 0.00901 |
| quintic | 0.0099 | 94.91 | 4950 | 0.00896 |
| full | 0.0174 | 84.53 | 4422 | 0.00826 |

表 3 的最低峰值 Jerk 属于 cubic。正文称 full 最低，与表中数字冲突。回归测试按表中显示精度逐项核对。图 7 保留趋势外推，固定 K 从 2 扫到 10，峰值在 K = 3 出现局部最大值。输出包括 `table3.csv`、`commands.csv`、`window_scan.csv`，加 `--plot` 会写 4 张 PNG。

## 抓取对照实验

```bash
lerobot-env/bin/python -m sim.chunk_transition grasp --paper --out sim/out/chunk_grid
/usr/bin/python3 -m sim.chunk_transition report sim/out/chunk_grid --plot
```

`--paper` 固定实验分组，使用六轴脚本场景。五种方法 × 五档噪声 × 100 回合，另加 motion 无噪声 100 回合，去重后共 2600 回合。每组按同一顺序交替抓取立方体和圆柱体，各 50 回合。默认种子为 0–99。布局随机流和观测噪声流分离，同一种子下各方法共享初始设置和标准正态噪声序列。

| 方法 | 参考轨迹 | 权重 | 窗口 |
|---|---|---|---|
| raw | 直接下发 | 无 | 0 |
| linear / cubic / quintic | 最后下发的位置 | 线性 / 三次 / 五次 | 固定 |
| motion | 匀速外推 | 五次 | 固定 |
| full | 匀速外推 | 五次 | 自适应 |

表 6 的 Fixed Ease 对应 quintic，Motion-Aware 对应 motion。论文未明确抓取对照组的固定 K，根据表 3 采用 5，可通过 `--fixed-k` 修改。自定义实验可以只跑部分组或调整参数。

```bash
lerobot-env/bin/python -m sim.chunk_transition grasp \
  --methods raw quintic motion full --noise 0 0.02 0.05 --episodes 10 \
  --horizon 32 --replan 8 --fixed-k 5 --k-min 2 --k-max 8 --gain 20 --seed 0
```

- **实验替代条件**。见 [arm.xml](arm.xml) 与 [proxy.py](proxy.py)。脚本已知目标初始位姿，利用逆运动学和带噪声的关节反馈生成接近、下探、夹持、抬升轨迹。目标的平面位置和偏航角按种子变化，抓取依靠物理接触。脚本既没有视觉误差也无需语言理解，容易在低噪声时出现成功率饱和。
- **滚动执行**。每 0.02 s 下发一次，默认预测 H = 32 步，只执行前 R = 8 步。参照表 1，独立高斯噪声只加在重规划时输入策略的关节观测上。第 4.4 节还提及末端状态，但未说明空间、单位和加噪方式，本实现没有独立末端观测。夹爪单独透传。
- **成功判定**。物体相对初始高度抬升至少 0.10 m 并连续保持 2 s。首次达标后相对最高点下降超过 0.03 m 即失败，轻微跌破阈值则重计保持时间。默认 15 s 超时。可用 `--max-steps` 缩短调试，此类提前结束记为 truncated。完成时间按仿真时间算，仅统计成功回合。
- **统计口径**。见 [metrics.py](metrics.py)。按一、二、三阶后向差分求速度、加速度、Jerk，时间对齐到差分末点。对每个回合取全部边界前后各 11 步内的最大 L2 范数，再跨回合求均值和总体标准差。R = 8 时这些窗口会重叠。平均 Jerk 覆盖全部有效时刻。能量采用 `dt × Σ‖jerk‖²`。指令和实测关节独立计算，分别使用 `cmd_` 和 `actual_` 前缀。

## 接入其他策略

[core.py](core.py) 接收反归一化后的绝对关节位置矩阵，单位 rad，形状为 `[H, d]`。每次重新推理时调用一次。第一块直接通过，只有一个历史动作时使用零速度。新块短于 K 时按实际长度截断。无论 R 是否小于 H，下一次都使用控制器限幅后真正下发的最后两个目标。

```python
import numpy as np
from sim.chunk_transition import blend_chunk

history = np.array([[0.10, 0.20], [0.11, 0.19]])
prediction = np.tile([0.25, 0.15], (32, 1))
result = blend_chunk(prediction, history, method="full")
print(result.distance, result.k, result.commands[:8])
```

获得 Psi 环境和权重后，可按 [benchmark.py](benchmark.py) 的 `Backend` 协议实现 `reset`、`predict`、`step`、`close`，并提供 `name`、`shapes`、`grip_unit`。在 `predict` 中读取图像和任务文本并返回关节块、夹爪块，在 `step` 中返回实际下发目标、关节状态、相对抬升高度及接触标记。将实例传给 `benchmark.run(backend, ProtocolConfig(), out, paper_groups(), 100, 0)` 即可沿用同一分组与指标。

### 本地 SO-101 与 ACT

```bash
lerobot-env/bin/python -m sim.chunk_transition grasp \
  --checkpoint /path/to/pretrained_model --device cpu --episodes 1 --methods raw full
```

[so101.py](so101.py) 读取含模型、配置及预处理和后处理文件的本地 ACT 目录。模型需要输出五个角度制关节和 0–100 夹爪，图像键与 SO-101 场景匹配，预测长度至少为 H。脚本调用 `predict_action_chunk`，反归一化，处理标定偏移并转换为弧度。关闭仿真自带的指数平滑和抓取辅助，改用统一的抬升保持规则。SO-101 的机构、物体和任务均不同于论文，适合验证接口和做同场景配对对照。

## 查看与复核日志

- `config.json` 保存运行参数和环境版本，`episodes.csv` 每行一回合，`summary.csv` 每行一组，成功率为 0–1。报告命令输出 `report.md`，加 `--plot` 输出 `grasp_comparison.png`。
- `traces/*.npz` 保存每步结束时间 `time_s`、新块首条指令的零基索引 `boundaries`、执行段原始预测 `q_raw`、实际下发 `q_cmd`、实测 `q_actual`、夹爪 `gripper`、抬升 `lift_m` 和接触 `contact`。初始块不计边界。每次重规划的输入为 `q_observed`，`k` 与 `distance_rad` 只在边界位置有意义。

```python
from pathlib import Path
import numpy as np

path = next(Path("sim/out/chunk_grid/traces").glob("full_sigma0.0_seed0_*.npz"))
with np.load(path) as log:
    b = log["boundaries"]
    print(np.column_stack((b, log["distance_rad"][b], log["k"][b])))
```
