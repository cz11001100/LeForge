import { useState, useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import VisualizerPanel from "./VisualizerPanel";
import {
  SlidersHorizontal,
  Pause,
  Play,
  RotateCcw,
  Minus,
  Plus,
  Square,
  Focus,
} from "lucide-react";
import { Switch } from "@/components/ui/switch";
import { Button } from "@/components/ui/button";
import { createScene, type SimFrame, type View } from "./ms6mtScene";

type Command = { op: string; pose?: number[]; axis?: number; mm?: number };
const keys = ["QA", "WS", "ED", "RF", "TG", "YH", "UJ"];
const home = [-90, -90, -60, -120, 90, 0, 100];
export default function MS6MTSimulation() {
  const navigate = useNavigate();
  const [stopped, setStopped] = useState(false);
  const [hz, setHz] = useState(0);
  const canvas = useRef<HTMLCanvasElement>(null);
  const previews = useRef<(HTMLCanvasElement | null)[]>([]);
  const [showCameras, setShowCameras] = useState(true);
  const scene = useRef<ReturnType<typeof createScene> | null>(null);
  const queue = useRef<Command[]>([]);
  const goal = useRef(home.slice());
  const [frame, setFrame] = useState<SimFrame>();
  const [target, setTarget] = useState(home);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
  const [view, setView] = useState<View>("工作台");
  const [session, restart] = useState(0);
  const [unit, setUnit] = useState(2);
  const enabled = !stopped && ready && !!frame && !error;
  const manual = enabled && !frame?.paused && !frame?.phase;
  useEffect(() => {
    if (stopped) return;
    let live = true;
    setHz(0);
    setReady(false);
    setFrame(undefined);
    setError("");
    setView("工作台");
    queue.current = [];
    goal.current = home.slice();
    setTarget(home);
    try {
      scene.current = createScene(canvas.current!);
    } catch {
      setError("无法创建 WebGL 视图，请开启浏览器硬件加速。");
      return;
    }
    const v = scene.current;
    const ws = new WebSocket(
      (location.protocol === "https:" ? "wss://" : "ws://") +
        location.host +
        "/ws/simulation/ms6mt",
    );
    v.loaded
      .then(() => {
        if (live) setReady(true);
      })
      .catch((e) => {
        if (live) {
          setError(String(e));
          ws.close();
        }
      });
    let last = performance.now();
    let start = last, count = 0;
    const watchdog = window.setInterval(() => {
      if (!document.hidden && performance.now() - last > 15000) ws.close();
    }, 3000);
    ws.onmessage = (e) => {
      if (!live) return;
      last = performance.now();
      count++;
      if (last - start >= 1000) {
        setHz(count * 1000 / (last - start));
        count = 0;
        start = last;
      }
      const d = JSON.parse(e.data);
      if (d.error || !d.sim || d.bodies?.length !== 13) {
        setError(d.error || "仿真数据无效");
        ws.close();
        return;
      }
      v.apply(d);
      setFrame(d);
      if (!queue.current.length) {
        goal.current = d.goal;
        setTarget(d.goal);
      }
      if (ws.readyState === WebSocket.OPEN)
        ws.send(JSON.stringify(queue.current.shift() || { op: "tick" }));
    };
    ws.onclose = () => {
      if (live) setError((old) => old || "仿真会话已断开，请重新加载。");
    };
    return () => {
      live = false;
      clearInterval(watchdog);
      ws.close();
      v.dispose();
      scene.current = null;
    };
  }, [session, stopped]);
  useEffect(() => {
    scene.current?.setPreviews(showCameras && enabled ? previews.current : []);
  }, [enabled, showCameras, session, stopped]);
  function command(op: string) {
    if (!enabled) return;
    queue.current = [{ op }];
  }
  function update(pose: number[]) {
    if (!manual) return;
    goal.current = pose;
    setTarget(pose);
    queue.current = [{ op: "target", pose }];
  }
  function adjust(i: number, v: number) {
    const pose = goal.current.slice();
    pose[i] = Math.max(i === 6 ? 0 : -180, Math.min(i === 6 ? 100 : 180, v));
    update(pose);
  }
  function nudge(i: number, sign: number) {
    adjust(i, goal.current[i] + sign * (i === 6 ? 5 : unit));
  }
  useEffect(() => {
    const handle = (e: KeyboardEvent) => {
      if (e.ctrlKey || e.altKey || e.metaKey || !manual || e.repeat) return;
      const arrows = [
        "ArrowLeft",
        "ArrowRight",
        "ArrowDown",
        "ArrowUp",
        "PageDown",
        "PageUp",
      ].indexOf(e.key);
      if (
        arrows !== -1 &&
        !(
          e.target instanceof HTMLInputElement ||
          e.target instanceof HTMLSelectElement
        )
      ) {
        e.preventDefault();
        queue.current = [
          {
            op: "translate",
            axis: Math.floor(arrows / 2),
            mm: (arrows % 2 ? 1 : -1) * (e.shiftKey ? 10 : 2),
          },
        ];
        return;
      }
      const key = e.key.toUpperCase();
      const idx = keys.findIndex((k) => k.includes(key));
      if (idx >= 0) {
        e.preventDefault();
        nudge(idx, keys[idx][0] === key ? 1 : -1);
      }
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [manual, unit]);
  function camera(next: View) {
    setView(next);
    scene.current?.adjust(next);
  }
  const status = stopped ? "已停止" : error ? "连接失败" : !enabled ? "加载中" : frame?.paused ? "已暂停" : "运行中";
  return (
    <div className="min-h-screen bg-sky-50 flex items-start lg:items-center justify-center p-2 sm:p-4">
      <div className="w-full flex lg:h-[95vh]">
        <VisualizerPanel
          title="仿真 Simulation"
          onGoBack={() => navigate("/")}
          headerExtra={
            <>
              <span className="text-xs border border-sky-300 bg-sky-50 rounded-md px-2 py-1">MuJoCo · MS6MT</span>
              <Button variant="outline" size="sm" disabled={!enabled} onClick={() => command("reset")}>
                <RotateCcw size={15} /> Reset
              </Button>
              <Button variant="outline" size="sm" disabled={!enabled} onClick={() => command("pause")}>
                {frame?.paused ? <Play size={15} /> : <Pause size={15} />}
                {frame?.paused ? "继续" : "暂停"}
              </Button>
            </>
          }
          viewer={
            <div className="relative h-full min-h-[50vh] lg:min-h-0">
            <div
              className="absolute inset-0 rounded overflow-hidden"
              style={{ background: "#15243a", color: "#ebf5ff" }}
            >
              <canvas
                ref={canvas}
                aria-label="MS6MT 三维仿真工作台"
                className="absolute inset-0 w-full h-full touch-none"
              />
              <span className="absolute top-3 left-3 rounded bg-black/60 text-xs px-3 py-2">{view}</span>
              <span
                className="absolute right-4 top-5 text-sm font-mono"
                style={{ color: "#a7e6ed" }}
              >
                {frame?.paused
                  ? "已暂停"
                  : frame
                    ? frame.time.toFixed(1) + " s"
                    : ""}
              </span>
              {!enabled && (
                <div
                  className="absolute inset-0 grid place-items-center text-center p-5"
                  style={{ background: "#101c30d9" }}
                >
                  <div>
                    {stopped ? "仿真已停止" : error || "正在加载机械臂模型与物理场景…"}
                    {!stopped && error && (
                      <Button
                        className="ml-3"
                        onClick={() => restart((s) => s + 1)}
                      >
                        重新加载
                      </Button>
                    )}
                  </div>
                </div>
              )}
              <div className="absolute bottom-3 left-3 right-3 flex gap-3 justify-between text-xs font-medium pointer-events-none flex-wrap">
                <span
                  className="rounded-lg px-3 py-2"
                  style={{ background: "#0d1a2cd9" }}
                >
                  {frame?.phase ||
                    (view === "腕部"
                      ? "虚拟腕部视角"
                      : "拖动旋转 · 滚轮缩放 · 右键平移")}
                </span>
                {frame && (
                  <span
                    className="font-mono rounded-lg px-3 py-2"
                    style={{ background: "#0d1a2cd9" }}
                  >
                    TCP　
                    {frame.tcp
                      .map((v, i) => "XYZ"[i] + " " + (v * 1000).toFixed(0))
                      .join("　")}{" "}
                    mm
                  </span>
                )}
              </div>
            </div>
            </div>
          }
          rightSlot={
            <aside className="space-y-3 lg:overflow-y-auto lg:min-h-0 lg:pr-1 text-slate-800">
              <section className="bg-sky-100 rounded-lg border border-sky-300 p-4 space-y-3">
                <div className="flex items-center gap-2">
                  <h2 className="text-lg font-medium">相机 Cameras</h2>
                  <Button className="ml-auto h-7 w-7" size="icon" variant="ghost" aria-label="重置视角"
                    onClick={() => camera("工作台")}><Focus size={16} /></Button>
                  <span className="text-sm">{showCameras ? "On" : "Off"}</span>
                  <Switch aria-label="仿真相机" checked={showCameras} onCheckedChange={setShowCameras} />
                </div>
                {showCameras && (["工作台", "俯视", "腕部"] as View[]).map((v,i) => (
                  <button type="button" key={v} aria-pressed={v === view} onClick={() => camera(v)}
                    disabled={!enabled}
                    className={`block w-full rounded-lg border overflow-hidden bg-sky-50 text-left ${v === view ? "border-blue-500" : "border-sky-300"}`}>
                    {enabled ? <canvas ref={el => { previews.current[i] = el; }} width={400} height={300}
                      className="block w-full aspect-[4/3]" /> :
                      <div className="p-3 text-sm">{stopped ? "已停止" : "等待画面"}</div>}
                    <div className="p-2 text-sm border-t border-sky-200">{v} {["Workbench", "Top", "Wrist"][i]}</div>
                  </button>
                ))}
              </section>
              <section className="space-y-3 bg-sky-100 rounded-lg border border-sky-300 p-4">
              <div className="flex items-center justify-between gap-1">
                <h2 className="flex items-center gap-2 text-lg font-medium">
                  <SlidersHorizontal size={18} />关节控制 Joint control
                </h2>
                <span role="status" className="text-xs bg-sky-50 rounded-full px-2 py-1">{status}</span>
              </div>
              <div className="rounded-lg border border-sky-300 bg-sky-50 p-3 text-xs font-mono space-y-1">
                <div>MS6MT · MuJoCo · 仅仿真</div>
                <div>{frame?.phase ? "自动抓取" : "关节滑块 / 键盘"} · {enabled ? hz.toFixed(1) + " Hz" : "—"}</div>
              </div>
              <Button className="w-full bg-blue-600 hover:bg-blue-700 text-white" onClick={() => setStopped(!stopped)}>
                {stopped ? <Play size={16} /> : <Square size={16} />}
                {stopped ? "启动仿真 Start" : "停止仿真 Stop"}
              </Button>
              <div className="bg-sky-50 rounded-lg border border-sky-300 p-3 space-y-2">
                <div className="flex justify-between items-center">
                  <strong className="text-sm">关节 Joints (deg / mm)</strong>
              <select
                aria-label="关节点动步长"
                className="border border-sky-300 rounded-md py-1 px-2 text-xs bg-sky-50"
                value={unit}
                onChange={(e) => setUnit(Number(e.target.value))}
              >
                {[0.5, 2, 5, 10].map((u) => (
                  <option key={u} value={u}>
                    步长 {u}°
                  </option>
                ))}
              </select>
            </div>
            <div className="text-xs flex justify-between text-slate-600">
              <span>按键 ＋ / −</span>
              <span>仿真反馈　/　目标</span>
            </div>
            {keys.map((k, i) => {
              const gap = i === 6,
                label = gap ? "J7 夹爪" : "J" + (i + 1);
              const fmt = (v: number) => v.toFixed(1) + (gap ? " mm" : "°");
              return (
                <div key={k}>
                  <div className="flex items-center gap-2 mb-1">
                    <strong className="text-xs">{label}</strong>
                    <span className="font-mono text-xs opacity-70">
                      {k[0]} / {k[1]}
                    </span>
                    <span className="ml-auto font-mono text-sm">
                      {frame ? fmt(frame.pose[i]) : "—"}{" "}
                      <span className="opacity-60 text-xs">
                        {" "}
                        / {fmt(target[i])}
                      </span>
                    </span>
                  </div>
                  <div className="flex gap-2 items-center">
                    <Button
                      className="w-6 h-6"
                      size="icon"
                      variant="outline"
                      disabled={!manual}
                      aria-label={label + " 减少"}
                      onClick={() => nudge(i, -1)}
                    >
                      <Minus size={14} />
                    </Button>
                    <input
                      type="range"
                      aria-label={label}
                      disabled={!manual}
                      className="flex-1 min-w-0 accent-blue-500 cursor-pointer"
                      min={gap ? 0 : -180}
                      max={gap ? 100 : 180}
                      step={0.1}
                      value={target[i]}
                      onChange={(e) => adjust(i, Number(e.target.value))}
                    />
                    <Button
                      className="w-6 h-6"
                      size="icon"
                      variant="outline"
                      disabled={!manual}
                      aria-label={label + " 增加"}
                      onClick={() => nudge(i, 1)}
                    >
                      <Plus size={14} />
                    </Button>
                  </div>
                </div>
              );
            })}
            <div className="flex gap-2">
              <Button
                className="flex-1"
                variant="outline"
                disabled={!manual}
                onClick={() => update(home.slice())}
              >
                初始姿态
              </Button>
              <Button
                variant="outline"
                disabled={!manual}
                onClick={() => adjust(6, 100)}
              >
                张开
              </Button>
              <Button
                variant="outline"
                disabled={!manual}
                onClick={() => adjust(6, 0)}
              >
                闭合
              </Button>
            </div>
            {frame?.notice && (
              <p role="status" className="text-sm">
                {frame.notice}
              </p>
            )}
            <p className="text-xs leading-5">
              方向键平移末端，PageUp / PageDown 升降。每次 2 mm，按住 Shift 为
              10 mm。夹爪步长 5 mm。演示使用简化碰撞体，不代表真机路径可执行。
            </p>
              </div>
            <div className="rounded-lg border border-sky-300 bg-sky-50 p-3 text-sm flex gap-2 items-center flex-wrap">
              <div className="flex-1 min-w-44">
                <div className="font-semibold">
                  {frame?.score === 4 ? "任务完成" : "将四个方块放入绿色托盘"}　
                  {frame?.score || 0} / 4
                </div>
                <p className="text-xs mt-1">
                  演示从重置场景开始，使用模拟夹爪抓放。
                </p>
              </div>
              <Button
                disabled={!enabled || frame?.paused}
                className="bg-blue-600 hover:bg-blue-700 text-white"
                onClick={() => command(frame?.phase ? "cancel" : "demo")}
              >
                {frame?.phase ? <Square size={16} /> : <Play size={16} />}
                {frame?.phase ? "停止演示" : "自动抓取演示"}
              </Button>
            </div>
              </section>
            </aside>
          }
        />
      </div>
    </div>
  );
}
