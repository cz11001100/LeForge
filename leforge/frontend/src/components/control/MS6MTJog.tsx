import { useEffect, useRef, useState } from "react";
import VisualizerPanel from "./VisualizerPanel";
import Twin from "./MS6MTTwin";
import { useNavigate } from "react-router-dom";
import {
  Play,
  Square,
  Minus,
  Plus,
  OctagonX,
  Power,
  ShieldCheck,
  Settings2,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card, CardHeader, CardContent, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogTitle,
  DialogHeader,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";

type Status = {
  bodies: number[][];
  gap?: number | null;
  jaw_warning?: string;
  pose: number[];
  power: number;
  home: number;
  moving: number;
  safety: number[];
  mode: number;
  limits: [number, number][];
  alarms: string[];
  blocks: string[];
  owned: boolean;
  enabled: boolean;
  sampled: number;
  message: string;
};
type Request = {
  op: string;
  axis?: number;
  delta?: number;
  speed?: number;
  phrase?: string;
  token?: string;
};
type Pending = Request & { pose: number[]; token: string };
const degrees = (n: number) => n.toFixed(3) + "°";

export default function MS6MTJog({ name }: { name: string }) {
  const navigate = useNavigate();
  const [cameraPanel, setCameraPanel] = useState<HTMLDivElement | null>(null);
  const [jaw, setJaw] = useState(false);
  const monitor = useRef(false);
  const ref = useRef<WebSocket | null>(null);
  const [state, setState] = useState<Status | null>(null);
  const [phase, setPhase] = useState("未连接");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState("");
  const [phrase, setPhrase] = useState("");
  const [step, setStep] = useState(0.1);
  const [speed, setSpeed] = useState(1);
  const [confirmText, setConfirmText] = useState("");
  const ending = useRef(false);
  const lock = useRef(false);
  const end = (op = "close") => {
    const ws = ref.current;
    if (!ws || ending.current) return;
    ending.current = true;
    setPending(null);
    setPhase("正在断开…");
    setState(null);
    setBusy(true);
    if (ws.readyState === WebSocket.OPEN) ws.send(monitor.current ? "disconnect" : JSON.stringify({ op }));
    else ws.close();
  };
  useEffect(() => {
    const leave = () => end("stop");
    const hidden = () => {
      if (document.hidden) leave();
    };
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") leave();
    };
    window.addEventListener("pagehide", leave);
    document.addEventListener("visibilitychange", hidden);
    window.addEventListener("keydown", key, true);
    return () => {
      window.removeEventListener("pagehide", leave);
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("keydown", key, true);
      const ws = ref.current;
      ref.current = null;
      ws?.close();
    };
  }, []);
  useEffect(() => {
    if (!pending) return;
    const timer = setTimeout(() => {
      setPending(null);
      setError("确认已过期，请重新选择。");
    }, 7500);
    return () => clearTimeout(timer);
  }, [pending]);
  function connect() {
    if (ref.current) return;
    ending.current = false;
    lock.current = false;
    setError("");
    setBusy(true);
    setPhase("连接中…");
    monitor.current = jaw;
    const ws = new WebSocket(
      (location.protocol === "https:" ? "wss://" : "ws://") + location.host + (jaw ? "/ws/ms6mt-twin/" : "/ws/ms6mt-jog/") + encodeURIComponent(name),
    );
    ref.current = ws;
    let last = Date.now();
    let sampled = 0;
    const timer = setInterval(() => {
      if (ref.current !== ws) {
        clearInterval(timer);
        return;
      }
      if (sampled && !ending.current && Date.now() - sampled > 2500) {
        setState(null);
        end("stop");
        setError("反馈已过期，已停止同步。");
        return;
      }
      if (Date.now() - last > 9000) {
        ws.close();
        return;
      }
      if (!jaw && ws.readyState === WebSocket.OPEN && !ending.current)
        ws.send(JSON.stringify({ op: "ping" }));
    }, 800);
    const finish = (message: string) => {
      clearInterval(timer);
      if (ref.current !== ws) return;
      ref.current = null;
      ws.close();
      setState(null);
      setPhrase("");
      setPending(null);
      setBusy(false);
      setPhase(message ? "连接异常" : "已断开");
      setError(message);
    };
    ws.onopen = () => {
      if (!ending.current) ws.send(jaw ? "monitor" : "read-twin");
    };
    ws.onmessage = (e) => {
      if (ref.current !== ws) return;
      const data = JSON.parse(e.data);
      last = Date.now();
      if (data.error || data.closed || data.released) {
        finish(data.error || "");
        return;
      }
      if (ending.current) return;
      if (data.state || jaw) {
        const s: Status = jaw ? {
          pose: data.pose?.slice(0, 6), gap: data.pose?.[6], bodies: data.bodies,
          sampled: data.sampled, jaw_warning: data.info?.jaw_warning,
          power: data.info?.power, home: data.info?.home, moving: data.info?.moving,
          mode: -1, safety: [], limits: [], alarms: [], blocks: [],
          enabled: false, owned: false, message: "",
        } : data.state;
        if (!Array.isArray(s.pose) || s.pose.length !== 6 || !s.pose.every(Number.isFinite) ||
            (jaw && (data.info?.mode !== "monitor" || data.pose.length !== 7 ||
              !(s.gap === null || Number.isFinite(s.gap)))) ||
            !Number.isFinite(s.sampled) || Math.abs(Date.now() - s.sampled * 1000) > 2500 ||
            !Array.isArray(s.bodies) || s.bodies.length !== (s.gap == null ? 7 : 9) ||
            !s.bodies.every(b => Array.isArray(b) && b.length === 7 && b.every(Number.isFinite))) {
          end("stop");
          return;
        }
        sampled = s.sampled * 1000;
        setState(s);
        setPhase(jaw ? "夹爪监测 · 只读" : s.owned ? "已获取控制权" : "已连接 · 只读");
        if (jaw && ws.readyState === WebSocket.OPEN) ws.send("next");
        if (!lock.current) setBusy(false);
      }
      if (data.ack) {
        lock.current = false;
        setBusy(false);
        setError(data.warning || "");
        setConfirmText("");
        setPending(data.confirm || null);
        if (!data.confirm) setPhrase("");
      }
    };
    ws.onclose = () => finish("未收到释放确认，请核对控制柜状态。");
  }
  function send(cmd: Request) {
    if (monitor.current) return;
    const ws = ref.current;
    if (
      !ws ||
      ws.readyState !== WebSocket.OPEN ||
      lock.current ||
      ending.current
    )
      return;
    lock.current = true;
    setBusy(true);
    setError("");
    setPending(null);
    setConfirmText("");
    ws.send(JSON.stringify(cmd));
  }
  const ready =
    state?.owned && state.enabled && !busy && !pending && !state.blocks.length;
  const canJog = ready && state?.power === 1 && state.home === 1;
  const preview =
    pending?.op === "step" && pending.axis && pending.delta
      ? "J" +
        pending.axis +
        "　" +
        degrees(pending.pose[pending.axis - 1]) +
        " → " +
        degrees(pending.pose[pending.axis - 1] + pending.delta) +
        "　速度 " +
        pending.speed +
        "%"
      : pending?.op === "on"
        ? "伺服上电"
        : "伺服下电";
  const confirmLabel =
    pending?.op === "step" ? "点动" : pending?.op === "on" ? "上电" : "下电";
  return (
    <div className="min-h-screen bg-sky-50 flex items-start lg:items-center justify-center p-2 sm:p-4">
      <main className="w-full flex lg:h-[95vh]">
        <VisualizerPanel
          onGoBack={() => navigate("/")}
          title="遥操作 Teleoperation"
          viewer={<Twin panel={cameraPanel} bodies={state?.bodies} sampled={state?.sampled} />}
          headerExtra={<>
            <span className="text-xs hidden xl:inline">{name} · 数字孪生</span>
          <span
            role="status"
            className="rounded-md border border-sky-300 px-2 py-1 text-xs"
          >
            {phase}
          </span>
          <Button
            className="ml-auto text-xs bg-red-700 hover:bg-red-800 text-white"
            disabled={!ref.current}
            onClick={() => end("stop")}
          >
            <OctagonX className="mr-2 h-5 w-5" />
            停止点动并断开 · Esc
          </Button>
          </>}
          rightSlot={
            <aside className="flex flex-col gap-3 lg:min-h-0 lg:overflow-y-auto lg:pr-1">
        {error && (
          <div role="alert" className="rounded-md border border-red-500 p-3">
            {error}
          </div>
        )}
          <div ref={setCameraPanel} className="shrink-0" />
          <Card className="shrink-0 bg-sky-100 border-sky-300 text-slate-800">
            <CardHeader className="p-4 pb-3">
              <CardTitle className="text-lg font-medium flex items-center gap-2">
                <ShieldCheck className="w-5 h-5 text-blue-700" /> 状态监测 Status
              </CardTitle>
            </CardHeader>
            <CardContent className="px-4 pb-4 space-y-3">
              <div className="font-mono text-xs">MS6MT · 192.168.10.200 · 机器人 1</div>
              <label className="flex gap-2 items-center text-sm">
                <input type="checkbox" checked={jaw} disabled={!!ref.current}
                  onChange={e => setJaw(e.target.checked)} /> 同时读取 J7 夹爪
              </label>
              <p className="text-xs text-slate-600">{jaw
                ? "连接时临时获取控制权，仅监测，断开释放。点动不可用。"
                : "连接仅读取 J1–J6，不申请控制权，不上电。未读取夹指时隐藏指尖。"}</p>
              <Button
                className="w-full bg-blue-600 hover:bg-blue-700 text-white rounded-full py-6 text-lg"
                onClick={() => (ref.current ? end() : connect())}
              >
                {ref.current ? <Square className="w-5 h-5 mr-2" /> : <Play className="w-5 h-5 mr-2" />}
                {ref.current ? "断开连接" : "连接并读取状态"}
              </Button>
              <dl className="grid grid-cols-2 gap-3 text-sm">
                {[
                  [
                    "伺服",
                    state &&
                      ["已下电", "已上电", "上电中", "下电中"][state.power],
                  ],
                  ["回零", state && ["未回零", "已回零", "回零中"][state.home]],
                  ["运动", state && ["停止", "准备", "运动中"][state.moving]],
                  [
                    "模式",
                    state && ["无效", "自动", "手动", "手动高速"][state.mode],
                  ],
                  ["急停", state && ["未触发", "触发"][state.safety[0]]],
                  ["保护停", state && ["未触发", "触发"][state.safety[1]]],
                ].map(([k, v]) => (
                  <div
                    key={k}
                    className="border-b border-sky-200 py-2 flex justify-between gap-2"
                  >
                    <dt>{k}</dt>
                    <dd className="font-semibold">{v || "—"}</dd>
                  </div>
                ))}
              </dl>
              <div className="text-sm break-words">
                报警 ·{" "}
                {state
                  ? jaw ? "此模式未读取" : state.alarms.length
                    ? state.alarms.join(" / ")
                    : "未返回报警"
                  : "待读取"}
              </div>
              {jaw && <p className="text-sm">J7 夹爪开度　{state?.gap == null ? "—" : state.gap.toFixed(1) + " mm"} {state?.jaw_warning}</p>}
              {state && !state.enabled && !jaw && (
                <p className="rounded-md border p-3 text-sm">
                  本次服务仅开放只读连接。获取控制权、上下电及点动已锁定。
                </p>
              )}
              {state?.blocks.map((v) => (
                <p key={v} className="text-sm">
                  {v}
                </p>
              ))}
              {state?.message && (
                <p className="text-sm font-semibold">{state.message}</p>
              )}
              <details className="border-t border-sky-200 pt-2">
              <summary className="text-sm cursor-pointer">控制权与伺服电源{!state?.enabled ? " · 已锁定" : ""}</summary>
              <div className="space-y-2 pt-2">
              {state?.enabled && !state.owned && (
                <Input
                  aria-label="控制权确认"
                  value={phrase}
                  onChange={(e) => setPhrase(e.target.value)}
                  placeholder="现场确认后输入 MS6MT"
                />
              )}
              <Button
                variant="outline"
                className="w-full"
                disabled={
                  !state?.enabled ||
                  busy ||
                  (!state.owned && phrase !== "MS6MT")
                }
                onClick={() =>
                  send(
                    state?.owned ? { op: "release" } : { op: "claim", phrase },
                  )
                }
              >
                {state?.owned ? "释放控制权" : "获取控制权"}
              </Button>
              <div className="grid grid-cols-2 gap-3">
                <Button
                  variant="outline"
                  disabled={!ready || state?.power !== 0 || state?.moving !== 0}
                  onClick={() => send({ op: "on" })}
                >
                  <Power className="w-4 mr-1" />
                  上电
                </Button>
                <Button
                  variant="outline"
                  disabled={!ready || state?.power !== 1}
                  onClick={() => send({ op: "off" })}
                >
                  下电
                </Button>
              </div>
              </div>
              </details>
            </CardContent>
          </Card>
          <Card className="shrink-0 bg-sky-100 border-sky-300 text-slate-800">
            <CardHeader className="p-4 pb-3">
              <CardTitle className="text-lg font-medium flex gap-2 items-center">
                <Settings2 className="w-5 h-5 text-teal-700" /> 关节控制 Joint control
              </CardTitle>
            </CardHeader>
            <CardContent className="px-4 pb-4 space-y-5">
              <div className="grid grid-cols-2 gap-4">
                <label className="text-sm">
                  单步角度
                  <select
                    className="block mt-2 bg-transparent border border-sky-300 rounded-md p-2 w-full"
                    disabled={busy}
                    value={step}
                    onChange={(e) => setStep(Number(e.target.value))}
                  >
                    {[0.1, 0.2, 0.5].map((v) => (
                      <option key={v} value={v}>
                        {v}°
                      </option>
                    ))}
                  </select>
                </label>
                <label className="text-sm">
                  点动速度
                  <select
                    className="block mt-2 bg-transparent border border-sky-300 rounded-md p-2 w-full"
                    disabled={busy}
                    value={speed}
                    onChange={(e) => setSpeed(Number(e.target.value))}
                  >
                    {[1, 2, 3, 4, 5].map((v) => (
                      <option key={v} value={v}>
                        {v}%
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <div>
                {Array.from({ length: 6 }, (_, i) => {
                  const angle = state?.pose[i],
                    range = state?.limits[i];
                  const button = (dir: number) => (
                    <Button
                      variant="outline"
                      size="icon"
                      aria-label={"J" + (i + 1) + (dir > 0 ? " 增加" : " 减少")}
                      disabled={
                        !canJog ||
                        angle == null ||
                        !range ||
                        angle + dir * step < range[0] ||
                        angle + dir * step > range[1]
                      }
                      onClick={() =>
                        send({
                          op: "step",
                          axis: i + 1,
                          delta: dir * step,
                          speed,
                        })
                      }
                    >
                      {dir > 0 ? <Plus /> : <Minus />}
                    </Button>
                  );
                  return (
                    <div
                      key={i}
                      className="flex items-center gap-2 py-1 border-b border-sky-200"
                    >
                      <strong>J{i + 1}</strong>
                      <div className="flex-1 min-w-0">
                        <div className="font-mono text-sm">
                          {angle != null ? degrees(angle) : "—"}
                        </div>
                        <div className="text-xs">
                          {range
                            ? range.map((v) => v.toFixed(2) + "°").join(" 至 ")
                            : "限位待读取"}
                        </div>
                      </div>
                      {button(-1)}
                      {button(1)}
                    </div>
                  );
                })}
              </div>
              <p className="text-sm">
                每次仅发送一次寸动，需单独确认。限位取控制柜与 ±180°
                的交集并向内保留 0.2°。不自动回零、清报警或操作夹爪。
              </p>
              {state && (
                <p className="text-xs">
                  采样时间{" "}
                  {new Date(state.sampled * 1000).toLocaleTimeString("zh-CN", {
                    hour12: false,
                  })}
                </p>
              )}
            </CardContent>
          </Card>
            </aside>
          }
        />
        <Dialog
          open={!!pending}
          onOpenChange={(open) => {
            if (!open && pending) send({ op: "cancel" });
          }}
        >
          <DialogContent>
            <DialogHeader>
              <DialogTitle>确认真机操作 · {name}</DialogTitle>
              <DialogDescription>
                192.168.10.200 · {preview}
                。请先确认工作区及负载安全，现场急停可用。输入“{confirmLabel}
                ”后单独确认。
              </DialogDescription>
            </DialogHeader>
            <Input
              aria-label="操作确认"
              autoComplete="off"
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
            />
            <DialogFooter>
              <Button variant="outline" onClick={() => send({ op: "cancel" })}>
                取消
              </Button>
              <Button
                variant="destructive"
                disabled={busy || !pending || confirmText !== confirmLabel}
                onClick={() =>
                  pending && send({ op: "confirm", token: pending.token })
                }
              >
                确认{confirmLabel}
              </Button>
            </DialogFooter>
          </DialogContent>
        </Dialog>
      </main>
    </div>
  );
}
