import { useEffect, useRef, useState } from "react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useApi } from "@/contexts/ApiContext";

type Sample = {
  side: "left" | "right";
  position_m: [number, number, number];
  grip: number;
  enabled: boolean;
};
type InputFrame = { left: Sample | null; right: Sample | null };

function validSample(value: unknown): value is Sample | null {
  if (value === null) return true;
  if (typeof value !== "object" || !value) return false;
  const sample = value as Partial<Sample>;
  return (sample.side === "left" || sample.side === "right") &&
    Array.isArray(sample.position_m) && sample.position_m.length === 3 &&
    sample.position_m.every(Number.isFinite) && Number.isFinite(sample.grip) &&
    typeof sample.enabled === "boolean";
}

/** Preview only. Selecting PICO or opening this panel never controls a robot. */
export default function PicoInputPanel() {
  const { wsBaseUrl } = useApi();
  const socket = useRef<WebSocket | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [state, setState] = useState<"idle" | "connecting" | "waiting" | "streaming" | "error">("idle");
  const [error, setError] = useState("");
  const [frame, setFrame] = useState<InputFrame>({ left: null, right: null });

  useEffect(() => () => {
    if (timer.current) clearTimeout(timer.current);
    const active = socket.current;
    socket.current = null;
    active?.close();
  }, []);

  const disconnect = () => {
    if (timer.current) clearTimeout(timer.current);
    const active = socket.current;
    socket.current = null;
    active?.close();
    setFrame({ left: null, right: null });
    setState("idle");
    setError("");
  };

  const connect = () => {
    setError("");
    setState("connecting");
    const ws = new WebSocket(`${wsBaseUrl.replace(/\/$/, "")}/ws/pico-input`);
    socket.current = ws;
    const fail = (message: string) => {
      if (socket.current !== ws) return;
      if (timer.current) clearTimeout(timer.current);
      socket.current = null;
      ws.close();
      setFrame({ left: null, right: null });
      setError(message);
      setState("error");
    };
    const watchdog = (timeoutMs = 1000) => {
      if (timer.current) clearTimeout(timer.current);
      timer.current = setTimeout(() => fail("预览连接超时，请检查 PICO 服务。"), timeoutMs);
    };
    watchdog(5000);
    ws.onmessage = (event) => {
      if (socket.current !== ws) return;
      try {
        const data = JSON.parse(event.data);
        if (typeof data.error === "string") return fail(data.error);
        const next = data.input;
        if (!next || !validSample(next.left) || !validSample(next.right) ||
            (next.left && next.left.side !== "left") || (next.right && next.right.side !== "right")) {
          return fail("PICO 预览数据无效，已断开。");
        }
        setFrame(next);
        setState(next.left || next.right ? "streaming" : "waiting");
        watchdog();
      } catch {
        fail("PICO 预览数据无效，已断开。");
      }
    };
    ws.onerror = () => fail("无法连接 PICO 预览服务。");
    ws.onclose = () => fail("PICO 预览已断开。");
  };

  const active = state === "connecting" || state === "waiting" || state === "streaming";
  return (
    <Card className="mb-6 bg-sky-50/70 border-sky-300">
      <CardHeader><CardTitle className="text-slate-800">PICO 手柄输入预览</CardTitle></CardHeader>
      <CardContent className="space-y-4 text-sm text-slate-700">
        <p>连接 PICO Service 后查看手柄追踪。预览不连接机械臂、不发送运动指令。</p>
        <Button onClick={active ? disconnect : connect} variant={active ? "outline" : "default"}>
          {active ? "停止预览" : "连接 PICO 预览"}
        </Button>
        <p role="status">{state === "connecting" ? "正在连接…" : state === "waiting" ? "等待 PICO 追踪数据" : state === "streaming" ? "已收到追踪数据" : state === "error" ? "预览不可用" : "未连接"}</p>
        {error && <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert>}
        {active && <div className="grid gap-3 sm:grid-cols-2">
          {(["left", "right"] as const).map((side) => {
            const sample = frame[side];
            return <div key={side} className="rounded-md border border-sky-300 bg-sky-50 p-3">
              <div className="font-medium">{side === "left" ? "左手柄" : "右手柄"}</div>
              {sample ? <div className="mt-1 space-y-1">
                <p>位置 {sample.position_m.map((n) => n.toFixed(3)).join(", ")} m</p>
                <p>握柄 {sample.grip.toFixed(2)} · {sample.enabled ? "已握持" : "未使能"}</p>
              </div> : <p className="mt-1">无有效追踪</p>}
            </div>;
          })}
        </div>}
        <p className="text-amber-800">实机 PICO 遥操和标定尚未启用；当前仅支持输入预览。</p>
      </CardContent>
    </Card>
  );
}
