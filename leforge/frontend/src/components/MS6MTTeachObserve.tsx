import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";

type Frame = { elapsed_s: number; read_duration_s: number; host_time_unix_s: number; joints_deg: number[]; state: Record<string, unknown>; controller_mode: number | null; mode_error: string | null };

export default function MS6MTTeachObserve({ robot }: { robot: string }) {
  const socket = useRef<WebSocket | null>(null);
  const pending = useRef<Record<string, string> | null>(null);
  const [active, setActive] = useState(false);
  const [recording, setRecording] = useState(false);
  const [task, setTask] = useState("六轴示教观察");
  const [frame, setFrame] = useState<Frame | null>(null);
  const [count, setCount] = useState(0);
  const [note, setNote] = useState("");
  const [error, setError] = useState("");
  useEffect(() => () => { socket.current?.close(); socket.current = null; }, []);
  function start() {
    if (socket.current) return;
    setError(""); setNote("正在连接控制柜…"); setFrame(null); setActive(true);
    const ws = new WebSocket(`${location.protocol === "https:" ? "wss:" : "ws:"}//${location.host}/ws/ms6mt-teach-observe/${encodeURIComponent(robot)}`);
    socket.current = ws;
    ws.onopen = () => ws.send(JSON.stringify({ op: "observe" }));
    ws.onmessage = (e) => {
      if (socket.current !== ws) return;
      const d = JSON.parse(e.data);
      if (d.error) { setError(d.error); setNote(""); return; }
      if (d.saved) { setNote(`已保存 ${d.saved.frames} 帧到 ${d.saved.path}`); setRecording(false); }
      if (d.discarded) { setNote("已丢弃本段观测"); setRecording(false); }
      if (d.frame) { setFrame(d.frame); setRecording(d.recording); setCount(d.count); setNote(old => old === "正在连接控制柜…" ? "只读观察中" : old); }
      const next = pending.current || { op: "next" }; pending.current = null;
      if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(next));
    };
    ws.onerror = () => setError("连接失败，请检查后台和控制柜。");
    ws.onclose = () => { if (socket.current !== ws) return; socket.current = null; pending.current = null; setActive(false); setRecording(false); setNote(old => old === "只读观察中" ? "连接已关闭；未保存的观测已放弃。" : old); };
  }
  function command(op: string) { pending.current = op === "record" ? { op, task } : { op }; }
  return <section className="rounded-lg border border-sky-300 bg-sky-50/70 p-5 space-y-3 text-slate-800">
    <h2 className="text-lg font-semibold">厂家拖动示教 · 六轴只读观察</h2>
    <p className="text-sm">本功能不进入或退出拖动模式，不登录控制柜，不发送动作；请通过厂家已验证的方式操作。夹爪、相机与动作目标不在本段记录中。</p>
    <label className="block text-sm">示教名称 <input className="border rounded p-2 w-full bg-white" maxLength={120} value={task} disabled={recording} onChange={e => setTask(e.target.value)} /></label>
    <div className="flex flex-wrap gap-2">
      {!active ? <Button onClick={start}>连接并观察六轴</Button> : <>
        {!recording ? <Button onClick={() => command("record")} disabled={!frame || !task.trim()}>开始录制</Button> : <>
          <Button onClick={() => command("save")} disabled={count < 2}>停止并保存</Button>
          <Button variant="outline" onClick={() => command("discard")}>丢弃本段</Button>
        </>}
        <Button variant="outline" onClick={() => command("disconnect")} disabled={recording}>断开观察</Button>
      </>}
    </div>
    {recording && <p role="status">录制中 · {count} 帧（最多 1200 帧）</p>}
    {frame && <>
      <div className="grid grid-cols-3 gap-2">{frame.joints_deg.map((v, i) => <div key={i} className="rounded bg-white p-2">J{i+1}: {v.toFixed(2)}°</div>)}</div>
      <p className="text-sm">控制器模式：{frame.controller_mode === null ? "不可读取" : ({0:"普通运动",1:"拖动示教",2:"力控"} as Record<number,string>)[frame.controller_mode] || `未知 (${frame.controller_mode})`} · 主机反馈时间 {new Date(frame.host_time_unix_s * 1000).toLocaleTimeString()} · 读取耗时 {(frame.read_duration_s * 1000).toFixed(0)} ms</p>
      {frame.mode_error && <p className="text-sm">模式读取失败：{frame.mode_error}</p>}
    </>}
    {note && <p role="status" className="text-sm break-all">{note}</p>}{error && <p role="alert" className="text-red-700">{error}</p>}
    <p className="text-xs">保存为本机六轴观测 JSON，不是训练动作标签，也不可直接用于真机回放。关闭页面或连接中断会放弃未保存的片段。</p>
  </section>;
}
