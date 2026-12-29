import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";

type Report = {
  accepted: boolean;
  poses: number;
  issues: string[];
  warnings: string[];
  mass_kg: number | null;
  com_mm: number[] | null;
  frame: string;
  mass_std_kg: number | null;
  com_std_m: number[] | null;
  bias_nm: number[];
  joint_weights: number[];
  previous_payload: { mass_kg: number; com_m: number[] };
  delta_payload: { mass_kg: number; com_m: number[] | null };
  rms_nm: number;
  joint_rms_nm: number[];
  rms_before_nm: number;
  fit_ratio: number;
  sigma_ratio: number | null;
  max_condition: number;
  mass_shift_kg: number;
  mass_shift_limit_kg: number;
  worst_omitted_joint: number | null;
  gripper_sanity: { consistent: boolean; mass_ratio: number | null; reference: { mass_kg: number; com_m: number[] } };
  current_check: { pooled_correlation: number | null; joint_correlation: (number | null)[] } | null;
  paired_poses: number | null;
  unpaired_poses: number | null;
};

type Suggestion = { q_deg: number[]; score: number; predicted_condition: number | null };
type Entry = {
  q_deg: number[];
  torque_nm: number[];
  current_a?: number[] | null;
  paired: boolean;
  pose_span_deg?: number;
  pair_span_deg?: number;
  frames?: number;
};
type Notice = { kind: "info" | "ok" | "error"; text: string };

export default function MS6MTPayload({ connected, jogBlocked, sendCommand, listener, movePose, poseMoving, stopMove }: {
  connected: boolean;
  jogBlocked: boolean;
  sendCommand: (cmd: Record<string, unknown>) => boolean;
  listener: React.MutableRefObject<((data: any) => void) | null>;
  movePose: (targets: number[]) => boolean;
  poseMoving: boolean;
  stopMove: () => void;
}) {
  const [ready, setReady] = useState(false);
  const [busyOp, setBusyOp] = useState<string | null>(null);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [minPoses, setMinPoses] = useState(5);
  const [maxPoses, setMaxPoses] = useState(24);
  const [current, setCurrent] = useState<number[] | null>(null);
  const [previous, setPrevious] = useState<{ mass_kg: number; com_m: number[] } | null>(null);
  const [previousUnit, setPreviousUnit] = useState<string | null>(null);
  const [limitsSource, setLimitsSource] = useState("");
  const [reference, setReference] = useState<{ mass_kg: number; com_m: number[] } | null>(null);
  const [pairTolerance, setPairTolerance] = useState(0.5);
  const [report, setReport] = useState<Report | null>(null);
  const [suggestions, setSuggestions] = useState<{ current_condition: number | null; suggestions: Suggestion[] } | null>(null);
  const [savedPath, setSavedPath] = useState("");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [error, setError] = useState("");
  const [open, setOpen] = useState(true);

  useEffect(() => {
    const handler = (data: any) => {
      if (data.warning) {
        setBusyOp(null);
        setError(data.warning);
        return;
      }
      const payload = data.payload;
      if (!payload) return;
      setBusyOp(null);
      setError("");
      if (payload.ready) {
        setReady(true); setMinPoses(payload.min_poses ?? 5); setMaxPoses(payload.max_poses ?? 24);
        setCurrent(payload.current_payload ?? null); setPrevious(payload.previous_payload ?? null);
        setPreviousUnit(payload.payload_com_unit ?? null); setLimitsSource(payload.limits_source ?? "");
        setReference(payload.gripper_reference ?? null); setPairTolerance(payload.pair_tolerance_deg ?? 0.5);
        setNotice(payload.payload_error
          ? { kind: "error", text: `读取控制柜当前负载失败：${payload.payload_error}` }
          : { kind: "info", text: "已就绪。请移动机械臂到第 1 个姿态，保持静止后点击「采集当前姿态」。" });
      }
      if (payload.pose) {
        const pose = payload.pose as Entry;
        setEntries(old => payload.paired ? [...old.slice(0, -1), { ...pose, paired: true }] : [...old, { ...pose, paired: false }]);
        setReport(null); setSuggestions(null); setSavedPath("");
        setNotice({ kind: "ok", text: payload.paired
          ? `第 ${payload.count} 个姿态已完成双侧平均（两侧姿态差 ${Number(payload.pose.pair_span_deg ?? 0).toFixed(3)}°），已抵消部分静摩擦。`
          : `第 ${payload.count} 个姿态已采集（静止跨度 ${Number(payload.pose.pose_span_deg ?? 0).toFixed(3)}°）。可轻移后从另一侧回到同一姿态，点「采集对侧」。` });
      }
      if (payload.undo) {
        setEntries(old => old.slice(0, -1)); setReport(null); setSuggestions(null); setSavedPath("");
        setNotice({ kind: "info", text: `已撤销上一个姿态，剩余 ${payload.count} 个。` });
      }
      if (payload.report) {
        setReport(payload.report); setSuggestions(null); setSavedPath("");
        setNotice({ kind: payload.report.accepted ? "ok" : "error",
          text: payload.report.accepted ? "拟合通过，可保存报告。" : `拟合未通过筛选（${payload.report.issues.join("、")}）。` });
      }
      if (payload.suggestions) {
        setSuggestions(payload.suggestions);
        setNotice({ kind: "info", text: `已生成 D-最优建议姿态（当前条件数 ${payload.suggestions.current_condition == null ? "—（姿态不足）" : payload.suggestions.current_condition.toFixed(1)}）。请人工核对后点动到达。` });
      }
      if (payload.reset) {
        setEntries([]); setReport(null); setSuggestions(null); setSavedPath("");
        setNotice({ kind: "info", text: "已清空全部姿态和拟合结果。" });
      }
      if (payload.saved) {
        setSavedPath(payload.saved.path);
        setNotice({ kind: "ok", text: "报告已保存到本地。" });
      }
    };
    listener.current = handler;
    return () => { if (listener.current === handler) listener.current = null; };
  }, [listener]);

  useEffect(() => {
    if (!connected) {
      setReady(false); setBusyOp(null); setError("");
      setEntries([]); setReport(null); setSuggestions(null); setSavedPath("");
      setNotice(old => old ? { kind: "info", text: "机械臂连接已断开，本次未保存的采集与拟合结果已清空；重新连接后请重新采集。" } : old);
      return;
    }
    setError("");
    const sent = sendCommand({ op: "payload_info" });
    if (sent) {
      setBusyOp("info");
    } else {
      setError("机械臂连接正忙，请稍后点击「刷新基准」。");
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connected]);

  function send(op: string, extra: Record<string, unknown> = {}) {
    if (!connected || busyOp) return;
    if (!sendCommand({ op, ...extra })) {
      setError(jogBlocked ? "正在点动或等待机械臂操作完成，请松开点动后再试。" : "机械臂连接正忙，请稍后再试。");
      return;
    }
    setBusyOp(op); setError("");
  }
  function refresh() {
    if (!connected || busyOp) return;
    if (!sendCommand({ op: "payload_info" })) {
      setError("机械臂连接正忙，请稍后再试。");
      return;
    }
    setBusyOp("info"); setError("");
  }

  const show = (x: number | null | undefined, digits = 3) => x == null || !Number.isFinite(x) ? "—" : x.toFixed(digits);
  const count = entries.length;
  const pairedCount = entries.filter(entry => entry.paired).length;
  const lastPaired = count > 0 && entries[count - 1].paired;
  const canOperate = connected && ready && !jogBlocked && !busyOp;
  const canFit = canOperate && count >= minPoses;
  const step = (done: boolean, activeStep: boolean) => done ? "border-emerald-500/60 bg-emerald-500/10 text-emerald-500" : activeStep ? "border-primary/60 bg-primary/10 text-primary" : "border-border/60 text-muted-foreground";
  const step1 = connected && ready;
  const step2Done = count >= minPoses;
  const step2Active = step1 && !step2Done;
  const step3Done = !!report;
  const step3Active = step1 && step2Done && !report;

  return <details open={open} onToggle={event => setOpen(event.currentTarget.open)} className="border-t border-border/60 pt-2 space-y-2">
    <summary className="text-sm font-semibold cursor-pointer">负载辨识 · 重力模型拟合（只读）</summary>
    <p className="text-xs text-muted-foreground">复用上方机械臂只读会话，读取关节角、力矩、电流，拟合 J6 法兰上全部刚性负载的总质量与质心（控制柜当前负载 + 增量），并估计每关节常值偏置。不申请控制权、不切换模式、不写入控制柜负载参数。</p>

    <div className="flex flex-wrap items-center gap-2">
      <span className={`text-xs rounded px-2 py-1 ${step1 ? "bg-emerald-500/15 text-emerald-500" : "bg-amber-500/15 text-amber-500"}`}>
        {connected ? (ready ? "已连接机械臂 · 复用只读会话" : "正在读取负载基准…") : "未连接机械臂"}
      </span>
      {connected && <Button variant="outline" className="h-6 px-2 text-xs" disabled={!ready || !!busyOp || jogBlocked} onClick={refresh}>刷新基准</Button>}
    </div>
    {!connected && <p className="text-xs text-amber-500">请先在上方连接六轴机械臂（J7 监测模式不支持负载辨识）。连接后本面板自动复用同一只读会话，无需再单独连接；只读连接也能采集，点动需要先获取控制权。</p>}
    {error && <p role="alert" className="rounded bg-red-500/10 px-2 py-1 text-xs text-red-500">{error}</p>}

    <div className="grid grid-cols-3 gap-1 text-center text-[11px]">
      <div className={`rounded border px-1 py-1 ${step(step1, !step1)}`}>1 连接机械臂</div>
      <div className={`rounded border px-1 py-1 ${step(step2Done, step2Active)}`}>2 采集姿态（{count}/{minPoses}）</div>
      <div className={`rounded border px-1 py-1 ${step(step3Done, step3Active)}`}>3 拟合与保存</div>
    </div>

      <div className="rounded border border-border/60 p-2 space-y-1 text-xs">
        <p className="font-medium">采集操作</p>
        <div className="flex flex-wrap gap-2">
          <Button className="bg-primary hover:bg-primary/90 text-primary-foreground" disabled={!canOperate || count >= maxPoses} onClick={() => send("payload_capture")}>
            {busyOp === "payload_capture" ? "采集中…（约 0.8 秒）" : `采集当前姿态（第 ${count + 1} 个）`}
          </Button>
          <Button variant="outline" disabled={!canOperate || count === 0 || lastPaired} onClick={() => send("payload_pair")}>
            {busyOp === "payload_pair" ? "采集中…（约 0.8 秒）" : "采集对侧（同姿态）"}
          </Button>
        </div>
        <p className="text-muted-foreground">每个姿态先保持静止后点「采集当前姿态」；再轻移一点、从另一侧回到同一姿态（关节差 ≤ {pairTolerance}°）点「采集对侧」，两侧力矩取平均抵消静摩擦。最多 {maxPoses} 个姿态。{jogBlocked ? "当前机械臂正在动作或处理操作，请等待静止后再采集。" : ""}</p>
        <div className={`rounded px-2 py-1 ${count >= minPoses ? "bg-emerald-500/10 text-emerald-500" : "bg-amber-500/10 text-amber-500"}`}>
          已采集 {count} 个姿态（双侧完成 {pairedCount} 个）· {count >= minPoses ? "数量已满足，可以拟合。" : `至少需要 ${minPoses} 个，还差 ${minPoses - count} 个。`}
        </div>
        {count > 0 && !lastPaired && <div className="space-y-1 rounded border border-border/60 p-2">
          <p className="font-medium">采集对侧快捷移动</p>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" className="h-7 px-2 text-xs" disabled={!canOperate || poseMoving}
              onClick={() => {
                const away = [...entries[count - 1].q_deg];
                away[1] = away[1] + 1.5;
                if (movePose(away)) setNotice({ kind: "info", text: "正在移动 J2 +1.5° 离开原姿态；到位后点「回到该姿态」。" });
                else setError("无法移动：请确认已获取控制权、机械臂静止且状态正常。");
              }}>离开一点（J2 +1.5°）</Button>
            <Button variant="outline" className="h-7 px-2 text-xs" disabled={!canOperate || poseMoving}
              onClick={() => {
                const target = entries[count - 1].q_deg;
                if (movePose(target)) setNotice({ kind: "info", text: "正在返回原姿态；到位后再点「采集对侧」。" });
                else setError("无法移动：请确认已获取控制权、机械臂静止且状态正常。");
              }}>回到该姿态</Button>
            {poseMoving && <Button variant="outline" className="h-7 px-2 text-xs" onClick={stopMove}>停止移动</Button>}
          </div>
          <p className="text-muted-foreground">{poseMoving ? "正在逐轴移动，请等待到位后再采集。" : "流程：离开一点 → 等待到位 → 回到该姿态 → 到位后点「采集对侧」，从另一侧逼近抵消静摩擦。"}</p>
        </div>}
      </div>

      {count > 0 && <div className="rounded border border-border/60">
        <div className="flex items-center justify-between border-b border-border/60 px-2 py-1">
          <span className="text-xs font-medium">已采集姿态列表（{count}）</span>
          <Button variant="outline" className="h-6 px-2 text-xs" disabled={!canOperate} onClick={() => send("payload_undo")}>撤销上一个</Button>
        </div>
        <div className="max-h-40 overflow-auto">
          <table className="w-full text-left text-[11px]">
            <thead><tr><th className="px-2 py-1">#</th><th>类型</th><th>关节角 °（J1–J6）</th><th>力矩 N·m（J1–J6）</th></tr></thead>
            <tbody>
              {entries.map((entry, index) => <tr key={index} className="border-t border-border/40">
                <td className="px-2 py-1">{index + 1}</td>
                <td className={entry.paired ? "text-emerald-500" : "text-amber-500"}>{entry.paired ? "双侧" : "单侧"}</td>
                <td className="whitespace-nowrap">{entry.q_deg.map(v => v.toFixed(1)).join(", ")}</td>
                <td className="whitespace-nowrap">{entry.torque_nm.map(v => v.toFixed(2)).join(", ")}</td>
              </tr>)}
            </tbody>
          </table>
        </div>
      </div>}

      {count > 0 && <div className="rounded border border-emerald-500/50 bg-emerald-500/5 p-2 space-y-1 text-xs">
        <p className="font-medium text-emerald-500">最新姿态 #{count}：{lastPaired ? "双侧平均" : "单侧采集"}（静止跨度 {show(entries[count - 1].pose_span_deg, 3)}°）</p>
        <p>关节角 °：[{entries[count - 1].q_deg.map(v => v.toFixed(2)).join(", ")}]</p>
        <p>关节力矩 N·m：[{entries[count - 1].torque_nm.map(v => v.toFixed(3)).join(", ")}]</p>
        {entries[count - 1].current_a && <p>关节电流 A：[{entries[count - 1].current_a!.map(v => v.toFixed(3)).join(", ")}]</p>}
        {entries[count - 1].paired && <p>两侧姿态差：{show(entries[count - 1].pair_span_deg, 3)}°</p>}
      </div>}

      <div className="flex flex-wrap gap-2">
        <Button className={canFit ? "bg-primary hover:bg-primary/90 text-primary-foreground" : ""} variant={canFit ? undefined : "outline"} disabled={!canFit} onClick={() => send("payload_fit")}>
          {busyOp === "payload_fit" ? "拟合中…" : "拟合负载"}
        </Button>
        <Button variant="outline" disabled={!canOperate} onClick={() => send("payload_suggest", { count: 3 })}>{busyOp === "payload_suggest" ? "计算中…" : "建议下一姿态"}</Button>
        <Button variant="outline" disabled={!canOperate || !report} onClick={() => send("payload_save")}>{busyOp === "payload_save" ? "保存中…" : "保存报告"}</Button>
        <Button variant="outline" disabled={!canOperate || (count === 0 && !report)} onClick={() => send("payload_reset")}>清空</Button>
      </div>
      {!canFit && !busyOp && count < minPoses && <p className="text-xs text-muted-foreground">至少采集 {minPoses} 个姿态后「拟合负载」才可用。</p>}

      {previous ? <p className="text-xs break-words text-muted-foreground">控制柜当前负载：{show(previous.mass_kg)} kg @ [{previous.com_m.map(v => show(v, 4)).join(", ")}] m（质心按 {previousUnit ?? "—"} 解读{previousUnit === "mm" ? "，已换算为 m" : ""}）· 原始值 [{current?.map(v => show(v, 3)).join(", ") ?? "—"}]</p>
        : <p className="text-xs text-muted-foreground">控制柜当前负载：连接机械臂后读取。</p>}
      {reference ? <p className="text-xs text-muted-foreground">PGIA 夹爪参考：{show(reference.mass_kg)} kg @ [{reference.com_m.map(v => (v * 1000).toFixed(1)).join(", ")}] mm · 关节限位来源：{limitsSource === "controller" ? "控制柜" : "URDF 默认"}</p>
        : <p className="text-xs text-muted-foreground">PGIA 夹爪参考：连接机械臂后读取。</p>}

      {suggestions && <div className="rounded border border-border/60 p-2 space-y-1 text-xs">
        <p className="font-medium">D-最优建议姿态（当前条件数 {show(suggestions.current_condition, 1)}）</p>
        {suggestions.suggestions.map((item, index) => <div key={index} className="flex items-center justify-between gap-2">
          <p>建议 {index + 1}：[{item.q_deg.map(v => v.toFixed(1)).join(", ")}]° · 预计条件数 {show(item.predicted_condition, 1)}</p>
          <Button variant="outline" className="h-6 shrink-0 px-2 text-xs" disabled={!canOperate || poseMoving}
            onClick={() => {
              if (movePose(item.q_deg)) setNotice({ kind: "info", text: `正在移动到建议 ${index + 1} 姿态；到位后可直接点「采集当前姿态」。` });
              else setError("无法移动：请确认已获取控制权、机械臂静止且状态正常。");
            }}>移动到该姿态</Button>
        </div>)}
        {poseMoving && <Button variant="outline" className="h-6 px-2 text-xs" onClick={stopMove}>停止移动</Button>}
        <p className="text-muted-foreground">仅基于回归矩阵信息量；点击按钮后逐轴移动，请先核对工作空间、碰撞和线缆。</p>
      </div>}

      {report && <div className={`rounded border p-2 space-y-1 text-xs ${report.accepted ? "border-emerald-500/50" : "border-red-500/50"}`}>
        <p className={`font-medium ${report.accepted ? "text-emerald-500" : "text-red-500"}`}>
          {report.accepted ? "拟合通过" : `拟合未通过筛选：${report.issues.join("、")}`}
        </p>
        <div className="grid grid-cols-2 gap-x-2 gap-y-1">
          <p>总质量：{show(report.mass_kg)} ± {show(report.mass_std_kg)} kg</p>
          <p>质心：[{report.com_mm?.map(v => show(v, 1)).join(", ") ?? "—"}] mm</p>
          <p>质心标准差：[{report.com_std_m?.map(v => show(v * 1000, 1)).join(", ") ?? "—"}] mm</p>
          <p>基准/增量：{show(report.previous_payload.mass_kg)} → +{show(report.delta_payload.mass_kg)} kg</p>
          <p>残差 RMS：{show(report.rms_nm)} N·m（前 {show(report.rms_before_nm)}）</p>
          <p>拟合度：{show(report.fit_ratio)}</p>
          <p>条件数：{show(report.sigma_ratio, 1)}（上限 {show(report.max_condition, 0)}）</p>
          <p>姿态：{report.poses} 个{report.paired_poses != null ? `（双侧 ${report.paired_poses}）` : ""}</p>
          <p>留一关节变化：{show(report.mass_shift_kg)} kg（限值 {show(report.mass_shift_limit_kg)} kg{report.worst_omitted_joint ? `，J${report.worst_omitted_joint}` : ""}）</p>
          <p>夹爪校验：{report.gripper_sanity.consistent ? "一致" : "偏差较大"}（质量比 {show(report.gripper_sanity.mass_ratio, 2)}）</p>
        </div>
        <p>每关节残差 N·m：[{report.joint_rms_nm.map(v => show(v, 2)).join(", ")}]</p>
        <p>每关节偏置 N·m：[{report.bias_nm.map(v => show(v, 2)).join(", ")}]</p>
        <p>每关节权重：[{report.joint_weights.map(v => show(v, 2)).join(", ")}]</p>
        {report.current_check && <p>力矩/电流相关性：{show(report.current_check.pooled_correlation, 2)}（按关节 [{report.current_check.joint_correlation.map(v => show(v, 2)).join(", ")}]）</p>}
        <p className="text-muted-foreground">坐标系：{report.frame}；结果依赖力矩符号与零位假设，控制柜负载参数单位/坐标系尚未实机核对。</p>
        {report.warnings.map(w => <p key={w} role="status" className="text-amber-500">{w}</p>)}
      </div>}

      {savedPath && <p className="break-all rounded bg-emerald-500/10 px-2 py-1 text-xs text-emerald-500">报告已保存：{savedPath}</p>}

    {notice && <p role="status" className={`text-xs break-all ${notice.kind === "ok" ? "text-emerald-500" : notice.kind === "error" ? "text-red-500" : "text-muted-foreground"}`}>{notice.text}</p>}
  </details>;
}
