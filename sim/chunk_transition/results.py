"""Portable raw tables and a human-readable report from measured episodes."""

from __future__ import annotations

import csv
import json
from pathlib import Path

from .core import METHODS


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def report(out: Path, plot: bool = False) -> None:
    meta = json.loads((out / "config.json").read_text(encoding="utf-8"))
    with (out / "summary.csv").open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream))
    if len(rows) != len(meta["groups"]):
        raise ValueError("Incomplete experiment. Wait for all groups to finish.")
    if plot:
        from .figures import plot_benchmark

        plot_benchmark(out, rows, meta)
    cfg = meta["protocol"]
    name = {"scripted_6r": "六轴脚本策略", "so101_act": "SO-101 与 ACT 策略"}.get(
        meta["backend"], meta["backend"]
    )
    lines = [
        f"# {name}的动作块衔接实测",
        "",
        (
            f"共 {len(rows)} 组，每组 {meta['episodes_per_group']} 回合，起始种子为 {meta['start_seed']}。"
            f"控制周期为 {cfg['dt']} s，H = {cfg['horizon']}，R = {cfg['replan']}。"
            "结果来自本地 MuJoCo 环境，不能用作原论文 Psi 策略的验证数据。"
        ),
        "",
    ]
    if cfg["dt"] * cfg["max_steps"] < 15:
        lines.extend(["本次缩短了超时上限，提前截断的回合按未成功统计。", ""])
    if plot:
        lines.extend(["![成功率及两种关节信号的峰值 Jerk](grasp_comparison.png)", ""])
    lines.extend(["## 各档观测噪声的成功率", ""])
    methods = [m for m in METHODS if any(r["method"] == m for r in rows)]
    lines.append("| σ (rad) | " + " | ".join(methods) + " |")
    lines.append("|---|" + "---:|" * len(methods))
    for sigma in sorted({float(r["sigma_rad"]) for r in rows}):
        rates = {
            r["method"]: float(r["success_rate"])
            for r in rows
            if float(r["sigma_rad"]) == sigma
        }
        cells = [f"{rates[m]:.2%}" if m in rates else "—" for m in methods]
        lines.append(f"| {sigma:g} | " + " | ".join(cells) + " |")

    def stat(row: dict, key: str) -> str:
        mean, std = row[key + "_mean"], row[key + "_std"]
        return f"{float(mean):.2f} ± {float(std):.2f}" if mean else "—"

    lines.extend(
        [
            "",
            "## 运动学与消融对照",
            "",
            (
                "时间仅统计成功回合。加速度单位为 rad/s²，Jerk 单位为 rad/s³。"
                f"峰值取每回合所有边界前后各 {cfg['boundary_radius']} 步内的最大关节向量范数，平均值覆盖所有有效时刻。"
                "表内均值和总体标准差按回合汇总。空缺表示未运行或无有效样本。"
            ),
            "",
        ]
    )
    if {"raw", "quintic", "motion", "full"} <= {
        r["method"] for r in rows if float(r["sigma_rad"]) == 0
    }:
        lines.extend(
            [
                "无噪声下按 raw、quintic、motion、full 的顺序可以比较五次权重、趋势外推与自适应窗口。",
                "",
            ]
        )
    lines.extend(
        [
            "| σ (rad) | 方法 | 成功数 | 耗时 (s) | 关节峰值加速度 | 关节峰值 Jerk | 关节平均 Jerk | 指令峰值 Jerk |",
            "|---:|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in sorted(rows, key=lambda r: float(r["sigma_rad"])):
        cells = [row["sigma_rad"], row["method"], row["successes"]]
        cells.extend(
            stat(row, key)
            for key in (
                "completion_s",
                "actual_boundary_peak_acc",
                "actual_boundary_peak_jerk",
                "actual_mean_jerk",
                "cmd_boundary_peak_jerk",
            )
        )
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(
        [
            "",
            "[运行配置](config.json) · [逐回合数据](episodes.csv) · [完整汇总](summary.csv)",
            "",
        ]
    )
    (out / "report.md").write_text("\n".join(lines), encoding="utf-8")
