import { useState, useRef, useEffect } from "react";
import { Link } from "react-router-dom";
import { ArrowLeft, Focus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { createScene, type View } from "./ms6mtScene";

type Packet = {
  pose: (number | null)[];
  bodies: number[][];
  sampled: number;
  info: {
    mode: string;
    power: number;
    home: number;
    moving: number;
    jaw_warning?: string;
  };
};
export default function Twin({ name }: { name: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const scene = useRef<ReturnType<typeof createScene> | null>(null);
  const socket = useRef<WebSocket | null>(null);
  const stopping = useRef(false);
  const [ready, setReady] = useState(false);
  const [state, setState] = useState("未连接");
  const [jaw, setJaw] = useState(false);
  const [error, setError] = useState("");
  const [sample, setSample] = useState<Packet | null>(null);
  const [view, setView] = useState<View>("工作台");
  const [interval, setIntervalMs] = useState(0);
  useEffect(() => {
    let alive = true;
    try {
      const s = createScene(canvas.current!, true);
      scene.current = s;
      s.loaded
        .then(() => {
          if (alive) setReady(true);
        })
        .catch((e) => {
          if (alive) setError(String(e));
        });
    } catch (e) {
      setError("模型加载失败 " + String(e));
    }
    const leave = () => socket.current?.close();
    window.addEventListener("pagehide", leave);
    return () => {
      alive = false;
      window.removeEventListener("pagehide", leave);
      leave();
      socket.current = null;
      scene.current?.dispose();
    };
  }, []);
  function clear() {
    setSample(null);
    setIntervalMs(0);
    scene.current?.clear();
  }
  function toggle() {
    const active = socket.current;
    if (active) {
      stopping.current = true;
      clear();
      setState("断开中…");
      if (active.readyState === WebSocket.OPEN) active.send("disconnect");
      else active.close();
      return;
    }
    stopping.current = false;
    setError("");
    setState("等待读数…");
    const ws = new WebSocket(
      "ws://" + location.host + "/ws/ms6mt-twin/" + encodeURIComponent(name),
    );
    socket.current = ws;
    let last = 0;
    let timer: number;
    function finish(msg: string) {
      window.clearTimeout(timer);
      if (socket.current !== ws) return;
      socket.current = null;
      ws.close();
      clear();
      setState("已断开");
      setError(msg);
    }
    function watch(ms: number) {
      window.clearTimeout(timer);
      timer = window.setTimeout(
        () => finish("反馈超时，已清空姿态。请检查连接。"),
        ms,
      );
    }
    watch(10000);
    const mode = jaw ? "monitor" : "read";
    ws.onopen = () => {
      if (!stopping.current) ws.send(mode);
    };
    ws.onclose = () => finish("连接中断，未收到断开确认。");
    ws.onmessage = (e) => {
      if (socket.current !== ws) return;
      const d = JSON.parse(e.data);
      if (d.error || d.released) {
        finish(d.error || "");
        return;
      }
      if (stopping.current) return;
      if (
        d.info?.mode !== mode ||
        !Array.isArray(d.pose) ||
        d.pose.length !== 7 ||
        !d.pose.slice(0, 6).every(Number.isFinite) ||
        !(d.pose[6] === null || Number.isFinite(d.pose[6])) ||
        !Array.isArray(d.bodies) ||
        d.bodies.length !== (d.pose[6] === null ? 7 : 9) ||
        !d.bodies.every(
          (b: number[]) =>
            Array.isArray(b) && b.length === 7 && b.every(Number.isFinite),
        ) ||
        !Number.isFinite(d.sampled) ||
        Math.abs(Date.now() - d.sampled * 1000) > 2500
      ) {
        finish("数据无效或已过期，已停止同步。");
        return;
      }
      if (last) setIntervalMs(Math.round((d.sampled - last) * 1000));
      last = d.sampled;
      scene.current?.apply(d);
      setSample(d);
      setState("同步中");
      watch(2500);
      if (ws.readyState === WebSocket.OPEN) ws.send("next");
    };
  }
  function changeView(v: View) {
    scene.current?.adjust(v);
    setView(v);
  }
  return (
    <div className="leforge-page min-h-screen text-slate-900">
      <main className="mx-auto max-w-[1580px] px-6 py-6 space-y-5">
        <header className="flex items-center flex-wrap gap-4">
          <Link aria-label="返回首页" to="/">
            <ArrowLeft />
          </Link>
          <h1 className="text-2xl font-bold">{name} · 数字孪生</h1>
          <span className="text-sm">真机关节反馈 → 三维模型</span>
          <Link
            className="ml-auto underline text-sm"
            to="/teleoperation?simulation=ms6mt"
          >
            返回离线仿真
          </Link>
        </header>
        <div className="grid gap-5 lg:grid-cols-[minmax(0,1fr)_360px]">
          <div
            className="relative min-h-[420px] lg:min-h-[620px] rounded-xl overflow-hidden"
            style={{ background: "#15243a", color: "white" }}
          >
            <canvas
              className="w-full h-full absolute inset-0 touch-none"
              ref={canvas}
              aria-label="真机反馈三维姿态"
            />
            <div
              className="absolute top-3 left-3 rounded-lg flex p-1"
              style={{ background: "#0d1a2cd9" }}
            >
              {(["工作台", "俯视", "腕部"] as View[]).map((v) => (
                <button
                  className="px-3 py-2 rounded text-sm"
                  style={{ background: view === v ? "#2563cf" : "transparent" }}
                  key={v}
                  onClick={() => changeView(v)}
                >
                  {v}
                </button>
              ))}
              <button
                className="p-2"
                aria-label="重置视角"
                onClick={() => changeView(view)}
              >
                <Focus size={16} />
              </button>
            </div>
            {!sample && (
              <div className="absolute inset-0 pointer-events-none grid place-items-center">
                <div
                  className="px-6 py-4 rounded-lg"
                  style={{ background: "#0d1a2cd9" }}
                >
                  {!ready
                    ? "等待模型加载"
                    : socket.current
                      ? "等待控制柜反馈"
                      : "开始同步后显示真机姿态"}
                </div>
              </div>
            )}
            <span
              className="absolute bottom-4 left-4 text-xs px-3 py-2 rounded-lg"
              style={{ background: "#0d1a2cd9" }}
            >
              虚拟参考台面 · 未标定现场位置 · 拖动旋转 / 滚轮缩放
            </span>
          </div>
          <aside className="forge-tile space-y-4">
            <div className="flex justify-between font-semibold">
              <span>192.168.10.200</span>
              <span role="status">{state}</span>
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input
                type="checkbox"
                checked={jaw}
                disabled={!!socket.current}
                onChange={(e) => setJaw(e.target.checked)}
              />
              同时读取 J7 夹爪
            </label>
            <p className="text-sm">
              {jaw
                ? "临时申请控制权读取 COM1，断开时释放。其他软件在控时请勿勾选。"
                : "仅读取 J1–J6，不申请控制权。"}{" "}
              不上电、不回零、不发送动作。
            </p>
            <Button
              disabled={!ready || state === "断开中…"}
              className="w-full bg-blue-600 text-white hover:bg-blue-700"
              onClick={toggle}
            >
              {socket.current ? "断开同步" : "开始同步"}
            </Button>
            {error && (
              <p
                role="alert"
                className="text-sm border border-red-500 p-2 rounded"
              >
                {error}
              </p>
            )}
            <div>
              {Array.from({ length: 7 }, (_, i) => {
                const v = sample?.pose[i];
                return (
                  <div
                    className="flex justify-between border-b border-sky-200 py-2 font-mono"
                    key={i}
                  >
                    <strong>{i === 6 ? "J7 夹爪" : "J" + (i + 1)}</strong>
                    <span>
                      {v == null
                        ? "—"
                        : i === 6
                          ? v.toFixed(1) + " mm"
                          : v.toFixed(3) + "°"}
                    </span>
                  </div>
                );
              })}
            </div>
            {sample && (
              <div className="text-sm space-y-2">
                <div>
                  伺服{" "}
                  {["下电", "上电", "上电中", "下电中"][sample.info.power] ||
                    "未知"}{" "}
                  · {["未回零", "已回零", "回零中"][sample.info.home] || "未知"}{" "}
                  · {["停止", "准备", "运动中"][sample.info.moving] || "未知"}
                </div>
                <div>
                  采样{" "}
                  {new Date(sample.sampled * 1000).toLocaleTimeString("zh-CN", {
                    hour12: false,
                  })}{" "}
                  {interval > 0 && " · 帧间隔 " + interval + " ms"}
                </div>
                {sample.pose[6] === null && (
                  <p>
                    {sample.info.jaw_warning || "未读取夹爪。"} 未显示指尖。
                  </p>
                )}
              </div>
            )}
          </aside>
        </div>
      </main>
    </div>
  );
}
