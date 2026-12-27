"""舵机布局验证：把 STS3215 实体包络放进缩比骨架，检查干涉与空间。

舵机局部系约定：原点=输出轴中心（顶面），z=输出轴，
body x∈[-35.2,10] y∈[-12.35,12.35] z∈[-35,0]，舵盘 r10 z∈[0,4]。
body 沿 -z（关节轴反方向）伸出，子连杆挂在 +z 舵盘侧。
"""
import os
import sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import leader_kinematics as lk

SERVO_L, SERVO_W, SERVO_H = 45.2, 24.7, 35.0
HORN_R, HORN_H = 10.0, 4.0

# 每个关节舵机的安装姿态：绕关节局部 z 的附加旋转[deg]，决定 body 的 x 朝向
MOUNT_ROT = {"J1": 0, "J2": 0, "J3": 0, "J4": 0, "J5": 0, "J6": 0}
# 舵盘沿关节 -z 方向的轴偏置[mm]：J2/J3/J4 让开 J1 轴线与相邻舵机
AXIAL_OFFSET = {"J1": 0, "J2": 22, "J3": 22, "J4": 22, "J5": 0, "J6": 0}


def servo_boxes(qs):
    """返回 [(name, R, t, dims, color)]，t 为体心世界坐标。"""
    frames, tcp = lk.fk(qs)
    out = []
    colors = ["#e4572e", "#2e933c", "#2660a4", "#8c3b8c", "#b58900", "#c44536"]
    for i, (name, _, _, _, _, _) in enumerate(lk.JOINTS):
        R = frames[i + 1][1]
        t = frames[i + 1][2] * 1000  # mm
        Rz = lk.rot_axis((0, 0, 1), np.deg2rad(MOUNT_ROT[name]))
        Rs = R @ Rz
        off = AXIAL_OFFSET[name]
        horn_c = t + Rs @ np.array([0, 0, -off + HORN_H / 2])
        body_c = t + Rs @ np.array([(-35.2 + 10) / 2, 0, -off - SERVO_H / 2])
        out.append((name + "body", Rs, body_c, (SERVO_L, SERVO_W, SERVO_H), colors[i]))
        out.append((name + "horn", Rs, horn_c, (2 * HORN_R, 2 * HORN_R, HORN_H), colors[i]))
    return out, tcp * 1000


def draw_box(ax, R, t, dims, color, alpha=0.55):
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    hx, hy, hz = np.array(dims) / 2
    corners = np.array([[sx * hx, sy * hy, sz * hz]
                        for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)])
    w = corners @ R.T + t
    faces = [[w[0], w[1], w[3], w[2]], [w[4], w[5], w[7], w[6]],
             [w[0], w[1], w[5], w[4]], [w[2], w[3], w[7], w[6]],
             [w[0], w[2], w[6], w[4]], [w[1], w[3], w[7], w[5]]]
    pc = Poly3DCollection(faces, alpha=alpha, facecolor=color,
                          edgecolor="k", linewidth=0.4)
    ax.add_collection3d(pc)


def obb_intersect(R1, t1, d1, R2, t2, d2):
    """分离轴定理：两个 OBB 是否相交（15 轴）。"""
    h1, h2 = np.array(d1) / 2, np.array(d2) / 2
    T = t2 - t1
    axes = list(R1.T) + list(R2.T)
    for a in R1.T:
        for b in R2.T:
            c = np.cross(a, b)
            if np.linalg.norm(c) > 1e-9:
                axes.append(c / np.linalg.norm(c))
    for L in axes:
        p1 = h1 @ np.abs(R1.T @ L)
        p2 = h2 @ np.abs(R2.T @ L)
        if abs(T @ L) > p1 + p2 + 1e-9:
            return False
    return True


def aabb_overlap(boxes):
    warns = []
    for i in range(len(boxes)):
        for j in range(i + 1, len(boxes)):
            n1, R1, t1, d1, _ = boxes[i]
            n2, R2, t2, d2, _ = boxes[j]
            if n1[:2] == n2[:2]:
                continue
            if obb_intersect(R1, t1, d1, R2, t2, d2):
                warns.append((n1, n2))
    return warns


def render(path):
    import matplotlib
    matplotlib.use("Agg")
    matplotlib.rcParams["font.sans-serif"] = ["WenQuanYi Zen Hei", "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False
    import matplotlib.pyplot as plt

    poses = {"零位": np.zeros(6), "工作姿态": np.deg2rad([0, -50, 70, 0, -30, 0])}
    fig = plt.figure(figsize=(15, 6.5))
    for k, (title, qs) in enumerate(poses.items(), 1):
        ax = fig.add_subplot(1, 2, k, projection="3d")
        boxes, tcp = servo_boxes(qs)
        for name, R, t, dims, color in boxes:
            draw_box(ax, R, t, dims, color, 0.45 if "body" in name else 0.8)
        frames, _ = lk.fk(qs)
        pts = np.array([f[2] for f in frames] + [tcp]) * 1000
        ax.plot(pts[:, 0], pts[:, 1], pts[:, 2], "k--", lw=1, alpha=0.6)
        for i, (name, R, t) in enumerate(frames[1:], 1):
            ax.text(*(t * 1000 + np.array([10, 10, 15])), name, fontsize=12,
                    fontweight="bold", color=boxes[2 * (i - 1)][4])
        warns = aabb_overlap(boxes)
        ax.set_title(f"{title}  OBB干涉: {len(warns)} 对")
        ax.set_xlabel("X"); ax.set_ylabel("Y"); ax.set_zlabel("Z")
        ax.set_xlim(-380, 120); ax.set_ylim(-250, 250); ax.set_zlim(-150, 350)
        ax.set_box_aspect((1.1, 1, 1))
        if k == 1:
            for a, b in warns:
                print(f"  疑似干涉: {a} × {b}")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    here = os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(os.path.dirname(here), "renders", "servo_layout.png")
    render(out)
    print("saved", out)