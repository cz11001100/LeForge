import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";

type Metric = { mean: number; std: number; min: number; max: number; range: number };
type Key = "position_deg" | "torque_nm" | "current_a";
type Configuration = { values: Record<string, number[] | null>; errors: Record<string, string> };
type Summary = { samples: number; elapsed_s: number; valid_samples: Record<Key, number>; stable_state: boolean; stationary_reported: boolean; controller_stable: boolean; alarms_stable: boolean; controller_status: number[] | null; alarms: (number | string)[] | null; pose_span_deg: number | null; reference_state: Record<string, number> | null; eligible_for_comparison: boolean; stats: Record<Key, Metric[] | null>; field_errors: Partial<Record<Key, string[]>>; configuration_stable?: boolean; configuration_before?: Configuration; configuration_after?: Configuration };
type Segment = { number: number; summary: Summary; path: string };
type Comparison = { segment: number; comparable: boolean; reason?: string; mean_difference_vs_first?: Record<Key, number[]> };

export default function MS6MTFeedbackCapture({ name, disabled, disabledHint, onActiveChange }: { name: string; disabled: boolean; disabledHint?: string; onActiveChange: (active: boolean) => void }) {
  const socket = useRef<WebSocket | null>(null);
  const working = useRef(false);
  const [active, setActive] = useState(false);
  const [ready, setReady] = useState(false);
  const [capturing, setCapturing] = useState(false);
  const [segments, setSegments] = useState<Segment[]>([]);
  const [comparisons, setComparisons] = useState<Comparison[]>([]);
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");
  useEffect(() => () => { const ws = socket.current; socket.current = null; ws?.close(); onActiveChange(false); }, [onActiveChange]);
  function connect() {
    if (socket.current || disabled) return;
    setError(""); setSegments([]); setComparisons([]); setProgress("正在连接…"); setActive(true); onActiveChange(true);
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws/ms6mt-feedback/${encodeURIComponent(name)}`);
    socket.current = ws;
    ws.onopen = () => ws.send(JSON.stringify({ op: "connect" }));
    ws.onmessage = event => {
      if (socket.current !== ws) return;
      const data = JSON.parse(event.data);
      if (data.error) { setError(data.error); setProgress(""); return; }
      if (data.ready) { setReady(true); setProgress("已连接，保持机械臂静止后采集。"); }
      if (data.progress) setProgress(`第 ${data.progress.segment} 段 · ${data.progress.count} 帧 · ${data.progress.elapsed_s.toFixed(1)} 秒${data.progress.error ? ` · ${data.progress.error}` : ""}`);
      if (data.segment) {
        setSegments(old => [...old, data.segment]); setComparisons(data.comparison || []);
        working.current = false; setCapturing(false); setProgress(`第 ${data.segment.number} 段已保存。`);
      }
    };
    ws.onerror = () => setError("连接失败，请检查后台和控制柜。");
    ws.onclose = () => {
      if (socket.current !== ws) return;
      socket.current = null; setReady(false); setActive(false); setCapturing(false); onActiveChange(false);
      if (working.current) setError("连接中断，本段可能未保存；已完成的段仍保存在磁盘。");
      working.current = false;
    };
  }
  function capture() {
    const ws = socket.current;
    if (!ws || ws.readyState !== WebSocket.OPEN || working.current || segments.length >= 3) return;
    working.current = true; setCapturing(true); setError(""); ws.send(JSON.stringify({ op: "capture" }));
  }
  function disconnect() {
    const ws = socket.current;
    if (!ws || working.current) return;
    ws.send(JSON.stringify({ op: "disconnect" }));
  }
  const show = (x: number) => Number.isFinite(x) ? x.toFixed(3) : "—";
  return <details className="border-t border-border/60 pt-3 space-y-2">
    <summary className="text-sm font-semibold cursor-pointer">六轴只读反馈采集（原始数据）</summary>
    <p className="text-xs text-muted-foreground">仅查看/保存原始六轴反馈；负载参数拟合请使用下方「负载辨识 · 重力模型拟合」。先断开上方状态连接；每段保持机械臂静止约 8 秒，连续采集三段并比较。程序不申请控制权、不切换模式、不发送运动或夹爪指令。</p>
    <div className="flex flex-wrap gap-2">
      {!active ? <Button variant="outline" disabled={disabled} onClick={connect}>连接只读采集</Button> : <>
        <Button variant="outline" disabled={!ready || capturing || segments.length >= 3} onClick={capture}>采集第 {Math.min(segments.length+1, 3)} 段</Button>
        <Button variant="outline" disabled={capturing} onClick={disconnect}>断开采集</Button>
      </>}
    </div>
    {disabled && !active && <p className="text-xs text-amber-500">{disabledHint || "请先断开上方状态连接并释放控制权。"}</p>}
    {progress && <p role="status" className="text-xs">{progress}</p>}
    {error && <p role="alert" className="text-xs text-red-500">{error}</p>}
    {segments.map(segment => <div key={segment.number} className="rounded border border-border/60 p-2 space-y-1 text-xs">
      <p>第 {segment.number} 段：{segment.summary.samples} 帧 / {show(segment.summary.elapsed_s)} 秒；状态{segment.summary.stationary_reported ? "报告静止" : "不满足静止筛选"}；姿态跨度 {segment.summary.pose_span_deg == null ? "未知" : `${show(segment.summary.pose_span_deg)}°`}</p>
      {segment.summary.reference_state?.power !== 1 && <p className="text-amber-500">未确认伺服上电；力矩和电流是否可用于承重分析尚不能判断。</p>}
      <p>控制柜状态：{segment.summary.controller_stable ? segment.summary.controller_status?.join(" / ") : "不一致或无法读取"}；报警：{!segment.summary.alarms_stable ? "不一致或无法读取" : segment.summary.alarms?.length ? segment.summary.alarms.join(" / ") : "未返回报警"}</p>
      <p>有效帧：角度 {segment.summary.valid_samples.position_deg}，力矩 {segment.summary.valid_samples.torque_nm}，电流 {segment.summary.valid_samples.current_a}。{segment.summary.eligible_for_comparison ? "符合本程序静态筛选。" : "不符合静态筛选，请检查状态和反馈。"}</p>
      <p>采集前后负载及安装配置：{segment.summary.configuration_stable ? "读取一致" : "读取失败或发生变化，不能用于段间比较"}。</p>
      {segment.summary.configuration_before && <p className="break-all text-muted-foreground">采集前 SDK 原始值：负载 {segment.summary.configuration_before.values.payload?.join(" / ") ?? "读取失败"}；安装姿态 {segment.summary.configuration_before.values.mount_pose?.join(" / ") ?? "读取失败"}。单位与坐标系待厂家确认。</p>}
      {[segment.summary.configuration_before, segment.summary.configuration_after].flatMap((config, index) => Object.entries(config?.errors ?? {}).map(([key, value]) => <p key={`${index}-${key}`} className="text-amber-500">{index ? "采集后" : "采集前"} {key}：{value}</p>))}
      {Object.entries(segment.summary.field_errors).filter(([, errors]) => errors.length > 0).map(([key, errors]) => <p key={key} className="text-amber-500">{key}：{errors.join(" / ")}</p>)}
      <div className="overflow-x-auto"><table className="w-full text-left"><thead><tr><th>轴</th><th>角度均值±标准差/范围 °</th><th>力矩均值±标准差/范围 Nm</th><th>电流均值±标准差/范围 A</th></tr></thead><tbody>
        {Array.from({ length: 6 }, (_, i) => <tr key={i}><td>J{i+1}</td>{(["position_deg", "torque_nm", "current_a"] as Key[]).map(k => { const v = segment.summary.stats[k]?.[i]; return <td key={k}>{v ? `${show(v.mean)} ± ${show(v.std)} / ${show(v.range)}` : "—"}</td>; })}</tr>)}
      </tbody></table></div>
      <p className="break-all text-muted-foreground">已保存：{segment.path}</p>
    </div>)}
    {comparisons.map(c => <div key={c.segment} className="text-xs border border-border/60 p-2 rounded">
      <p>第 {c.segment} 段与第 1 段：{c.comparable ? "满足可比筛选；以下为均值差" : c.reason}</p>
      {c.comparable && c.mean_difference_vs_first && <><p>角度差 °：{c.mean_difference_vs_first.position_deg.map(show).join(" / ")}</p><p>力矩差 Nm：{c.mean_difference_vs_first.torque_nm.map(show).join(" / ")}</p><p>电流差 A：{c.mean_difference_vs_first.current_a.map(show).join(" / ")}</p></>}
    </div>)}
    <p className="text-xs text-muted-foreground">控制柜状态、报警和三类数值依次读取、非同步；0.1° 阈值只是筛选数据，不能证明传感器精度。SDK 力矩可能为估算值，需独立校验。</p>
  </details>;
}
