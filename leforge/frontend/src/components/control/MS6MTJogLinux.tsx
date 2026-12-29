import MS6MTFeedbackCapture from "./MS6MTFeedbackCapture";
import MS6MTPayload from "./MS6MTPayload";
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
  Camera,
  RefreshCw,
  X,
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
  continuous_jog?: boolean;
  gripper?: { connected: boolean; verified: boolean; position: number | null; grip: number | null; fault: boolean };
  cartesian?: { values: number[]; frame: number; sampled: number } | null;
};
type GravityReadiness = {
  sampled: number;
  sdk: string | null;
  firmware: string | null;
  values: { control_mode: number | null; mount_pose: number[] | null; payload: number[] | null };
  errors: Record<string, string>;
};
type Request = {
  op: string;
  axis?: number | string;
  delta?: number;
  direction?: number;
  distance?: number;
  frame?: number;
  speed?: number;
  phrase?: string;
  token?: string;
};
type Pending = Request & { pose: number[]; token: string };
const degrees = (n: number) => n.toFixed(3) + "°";

function CameraStream({ baseUrl, index, label }: { baseUrl: string; index: number; label: string }) {
  const [failed, setFailed] = useState(false);
  return (
    <>
      {failed ? (
        <div className="grid h-full place-items-center text-xs text-amber-300">无法打开摄像头</div>
      ) : (
        <img
          src={`${baseUrl}/camera-preview/${index}`}
          alt={label}
          className="h-full w-full object-cover"
          onError={() => setFailed(true)}
        />
      )}
      <span className="absolute left-1.5 top-1.5 rounded bg-black/60 px-1.5 py-0.5 text-[11px] text-white">{label}</span>
    </>
  );
}

export default function MS6MTJog({ name }: { name: string }) {
  const navigate = useNavigate();
  const { baseUrl } = useApi();
  const [hostCameras, setHostCameras] = useState<{ index: number; name: string }[]>([]);
  const [cameraEpoch, setCameraEpoch] = useState(0);
  const [cameraError, setCameraError] = useState("");
  const [camerasLoading, setCamerasLoading] = useState(true);
  const [jaw, setJaw] = useState(false);
  const [feedbackActive, setFeedbackActive] = useState(false);
  const monitor = useRef(false);
  const ref = useRef<WebSocket | null>(null);
  const payloadListener = useRef<((data: any) => void) | null>(null);
  const payloadPending = useRef(false);
  const [state, setState] = useState<Status | null>(null);
  const [gravityReadiness, setGravityReadiness] = useState<GravityReadiness | null>(null);
  const [phase, setPhase] = useState("未连接");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [error, setError] = useState("");
  const [phrase, setPhrase] = useState("");
  const step = 0.1;
  const NATIVE_STEP_SPEED = 5;
  const [speed, setSpeed] = useState(1);
  const [stepDistance, setStepDistance] = useState(0.1);
  const [cartFrame, setCartFrame] = useState(2);
  const [jogMode, setJogMode] = useState<"continuous" | "native_step">("continuous");
  const [confirmText, setConfirmText] = useState("");
  const ending = useRef(false);
  async function loadCameras() {
    setCamerasLoading(true);
    setCameraError("");
    try {
      const res = await fetch(`${baseUrl}/available-cameras`);
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.status !== "success") throw new Error(data.message || "读取摄像头失败");
      setHostCameras(
        (Array.isArray(data.cameras) ? data.cameras : [])
          .filter((c: { available?: boolean }) => c.available !== false)
          .slice(0, 3),
      );
      setCameraEpoch((e) => e + 1);
    } catch (e) {
      setCameraError(e instanceof Error ? e.message : String(e));
      setHostCameras([]);
    } finally {
      setCamerasLoading(false);
    }
  }
  useEffect(() => {
    loadCameras();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const lock = useRef(false);
  const stateRef = useRef<Status | null>(null);
  const hold = useRef<{ id: string; timer: number; axis?: number; target?: number; pose?: boolean } | null>(null);
  const poseMove = useRef<{ targets: number[]; next: number } | null>(null);
  const [poseMoving, setPoseMoving] = useState(false);
  const [poseMessage, setPoseMessage] = useState("");
  const [poseTargetText, setPoseTargetText] = useState<string[]>(["", "", "", "", "", ""]);
  function stopHold() {
    const active = hold.current;
    if (!active) return;
    hold.current = null;
    window.clearInterval(active.timer);
    const ws = ref.current;
    if (ws?.readyState === WebSocket.OPEN)
      ws.send(JSON.stringify({ op: "hold_stop", id: active.id }));
  }
  function startHold(axis: number | string, direction: number, frame?: number, target?: number) {
    const ws = ref.current;
    if (hold.current || !ws || ws.readyState !== WebSocket.OPEN || !canJog || !state?.continuous_jog) return;
    const id = crypto.randomUUID();
    ws.send(JSON.stringify({ op: "hold_start", id, axis, direction, speed, ...(frame === undefined ? {} : { frame }), ...(target === undefined ? {} : { target }) }));
    const timer = window.setInterval(() => {
      if (ref.current !== ws || ws.readyState !== WebSocket.OPEN) { stopHold(); return; }
      ws.send(JSON.stringify({ op: "hold_ping", id }));
    }, 200);
    hold.current = { id, timer, axis: typeof axis === "number" ? axis : undefined, target };
  }
  function stopPoseMove(message = "") {
    poseMove.current = null;
    setPoseMoving(false);
    if (message) setPoseMessage(message);
    stopHold();
  }
  function beginNextPoseJoint() {
    const plan = poseMove.current;
    const ws = ref.current;
    const s = stateRef.current;
    if (!plan) return;
    if (!ws || ws.readyState !== WebSocket.OPEN || !s) {
      stopPoseMove("连接已断开，绝对关节移动已停止。");
      return;
    }
    if (!s.owned || !s.enabled || !s.continuous_jog || lock.current || ending.current || monitor.current) {
      stopPoseMove("当前状态不允许继续移动，绝对关节移动已停止。");
      return;
    }
    if (s.moving !== 0 && s.moving !== 1) {
      window.setTimeout(() => { if (poseMove.current === plan) beginNextPoseJoint(); }, 150);
      return;
    }
    if (s.blocks.length) {
      stopPoseMove(`绝对关节移动已停止：${s.blocks.join("；")}。`);
      return;
    }
    const poseSpeed = Math.min(jogMode === "native_step" ? NATIVE_STEP_SPEED : speed, 10);
    if (poseSpeed <= 0) {
      stopPoseMove("速度为 0%，绝对关节移动已停止。");
      return;
    }
    while (plan.next < 6) {
      const axis = plan.next + 1;
      plan.next += 1;
      const target = plan.targets[axis - 1];
      const current = s.pose[axis - 1];
      if (!Number.isFinite(target) || !Number.isFinite(current)) {
        stopPoseMove("目标角度或关节反馈无效，绝对关节移动已停止。");
        return;
      }
      if (Math.abs(target - current) <= 0.05) continue;
      const direction = target > current ? 1 : -1;
      const id = crypto.randomUUID();
      ws.send(JSON.stringify({ op: "hold_start", id, axis, direction, speed: poseSpeed, target }));
      const timer = window.setInterval(() => {
        if (ref.current !== ws || ws.readyState !== WebSocket.OPEN) { stopHold(); return; }
        ws.send(JSON.stringify({ op: "hold_ping", id }));
      }, 200);
      hold.current = { id, timer, axis, target, pose: true };
      setPoseMoving(true);
      setPoseMessage(`正在移动 J${axis} → ${target.toFixed(2)}°（第 ${plan.next}/6 轴，速度 ${poseSpeed}%）`);
      const startPose = current;
      window.setTimeout(() => {
        if (hold.current?.id !== id) return;
        const now = stateRef.current;
        if (now && now.moving !== 2 && Math.abs(now.pose[axis - 1] - startPose) <= 0.05) {
          stopPoseMove("移动未启动或长时间无进展，已停止，请核对后重试。");
        }
      }, 4000);
      return;
    }
    poseMove.current = null;
    setPoseMoving(false);
    setPoseMessage("绝对关节移动完成，请核对实际角度。");
  }
  function movePose(targets: number[]): boolean {
    const ws = ref.current;
    const s = stateRef.current;
    if (monitor.current || hold.current || poseMove.current || !ws || ws.readyState !== WebSocket.OPEN ||
        !s || !s.owned || !s.enabled || !s.continuous_jog || lock.current || ending.current ||
        !s.pose.every(Number.isFinite) || s.moving !== 0 && s.moving !== 1) return false;
    if (!Array.isArray(targets) || targets.length !== 6 || !targets.every(Number.isFinite)) return false;
    const margin = 5.0;
    for (let i = 0; i < 6; i++) {
      const range = s.limits[i] ?? [-180, 180];
      if (targets[i] < range[0] + margin || targets[i] > range[1] - margin) {
        setError(`J${i + 1} 目标 ${targets[i].toFixed(1)}° 超出允许范围 [${(range[0] + margin).toFixed(1)}, ${(range[1] - margin).toFixed(1)}]°。`);
        return false;
      }
    }
    if (!targets.some((target, i) => Math.abs(target - s.pose[i]) > 0.05)) {
      setPoseMessage("机械臂已在目标姿态附近。");
      return true;
    }
    poseMove.current = { targets: targets.slice(), next: 0 };
    setPoseMoving(true);
    setPoseMessage("准备移动到目标姿态…");
    setError("");
    beginNextPoseJoint();
    return true;
  }
  const end = (op = "close") => {
    const ws = ref.current;
    if (!ws || ending.current) return;
    stopPoseMove();
    ending.current = true;
    setPending(null);
    setPhase("正在断开…");
    stateRef.current = null;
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
    window.addEventListener("blur", stopHold);
    window.addEventListener("pagehide", leave);
    document.addEventListener("visibilitychange", hidden);
    window.addEventListener("keydown", key, true);
    return () => {
      stopHold();
      window.removeEventListener("blur", stopHold);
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
    if (ref.current || feedbackActive) return;
    ending.current = false;
    lock.current = false;
    setError("");
    setGravityReadiness(null);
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
      if (sampled && !ending.current && !payloadPending.current && Date.now() - sampled > 2500) {
        setState(null);
        end("stop");
        setError("反馈已过期，已停止同步。");
        return;
      }
      if (Date.now() - last > 9000 && !payloadPending.current) {
        ws.close();
        return;
      }
      if (!jaw && ws.readyState === WebSocket.OPEN && !ending.current)
        ws.send(JSON.stringify({ op: "ping" }));
    }, 800);
    const finish = (message: string) => {
      clearInterval(timer);
      if (ref.current !== ws) return;
      stopPoseMove();
      ref.current = null;
      payloadPending.current = false;
      stateRef.current = null;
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
      const payloadReply = payloadPending.current && (data.payload !== undefined || data.warning !== undefined);
      if (payloadReply) {
        payloadListener.current?.(data);
        if (data.ack) payloadPending.current = false;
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
        stateRef.current = s;
        setState(s);
        setPhase(jaw ? "夹爪监测 · 只读" : s.owned ? "已获取控制权" : "已连接 · 只读");
        if (jaw && ws.readyState === WebSocket.OPEN) ws.send("next");
        if (!lock.current) setBusy(false);
      }
      if (data.hold_stopped) {
        const wasPose = hold.current?.pose === true;
        const plan = poseMove.current;
        stopHold();
        if (data.warning) {
          if (wasPose || plan) stopPoseMove(`绝对关节移动已中止：${data.warning}`);
          setError(data.warning);
        } else if (wasPose && plan) {
          window.setTimeout(() => { if (poseMove.current === plan) beginNextPoseJoint(); }, 250);
        }
      }
      if (data.gravity_readiness) setGravityReadiness(data.gravity_readiness);
      if (data.ack) {
        lock.current = false;
        setBusy(false);
        setError(payloadReply ? "" : data.warning || "");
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
  function sendPayload(cmd: Record<string, unknown>) {
    if (monitor.current) return false;
    const ws = ref.current;
    if (!ws || ws.readyState !== WebSocket.OPEN || lock.current || ending.current) return false;
    lock.current = true;
    payloadPending.current = true;
    setBusy(true);
    setError("");
    setPending(null);
    setConfirmText("");
    ws.send(JSON.stringify(cmd));
    return true;
  }
  const ready =
    state?.owned && state.enabled && !busy && !pending && !state.blocks.length;
  const nearLimit = !!state?.continuous_jog && state.pose.some((angle, i) => {
    const range = state.limits[i];
    return !range || angle < range[0] + 5 || angle > range[1] - 5;
  });
  const gripper = state?.gripper;
  const effectiveSpeed = jogMode === "native_step" ? NATIVE_STEP_SPEED : speed;
  const speedMax = !state || state.continuous_jog ? 100 : 5;
  const canJog = ready && state?.power === 1 && state.home === 1 && !nearLimit && effectiveSpeed > 0 && !poseMoving;
  const jogReasons = !state ? ["先连接机械臂"] : [
    ...(jaw ? ["J7 监测模式不支持 Jog，请断开并取消 J7 监测"] : []),
    ...(!jaw && !state.enabled ? ["服务处于只读模式"] : []),
    ...(!jaw && state.enabled && !state.owned ? ["请先获取控制权"] : []),
    ...(state.power !== 1 ? ["伺服未确认上电"] : []),
    ...(state.home !== 1 ? ["机械臂未确认回零"] : []),
    ...state.blocks,
    ...(nearLimit ? ["存在关节距限位不足 5°"] : []),
    ...(jogMode === "continuous" && speed === 0 ? ["速度为 0%，请调高速度"] : []),
    ...((busy || pending) ? ["正在处理操作或等待确认"] : []),
  ];
  const preview =
    pending?.op === "step" && typeof pending.axis === "number" && pending.delta
      ? "J" +
        pending.axis +
        "　" +
        degrees(pending.pose[pending.axis - 1]) +
        " → " +
        degrees(pending.pose[pending.axis - 1] + pending.delta) +
        "　速度 " +
        pending.speed +
        "%"
      : pending?.op === "native_step"
        ? `${typeof pending.axis === "number" ? `J${pending.axis}` : pending.axis} ${pending.direction === 1 ? "+" : "−"}　控制柜步距 ${pending.distance}　速度 ${pending.speed}%`
        : pending?.op === "on" ? "伺服上电" : "伺服下电";
  const confirmLabel =
    pending?.op === "step" || pending?.op === "native_step" ? "点动" : pending?.op === "on" ? "上电" : "下电";
  return (
    <div className="min-h-screen leforge-page flex items-start lg:items-center justify-center p-2">
      {(error || jogReasons.length > 0) && (
        <div className="pointer-events-none fixed bottom-4 right-4 z-50 flex w-[min(26rem,calc(100vw-2rem))] flex-col gap-2">
          {error && (
            <div role="alert" className="pointer-events-auto flex items-start gap-3 rounded-lg border border-red-500 bg-card p-3 text-sm text-foreground shadow-lg">
              <span className="min-w-0 flex-1 break-words">{error}</span>
              <button type="button" aria-label="关闭错误提示" className="shrink-0 rounded p-1 text-muted-foreground hover:text-foreground" onClick={() => setError("")}>
                <X className="h-4 w-4" />
              </button>
            </div>
          )}
          {jogReasons.length > 0 && (
            <p role="status" className="rounded-lg border border-amber-500/50 bg-card p-3 text-xs text-amber-200 shadow-lg">
              Jog 不可用：{jogReasons.join("；")}。
            </p>
          )}
        </div>
      )}
      <main className="w-full flex lg:h-[calc(100vh-1rem)]">
        <VisualizerPanel
          onGoBack={() => navigate("/")}
          title="遥操作 Teleoperation"
          forgeTheme
          className="!p-0"
          viewerClassName="border-0 bg-transparent min-h-0 overflow-y-auto"
          viewer={
          <div className="space-y-3">
          <Card className="border-border/60 bg-card/65 text-foreground">
            <CardHeader className="px-3 pt-2 pb-1">
              <CardTitle className="text-lg font-medium flex gap-2 items-center">
                <Settings2 className="w-5 h-5 text-primary" /> 关节控制 Joint control
              </CardTitle>
            </CardHeader>
            <CardContent className="px-3 pb-3 space-y-3">
              <div className="flex flex-wrap items-start gap-3 text-sm">
                <div className="space-y-2 min-w-0">
                  <div className="font-mono text-xs text-muted-foreground">MS6MT · 192.168.10.200 · 机器人 1</div>
                  <label className="flex gap-2 items-center text-sm">
                    <input type="checkbox" checked={jaw} disabled={!!ref.current}
                      onChange={e => setJaw(e.target.checked)} /> 同时读取 J7 夹爪
                  </label>
                  {jaw && <span className="text-xs text-muted-foreground">夹爪监测时不能 Jog。</span>}
                  {state?.enabled && !state.owned && !state.continuous_jog && (
                    <Input
                      aria-label="控制权确认"
                      value={phrase}
                      onChange={(e) => setPhrase(e.target.value)}
                      placeholder="现场确认后输入 MS6MT"
                    />
                  )}
                </div>
                <div className="ml-auto flex flex-col items-end gap-2">
                  <div className="flex items-center gap-2">
                    <Button
                      className="bg-primary hover:bg-primary/90 text-primary-foreground h-9"
                      disabled={!ref.current && feedbackActive}
                      onClick={() => (ref.current ? end() : connect())}
                    >
                      {ref.current ? <Square className="w-5 h-5 mr-2" /> : <Play className="w-5 h-5 mr-2" />}
                      {ref.current ? "断开" : "连接"}
                    </Button>
                    {state?.continuous_jog && !state.owned ? (
                      <Button
                        className="bg-primary hover:bg-primary/90 text-primary-foreground"
                        disabled={!state.enabled || busy || !!pending || !!state.blocks.length}
                        onClick={() => send({ op: "claim", phrase: "MS6MT" })}
                      >
                        <Power className="w-4 mr-1" />
                        {busy ? "处理中…" : "获取控制权"}
                      </Button>
                    ) : state?.continuous_jog ? (
                      state.power === 0 && (
                        <Button
                          variant="outline"
                          disabled={busy || !!pending || !!state.blocks.length || state.moving === 2}
                          onClick={() => send({ op: "on" })}
                        >
                          <Power className="w-4 mr-1" />
                          上电
                        </Button>
                      )
                    ) : (
                      <Button
                        variant="outline"
                        disabled={!state?.enabled || busy || !!pending || !!state.blocks.length || state.power !== 0 || state.moving !== 0 || (!state.owned && phrase !== "MS6MT")}
                        onClick={() => send(state?.owned ? { op: "on" } : { op: "claim", phrase })}
                      >
                        <Power className="w-4 mr-1" />
                        上电
                      </Button>
                    )}
                    <Button
                      variant="outline"
                      disabled={!ready || state?.power !== 1}
                      onClick={() => send({ op: "off" })}
                    >
                      下电
                    </Button>
                  </div>
                </div>
              </div>
              <div className="grid grid-cols-1 lg:grid-cols-2 xl:grid-cols-[minmax(13rem,0.9fr)_minmax(16rem,1.2fr)_minmax(16rem,1.2fr)] gap-3 items-start">
                <div className="space-y-2">
              {(!state || state.continuous_jog) && <div className="grid grid-cols-2 gap-2 items-end">
                <label className="text-xs block">Jog 模式
                  <select aria-label="Jog 模式" className="mt-1 block w-full bg-transparent border border-border rounded-md p-1 text-xs"
                    value={jogMode} disabled={!state || busy} onChange={event => { stopHold(); setJogMode(event.target.value as "continuous" | "native_step"); }}>
                    <option value="continuous">按住连续运动</option><option value="native_step">控制柜原生寸动</option>
                  </select>
                </label>
                {jogMode === "continuous" ? <label className="text-xs block">
                  <span className="flex items-center justify-between gap-2">速度 <span className="font-mono font-semibold text-primary">{speed}%</span></span>
                  <input aria-label="Jog 速度" type="range" min={0} max={speedMax} step={1}
                    className="mt-2 block w-full accent-primary" disabled={!state || busy}
                    value={Math.min(speed, speedMax)}
                    onChange={(e) => { stopHold(); setSpeed(Number(e.target.value)); }} />
                </label> : <label className="text-xs block">步长
                  <select aria-label="寸动步长" className="mt-1 block w-full bg-transparent border border-border rounded-md p-1 text-xs"
                    value={stepDistance} disabled={!state || busy} onChange={event => setStepDistance(Number(event.target.value))}>
                    <option value={0.1}>0.1°</option><option value={0.2}>0.2°</option><option value={0.5}>0.5°</option>
                  </select>
                </label>}
              </div>}
              {(!state || state.continuous_jog) && <p className="text-[11px] text-muted-foreground -mt-1">
                {jogMode === "native_step" ? `寸动每次按所选步长移动，速度固定 ${NATIVE_STEP_SPEED}%，需确认。` : "按住移动，松开停止；寸动需确认。"}
              </p>}
              {(!state || state.continuous_jog) && <div className="space-y-1 border-t border-border/60 pt-2">
                <strong className="text-xs">移动到绝对关节角度（6 轴）</strong>
                <div className="grid grid-cols-6 gap-1">
                  {[0, 1, 2, 3, 4, 5].map(index => (
                    <label key={index} className="text-[11px] text-muted-foreground">J{index + 1}
                      <Input type="number" step="0.1" className="h-7 px-1 mt-0.5 text-xs" disabled={poseMoving}
                        value={poseTargetText[index]}
                        onChange={event => setPoseTargetText(old => old.map((value, i) => i === index ? event.target.value : value))} />
                    </label>
                  ))}
                </div>
                <div className="flex gap-2">
                  <Button variant="outline" className="h-8 flex-1 px-2 text-xs" disabled={!state || poseMoving}
                    onClick={() => setPoseTargetText(state.pose.map(value => value.toFixed(2)))}>读取当前姿态</Button>
                  <Button variant="outline" className="h-8 flex-1 px-2 text-xs"
                    disabled={!state || !state.owned || !state.enabled || !state.continuous_jog || busy || !!pending || !!state.blocks.length || nearLimit ||
                      (jogMode === "continuous" && speed <= 0) || poseTargetText.some(value => !value.trim() || !Number.isFinite(Number(value)))}
                    onPointerDown={event => {
                      if (event.button !== 0 || !state) return;
                      event.preventDefault();
                      event.currentTarget.setPointerCapture(event.pointerId);
                      if (!movePose(poseTargetText.map(Number))) setError("无法开始绝对关节移动：请确认已获取控制权、机械臂静止且状态正常。");
                    }}
                    onPointerUp={() => { if (hold.current?.pose || poseMove.current) stopPoseMove("已停止绝对关节移动，请核对实际角度。"); }}
                    onPointerCancel={() => { if (hold.current?.pose || poseMove.current) stopPoseMove("已停止绝对关节移动，请核对实际角度。"); }}
                    onLostPointerCapture={() => { if (hold.current?.pose || poseMove.current) stopPoseMove("已停止绝对关节移动，请核对实际角度。"); }}>
                    按住移动到目标姿态
                  </Button>
                </div>
                {poseMoving && <Button variant="outline" className="h-7 w-full px-2 text-xs" onClick={() => stopPoseMove("已停止绝对关节移动，请核对实际角度。")}>停止移动</Button>}
                <p className="text-[11px] text-muted-foreground">{poseMessage || "松开停止；逐轴依次移动，非规划轨迹；速度上限 10%，请确认周围安全。"}</p>
              </div>}
                </div>
                <div><div className="text-xs font-semibold mb-1">关节 J1–J7</div>              <div className="grid grid-cols-2 gap-x-2">
                {Array.from({ length: 6 }, (_, i) => {
                  const angle = state?.pose[i],
                    range = state?.limits[i];
                  const button = (dir: number) => (
                    <Button
                      variant="outline"
                      size="icon"
                      className="h-8 w-8 shrink-0"
                      aria-label={"J" + (i + 1) + (dir > 0 ? " 增加" : " 减少")}
                      disabled={
                        !canJog ||
                        angle == null ||
                        !range ||
                        angle + dir * (state?.continuous_jog ? 5 : step) < range[0] ||
                        angle + dir * (state?.continuous_jog ? 5 : step) > range[1]
                      }
                      onPointerDown={state?.continuous_jog && jogMode === "continuous" ? (event) => {
                        if (event.button !== 0) return;
                        event.preventDefault();
                        event.currentTarget.setPointerCapture(event.pointerId);
                        startHold(i + 1, dir);
                      } : undefined}
                      onPointerUp={state?.continuous_jog && jogMode === "continuous" ? stopHold : undefined}
                      onPointerCancel={state?.continuous_jog && jogMode === "continuous" ? stopHold : undefined}
                      onLostPointerCapture={state?.continuous_jog && jogMode === "continuous" ? stopHold : undefined}
                      onClick={state?.continuous_jog ? (jogMode === "native_step" ? () =>
                        send({ op: "native_step", axis: i + 1, direction: dir, distance: stepDistance, speed: NATIVE_STEP_SPEED }) : undefined) : () =>
                        send({ op: "step", axis: i + 1, delta: dir * step, speed })
                      }
                    >
                      {dir > 0 ? <Plus /> : <Minus />}
                    </Button>
                  );
                  return (
                    <div
                      key={i}
                      className="flex items-center gap-1 py-0.5 border-b border-border/60"
                    >
                      <strong>J{i + 1}</strong>
                      <div className="flex-1 min-w-0">
                        <div className="font-mono text-sm">
                          {angle != null ? degrees(angle) : "—"}
                        </div>

                      </div>
                      {button(-1)}
                      {button(1)}
                    </div>
                  );
                })}
                <div className="col-span-2 flex items-center gap-1 py-0.5 border-b border-border/60">
                  <strong>J7</strong>
                  <div className="flex-1 min-w-0">
                    <div className="font-mono text-sm">
                      {jaw
                        ? (state?.gap == null ? "—" : state.gap.toFixed(1) + " mm")
                        : gripper?.position == null ? "—" : `${gripper.position.toFixed(1)} mm`}
                    </div>
                  </div>
                  {(!state || state.continuous_jog) && !jaw && (
                    <Button variant="outline" className="h-8 px-2 text-xs"
                      aria-label={gripper?.connected ? "断开夹爪" : "连接夹爪"}
                      disabled={!state?.owned || busy || !!pending || !!gripper?.fault}
                      onClick={() => send({ op: gripper?.connected ? "gripper_disconnect" : "gripper_connect" })}>
                      {gripper?.connected ? "断开" : "连接"}
                    </Button>
                  )}
                  {[-1, 1].map(dir => (
                    <Button key={dir} variant="outline" size="icon" className="h-8 w-8 shrink-0"
                      aria-label={dir < 0 ? "J7 夹紧 1 mm" : "J7 张开 1 mm"}
                      disabled={!canJog || jaw || !gripper || !gripper.connected || !gripper.verified
                        || gripper.fault || ![1, 2].includes(gripper.grip ?? -1)
                        || (dir < 0 ? (gripper.position ?? 0) < 1 : (gripper.position ?? 100) > 99)}
                      onClick={() => send({ op: "gripper_step", direction: dir })}>
                      {dir > 0 ? <Plus /> : <Minus />}
                    </Button>
                  ))}
                </div>
              </div>
              {(!state || state.continuous_jog) && !jaw && gripper?.connected && (
                <p role={gripper.verified ? undefined : "status"}
                  className={gripper.verified ? "text-[11px] text-muted-foreground" : "text-[11px] text-amber-200"}>
                  {gripper.verified ? "夹爪停止依赖现场物理急停。" : "夹爪物理停止路径未验证，控制已锁定。"}
                </p>
              )}
              {jaw && state?.jaw_warning && <p role="status" className="text-[11px] text-amber-200">{state.jaw_warning}</p>}
                </div>
                <div className="space-y-2">              {(!state || state.continuous_jog) && <div className="space-y-1">
                <div className="flex items-center justify-between gap-3">
                  <strong>笛卡尔 Jog</strong>
                  <label className="text-sm">坐标系
                    <select aria-label="笛卡尔 Jog 坐标系"
                      className="ml-2 bg-transparent border border-border rounded-md p-1"
                      value={cartFrame} disabled={!state || busy}
                      onChange={event => { stopHold(); setCartFrame(Number(event.target.value)); }}>
                      <option value={2}>世界 World</option>
                      <option value={3}>工具 Tool</option>
                      <option value={5}>基座 Base</option>
                    </select>
                  </label>
                </div>
                <div className="grid grid-cols-2 gap-x-2">{["X", "Y", "Z", "Yaw", "Pitch", "Roll"].map(axis => (
                  <div key={axis} className="flex items-center gap-1 py-0.5 border-b border-border/60">
                    <div className="flex-1"><strong>{axis}</strong><span className="ml-3 font-mono text-sm">
                      {(() => {
                        const i = ["X", "Y", "Z", "Yaw", "Pitch", "Roll"].indexOf(axis);
                        const sample = state?.cartesian;
                        return sample && Date.now() - sample.sampled * 1000 < 2500 && Number.isFinite(sample.values[i])
                          ? sample.values[i].toFixed(2) : "—";
                      })()}
                    </span></div>
                    {[-1, 1].map(dir => <Button key={dir} variant="outline" size="icon" className="h-8 w-8 shrink-0"
                      aria-label={`${axis} ${dir > 0 ? "正向" : "负向"}`}
                      disabled={!canJog || !state || !state.pose.every((angle, i) => {
                        const range = state.limits[i];
                        return range && angle >= range[0] + 5 && angle <= range[1] - 5;
                      })}
                      onPointerDown={jogMode === "continuous" ? event => {
                        if (event.button !== 0) return;
                        event.preventDefault();
                        event.currentTarget.setPointerCapture(event.pointerId);
                        startHold(axis, dir, cartFrame);
                      } : undefined}
                      onPointerUp={jogMode === "continuous" ? stopHold : undefined}
                      onPointerCancel={jogMode === "continuous" ? stopHold : undefined}
                      onLostPointerCapture={jogMode === "continuous" ? stopHold : undefined}
                      onClick={jogMode === "native_step" ? () => send({ op: "native_step", axis, frame: cartFrame, direction: dir, distance: stepDistance, speed: NATIVE_STEP_SPEED }) : undefined}>
                      {dir > 0 ? <Plus /> : <Minus />}
                    </Button>)}
                  </div>
                ))}</div>
                <p className="text-xs text-muted-foreground">反馈坐标系：{state?.cartesian ? (["无效", "关节", "世界", "工具", "用户", "基座"][state.cartesian.frame] || "未知") : "待读取"} · 无碰撞检测</p>
              </div>}
                </div>
              </div>
              <div className="border-t border-border/60 pt-2 grid grid-cols-1 lg:grid-cols-[minmax(11rem,14rem)_minmax(0,1fr)] gap-3 items-stretch">
                <div className="space-y-1">
                  <div className="text-sm font-semibold flex items-center gap-2">
                    <ShieldCheck className="w-4 h-4 text-primary" /> 状态监测 Status
                  </div>
                  <dl className="space-y-0.5 text-xs">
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
                        className="border-b border-border/60 py-0.5 flex justify-between gap-2"
                      >
                        <dt className="text-muted-foreground">{k}</dt>
                        <dd className="font-semibold text-right">{v || "—"}</dd>
                      </div>
                    ))}
                  </dl>
                  <div className="text-xs break-words">
                    报警 ·{" "}
                    {state
                      ? jaw ? "此模式未读取" : state.alarms.length
                        ? state.alarms.join(" / ")
                        : "未返回报警"
                      : "待读取"}
                  </div>
                  {state && !state.enabled && !jaw && (
                    <p className="rounded-md border p-1.5 text-xs">
                      本次服务仅开放只读连接。获取控制权、上下电及点动已锁定。
                    </p>
                  )}
                  {state?.message && (
                    <p className="text-xs font-semibold">{state.message}</p>
                  )}
                </div>
                <div className="h-48 w-full overflow-hidden rounded border border-border/60">
                  <Twin mini compact panel={null} bodies={state?.bodies} sampled={state?.sampled} />
                </div>
              </div>
            </CardContent>
          </Card>
          <Card className="border-border/60 bg-card/65 text-foreground">
            <CardHeader className="px-3 pt-2 pb-1">
              <CardTitle className="text-lg font-medium flex items-center gap-2">
                <Camera className="w-5 h-5 text-primary" /> 摄像头预览 Cameras
                <Button variant="outline" size="sm" className="ml-auto h-7 text-xs" disabled={camerasLoading} onClick={loadCameras}>
                  <RefreshCw className={`mr-1 h-3.5 w-3.5 ${camerasLoading ? "animate-spin" : ""}`} /> 刷新
                </Button>
              </CardTitle>
            </CardHeader>
            <CardContent className="px-3 pb-3 space-y-2">
              {cameraError && <p role="alert" className="text-xs text-amber-300">{cameraError}</p>}
              <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-3 gap-2">
                {[0, 1, 2].map((slot) => {
                  const cam = hostCameras[slot];
                  return (
                    <div key={slot} className="relative aspect-video overflow-hidden rounded-lg border border-border/60 bg-[#0c1524]">
                      {cam ? (
                        <CameraStream key={`${cam.index}:${cameraEpoch}`} baseUrl={baseUrl} index={cam.index} label={cam.name} />
                      ) : (
                        <div className="grid h-full place-items-center text-xs text-muted-foreground">
                          {camerasLoading ? "正在扫描摄像头…" : "未检测到摄像头"}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </CardContent>
          </Card>
          </div>
          }
          headerExtra={<>
            <span className="text-xs hidden xl:inline">{name}</span>
          <span
            role="status"
            className="rounded-md border border-border px-2 py-1 text-xs"
          >
            {phase}
          </span>
          <span className="text-xs text-amber-400" role="note">
            紧急情况请按实体急停；页面停止按钮不是急停
          </span>
          <Button
            className="ml-auto text-xs bg-red-700 hover:bg-red-800 text-white"
            disabled={!ref.current}
            onClick={() => end("stop")}
          >
            <OctagonX className="mr-2 h-5 w-5" />
            软件停止点动并断开 · Esc
          </Button>
          </>}
          rightSlot={
            <aside className="flex flex-col gap-2 lg:min-h-0 lg:overflow-y-auto lg:pr-1">
              <Card className="shrink-0 border-border/60 bg-card/65 text-foreground">
                <CardContent className="px-2 pb-2 pt-2 space-y-1">
                  <MS6MTFeedbackCapture name={name} disabled={!!ref.current} onActiveChange={setFeedbackActive} />
                  <MS6MTPayload connected={!!state && !jaw} jogBlocked={busy || !!pending || poseMoving || state?.moving === 2} sendCommand={sendPayload} listener={payloadListener} movePose={movePose} poseMoving={poseMoving} stopMove={() => stopPoseMove("已停止绝对关节移动，请核对实际角度。")} />
                  <details className="border-t border-border/60 pt-2 space-y-2">
                    <summary className="text-sm font-semibold cursor-pointer">拖动示教 · 参数核查</summary>
                    <p className="text-xs text-muted-foreground">只读取厂家控制模式、安装姿态和负载；不会开启拖动或修改控制柜参数。请核对地面安装姿态和当前 PGIA 夹爪负载，具体拖动条件须由厂家确认。</p>
                    <Button variant="outline" className="w-full" disabled={!state || jaw || busy || !!pending} onClick={() => send({ op: "gravity_readiness" })}>读取拖动配置</Button>
                    {gravityReadiness && <div className="text-xs space-y-1 break-words">
                      <p>读取时间：{new Date(gravityReadiness.sampled * 1000).toLocaleTimeString()}</p>
                      <p>控制模式：{gravityReadiness.values.control_mode == null ? "不可读取" : ({0: "普通运动", 1: "免驱拖动", 2: "力控"} as Record<number, string>)[gravityReadiness.values.control_mode]}</p>
                      <p>安装姿态 [x, y, z, Rx, Ry, Rz]：{gravityReadiness.values.mount_pose?.join(", ") ?? "不可读取"}</p>
                      <p>当前负载 [M, x, y, z, Ixx, Iyy, Izz, Ixy, Iyz, Izx]：{gravityReadiness.values.payload?.join(", ") ?? "不可读取"}</p>
                      {Object.entries(gravityReadiness.errors).map(([key, value]) => <p key={key} role="alert">{key}：{value}</p>)}
                      <p>原始 SDK 值，单位和坐标系须按控制柜文档确认；读取成功不代表参数正确或可安全启用。</p>
                    </div>}
                  </details>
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
                。请确认工作区安全、现场急停可用。
                {!(state?.continuous_jog && pending?.op === "native_step") && <>输入“{confirmLabel}”后确认。</>}
              </DialogDescription>
            </DialogHeader>
            {!(state?.continuous_jog && pending?.op === "native_step") && <Input
              aria-label="操作确认"
              autoComplete="off"
              value={confirmText}
              onChange={(e) => setConfirmText(e.target.value)}
            />}
            <DialogFooter>
              <Button variant="outline" onClick={() => send({ op: "cancel" })}>
                取消
              </Button>
              <Button
                variant="destructive"
                disabled={busy || !pending || (!(state?.continuous_jog && pending.op === "native_step") && confirmText !== confirmLabel)}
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
