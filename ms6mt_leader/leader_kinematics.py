"""MS6MT 主臂（leader）运动学定义：从臂的 0.4 缩比同构副本。

来源：/home/cz/MS6MT_TH6/src/ms6mt_description/urdf/ms6mt_arm.xacro
所有平移量 ×SCALE，旋转/轴序照抄，保证关节角 1:1 映射（rad→deg 后发 servo_j）。
"""
import numpy as np

SCALE = 0.4

# (名称, 父link, 子link, xyz[米,已缩比], rpy[rad], 限位[rad])
# 原始值见 xacro：J1(0,0,.1195) J2(rx90) J3(-.45,0,.0205) J4(-.3975,0,0)
#                J5(0,0,.1145,rx90) J6(0,.1035,.1145,rx90,rz180)
JOINTS = [
    ("J1", "base_link", "link1", (0, 0, 0.1195 * SCALE), (0, 0, 0), (-6.28, 6.28)),
    ("J2", "link1", "link2", (0, 0, 0), (np.pi / 2, 0, 0), (-6.28, 6.28)),
    ("J3", "link2", "link3", (-0.45 * SCALE, 0, 0.0205 * SCALE), (0, 0, 0), (-2.79, 2.79)),
    ("J4", "link3", "link4", (-0.3975 * SCALE, 0, 0), (0, 0, 0), (-6.28, 6.28)),
    ("J5", "link4", "link5", (0, 0, 0.1145 * SCALE), (np.pi / 2, 0, 0), (-6.28, 6.28)),
    ("J6", "link5", "link6", (0, 0.1035 * SCALE, 0.1145 * SCALE), (np.pi / 2, 0, np.pi), (-6.28, 6.28)),
]
TCP_XYZ = (0, 0, -0.0454 * SCALE)

# 估算质量[kg]：打印件+STS3215(约55g/个)+轴承，用于重力补偿设计
LINK_MASS = {"base_link": 0.15, "link1": 0.12, "link2": 0.25, "link3": 0.20,
             "link4": 0.15, "link5": 0.10, "link6": 0.12}


def rpy_to_R(r, p, y):
    cr, sr, cp, sp, cy, sy = np.cos(r), np.sin(r), np.cos(p), np.sin(p), np.cos(y), np.sin(y)
    Rz = np.array([[cy, -sy, 0], [sy, cy, 0], [0, 0, 1]])
    Ry = np.array([[cp, 0, sp], [0, 1, 0], [-sp, 0, cp]])
    Rx = np.array([[1, 0, 0], [0, cr, -sr], [0, sr, cr]])
    return Rz @ Ry @ Rx


def rot_axis(axis, q):
    a = np.asarray(axis, float)
    a = a / np.linalg.norm(a)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(q) * K + (1 - np.cos(q)) * (K @ K)


def fk(qs):
    """返回各关节坐标系 (R, t) 及 tcp 位置。qs: 6 个关节角[rad]。"""
    R, t = np.eye(3), np.zeros(3)
    frames = [("base", R.copy(), t.copy())]
    for (name, _, _, xyz, rpy, _), q in zip(JOINTS, qs):
        R = R @ rpy_to_R(*rpy)
        t = t + R @ np.array(xyz)
        R = R @ rot_axis((0, 0, 1), q)
        frames.append((name, R.copy(), t.copy()))
    tcp = t + R @ np.array(TCP_XYZ)
    return frames, tcp


def gravity_torque(qs):
    """各关节重力矩[N·m]（绕各自 z 轴的分量），用于选弹簧/配重。"""
    frames, tcp = fk(qs)
    torques = np.zeros(6)
    for i in range(6):
        Ri, ti = frames[i + 1][1], frames[i + 1][2]
        axis = Ri[:, 2]
        tau = np.zeros(3)
        for j in range(i, 6):
            link = JOINTS[j][2]
            # 质心近似取下一关节原点与本关节原点中点；末端 link6 取 tcp
            pj = frames[j + 1][2]
            pj1 = frames[j + 2][2] if j < 5 else tcp
            com = (pj + pj1) / 2
            tau += np.cross(com - ti, np.array([0, 0, -9.81 * LINK_MASS[link]]))
        torques[i] = tau @ axis
    return torques


def write_urdf(path):
    links = ["base_link"] + [j[2] for j in JOINTS]
    xml = ['<?xml version="1.0"?>', '<robot name="ms6mt_leader">']
    for i, link in enumerate(links):
        xml.append(f'  <link name="{link}">')
        if i > 0:
            xml.append('    <visual><geometry>'
                       f'<cylinder radius="0.018" length="0.05"/></geometry>'
                       '<material name="gray"><color rgba="0.7 0.7 0.75 1"/></material>'
                       '</visual>')
        xml.append(f'    <inertial><mass value="{LINK_MASS[link]}"/>'
                   '<inertia ixx="1e-4" ixy="0" ixz="0" iyy="1e-4" iyz="0" izz="1e-4"/>'
                   '</inertial>')
        xml.append('  </link>')
    for name, parent, child, xyz, rpy, (lo, hi) in JOINTS:
        xyz_s = " ".join(f"{v:.6f}" for v in xyz)
        rpy_s = " ".join(f"{v:.6f}" for v in rpy)
        xml.append(f'  <joint name="{name}" type="revolute">')
        xml.append(f'    <parent link="{parent}"/><child link="{child}"/>')
        xml.append(f'    <origin xyz="{xyz_s}" rpy="{rpy_s}"/>')
        xml.append('    <axis xyz="0 0 1"/>')
        xml.append(f'    <limit lower="{lo}" upper="{hi}" effort="3.0" velocity="6.0"/>')
        xml.append('  </joint>')
    xml.append('  <joint name="tcp_joint" type="fixed">')
    xml.append('    <parent link="link6"/><child link="tcp_link"/>')
    xml.append(f'    <origin xyz="{" ".join(f"{v:.6f}" for v in TCP_XYZ)}" rpy="0 0 0"/>')
    xml.append('  </joint>')
    xml.append('  <link name="tcp_link"/>')
    xml.append('</robot>')
    with open(path, "w") as f:
        f.write("\n".join(xml) + "\n")


def render_skeleton(path):
    import matplotlib
    matplotlib.use("Agg")
    matplotlib.rcParams["font.sans-serif"] = ["WenQuanYi Zen Hei", "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d import Axes3D  # noqa: F401

    poses = {"零位": np.zeros(6),
             "工作姿态": np.deg2rad([0, -50, 70, 0, -30, 0])}
    fig = plt.figure(figsize=(14, 6))
    for k, (title, qs) in enumerate(poses.items(), 1):
        ax = fig.add_subplot(1, 2, k, projection="3d")
        frames, tcp = fk(qs)
        pts = np.array([f[2] for f in frames] + [tcp])
        ax.plot(pts[:, 0], pts[:, 1], pts[:, 2], "o-", color="#444", lw=2, ms=4)
        colors = ["#e4572e", "#2e933c", "#2660a4", "#8c3b8c", "#b58900", "#c44536"]
        for i, (name, R, t) in enumerate(frames[1:], 1):
            ax.scatter(*t, s=90, color=colors[i - 1], zorder=5)
            ax.text(*(t + np.array([0.012, 0.012, 0.02])), name,
                    color=colors[i - 1], fontsize=13, fontweight="bold")
            for c, vec, lab in zip("rgb", R.T, "xyz"):
                ax.quiver(*t, *(vec * 0.045), color=c, arrow_length_ratio=0.15, lw=1.2)
        ax.scatter(*tcp, marker="*", s=160, color="k")
        ax.text(*tcp, " tcp", fontsize=10)
        ax.set_title(f"{title}  qs={np.round(np.rad2deg(qs)).astype(int).tolist()} deg")
        ax.set_xlabel("X"); ax.set_ylabel("Y"); ax.set_zlabel("Z")
        lim = 0.32
        ax.set_xlim(-lim, lim); ax.set_ylim(-lim, lim); ax.set_zlim(-0.05, 0.45)
        ax.set_box_aspect((1, 1, 0.8))
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    import os
    here = os.path.dirname(os.path.abspath(__file__))
    write_urdf(os.path.join(here, "urdf", "ms6mt_leader.urdf"))
    render_skeleton(os.path.join(here, "renders", "leader_skeleton.png"))

    print(f"缩放 1:{1/SCALE:.1f}  大臂 {450*SCALE:.0f}mm  小臂 {397.5*SCALE:.0f}mm")
    frames, tcp = fk(np.zeros(6))
    reach = np.linalg.norm(tcp - frames[1][2])
    print(f"零位 tcp={np.round(tcp*1000,1)}mm  J2轴到tcp {reach*1000:.0f}mm")
    tau = gravity_torque(np.zeros(6))
    print("零位(大臂水平)重力矩[N·m]:", dict(zip([j[0] for j in JOINTS], np.round(tau, 3))))