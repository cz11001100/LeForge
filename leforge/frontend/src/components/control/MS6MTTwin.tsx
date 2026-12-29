import { useState, useRef, useEffect } from "react";
import { createPortal } from "react-dom";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { Focus } from "lucide-react";
import { createScene, type View } from "./ms6mtScene";

export default function Twin({ bodies, sampled, panel, compact = false, mini = false }: { panel: HTMLDivElement | null; bodies?: number[][]; sampled?: number; compact?: boolean; mini?: boolean }) {
  const previews = useRef<(HTMLCanvasElement | null)[]>([]);
  const [visible, setVisible] = useState(true);
  const canvas = useRef<HTMLCanvasElement>(null);
  const scene = useRef<ReturnType<typeof createScene> | null>(null);
  const [view, setView] = useState<View>("工作台");
  const [ready, setReady] = useState(false);
  const [error, setError] = useState("");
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
    return () => {
      alive = false;
      scene.current?.dispose();
      scene.current = null;
    };
  }, []);
  useEffect(() => {
    if (bodies) scene.current?.apply({ bodies });
    else scene.current?.clear();
  }, [bodies]);
  const active = ready && !!bodies && !error;
  useEffect(() => {
    const current = scene.current;
    if (!current || !panel || !active || !visible) return;
    current.setPreviews(previews.current);
    return () => current.setPreviews([]);
  }, [active, visible, panel]);
  function changeView(next: View) {
    setView(next);
    scene.current?.adjust(next);
  }
  const viewPanel = panel && createPortal(
    <section className={`bg-sky-100 rounded-lg border border-sky-300 text-slate-800 ${compact ? "p-2 space-y-2" : "p-4 space-y-3"}`}>
      <div className="flex items-center gap-2">
        <h2 className="text-lg font-medium">摄像头视角 Views</h2>
        <Button className="ml-auto h-7 w-7" size="icon" variant="ghost" aria-label="重置视角"
          onClick={() => changeView("工作台")}><Focus size={16} /></Button>
        <span className="text-sm">{visible ? "On" : "Off"}</span>
        <Switch aria-label="摄像头视角预览" checked={visible} onCheckedChange={setVisible} />
      </div>
      {visible && <div className={compact ? "grid grid-cols-3 gap-1" : "space-y-3"}>{(["工作台", "俯视", "腕部"] as View[]).map((v, i) => (
        <button key={v} type="button" aria-pressed={view === v} onClick={() => changeView(v)}
          disabled={!active}
          className={`block w-full rounded-lg border overflow-hidden bg-sky-50 text-left ${v === view ? "border-blue-500" : "border-sky-300"}`}>
          {active && <canvas ref={el => { previews.current[i] = el; }} width={400} height={300}
            className={compact ? "block w-full h-14" : "block w-full aspect-[4/3]"} />}
          <div className={`${compact ? "p-1 text-xs" : "p-2 text-sm"} flex justify-between border-t border-sky-200`}>
            {v} {!compact && ["Workbench", "Top", "Wrist"][i]}
            {!active && !compact && <span className="text-slate-600 text-xs">等待反馈</span>}
          </div>
        </button>
      ))}</div>}
    </section>, panel
  );
  return (
    <div className={mini ? "relative h-full w-full overflow-hidden rounded text-white bg-[#15243a]" : "relative h-full min-h-[50vh] lg:min-h-0 overflow-hidden rounded text-white bg-[#15243a]"}>
      <canvas className="w-full h-full absolute inset-0 touch-none" ref={canvas} aria-label="真机反馈三维姿态" />
      <span className={`absolute top-3 left-3 rounded bg-black/60 text-xs px-3 py-2 ${mini ? "hidden" : ""}`}>{view}</span>
      {viewPanel}
      <div className={`absolute top-4 right-3 rounded-md bg-black/60 text-xs px-3 py-2 ${mini ? "hidden" : ""}`}>
        {bodies && ready && !error ? "● 单向同步" : "数字孪生"}
      </div>
      {!mini && (!ready || !bodies || error) && (
        <div className="pointer-events-none absolute inset-0 grid place-items-center text-center px-5">
          <div className="rounded-lg bg-slate-950/80 px-5 py-3 text-sm">
            {error || (!ready ? "正在加载三维模型…" : <span style={{ color: "#000" }}>连接并读取状态后显示真机姿态</span>)}
          </div>
        </div>
      )}
      <div className={`absolute bottom-3 left-3 right-3 flex flex-wrap justify-between gap-2 pointer-events-none text-xs ${mini ? "hidden" : ""}`}>
        <span className="rounded-md bg-black/60 px-3 py-2">虚拟参考台面 · 未标定现场位置</span>
        {sampled && <span className="rounded-md bg-black/60 px-3 py-2">采样 {new Date(sampled * 1000).toLocaleTimeString()}</span>}
      </div>
    </div>
  );
}
