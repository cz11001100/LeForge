import { useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowLeft,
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
    setBusy(true);
    if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ op }));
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
    const ws = new WebSocket(
      "ws://" + location.host + "/ws/ms6mt-jog/" + encodeURIComponent(name),
    );
    ref.current = ws;
    let last = Date.now();
    const timer = setInterval(() => {
      if (ref.current !== ws) {
        clearInterval(timer);
        return;
      }
      if (Date.now() - last > 9000) {
        ws.close();
        return;
      }
      if (ws.readyState === WebSocket.OPEN && !ending.current)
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
      if (!ending.current) ws.send("read");
    };
    ws.onmessage = (e) => {
      if (ref.current !== ws) return;
      const data = JSON.parse(e.data);
      last = Date.now();
      if (data.error || data.closed) {
        finish(data.error || "");
        return;
      }
      if (ending.current) return;
      if (data.state) {
        const s = data.state as Status;
        if (s.pose.length !== 6 || !s.pose.every(Number.isFinite)) {
          end("stop");
          return;
        }
        setState(s);
        setPhase(s.owned ? "已获取控制权" : "已连接 · 只读");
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
    <div className="leforge-page min-h-screen text-slate-900">
      <main className="mx-auto max-w-6xl px-5 py-7 space-y-5">
        <header className="flex flex-wrap gap-4 items-center">
          <Link to="/" aria-label="返回 LeForge 首页">
            <ArrowLeft />
          </Link>
          <h1 className="text-2xl font-bold">遥操作 Teleoperation · {name}</h1>
          <span
            role="status"
            className="rounded-md border border-sky-300 px-3 py-1 text-sm"
          >
            {phase}
          </span>
          <Button
            className="ml-auto bg-red-700 hover:bg-red-800 text-white"
            disabled={!ref.current}
            onClick={() => end("stop")}
          >
            <OctagonX className="mr-2 h-5 w-5" />
            停止点动并断开 · Esc
          </Button>
        </header>
        <p className="text-sm">
          MS6MT · 192.168.10.200 · 机器人
          1　仅支持单轴寸动。软件停止仅用于本页点动，无法替代现场急停。断开不改变供电状态。
        </p>
        {error && (
          <div role="alert" className="rounded-md border border-red-500 p-3">
            {error}
          </div>
        )}
        <div className="grid gap-5 lg:grid-cols-[minmax(320px,2fr)_3fr]">
          <Card className="bg-sky-50/70 border-sky-300 text-slate-800">
            <CardHeader>
              <CardTitle className="flex items-center gap-2">
                <ShieldCheck /> 控制柜
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <Button
                className="w-full bg-blue-600 hover:bg-blue-700 text-white"
                onClick={() => (ref.current ? end() : connect())}
              >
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
                  ? state.alarms.length
                    ? state.alarms.join(" / ")
                    : "未返回报警"
                  : "待读取"}
              </div>
              {state && !state.enabled && (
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
            </CardContent>
          </Card>
          <Card className="bg-sky-50/70 border-sky-300 text-slate-800">
            <CardHeader>
              <CardTitle className="flex gap-2 items-center">
                <Settings2 /> 关节点动
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-5">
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
                      className="flex items-center gap-3 py-3 border-b border-sky-200"
                    >
                      <strong>J{i + 1}</strong>
                      <div className="flex-1 min-w-0">
                        <div className="font-mono text-lg">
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
        </div>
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
