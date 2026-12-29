import { useEffect, useRef, useState } from "react";
import { useApi } from "@/contexts/ApiContext";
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
import { Card, CardHeader, CardContent, CardTitle } from "@/components/ui/card";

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
  hold_supported?: boolean;
  hold_protocol?: number;
  on_blocks?: string[];
  home_blocks?: string[];
  owned: boolean;
  enabled: boolean;
  sampled: number;
  message: string;
};
type Request = {
  hold?: boolean;
  hold_id?: string;
  op: string;
  axis?: number;
  delta?: number;
  direction?: number;
  speed?: number;
  phrase?: string;
  token?: string;
};
const degrees = (n: number) => n.toFixed(3) + "°";
const supportsHold = (s: Status) => s.hold_supported === true && s.hold_protocol === 3;
const UI_VERSION = "home-ui-5 · 2026-12-29";

type Hold = {
  id: number;
  button: HTMLButtonElement;
  cmd: Request;
  started: number;
  phase: "prepare" | "check" | "feedback";
};

function stillHeld(h: Hold | null, request: Request, phase: Hold["phase"]) {
  return h && h.phase === phase &&
    h.button.isConnected && h.button.hasPointerCapture(h.id) &&
    document.hasFocus() && !document.hidden && request.hold_id === h.cmd.hold_id &&
    request.axis === h.cmd.axis && request.direction === h.cmd.direction && request.speed === h.cmd.speed;
}

export default function MS6MTJogWindows({ name }: { name: string }) {
  const { wsBaseUrl } = useApi();
  const navigate = useNavigate();
  const [cameraPanel, setCameraPanel] = useState<HTMLDivElement | null>(null);
  const [jaw, setJaw] = useState(false);
  const monitor = useRef(false);
  const ref = useRef<WebSocket | null>(null);
  const [state, setState] = useState<Status | null>(null);
  const [phase, setPhase] = useState("未连接");
  const [waiting, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [step, setStep] = useState(0.1);
  const [speed, setSpeed] = useState(1);
  const [repeat, setRepeat] = useState(false);
  const increment = repeat ? 5 : step; // direction clearance only in continuous mode
  const [pressed, setPressed] = useState(0);
  const [progress, setProgress] = useState("");
  const busy = waiting || pressed !== 0;
  const held = useRef<Hold | null>(null);
  function releaseHold(source?: Event | string) {
    const h = held.current;
    if (!h) return;
    held.current = null;
    const reason = typeof source === "string" ? source : source?.type ?? "cancel";
    const label = ({ pointerup: "已松开", pointercancel: "指针操作取消", blur: "窗口失焦",
      leave: "指针移出按钮", capture: "失去指针捕获",
      proof: "按住状态未通过复核", stale: "状态更新超时" } as Record<string,string>)[reason];
    setProgress(label || "长按结束，请核对关节反馈。");
    setPressed(0);
    if (ref.current?.readyState === WebSocket.OPEN)
      ref.current.send(JSON.stringify({ op: "hold-end", reason,
        elapsed: Math.round(performance.now() - h.started) }));
  }
  const powerTarget = useRef<"on" | "off" | null>(null);
  const powerStage = useRef<
    "wait-connect" | "claim" | "on" | "off" | "confirm" | null
  >(null);
  const claimBlocked = useRef(false);
  const ending = useRef(false);
  const lock = useRef(false);
  const end = (op = "close") => {
    releaseHold();
    const ws = ref.current;
    if (!ws || ending.current) return;
    ending.current = true;
    powerStage.current = null;
    powerTarget.current = null;
    claimBlocked.current = false;
    setPhase("正在断开…");
    setState(null);
    setBusy(true);
    if (ws.readyState === WebSocket.OPEN) ws.send(monitor.current ? "disconnect" : JSON.stringify({ op }));
    else ws.close();
  };
  useEffect(() => {
    window.addEventListener("blur", releaseHold);
    window.addEventListener("pointerup", releaseHold, true);
    window.addEventListener("pointercancel", releaseHold, true);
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
      window.removeEventListener("blur", releaseHold);
      window.removeEventListener("pointerup", releaseHold, true);
      window.removeEventListener("pointercancel", releaseHold, true);
      releaseHold();
      window.removeEventListener("pagehide", leave);
      document.removeEventListener("visibilitychange", hidden);
      window.removeEventListener("keydown", key, true);
      const ws = ref.current;
      ref.current = null;
      ws?.close();
    };
  }, []);
  function connect() {
    if (ref.current) return;
    ending.current = false;
    lock.current = false;
    claimBlocked.current = false;
    setError("");
    setBusy(true);
    setPhase("连接中…");
    monitor.current = jaw;
    const ws = new WebSocket(
      wsBaseUrl + (jaw ? "/ws/ms6mt-twin/" : "/ws/ms6mt-jog/") + encodeURIComponent(name),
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
      releaseHold();
      ref.current = null;
      ws.close();
      setState(null);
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
      if (data.hold_check) {
        // A separate reply inside the current command. Do not unlock or queue
        // another step while the SDK is waiting for this single-use proof.
        const h = held.current;
        const check = data.hold_check;
        if (check.live && check.sample) {
          const sample = check.sample as Status;
          if (!Array.isArray(sample.pose) || sample.pose.length !== 6 || !sample.pose.every(Number.isFinite) ||
              !Array.isArray(sample.bodies) || sample.bodies.length !== 7 ||
              !sample.bodies.every(b => Array.isArray(b) && b.length === 7 && b.every(Number.isFinite)) ||
              !Number.isFinite(sample.sampled) || Math.abs(Date.now()-sample.sampled*1000) > 300) {
            releaseHold("stale");
            return;
          }
          sampled = sample.sampled*1000;
          setState(sample);
        }
        if (h && lock.current && stillHeld(h, check, check.live ? "feedback" : "check") &&
            typeof check.nonce === "string" && check.nonce && ws.readyState === WebSocket.OPEN &&
            !ws.bufferedAmount && sampled && Math.abs(Date.now() - sampled) <= 2500) {
          h.phase = "feedback";
          setProgress(check.live ? "持续按住 · 松开停止" : "正在确认连续 Jog");
          ws.send(JSON.stringify({ op: "hold-proof", nonce: check.nonce }));
        } else {
          releaseHold("proof");
        }
        return;
      }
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
        const h = held.current;
        if (h) {
          if (!supportsHold(s) || !s.owned || !s.enabled || s.blocks.length ||
              s.power !== 1 || s.home !== 1)
            releaseHold();
          return;
        }
        if (powerStage.current === "wait-connect") {
          const target = powerTarget.current;
          powerStage.current = s.owned ? target : "claim";
          if (s.owned && target) send({ op: target });
          else send({ op: "claim", phrase: "MS6MT" });
        } else if (!jaw && !s.owned && powerStage.current === null && !claimBlocked.current) {
          powerStage.current = "claim";
          send({ op: "claim", phrase: "MS6MT" });
        }
      }
      if (data.ack) {
        lock.current = false;
        setBusy(false);
        setError(data.warning || "");
        const stage = powerStage.current;
        if (data.warning) releaseHold();
        if (data.confirm?.hold) {
          const h = held.current;
          if (!data.warning && h && data.confirm.token && stillHeld(h, data.confirm, "prepare")) {
            h.phase = "check";
            setProgress("控制柜正在准备点动");
            send({ op: "confirm", token: data.confirm.token });
          } else {
            releaseHold();
            send({ op: "cancel" });
          }
          return;
        }
        if (held.current && !data.confirm) releaseHold("complete");
        if (data.warning) {
          if (stage === "claim") claimBlocked.current = true;
          powerStage.current = null;
          powerTarget.current = null;
        } else if (stage === "claim") {
          const target = powerTarget.current;
          powerStage.current = target;
          if (target) send({ op: target });
        } else if ((stage === "on" || stage === "off") && data.confirm?.token) {
          powerStage.current = "confirm";
          send({ op: "confirm", token: data.confirm.token });
        } else if (stage === "confirm") {
          powerStage.current = null;
          powerTarget.current = null;
        } else if (data.confirm?.token) {
          send({ op: "confirm", token: data.confirm.token });
        }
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
    ws.send(JSON.stringify(cmd));
  }
  function beginPower(target: "on" | "off") {
    if (monitor.current || jaw) return;
    claimBlocked.current = false;
    powerTarget.current = target;
    if (!ref.current) {
      powerStage.current = "wait-connect";
      connect();
      return;
    }
    const owned = state?.owned;
    powerStage.current = owned ? target : "claim";
    send(owned ? { op: target } : { op: "claim", phrase: "MS6MT" });
  }
  const authorized = state?.owned && state.enabled && !busy;
  const ready = authorized && !state.blocks.length;
  const canJog = ready && state?.power === 1 && state.home === 1 &&
    (!repeat || supportsHold(state));
  const holdHint = !repeat ? "" :
    jaw ? "夹爪监测为只读，请使用关节控制连接。" :
    !state ? "已选长按，等待连接机械臂。" :
    !supportsHold(state) ? "当前服务不支持长按复核，请核对后端版本。" :
    !state.enabled ? "当前服务未开放点动权限。" :
    !state.owned ? "尚未取得控制权。" :
    state.blocks.length ? state.blocks.join("；") :
    state.power !== 1 ? "伺服未上电，关节按钮已锁定。" :
    state.home !== 1 ? "尚未确认回零，关节按钮已锁定。" : "";
  const homeBlocked = !state ? "请先连接并读取状态。" :
    jaw ? "夹爪监测模式不可回零。" :
    busy ? "正在执行操作，请等待。" :
    !state.enabled ? "当前服务未开放点动权限。" :
    !state.owned ? "尚未取得控制权。" :
    state.power !== 1 ? "回零需要先上电。" :
    state.home === 2 ? "正在回零中。" :
    state.moving === 2 ? "机械臂运动中，暂不能回零。" :
    (state.home_blocks ?? state.blocks).join("；");
  const homeNote = homeBlocked ? `回零不可用：${homeBlocked}` :
    state?.home === 1 ? "当前已是已回零；再次点击会重新执行 set_home，编码器机型不会移动机械臂。" :
    "回零可点击，点击后再确认。";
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
          <span className="rounded-md border border-slate-300 px-2 py-1 text-[10px] text-slate-500">
            {UI_VERSION}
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
        {error && !repeat && (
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
                : "连接时读取状态并尝试获取控制权，不自动上电。点击上电时，如处于自动模式，会先请求切换到手动模式。"}</p>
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
              {state?.mode === 1 && (
                <p className="text-sm">
                  自动模式：点动需手动模式；确认上电时会先自动切换到手动模式
                  {state.safety[4] === 1 ? "（AutoOn 已确认）" : ""}
                </p>
              )}
              {Array.from(new Set([...(state?.blocks ?? []), ...(state?.power === 0 ? state.on_blocks ?? [] : [])])).map((v) => (
                <p key={v} className="text-sm">
                  {v}
                </p>
              ))}
              {state?.message && (
                <p className="text-sm font-semibold">{state.message}</p>
              )}
              <details open className="border-t border-sky-200 pt-2">
              <summary className="text-sm cursor-pointer">伺服电源{!state?.enabled ? " · 已锁定" : ""}</summary>
              <div className="space-y-2 pt-2">
              <div className="grid grid-cols-3 gap-3">
                <Button
                  variant="outline"
                  disabled={
                    busy ||
                    jaw ||
                    (state
                      ? !state.enabled ||
                        state.on_blocks?.length !== 0 ||
                        state.power !== 0 ||
                        state.moving !== 0
                      : false)
                  }
                  onClick={() => beginPower("on")}
                >
                  <Power className="w-4 mr-1" />
                  上电
                </Button>
                <Button
                  variant="outline"
                  disabled={
                    busy ||
                    jaw ||
                    !state ||
                    !state.enabled ||
                    state.power !== 1 ||
                    state.blocks.length !== 0
                  }
                  onClick={() => beginPower("off")}
                >
                  下电
                </Button>
                <Button
                  variant="outline"
                  title={homeBlocked || "回零"}
                  onClick={() => {
                    if (homeBlocked) {
                      setError(`回零不可用：${homeBlocked}`);
                      setProgress(`回零不可用：${homeBlocked}`);
                      return;
                    }
                    setError("");
                    send({ op: "home" });
                  }}
                >
                  {state?.home === 1 ? "重新回零" : "回零"}
                </Button>
              </div>
              <p className="text-xs text-slate-600">
                {homeNote}
              </p>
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
              <label className="flex items-center gap-2 text-sm cursor-pointer">
                <input type="checkbox" disabled={pressed !== 0}
                  checked={repeat} onChange={e => setRepeat(e.target.checked)} />
                连续 Jog · 按住移动，松开停止
              </label>
              {repeat && (
                <div role="status" className={`h-16 overflow-y-auto text-sm ${error ? "text-red-600" : "text-slate-700"}`}>
                  {error || holdHint || (pressed
                    ? `J${Math.abs(pressed)} ${pressed > 0 ? "+" : "−"} · ${progress}`
                    : progress || "等待按住关节方向键")}
                </div>
              )}
              <div className={repeat ? "grid gap-4" : "grid grid-cols-2 gap-4"}>
                {!repeat && <label className="text-sm">
                  单步角度
                  <select
                    className="block mt-2 bg-transparent border border-sky-300 rounded-md p-2 w-full"
                    disabled={busy || repeat}
                    value={increment}
                    onChange={(e) => setStep(Number(e.target.value))}
                  >
                    {[0.1, 0.2, 0.5].map((v) => (
                      <option key={v} value={v}>
                        {v}°
                      </option>
                    ))}
                  </select>
                </label>}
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
                      style={{ touchAction: "none", userSelect: "none" }}
                      className={pressed === dir * (i+1) ? "bg-teal-700 text-white" : ""}
                      onContextMenu={e => e.preventDefault()}
                      onPointerDown={e => {
                        if (!repeat || !state || !supportsHold(state) || !canJog || lock.current ||
                            held.current || e.button !== 0 || !e.isPrimary || !document.hasFocus()) return;
                        e.preventDefault();
                        e.currentTarget.setPointerCapture(e.pointerId);
                        const cmd = { op: "continuous", hold: true, hold_id: crypto.randomUUID(),
                          axis: i+1, direction: dir, speed };
                        held.current = { id: e.pointerId, button: e.currentTarget, cmd, phase: "prepare",
                          started: performance.now() };
                        setPressed(dir * (i+1));
                        setProgress("已请求点动，等待后端校验");
                        send(cmd);
                      }}
                      onPointerMove={e => {
                        if (held.current?.id !== e.pointerId) return;
                        const b = e.currentTarget.getBoundingClientRect();
                        if (!(e.buttons & 1) || e.clientX < b.left || e.clientX > b.right ||
                            e.clientY < b.top || e.clientY > b.bottom) releaseHold("leave");
                      }}
                      onLostPointerCapture={() => releaseHold("capture")}
                      disabled={
                        pressed ? pressed !== dir * (i+1) : !canJog ||
                        angle == null ||
                        !range ||
                        angle + dir * increment < range[0] ||
                        angle + dir * increment > range[1]
                      }
                      onClick={repeat ? undefined : () =>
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
                {repeat ? "按住 ± 连续移动，移出按钮或失焦也会请求停止。停止有延迟，电脑或网络故障时控制柜超时最长 10 分钟。距行程边界不足 5° 时禁止继续靠近。" : "每次点击发送一次寸动。"}限位取控制柜与 ±180°
                的交集并向内保留 0.2°。回零需单独点击确认，不自动清报警或操作夹爪。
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
      </main>
    </div>
  );
}
