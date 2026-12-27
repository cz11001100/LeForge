"""基座模块：垫高台 + J1 舵机夹持 + 转塔（J1 输出扛 J2 舵机）。

坐标：base_link 系，z=0 为基座顶板面，J1 轴原点 (0,0,47.8)。
J1 舵机：body z∈[12.8,47.8]，舵盘 z∈[47.8,51.8]。
J2 舵机挂在转塔上：轴线过 (0,0,47.8) 沿 -Y，舵盘中心 y=+22，body y∈[22,57]。
"""
import os
import sys
import cadquery as cq
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import leader_kinematics as lk

MM = 1.0
SERVO = (45.2, 24.7, 35.0)
CLEAR = 0.3
J1_Z = 119.5 * lk.SCALE  # 47.8mm


def base():
    """垫高台 120×120×60（z∈[-60,0]）+ 顶板 + J1 舵机围腔。"""
    ped = (cq.Workplane("XY").box(120, 120, 60, centered=(True, True, False))
           .translate((0, 0, -60)))
    # 减重腔 + 走线口
    ped = ped.cut(cq.Workplane("XY").box(96, 96, 52, centered=(True, True, False))
                  .translate((0, 0, -56)))
    ped = ped.cut(cq.Workplane("YZ").box(30, 20, 130, centered=(True, True, False))
                  .translate((-65, 0, -40)))
    plate = cq.Workplane("XY").box(120, 120, 6, centered=(True, True, False))
    # J1 舵机围腔：四面墙，内腔按舵机包络+ clearance，z∈[6,47.8]
    L, W, H = SERVO
    wall = 4
    ox = (-35.2 + 10) / 2  # body x 中心 -12.6
    outer = (cq.Workplane("XY")
             .box(L + 2 * wall + CLEAR, W + 2 * wall + CLEAR, J1_Z - 6,
                  centered=(True, True, False))
             .translate((ox, 0, 6)))
    inner = (cq.Workplane("XY")
             .box(L + CLEAR, W + CLEAR, J1_Z, centered=(True, True, False))
             .translate((ox, 0, 6)))
    housing = outer.cut(inner)
    # 顶部收口环：留舵盘孔 r11
    ring = (cq.Workplane("XY").box(L + 2 * wall + CLEAR, W + 2 * wall + CLEAR, 5,
                                   centered=(True, True, False))
            .translate((ox, 0, J1_Z - 5)))
    ring = ring.cut(cq.Workplane("XY").cylinder(10, 11.5).translate((0, 0, J1_Z - 5)))
    # 舵机出线口（body 尾部 -x 侧）
    housing = housing.cut(cq.Workplane("YZ").box(14, 10, 20, centered=(True, True, False))
                          .translate((ox - L / 2 - wall, 0, 20)))
    return ped.union(plate).union(housing).union(ring)


def turret():
    """J1 输出转塔：舵盘连接板 + 龙门式 J2 舵机夹持。

    J2 舵机世界包络 x∈[-35.2,10] y∈[22,57] z∈[35.4,60.1]，舵盘朝 -Y 在 y∈[18,22]。
    主板只盖 J1 舵盘区(y≤12)，立撑+顶梁从上方夹 J2 body，下方让位给大臂连杆板(y∈[14,18])。
    """
    J2_OFF = 22.0
    L, W, H = SERVO
    plate = (cq.Workplane("XY")
             .box(70, 36, 6, centered=(True, True, False))
             .translate((-10, -6, J1_Z + 4)))
    plate = plate.cut(cq.Workplane("XY").cylinder(8, 11).translate((0, 0, J1_Z + 4)))
    cheek_x = [10 + CLEAR / 2, -35.2 - CLEAR / 2 - 4]
    z_top = 70.0
    parts = plate
    for cx in cheek_x:
        riser = (cq.Workplane("XY")
                 .box(4, 8, z_top - (J1_Z + 10), centered=(False, False, False))
                 .translate((cx, 12, J1_Z + 10)))
        cheek = (cq.Workplane("XY")
                 .box(4, 40, z_top - 34, centered=(False, False, False))
                 .translate((cx, 20, 34)))
        parts = parts.union(riser).union(cheek)
    bridge = (cq.Workplane("XY")
              .box(cheek_x[0] + 4 - cheek_x[1], 46, 6, centered=(False, False, False))
              .translate((cheek_x[1], 16, z_top)))
    brace = (cq.Workplane("XY")
             .box(cheek_x[0] + 4 - cheek_x[1], 4, 26, centered=(False, False, False))
             .translate((cheek_x[1], J2_OFF + W + CLEAR, 35)))
    return parts.union(bridge).union(brace)


def export_and_render():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    os.makedirs(os.path.join(root, "parts"), exist_ok=True)
    b, t = base(), turret()
    cq.exporters.export(b, os.path.join(root, "parts", "base.stl"))
    cq.exporters.export(t, os.path.join(root, "parts", "turret.stl"))
    cq.exporters.export(b, os.path.join(root, "parts", "base.step"))
    cq.exporters.export(t, os.path.join(root, "parts", "turret.step"))

    import trimesh
    import matplotlib
    matplotlib.use("Agg")
    matplotlib.rcParams["font.sans-serif"] = ["WenQuanYi Zen Hei", "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    mb = trimesh.load(os.path.join(root, "parts", "base.stl"))
    mt = trimesh.load(os.path.join(root, "parts", "turret.stl"))
    fig = plt.figure(figsize=(13, 6))
    for k, (elev, azim) in enumerate([(20, -60), (15, 120)], 1):
        ax = fig.add_subplot(1, 2, k, projection="3d")
        for mesh, color, alpha in [(mb, "#8a97a8", 0.9), (mt, "#e4572e", 0.85)]:
            tri = mesh.vertices[mesh.faces]
            pc = Poly3DCollection(tri, alpha=alpha, facecolor=color,
                                  edgecolor="none")
            ax.add_collection3d(pc)
        ax.set_xlim(-120, 120); ax.set_ylim(-120, 120); ax.set_zlim(-70, 130)
        ax.set_box_aspect((1, 1, 0.85))
        ax.view_init(elev=elev, azim=azim)
        ax.set_title(f"基座+转塔  视角{k}")
        ax.set_xlabel("X"); ax.set_ylabel("Y"); ax.set_zlabel("Z")
    fig.tight_layout()
    out = os.path.join(root, "renders", "base_turret.png")
    fig.savefig(out, dpi=120)
    print("saved", out)
    print("base 体积 cm3:", round(mb.volume / 1000, 1),
          " turret 体积 cm3:", round(mt.volume / 1000, 1))


if __name__ == "__main__":
    export_and_render()