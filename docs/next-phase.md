# LeForge 下一阶段开发指南

先在同一桌面上比较抓取与放置，再接入独立场景。每轮实验记录策略成功的条件、失败发生的步骤，以及可以进入下一轮训练的数据。

## 现在可以直接用的入口

| 目的 | 网页入口 | 对应代码或配置 |
| --- | --- | --- |
| 配置任务与判分 | 仿真录制、部署、运行时切换目标、仿真评测 | [layout.json](../leforge/sim/so101-tabletop-mujoco/layout.json) 的 `task.goals` 和 [env.py](../leforge/sim/so101-tabletop-mujoco/env.py) |
| 复测泛化能力 | 模型 → 仿真评测 → 评测任务、起始随机种子、场景变体 | [variants.json](../leforge/sim/so101-tabletop-mujoco/variants.json)、[sim_eval.py](../leforge/leforge/sim_eval.py) |
| 验证环境能否重复运行 | 本地命令行，不依赖模型 | [check_scene.py](../leforge/sim/check_scene.py) |
| 验证无辅助抓球 | 仿真遥操作 → Sim expert，仿真录制可选红球或蓝球 | [视觉抓取规划](../leforge/leforge/sim_ball_grasp.py)、[批量验收](../leforge/sim/check_grasp.py) |
| 三相机抓取试采与回放 | 本地命令行，同一摆位分别抓红、蓝球 | [小样本采集](../leforge/sim/pilot_three_camera.py)、[逐帧核对与物理回放](../leforge/sim/verify_three_camera.py) |
| 对齐相机、关节、单位 | 数据集转换 → 导入转换 → 字段映射与内容质检 | [SO-101 示例](../leforge/configs/so101-custom-hdf5.json)、[profile.py](../leforge/leforge/dataset_io/profile.py) |
| 查找可疑帧 | 导入完成 → 查看异常位置 | [content_qc.py](../leforge/leforge/dataset_io/content_qc.py) 和目标数据集的 `meta/leforge_import.json` |

下文命令从仓库根目录运行，使用已安装 LeForge 和 LeRobot 依赖的 Python 3.12 环境。未安装可编辑包时，Linux 可先执行 `export PYTHONPATH="$PWD/leforge:$PWD/lerobot/src"`，PowerShell 可执行 `$env:PYTHONPATH="$PWD/leforge;$PWD/lerobot/src"`。

## 第一轮实验如何验证数据和环境

### 1. 验证任务、渲染与随机化

```bash
python leforge/sim/check_scene.py --seed 1000 --out sim/out/check/scene.json
python leforge/sim/check_scene.py --split holdout --task "place the red ball on the plate" --out sim/out/check/place.json
```

脚本会执行本地场景目录的 `env.py`，只对受信任的场景使用 `--scene`。默认遍历 4 条指令和 5 个变体。每组用相同种子重置两次，各保持初始关节目标一步，检查观测空间、全黑画面、目标球、球位、关节、奖励、终止标志和三路图像摘要。任一组不一致时退出码非零。使用 128×96 低分辨率，完整策略的输入尺寸另由评测流程处理。

Linux 无窗口测试可设 `MUJOCO_GL=egl`。可在具备 Mesa 软件渲染支持的机器上另加 `LIBGL_ALWAYS_SOFTWARE=1`，保存第二份报告。跨机比较先核对版本和种子，再按任务及变体对齐球位与关节，最后看图像摘要。驱动差异可能改变像素，需要复查对应画面。同机重复通过不能证明跨机一致。

当前 [MJCF](../leforge/sim/so101-tabletop-mujoco/so101_tabletop.xml) 只有红蓝两球和一个固定托盘。四条指令共享这套几何模型，默认是抓红球。

| 目标 | 指令示例 | 回合成功条件 |
| --- | --- | --- |
| `lift` | `grasp the red ball` | 两指同时对目标球施加正法向力，球心相对初始高度升高至少 5 cm，线速度不超过 0.02 m/s，连续保持 1.5 秒 |
| `place_on_plate` | `place the blue ball on the plate` | 先达到抬升阈值，再脱离夹爪与抓取辅助，球在托盘上方接触托盘，线速度不超过 0.02 m/s，连续保持 5 步 |

成功奖励为 1，其余步为 0。放置阈值是本轮工程默认值，后续应按人工标注的成功、擦边、滚落和未松爪视频校准。录制放置动作可用键盘或主臂。脚本专家目前只会抓取。

- `layout.json` 保存默认指令、目标物、相机标定与关节偏差。复制场景后保留 `task.runtime = "so101_tabletop"` 就能沿用相机映射和 SimRobot 评测入口。普通 EnvHub 仍可走通用评测。
- `variants.json` 分为 `train` 与 `holdout`，名称跨组唯一。球位沿用用户坐标系厘米，关节噪声用度，相机位移用米。每个变体覆盖同名随机化组。
- `far_edge` 组合光照、材质调色、球体质量与摩擦倍率、相机增益与噪声，并在无纹理和已有木纹间抽样。纹理候选是 MJCF 中的资源名，`null` 表示不贴图。增添新纹理先在 XML 的 `asset` 内声明。当前变体的球位区间有重叠，留出分组隔离的是配置，并未保证空间不重叠。
- 评测按变体重复相同起始种子序列。结果中的 `by_split` 按总集数加权。历史排名按场景、指令、变体模式和起始种子分组。比较模型时还应固定最大步数、动作平滑和配置版本。抓取辅助只用于调试，关闭后再做正式评测。

#### 无辅助抓球复测

在内置桌面仿真中选择 `Sim expert`。默认抓红球，录制蓝球时选 `grasp the blue ball`。专家根据首张顶视 RGB 图、相机标定、已知球径和初始关节角规划一次动作。夹爪降至球两侧，缓慢闭合，随后沿下降路径反向抬臂。规划器只发送六个关节目标。看不到球或无法到达时该回合失败，不读取球的真实坐标补救。旧版自定义场景缺少 `task.expert = "top_rgb"` 时仍使用原有的仿真状态规划器。

~~~bash
python leforge/sim/check_grasp.py --split all --seed 5000 --episodes 100 --hold-seconds 4 --workers 6 --out sim/out/grasp-validation-5000.json
~~~

每个变体和每种球色各运行 100 次。同一变体同一种子的两次抓取共用摆位，分别指定红球和蓝球。共 500 组摆位、1,000 个回合，其中 400 回合属于留出变体。命令只渲染定位所需的首帧，保留完整物理步进。内存有限时使用默认的单进程。Linux 无显卡环境可设置 `MUJOCO_GL=egl LIBGL_ALWAYS_SOFTWARE=1`。

工作台默认要求稳定 45 个控制步。上述命令提高到 120 步，按 30 Hz 仿真时间计 4 秒。任一条件中断即重新计时。辅助、球速截断、球体复位或 MuJoCo 运行时警告会使批量验收失败。报告包含每个回合的原始摆位、目标、保持步数、最低抬升与相对保持起点的最大位移。旧报告用瞬时高度判分，和新结果比较前应先复测。该基准验证固定标定、直径 52 mm 球及当前场景变体，学习策略需要另行闭环评测。

#### 从无辅助示教到 ACT 闭环评测

在项目根目录使用 LeForge 的 Python 环境。以下命令只访问本地文件，输出目录或报告文件须使用新名称。第一条命令按三个训练变体、两种球色、每组 200 次采集，共尝试 1,200 回合。最后两条命令分别运行新摆位测试和已知难例所在的回归组，均要求稳定 300 个控制步。显存不足时可改用 `--device cpu`，内存不足时可降低 `--workers`。

~~~bash
python leforge/sim/collect_grasp.py --seed 12000 --episodes 200 --hold-seconds 10 --workers 6 --out sim/out/my-run/demos
python leforge/sim/train_grasp_act.py --data sim/out/my-run/demos --device cuda --steps 20000 --out sim/out/my-run/model
python leforge/sim/export_grasp.py --data sim/out/my-run/demos --out sim/out/my-run/lerobot
python leforge/sim/compare_grasp_act.py --model sim/out/my-run/model --seed 60000 --episodes 100 --hold-seconds 10 --split all --workers 6 --out sim/out/my-run/paired.json
python leforge/sim/compare_grasp_act.py --model sim/out/my-run/model --seed 50000 --episodes 30 --hold-seconds 10 --split all --workers 6 --out sim/out/my-run/long.json
~~~

- 采集清单 `manifest.json` 记录全部尝试与判分。只有成功示教会保存 NPZ，包含首帧顶视 RGB、从图像估计的目标平面坐标、动作前关节读数和六轴绝对指令。可选的 LeRobot v3 导出保留原始关节和动作，`observation.environment_state` 包含视觉估计的初始 X、Y（米）和时间（秒）。新版还保存 `neighbor_side`。1 和 −1 分别表示普通规划建议翻腕和常规方向，0 表示未检出旁球。远端近邻的实际抓姿另有标签。旧版三维观测仍可单独训练，新旧格式不能混在同一批。原始首帧保留在 NPZ 中，导出数据没有逐帧视频。
- ACT 和专家共用颜色定位、标定参数与已知球径。ACT 以目标方位为基准表示底座角，利用距离、时间编码及实时关节读数预测接下来 12 步指令。每步合并重叠预测，时序集成系数为 0.01。训练时对底座转向做数据增强，动作片段不跨回合。新版根据第二种颜色的方位、距离及腕部相机间隙选择抓取方向。训练时将反向腕角映射到统一符号，并对这类少数片段做四倍采样，推理时还原实际腕角。控制器不调用专家或仿真球体位姿。首帧看不到目标会导致失败，目标在首帧后被移动时没有视觉跟踪。
- 模型目录中的 `config.json`、`model.safetensors` 和 `grasp_act.json` 需要一起保留。第三个文件给出相机参数、归一化和训练种子等信息。LeForge 的 SimRobot 仿真评测入口识别该文件后使用专用输入处理和 CPU 推理，仅接受红球或蓝球抓取，拒绝抓取辅助，稳定保持至少 4 秒。常规 ACT 保留原评测流程。该检查点限仿真使用。
- 对照脚本拒绝在评测中使用本次训练种子，逐对核对两次重置的球位、顶视图和初始关节读数。每组红蓝目标共享摆位，不能视为两个独立摆位。报告保留全部失败回合，任一失败时程序返回非零状态。延长保持时会按相同步数增加回合上限。旁球位移和关节指令变化单独记录。报告的 `held_within_5mm_both` 额外要求保持期间目标球漂移和整个回合旁球水平位移均不超过 5 毫米。

需要观看三视角录像时，可直接运行工作台使用的评测入口。以下示例使用上面训练的模型。若使用已有检查点，替换 `--policy-path` 为整个模型目录。仿真以 30 Hz 步进，实际生成录像所需时间取决于渲染性能。

~~~bash
python -m leforge.sim_eval_runtime --policy-path sim/out/my-run/model --run-dir sim/out/my-run/replay-red --env-hub-path sim/so101-tabletop-mujoco --task "grasp the red ball" --seed 60000 --n-episodes 1 --max-episode-steps 580 --env-extra '{"grasp_hold_seconds":10}'
~~~

#### 远端双球相邻时的抓取与独立验收

内置桌面专家从首帧顶视图估计两球位置。目标离肩轴至少 372 毫米、邻球处在夹指扫过的区域时，专家比较三种主要抓姿。它在独立的 MuJoCo 数据对象上逐个控制点检查夹指和相机支架到邻球、桌面的距离，优先选间隙最大的可行姿态。前三种都未达到 1 毫米时再依次尝试两种备用姿态。全部受阻时报告失败。间隙仅是离散指令的几何估计，接触、滑落和位移仍需通过物理仿真验证。

录制时，只有原有保持验收通过、碰撞计数为零、保持阶段球心漂移及全程邻球水平位移均不超过 5 毫米的轨迹才会保存。清单中保留失败。NPZ 增加邻球视觉坐标 `neighbor_xy` 和监督标签 `pose_id`。LeRobot v3 导出把邻球坐标附在观测末尾，未检出时填零并由 `neighbor_side=0` 标记。单独的 `expert_pose_id` 是监督标签，评测不能把它作为观测传给控制器。

训练时用首帧估计的目标距离、邻球径向和横向偏移学习抓姿类别。ACT 输入增加类别独热码及相对位置。推理时从首帧预测抓姿，条件固定到本回合结束，关节读数每步更新。没有在线专家、仿真真值输入或抓取辅助。v5 组合模型用首帧的几何条件决定是否启用远端模型，其余摆位沿用冻结的 v4b，各自保留原有归一化和时序集成。复制或导入时需保留整个目录，包含 `ordinary/` 中的常规模型。两组训练种子都会被评测入口排除。

下列命令在项目根目录的 LeForge Python 环境运行，使用新目录。远端训练样本与验证、独立压力测试分别从 150000、300000、400000 开始选取。选样只依赖初始几何关系，列表只记录变体、目标颜色和种子。压力测试的场景变体为 center，未见种子与未见变体要分别统计。复现 v5 固定腕部抬升时加 `--straight-lift`。采集命令的 −33° 用于第一版示教，省略该角度则使用 −34°。已有示教可直接从训练命令开始。

~~~bash
run=sim/out/my-grasp-v5
base=sim/out/grasp-act/model-v4b
python leforge/sim/grasp_cases.py --seed 150000 --count 1200 --out "$run/train.json"
python leforge/sim/grasp_cases.py --seed 300000 --count 150 --out "$run/validation.json"
python leforge/sim/grasp_cases.py --seed 400000 --count 300 --out "$run/stress.json"
python leforge/sim/collect_grasp.py --seed 120000 --episodes 250 --extra-cases "$run/train.json" --hold-seconds 10 --workers 6 --straight-lift --fallback-twist -33 --out "$run/demos"
OMP_NUM_THREADS=1 python leforge/sim/train_grasp_act.py --data "$run/demos" --device cuda --steps 30000 --noise 0.035 --seed 42 --out "$run/specialist"
python leforge/sim/compare_grasp_act.py --model "$run/specialist" --cases "$run/validation.json" --hold-seconds 10 --workers 6 --out "$run/val.json"
python leforge/sim/bundle_grasp_act.py --specialist "$run/specialist" --ordinary "$base" --out "$run/act-v5"
python leforge/sim/compare_grasp_act.py --model "$base" --cases "$run/stress.json" --hold-seconds 10 --workers 6 --out "$run/old300.json"
python leforge/sim/compare_grasp_act.py --model "$run/act-v5" --cases "$run/stress.json" --hold-seconds 10 --workers 6 --baseline "$run/old300.json" --out "$run/final300.json"
python leforge/sim/compare_grasp_act.py --model "$base" --split all --seed 600000 --episodes 100 --hold-seconds 10 --workers 10 --out "$run/old1000.json"
python leforge/sim/compare_grasp_act.py --model "$run/act-v5" --split all --seed 600000 --episodes 100 --hold-seconds 10 --workers 10 --baseline "$run/old1000.json" --out "$run/final1000.json"
~~~

逐条执行评测。存在失败回合时仍会保存 JSON，进程以 1 退出。`held` 要求连续夹持达标，`held_clean` 再加碰撞和两项位移限制。`--baseline` 核对版本、保持时间、辅助状态、每个回合的初始球位和 RGB 哈希。两个报告均含初始关节哈希时也检查关节。`paired` 给出新增通过、退步以及两版均通过或均失败的回合数。

#### 20 秒无辅助夹持与新摆位验收

v6 让夹爪在抬升开始 7 步后向上转腕，保持闭合指令不变。v7 增加两组正向抓姿。专家在采集阶段用独立的运动学计算检查相机支架和夹爪间隙。ACT 只在首帧用顶视 RGB 估计两球位置，按几何范围选择模型，并用训练得到的分类器预测抓姿。之后每步用实时关节读数和时间编码推理。控制器不读取球的仿真坐标，不调用运动学规划器。转腕会使部分摆位的抬升高度超过 30 cm，未在真机验证。

| 模型组件 | 适用范围 | 数据来源 |
|---|---|---|
| 主模型 | 距肩轴至少 372 mm 且邻球进入远端干涉区 | `--forward-grasps`，保留 999 条示教 |
| `ordinary/` 的侧向近邻分支 | v7c 启用，距肩轴不超过 330 mm 且符合下述侧向间隙条件 | 冻结的 v4b |
| `extended/` | 其余距肩轴至少 285 mm 且可定位邻球的摆位 | `--extended`，保留 1,394 条示教 |
| `ordinary/` | 其余摆位及未检出邻球的回合 | 冻结的 v4b |

`act-v7a` 与 `act-v7b` 共用主模型和 v4b。前者的 `open_space/` 只在距离至少 310 mm 且双球间距至少 86 mm 时启用。后者改用 `extended/`。v7c 与 v7b 共用全部 ACT 权重。启用 `--lateral-clearance` 后，目标距肩轴不超过 330 mm，两球表面间距不超过 14 mm，邻球位于肩轴坐标系左右侧向各 30° 范围内时，选用原有的 `ordinary/`。这个选择只在首帧执行一次，专家基线不变。这里的距离和方向均由首帧定位计算。模型目录需连同子目录复制，加载时会核对子模型哈希及训练种子。

在仓库根目录使用 LeForge Python 环境。以下命令使用新输出目录。此处保留已完成的 v4b。若已有相应的训练样本或权重，可直接从下一步开始。单机内存紧张时降低 `--workers`，不影响种子和物理判分。

~~~bash
export PYTHONPATH="$PWD:$PWD/leforge:$PWD/lerobot/src:$PWD/sim"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 HF_HUB_OFFLINE=1
run=sim/out/reproduce-grasp-v7
base=sim/out/grasp-act/model-v4b
python leforge/sim/grasp_cases.py --seed 710000 --count 1000 --out "$run/forward.json"
python leforge/sim/collect_grasp.py --episodes 0 --extra-cases "$run/forward.json" --forward-grasps --hold-seconds 20 --workers 6 --out "$run/demos"
python leforge/sim/train_grasp_act.py --data "$run/demos" --device cuda --steps 30000 --noise 0.035 --yaw-range 25 --seed 42 --out "$run/forward-model"
python leforge/sim/grasp_cases.py --extended --seed 1200000 --count 1400 --out "$run/reach-train.json"
python leforge/sim/collect_grasp.py --episodes 0 --extra-cases "$run/reach-train.json" --extended --hold-seconds 20 --workers 6 --out "$run/reach-demos"
python leforge/sim/train_grasp_act.py --data "$run/reach-demos" --device cuda --steps 30000 --noise 0.035 --yaw-range 75 --seed 42 --out "$run/reach-model"
python leforge/sim/bundle_grasp_act.py --specialist "$run/forward-model" --ordinary "$base" --extended "$run/reach-model" --out "$run/act-v7b"
python leforge/sim/bundle_grasp_act.py --specialist "$run/forward-model" --ordinary "$base" --extended "$run/reach-model" --lateral-clearance --out "$run/act-v7c"
python leforge/sim/export_grasp.py --data "$run/reach-demos" --out "$run/reach-lerobot"
python leforge/sim/verify_grasp_export.py --data "$run/reach-demos" --dataset "$run/reach-lerobot"
~~~

对照组使用与 v7a 相同的首帧、初始关节、种子、目标和场景参数。若原机和当前机器的渲染不同，请在同一台机器上依次运行两个模型。评测中出现失败回合时会保存报告并返回 1，逐条执行命令。单独检查报告是否完整。

~~~bash
python leforge/sim/compare_grasp_act.py --model sim/out/grasp-act/v7/act-v7a --seed 1100000 --episodes 30 --split all --hold-seconds 20 --workers 10 --out "$run/current-300.json"
python leforge/sim/compare_grasp_act.py --model "$run/act-v7b" --seed 1100000 --episodes 30 --split all --hold-seconds 20 --workers 10 --baseline "$run/current-300.json" --out "$run/paired-300.json"
python leforge/sim/compare_grasp_act.py --model "$run/act-v7c" --seed 1100000 --episodes 30 --split all --hold-seconds 20 --workers 5 --baseline "$run/paired-300.json" --out "$run/lateral-300.json"
python leforge/sim/grasp_cases.py --seed 910000 --count 400 --out "$run/far.json"
python leforge/sim/compare_grasp_act.py --model "$run/act-v7b" --cases "$run/far.json" --hold-seconds 20 --workers 8 --out "$run/far-400.json"
python leforge/sim/compare_grasp_act.py --model "$run/act-v7c" --seed 1300000 --episodes 100 --split all --hold-seconds 20 --workers 10 --out "$run/fresh-1000.json"
~~~

20 秒验收要求 600 个连续控制步双侧带力夹持，球心抬升至少 50 mm、速度不超过 20 mm/s。批量评测保留最多 280 步用于接近、夹取和稳定。辅助、状态修正和 MuJoCo 警告都判失败。`held_clean` 再要求非球碰撞计数为零，保持阶段球心漂移、邻球全程水平位移均不超过 5 mm。碰到邻球的回合单独统计为 `other_ball_contact_episodes`。同一回合会记录达到 10 秒时的结果，限于前 580 步，后续滑落仍会影响 20 秒判分。1,000 回合由 500 组摆位分别抓红、蓝球构成，包含 400 个留出变体回合。远端专项集中在 center，单独列出。

固定 v7c 权重和分支条件后，以种子 1300000 至 1300099 完成本机验收。ACT 保持 20 秒 1,000/1,000，严格通过 997/1,000，其中留出变体严格通过 400/400。脚本专家对应为 999/1,000 和 997/1,000，因有一次未规划，比较器写出报告后退出码为 1。ACT 没有抓取辅助、球体状态修正或邻球接触。3 次超限均为短距抓姿保持后段的球心漂移，其中两次在脚本专家上也能复现，另一次还出现固定夹指接触托盘。原始结果和重放方法见本机 `sim/out/grasp-act/v7/README.md`。该指标限于标定顶视 RGB 定位的桌面抓起保持任务。

工作台同一路径的复测命令如下。第一个蓝球回合用于检查 v7b 的起抬与保持，第二个用于检查 v7c 在远缘变体中的邻球避让。

~~~bash
python -m leforge.sim_eval_runtime --policy-path "$run/act-v7b" --run-dir "$run/workbench-v7b" --env-hub-path sim/so101-tabletop-mujoco --task "grasp the blue ball" --seed 1100026 --n-episodes 1 --max-episode-steps 880 --env-extra '{"grasp_hold_seconds":20}'
extra=$(python -c 'import json; scene=json.load(open("sim/so101-tabletop-mujoco/variants.json")); print(json.dumps({"grasp_hold_seconds":20,"randomize":next(v["randomize"] for v in scene["holdout"] if v["name"]=="far_edge")}))')
python -m leforge.sim_eval_runtime --policy-path "$run/act-v7c" --run-dir "$run/workbench-v7c" --env-hub-path sim/so101-tabletop-mujoco --task "grasp the blue ball" --seed 1100022 --n-episodes 1 --max-episode-steps 880 --env-extra "$extra"
~~~

#### 三相机 ACT 试采与物理回放

以下命令只试采一对指令，不训练模型。优先复查已有输出，采集程序要求使用新目录。Linux 下示例将进程限制到一个允许使用的 CPU 核，适合本地调试。使用 LeForge 虚拟环境，从项目根目录运行。

~~~bash
export PYTHONPATH="$PWD:$PWD/leforge:$PWD/lerobot/src:$PWD/sim"
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 LP_NUM_THREADS=1
export MUJOCO_GL=egl HF_HUB_OFFLINE=1
export HF_DATASETS_CACHE="$(mktemp -d)"
core=$(python -c 'import os; print(min(os.sched_getaffinity(0)))')
run=sim/out/reproduce-three-camera
nice -n 15 taskset -c "$core" python leforge/sim/pilot_three_camera.py --out "$run" --seed 1400000
nice -n 15 taskset -c "$core" python leforge/sim/verify_three_camera.py "$run"
~~~

本机已有结果位于 `sim/out/grasp-act/three-camera-pilot/`。训练输入只取 `dataset/`。本次试采专用于验证，不并入后续训练或独立验收。顶、侧、腕相机分别为 `up → top`、`side → front`、`wrist → wrist_cam`。按名称读取，显示顺序不能决定网络的输入顺序。每行保存动作前状态、同一步的三路 RGB 和随后发送的六维绝对关节目标。前五维为度，夹爪为 0–100。种子、初始物理状态、阶段、哈希与重放诊断单独存放。

当前标准 ACT 不使用任务文本作为网络输入。此试采额外记录 `observation.environment_state`，顺序为 `target_red, target_blue`，仅由任务指令产生。训练得到的对应模型需要把该次采集的 `grasp_task.json` 和 `config.json` 放在同一检查点目录中。工作台仿真评测读取此标记后才声明并检查两维指令，验证三路相机和任务，禁止抓取辅助。不要将标记放入历史检查点。普通网页录制尚未自动写入这两个指令分量。v7c 仍使用独立的 `grasp_act.json`。

核验器逐行检查 Parquet、动作前状态、指令、时间和视频 PTS，抽检 LeRobot 读取的首、中、末帧，在相同初态重播原动作，并在关键时刻重渲染核对源图像。录制覆盖连续夹持 45 步，之后仅在物理重放里保持最后一条指令至 600 步。分割和真值球位只用于离线诊断。两集试采不足以推断模型成功率。后续批量采集需在云平台确认后开展，按摆位划分训练、验证和独立验收，同一摆位的两种任务始终分在同一组。

#### 云端三相机预检

[三相机预检脚本](../leforge/sim/cloud_three_camera.py)的 `pack` 只在本地创建独立代码包。它按文件清单打包当前工作树中的试采、核验、场景资源及补丁版 LeRobot，排除 SSH 配置、模型、历史示教和 Git 数据库。源版本记录在 `source-revision.txt` 中。旧的 `cloud_grasp.py run` 会启动 v7b 训练及批量评测，不能用于此步骤。

~~~bash
python leforge/sim/cloud_three_camera.py pack --out sim/out/grasp-act/three-camera-cloud/pilot.tar.gz
~~~

实例和上传范围确认后，在云端持久化目录下新建工作目录，核对包的 SHA-256 后再解压。使用兼容的 Python 3.12 独立环境，确保安装了包内 LeRobot 的发行元数据以及试采依赖。先用 `nvidia-smi` 和 `df -h .` 核对设备、空间和挂载点。在解压根目录运行以下检查。

~~~bash
export PYTHONPATH="$PWD:$PWD/leforge:$PWD/lerobot/src:$PWD/sim"
export MUJOCO_GL=egl PYOPENGL_PLATFORM=egl HF_HUB_OFFLINE=1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1
python leforge/sim/cloud_three_camera.py preflight
~~~

该命令仅重置场景并检查三张图像，同时核对 CUDA、MuJoCo 4.2.0、H.264 编码器和 NVIDIA EGL 渲染。预检不会启动试采、训练或批量评测。获准试采后再使用上一节的 `pilot_three_camera.py` 与 `verify_three_camera.py`，在同一设备上完成采集与校验。跨设备不要求 RGB 逐字节相同。开始批量任务前确认授权和存储预算。

#### 云端 20 集配对验收

[入口](../leforge/sim/series_three_camera.py)固定使用 center 变体的 1400001 至 1400010 号种子，每个摆位依次抓红球和蓝球。仅在云端明确执行以下命令才会开始采集。入口先检查 NVIDIA EGL，再逐对运行试采和原动作物理回放。它不会启动 ACT 训练。

~~~bash
python leforge/sim/series_three_camera.py --out series-1400001-1400010/pairs
~~~

每组有独立的 LeRobot v3 目录、采集清单和验收报告。已完成的组保存在 `pairs/progress.json`。两种任务可能共用一个视频分片，查看时按各自起始时间定位。不要将组内相同初态的不同颜色任务拆进训练和验证两个集合。试采和本轮 10 组摆位留作流程回归，后续独立验收另取种子。

本地在 `sim/out/grasp-act/three-camera-cloud/series-1400001-1400010/` 保存下载包、分组校验和、汇总和三路回放。回收计算资源前先确认任务退出、数据与报告完整回传、每个归档的 SHA-256 一致，并确认同一实例没有其他工作。通过优云控制台关机，核对状态。保留实例和数据，后续需要计算再开机。

#### 三相机抓球的抬升视角与批量采集

保留默认侧相机 `front` 和现有模型。新增的 `front_lift` 与标定侧相机同位置，向下约 10°，垂直视野 80°。使用 `--lift-view` 时，录制、回放和工作台评测都用 `side → front_lift`，相机名和红蓝指令顺序随 `grasp_task.json` 第 2 版保存。后续训练完成要将此文件复制到对应检查点的 `config.json` 旁。不要混合两种侧视角的数据。训练的统计量只从训练分组计算。

沿用上文低负载环境设置，复现已下载的 20 集数据检查和一组新试采。侧视对照在同一个物理状态渲染两个侧视角，状态和动作不变。统计检查只读，使用原来的视频核验结果。试采的输出目录必须是新目录。

~~~bash
pairs=sim/out/grasp-act/three-camera-cloud/series-1400001-1400010/pairs
work=$(mktemp -d)
nice -n 15 taskset -c "$core" python leforge/sim/compare_grasp_views.py "$pairs" --out "$work/visibility.json"
nice -n 15 taskset -c "$core" python leforge/sim/check_grasp_stats.py "$pairs" --out "$work/normalization.json"
nice -n 15 taskset -c "$core" python leforge/sim/pilot_three_camera.py --seed 1400011 --lift-view --out "$work/pilot"
nice -n 15 taskset -c "$core" python leforge/sim/verify_three_camera.py "$work/pilot"
~~~

本地[试采报告](../leforge/sim/out/grasp-act/three-camera-lift/README.md)记录了视野收益、目标像素变小的代价和两组红蓝示教的实测结果。模型闭环成绩需在后续训练完成后另行评测。

[第 4 步采集脚本](../leforge/sim/batch_three_camera.py)不带参数时仅输出计划。只在已授权的云端工作目录内执行下面的采集命令。固定 1500000 至 1500099 号摆位，尾号 9 留作验证，其他用于训练。按摆位写成独立的两集 LeRobot 数据集，初始球位和诊断信息在训练数据集之外。该步骤只做采集及写盘检查。批量物理重放、筛选、合并和训练另行开展。

~~~bash
python leforge/sim/batch_three_camera.py --collect pairs
~~~

每组先写入独立临时目录，检查通过才改名。中断后以相同参数重跑，程序核对计划与已完成组的 SHA-256，跳过完整分组，保留未完成目录。关机前核对 `progress.json`、每组的 `checksums.json` 以及本地回传文件。按计划应有 90 个训练摆位和 10 个验证摆位，均与 1400000 至 1400011 的试采隔离。

#### 排查三相机 ACT 闭环失败

先做示教重放，再核对时序和归一化，最后在相同的初始状态比较检查点。以下例子针对本机 30 Hz、每个相机一个 MP4、单一红球指令的 LeRobot v3 录制。旧视频未保存种子，因此重放只在重置时用首帧估计球位，初始关节取录制首行。用同一组位置运行两次，一次逐帧执行原动作并持续发送末帧指令，另一次运行当前顶视图专家。原录像无法证明录制结束后仍夹稳，延长保持属于单独的压力测试。

~~~bash
cache="$HOME/.cache/huggingface/lerobot"
dataset="$cache/local/so101_expert_grasp_merged_1206"
prefix="$cache/outputs/train/imported_act_local_so101_expert_grasp_merged_1206_2026-12-08_19-58-33_s"
models=("${prefix}5000/model" "${prefix}10000/model" "${prefix}15000/model")
dst=sim/out/my-run/audit
python leforge/sim/audit_grasp_demos.py --dataset "$dataset" --out "$dst/replay.json"
python leforge/sim/audit_grasp_demos.py --dataset "$dataset" --sensitivity "$dst/replay.json" --workers 6 --out "$dst/sensitivity.json"
python leforge/sim/audit_grasp_demos.py --dataset "$dataset" --visual-sync --sync-step 40 --out "$dst/sync40.json"
python leforge/sim/audit_grasp_demos.py --dataset "$dataset" --device cuda --model "${models[@]}" --out "$dst/open.json"
python leforge/sim/diagnose_grasp_act.py --model "${models[@]}" --device cuda --replan 10 100 --seed 2000 --episodes 30 --reference sim/out/my-run/model --out "$dst/closed.json"
~~~

- 敏感性实验单独改变初始目标位置（±2 mm）或离线重放的夹爪闭合下限（28、32、34）。原文件和模型不变。三个数都是本场景 0–100 的开度指令，不能直接用于其他夹爪。
- 同步检查比较控制步对应的重渲染画面和视频前后各一帧。改变 `--sync-step` 可查其他时刻。静止背景和遮挡会影响像素差，需结合运动阶段和关节重放误差判断。
- 开环每 10 帧输入一组录制的三视角和关节，预测误差在回合边界截断，五关节按度、夹爪按开度单独报告。训练集误差只表示拟合程度。
- 闭环固定 30 Hz、580 步上限、10 秒保持，不加关节噪声、动作平滑或抓取辅助。报告核对各控制器的初始球位、关节和首帧哈希。推理间隔仅作用于普通三相机 ACT。额外的 `--reference` 同时测试视觉专家和特征版 ACT。发生状态修正的回合记失败并保留明细。

### 2. 导入外部数据之前先预览

```bash
python -m leforge.dataset_io.cli inspect --path /data/source
python -m leforge.dataset_io.cli inspect --path /data/source --preset custom_hdf5 --profile leforge/configs/so101-custom-hdf5.json
python -m leforge.dataset_io.cli import --source /data/source --preset custom_hdf5 --profile leforge/configs/so101-custom-hdf5.json --repo-id local/so101_trial
```

替换源路径和目标标识。第一次检测列出自定义 HDF5 首文件的前 100 个字段。复制并修改示例配置，再次检测会解码首集，显示映射后的首帧状态和动作，不创建目标数据集。网页可直接粘贴同一份 JSON，表单和 JSON 中的字段不要重复。已有非空目标会被拒绝。

**示例的输入假设**为每文件一集，状态和动作均为六列绝对位置，原第 0 列是 0–100 的夹爪值，后五列依次是五个关节弧度值。若源数据已有 LeRobot 顺序且单位为度，应移除重排和转角字段。请按实际来源修改配置。

| 字段 | 约定 |
| --- | --- |
| `state_key`、`action_key` | 自定义 HDF5 必填，按文件根目录解析。所有映射字段须有相同且非零的首维长度 |
| `image_keys` | 源路径到目标相机名。仅保留显式列出的相机，名称不可重复。自定义 HDF5 省略时只导入数值 |
| `state_order`、`action_order` | 按输出顺序列出从 0 开始的源列号，必须覆盖全部列一次。两个数组相互独立 |
| `state_rad_to_deg`、`action_rad_to_deg` | 只转指定的**输出列**，在重排后执行。不会猜测动作语义、坐标系或四元数顺序 |
| `joint_names` | 重排后的名称，分别用于维度匹配的状态和动作。统计量由 v3 写入器重新计算 |
| `content_qc` | 按需提供阈值。灰度均值不高于 `black_mean` 时标黑帧，其余图像按拉普拉斯方差低于 `blur_variance` 提示疑似模糊。图像每 `image_stride` 帧检查一次 |
| `action_jump` | 放在 `content_qc` 内，逐集比较所有相邻帧，任一输出列绝对差超过阈值就标记该帧。角度和夹爪共用阈值，需按数据校准 |

图像检查发生在重新编码之前。内容告警不会删帧、插值或改动作。报告保留总数和前 20 个样本，集号与帧号从 0 开始。低纹理图像也可能触发模糊告警。把报告里的 `profile` 对象单独保存即可复用。

| 来源 | 相机源键示例 | 支持方向 |
| --- | --- | --- |
| ALOHA / ACT HDF5 | 相对 `observations/images` 的 `cam_high` | 导入、导出 |
| robomimic HDF5 | 相对每个 demo 的 `obs` 的 `agentview_image` | 导入、导出 |
| Zarr | 完整数组键 `data/overhead` | 导入、导出 |
| LeRobot v2 | 完整特征名 `observation.images.front` | 导入、导出 v2.1 |
| 自定义 HDF5 | 文件根目录下的 `rgb/overhead` | 导入，每个文件一集 |

### 3. 训练、评测和失败回流

先用同一指令录制若干集，在查看器里对照首帧和动作曲线。按录制批次拆分训练与留出数据，保留来源、任务、种子和场景配置副本。用现有训练入口训练，在仿真评测里选同一指令。优先比较留出组的成功集数、总集数、抬升高度、碰撞和步数。

路径 4、5、6 仍由 [run_rl_paths.py](../leforge/sim/run_rl_paths.py) 组织。路径 4 只复原首帧关节，路径 5 用离线数据训练 TDMPC，路径 6 把 rollout 加回训练集迭代。路径 5 和 6 需要核对 `next.reward`、图像键和尺寸。普通示教或转换出的 v3 数据不一定含奖励列。

建议将训练变体失败回合按未接触、未抬起、滑落、放置未稳定分类。经人工纠正或奖励筛选后再并入训练集。留出集只用于最终评测，若用过其中的样本调参或训练，应另建留出版本。每轮记录数据版本、父 checkpoint、场景配置、种子和新旧模型的分组成绩。

## 独立料框场景

[料框 MJCF](../leforge/sim/so101-bin-mujoco/so101_bin.xml) 在独立目录中定义箱底、四壁和内腔。红球与蓝球各有一条放置指令。判分要求目标球先抬升至少 5 cm，脱离夹爪后完整落入内腔，接触箱底并连续稳定 5 步。训练和留出变体单独配置，留出组改变料框位置与朝向、球位、质量、摩擦和相机噪声。

- 录制和部署使用仿真后端，选择 `put the red ball in the bin` 或 `put the blue ball in the bin`。录制使用键盘或主臂遥操作，选择的指令写入数据集。数据集回放通过该指令选择料框场景。
- 仿真评测选择环境「SO-101 料框」以及对应任务。使用与策略训练一致的任务和相机。
- 在命令行重跑环境与渲染检查，报告包含料框的 2 条指令与 3 个训练或留出变体。

```bash
python leforge/sim/check_scene.py --scene sim/so101-bin-mujoco --out sim/out/check/bin.json
```

## 增加数据来源和 v2.1 输出

在激活的 LeForge Python 环境按需安装格式依赖。现有 HDF5、Zarr 和 v2.1 转换不需要这些依赖。

```bash
uv pip install 'rosbags>=0.11,<0.12'
uv pip install 'tensorflow>=2.19,<3' 'tensorflow-datasets>=4.9,<5' importlib-resources
```

| 格式 | 网页配置和处理方式 |
| --- | --- |
| ROS1 rosbag、ROS2 SQLite 和 ROS2 MCAP | 先检测话题。以 `state_key` 和 `action_key` 指定两个不同的话题，`image_keys` 从相机话题映射到 LeRobot 相机名。默认读取 `JointState.position`，可通过 `ros_state_field` 和 `ros_action_field` 选取向量字段，例如 `Float64MultiArray.data`。支持常用 8 位 ROS 图像以及 JPEG/PNG 压缩图像。每个输入录制作为一集，用 bag 记录时间按 FPS 对齐。在高级 JSON 中设置 `sync_tolerance_ms`，默认 25 ms。超过容差会终止导入并显示首个缺帧位置。 |
| RLDS / TFDS | 选择含 `dataset_info.json` 和 `features.json` 的本地版本目录。用 `tfds_split` 指定分组，默认用 `train` 或唯一分组。路径相对每一步，例如 `observation/state` 或 `observation/image`。最终观测的动作无效，按 RLDS 边界丢弃。FPS 应按数据集实际采样率填写。见 [RLDS 定义](https://github.com/google-research/rlds)。 |
| 视频与动作时间轴 | 用 `video_dataset.json` 或 `*.video.json` 配对 Parquet 和相机视频。输入 Parquet 至少有整数 `timestamp_ns`、向量 `state` 和向量 `action`。各视频首帧通过 `start_ns` 放入同一时间轴，后续以实际 PTS 对齐。无动作的纯视频可用于浏览和标注。 |
| LeRobot v2.1 输出 | 选择「LeRobot v2 数据集」并填一个尚不存在的目录。导出逐集 Parquet、RGB MP4、任务和统计。导出后核对逐集帧数。奖励、自定义传感器和额外标注应留在 v3 原始数据中。见 [LeRobot 数据集迁移文档](https://huggingface.co/docs/lerobot/en/porting_datasets_v3)。 |

ROS 示例映射为 `{"state_key":"/joint_states","action_key":"/joint_targets","image_keys":{"/camera/image_raw":"up"},"sync_tolerance_ms":25}`。列顺序和单位仍由映射配置决定。关于 ROS 读取器的版本和消息定义，参见 [Rosbags Highlevel API](https://ternaris.gitlab.io/rosbags/topics/highlevel.html)。

视频清单示例

```json
{
  "fps": 30,
  "episodes": [
    {
      "task": "put the red ball in the bin",
      "table": "episode_000.parquet",
      "videos": {
        "up": {"path": "episode_000_top.mp4", "start_ns": 123000000000}
      }
    }
  ]
}
```

## 对照验证和关节响应拟合

在另一台机器用相同场景、种子和分组运行 `check_scene.py`。比较命令对齐任务与变体，输出关节角和物体位置的最大误差、成功标志和图像是否一致。默认容差为 0.01° 和 0.02 cm。超过物理容差会返回非零退出码。图像哈希单独报告，便于对照不同显卡驱动。

```bash
python leforge/sim/transfer_check.py compare host-a.json host-b.json --out sim/out/transfer/comparison.json
```

使用两集已录制的真机 v3 数据拟合关节响应。状态和动作前五列为度，第六列为夹爪 0–100。动作必须是绝对关节目标。训练片段用有足够关节运动的空载轨迹，留出片段用另一段动作。脚本拟合位置增益、阻尼倍率和整数帧延迟，报告两集调整前后的逐关节 MAE 和 RMSE。拟合参数保存在报告中，使用前先复核留出误差和实际单位。

```bash
uv pip install 'scipy>=1.15,<2'
python leforge/sim/transfer_check.py fit --dataset /data/real_v3 --train 0 --holdout 1 --out sim/out/transfer/fit.json
```

## 仿真内在线 SAC

SAC 用仿真关节、夹爪与目标球位置作为输入，在训练变体采样，并在运行中用经验回放更新网络。评测使用固定留出种子。快照保存策略、优化器和经验池。中断后可按快照恢复训练，仿真从新回合开始。安装版本与现有 PyTorch 2.7 兼容。

```bash
uv pip install 'stable-baselines3>=2.7,<2.8'
python leforge/sim/train_online.py --out sim/out/sac-bin --steps 20000 --export-episodes 8
python leforge/sim/train_online.py --out sim/out/sac-bin --resume --steps 5000 --export-episodes 8
```

`report.json` 记录交互步数、梯度更新次数、基线与留出回合结果。导出的 v3 样本只来自训练变体，带顶视 RGB、绝对动作、任务、奖励和终止标志。元数据附有每集种子、场景变体和成功标记，可用于筛选训练样本。SAC 策略依赖仿真中的物体真值，导出的 v3 可进入既有离线训练流程。比较在线和离线策略时，应固定留出场景、种子及回合预算，并记录各策略使用的输入。

## 验收范围

本轮用合成录制测试格式与时间轴，用两个本机进程验证场景对照。关节拟合已在缓存的 `CZ11001100/1021_8` 实机录制上做离线验证。以第 0 集拟合，留出第 1 集的五关节平均 MAE 从 1.84° 降到 0.86°。拟合增益接近搜索下界，延迟估计为 4 帧，应再用独立空载轨迹复核参数。

SAC 完成 2,000 个仿真交互步和 1,700 次梯度更新，留出组 0/3 成功。另一次短程运行验证了快照恢复。训练变体导出的两集共 320 帧，已跑通路径 6 的 TDMPC 训练、10 帧仿真采样、330 帧合并数据集、再训练和闭环评测。跨第二台机器与上机闭环仍需实测。本轮跳过 P5。

## 回归测试

```bash
python -m pytest leforge/tests/test_sim_scenes.py leforge/tests/test_sim_eval_runtime.py leforge/tests/test_robot_factory.py leforge/tests/test_dataset_profiles.py leforge/tests/test_dataset_io_jobs.py leforge/tests/test_dataset_external_sources.py
```

测试中使用真实 MuJoCo 碰撞和 v3 写入器。物理单测替换了渲染器，真实离屏渲染由 `sim/check_scene.py` 单独验证。更改网页后在 `leforge/frontend` 下执行 `npx tsc -p tsconfig.app.json --noEmit` 和 `npm run build`。
