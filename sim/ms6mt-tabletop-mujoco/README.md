# MS6MT 桌面抓取仿真

LeForge 首页选择 MS6MT，再点击 Simulation。直达路径为 `/teleoperation?simulation=ms6mt`。每个浏览器连接单独创建 MuJoCo 状态。刷新会重置场景。此入口不调用 Pallas SDK、串口、实体相机或真机遥操作接口。

## 操作

- 点击自动抓取演示从初始布局执行四次抓放。绿色托盘中的方块按实际位置计分。可暂停、继续、停止演示或重置场景。
- J1 至 J6 对应 Q/A、W/S、E/D、R/F、T/G、Y/H，前键增加，后键减小。U/J 控制两指总间距，单位毫米。
- 方向键调整末端 X/Y，PageUp 和 PageDown 调整高度。每次 2 mm，Shift 组合键为 10 mm。操作前让焦点离开滑块。
- 拖动旋转、滚轮缩放、右键平移。工作台、俯视和虚拟腕部视角共用同一个物理世界。

## 物理模型和适用范围

scene.xml 的关节变换、惯量、质量和指垫尺寸来自 AnyGrasp_Robot/logs/robot.urdf 的 right 分支。基座上移 46 mm 以匹配模拟支架。夹爪以两个等距滑动关节建模，每指行程 50 mm。外观使用本地 STL，碰撞使用近似胶囊和盒体，肩部和腕部部分相邻外壳排除碰撞。重力补偿、伺服参数、材料摩擦和相机视角是模拟设置。演示使用逆运动学和位置伺服，方块只有重力与接触力作用。此仿真不用于验证真机路径安全、夹持力或相机标定。

仿真模块为 leforge/leforge/ms6mt_sim.py，传输层为 ms6mt_sim_api.py。回归测试位于 leforge/tests/test_ms6mt_sim.py。
