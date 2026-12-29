import MS6MTTeachObserve from "./MS6MTTeachObserve";
import { useState, useEffect, useRef } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Card, CardHeader, CardTitle, CardContent } from "@/components/ui/card";
import { useRobots } from "@/hooks/useRobots";

type Mode = "recording" | "training" | "inference";
export type Meta = {
  name: string;
  frames: number;
  seconds: number;
  task: string;
  labeled: boolean;
  camera: boolean;
  trained: boolean;
};
type Frame = {
  t: number;
  state: number[];
  action: number[] | null;
  jpeg?: string;
};
const axes = ["J1", "J2", "J3", "J4", "J5", "J6", "J7 夹爪"];
const labels = {
  recording: "录制与回放",
  training: "离线训练",
  inference: "离线推理",
};
const num = (x: number, i: number) =>
  Number.isFinite(x)
    ? x.toFixed(i === 6 ? 1 : 3) + (i === 6 ? " mm" : "°")
    : "—";
async function api(op: string, args: Record<string, unknown> = {}) {
  const r = await fetch("/ms6mt/offline", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ op, ...args }),
  });
  const data = await r.json();
  if (!r.ok) throw Error(data.detail || "请求失败");
  return data;
}
export async function listMS6MTRecords(): Promise<Meta[]> {
  return (await api("list")).items;
}
function download(rows: (string | number)[][], name: string) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(
    new Blob([rows.map((row) => row.join(",")).join("\r\n")], {
      type: "text/csv",
    }),
  );
  a.download = name + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
export function RobotFlow({
  mode,
  children,
}: {
  mode: Mode;
  children: React.ReactNode;
}) {
  const [params] = useSearchParams();
  const robot = params.get("ms6mt");
  return robot ? <Seven mode={mode} robot={robot} /> : <>{children}</>;
}
function Seven({ mode, robot }: { mode: Mode; robot: string }) {
  const { records } = useRobots();
  const [params] = useSearchParams();
  const [list, setList] = useState<Meta[]>([]);
  const [name, setName] = useState(params.get("dataset") || "");
  const [rows, setRows] = useState<Frame[]>([]);
  const [index, setIndex] = useState(0);
  const [playing, play] = useState(false);
  const [task, setTask] = useState(params.get("task") || "单臂示教");
  const [camera, setCamera] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const [live, setLive] = useState<number[]>([]);
  const [steps, setSteps] = useState(10);
  const [pred, setPred] = useState<number[][]>([]);
  const [mae, setMae] = useState<number[]>([]);
  const [header, setHeader] = useState<string[]>([]);
  const [targets, setTargets] = useState<string[]>([]);
  const socket = useRef<WebSocket | null>(null);
  const pending = useRef("");
  const meta = list.find((d) => d.name === name);
  const frame = rows[index];
  const recording = mode === "recording";
  const link = (key: Mode) =>
    "/" +
    key +
    "?ms6mt=" +
    encodeURIComponent(robot) +
    "&dataset=" +
    encodeURIComponent(name);
  async function refresh(prefer?: string) {
    const data = await api("list");
    setList(data.items);
    setHeader(data.header);
    setTargets(data.targets);
    if (prefer) setName(prefer);
    else if (!params.has("new") && !name && data.items.length) setName(data.items[0].name);
  }
  useEffect(() => {
    refresh().catch((e) => setError(e.message));
    const close = () => socket.current?.close();
    window.addEventListener("pagehide", close);
    return () => {
      window.removeEventListener("pagehide", close);
      close();
      socket.current = null;
    };
  }, []);
  useEffect(() => {
    let valid = true;
    play(false);
    setRows([]);
    setPred([]);
    setMae([]);
    setIndex(0);
    if (name)
      api("replay", { name })
        .then((d) => {
          if (valid) setRows(d.rows);
        })
        .catch((e) => {
          if (valid) setError(e.message);
        });
    return () => {
      valid = false;
    };
  }, [name]);
  useEffect(() => {
    if (!playing || !frame) return;
    if (index === rows.length - 1) {
      play(false);
      return;
    }
    const t = setTimeout(
      () => setIndex(index + 1),
      (rows[index + 1].t - frame.t) * 1000,
    );
    return () => clearTimeout(t);
  }, [index, playing, rows]);
  async function run(fn: () => Promise<void>) {
    setBusy(true);
    setError("");
    setNote("");
    play(false);
    try {
      await fn();
    } catch (e) {
      setNote("");
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }
  function start() {
    if (socket.current || busy) return;
    play(false);
    setLive([]);
    setBusy(true);
    setError("");
    setNote("正在连接控制柜…");
    pending.current = "";
    const ws = new WebSocket(
      "ws://" + location.host + "/ws/ms6mt-record/" + encodeURIComponent(robot),
    );
    socket.current = ws;
    let released = false,
      saved = false;
    ws.onopen = () =>
      ws.send(
        JSON.stringify({
          op: "record",
          task,
          camera: camera === "" ? null : Number(camera),
        }),
      );
    ws.onmessage = (e) => {
      if (socket.current !== ws) return;
      const d = JSON.parse(e.data);
      if (d.error) {
        setError(d.error);
        setNote("");
        return;
      }
      if (d.released) {
        released = true;
        setNote(
          pending.current === "discard"
            ? "已释放控制权，已丢弃"
            : "已释放控制权，正在保存…",
        );
        return;
      }
      if (d.saved) {
        saved = true;
        setNote("已保存 " + d.saved.frames + " 帧观测");
        refresh(d.saved.name).catch((e) => setError(e.message));
        return;
      }
      setLive(d.pose);
      setNote("采集中 · " + d.count + " 帧 · " + d.elapsed.toFixed(1) + " 秒");
      if (ws.readyState === WebSocket.OPEN) ws.send(pending.current || "next");
    };
    ws.onclose = () => {
      if (socket.current !== ws) return;
      socket.current = null;
      setLive([]);
      setBusy(false);
      if (!released) {
        setNote("");
        setError((old) => old || "连接中断，请核对控制柜。");
      } else if (!saved && pending.current !== "discard") {
        setNote("");
        setError((old) => old || "未收到保存结果，请刷新记录列表。");
      }
    };
  }
  const stop = (cmd: string) => {
    pending.current = cmd;
    setNote("正在停止采集…");
  };
  const selected = records[robot];
  const cameraHint = selected?.cameras?.find(
    (c) => c.camera_index !== undefined,
  )?.camera_index;
  return (
    <div className="leforge-page min-h-screen text-slate-900">
      <main className="max-w-6xl mx-auto px-5 py-8 space-y-5">
        <div className="flex gap-4 items-center flex-wrap">
          <Link to="/">← LeForge</Link>
          <h1 className="text-2xl font-bold">
            {robot} · {labels[mode]}
          </h1>
          <div className="ml-auto flex gap-4">
            {(Object.keys(labels) as Mode[]).map((k) => (
              <Link
                key={k}
                className={k === mode ? "font-bold underline" : ""}
                to={link(k)}
              >
                {labels[k]}
              </Link>
            ))}
          </div>
        </div>
        <p className="text-sm">
          仅录制需要临时登录控制柜。回放、训练和推理均离线运行，不发送动作。PICO
          接口待接入。
        </p>
        {recording && params.has("resume") && (
          <p className="text-sm">续录沿用所选任务，保存为独立片段，不改写原记录。</p>
        )}
        {error && (
          <p
            role="alert"
            className="rounded-md border border-red-500 text-red-600 p-3"
          >
            {error}
          </p>
        )}
        {note && (
          <p role="status" className="font-semibold">
            {note}
          </p>
        )}
        {recording && <MS6MTTeachObserve robot={robot} />}
        <div className="grid gap-5 lg:grid-cols-2">
          <Card className="bg-sky-50/70 border-sky-300 text-slate-800">
            <CardHeader>
              <CardTitle>{recording ? "录制实测状态" : "本地数据集"}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {recording && (
                <>
                  <label className="block">
                    任务
                    <Input
                      value={task}
                      disabled={busy}
                      maxLength={120}
                      onChange={(e) => setTask(e.target.value)}
                    />
                  </label>
                  <label className="block">
                    相机索引（可选）
                    <Input
                      placeholder="留空只录七轴，或填写 0–9"
                      type="number"
                      min={0}
                      max={9}
                      value={camera}
                      disabled={busy}
                      onChange={(e) => setCamera(e.target.value)}
                    />
                  </label>
                  {cameraHint !== undefined && (
                    <Button
                      variant="outline"
                      disabled={busy}
                      onClick={() => setCamera(String(cameraHint))}
                    >
                      使用已配置相机 {cameraHint}
                    </Button>
                  )}
                  <div className="flex gap-2">
                    {!socket.current ? (
                      <Button
                        disabled={
                          busy || !task.trim() || selected?.model !== "ms6mt"
                        }
                        onClick={start}
                      >
                        连接并录制
                      </Button>
                    ) : (
                      <>
                        <Button onClick={() => stop("save")}>停止并保存</Button>
                        <Button
                          variant="outline"
                          onClick={() => stop("discard")}
                        >
                          丢弃并断开
                        </Button>
                      </>
                    )}
                  </div>
                  <p className="text-sm">
                    单相机 640×480，按主机时间配对，超过 100 ms 停止。每段最多
                    60 秒，带图像最多 180
                    帧。离开页面会放弃未保存的采集。只录实测值，不生成动作标签。
                  </p>
                </>
              )}
              <label className="block">
                记录
                <select
                  className="block border rounded-md bg-transparent w-full p-2"
                  disabled={busy}
                  value={name}
                  onChange={(e) => {
                    setName(e.target.value);
                    setError("");
                    setNote("");
                  }}
                >
                  <option value="">选择记录</option>
                  {list.map((d) => (
                    <option key={d.name} value={d.name}>
                      {d.task} · {d.name}
                    </option>
                  ))}
                </select>
              </label>
              {meta && (
                <p>
                  {meta.frames} 帧 · {meta.seconds} 秒 ·{" "}
                  {meta.camera ? "含图像" : "无图像"} ·{" "}
                  {meta.labeled ? "含独立目标" : "仅观测"}
                </p>
              )}
              {recording ? (
                <div className="space-y-3">
                  <div className="flex flex-wrap gap-2">
                    <Button
                      disabled={busy || !header.length}
                      variant="outline"
                      onClick={() => download([header], "ms6mt_demo")}
                    >
                      下载示教表头
                    </Button>
                    {rows.length > 0 && (
                      <Button
                        variant="outline"
                        onClick={() =>
                          download(
                            [
                              meta?.labeled ? header : header.slice(0, 8),
                              ...rows.map((r) => [
                                r.t,
                                ...r.state,
                                ...(r.action || []),
                              ]),
                            ],
                            name,
                          )
                        }
                      >
                        导出 CSV
                      </Button>
                    )}
                  </div>
                  <label className="block">
                    导入完整示教 CSV（秒、度、毫米）
                    <Input
                      type="file"
                      accept=".csv"
                      disabled={busy}
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        e.target.value = "";
                        if (f)
                          run(async () => {
                            const d = await api("import", {
                              csv: await f.text(),
                              task,
                            });
                            await refresh(d.name);
                            setNote("已导入独立动作与观测");
                          });
                      }}
                    />
                  </label>
                  {meta && !meta.labeled && rows.length > 0 && (
                    <>
                      <Button
                        variant="outline"
                        onClick={() =>
                          download(
                            [
                              targets,
                              ...rows.map((r) => [r.t, ...Array(7).fill("")]),
                            ],
                            name + "_targets",
                          )
                        }
                      >
                        下载逐帧目标模板
                      </Button>
                      <label className="block">
                        为本段匹配已有控制目标（保留原记录）
                        <Input
                          type="file"
                          accept=".csv"
                          disabled={busy}
                          onChange={(e) => {
                            const f = e.target.files?.[0];
                            e.target.value = "";
                            if (f)
                              run(async () => {
                                const d = await api("import", {
                                  name,
                                  csv: await f.text(),
                                });
                                await refresh(d.name);
                                setNote("已生成带目标的示教记录");
                              });
                          }}
                        />
                      </label>
                    </>
                  )}
                </div>
              ) : (
                <>
                  <p>
                    {meta?.camera
                      ? "视觉 ACT · 单相机"
                      : "关节状态 MLP · 无视觉"}{" "}
                    · 七维目标
                  </p>
                  {!meta?.labeled && (
                    <p>需要带独立控制目标的示教记录。仅观测数据不能训练。</p>
                  )}
                  {mode === "training" ? (
                    <>
                      <label className="block">
                        训练步数（1–500）
                        <Input
                          type="number"
                          min={1}
                          max={500}
                          value={steps}
                          onChange={(e) => setSteps(Number(e.target.value))}
                        />
                      </label>
                      <Link to="/training" className="block underline">
                        打开 LeForge 通用训练配置
                      </Link>
                      <p className="text-sm">
                        单段本地验证，重新训练会替换本段离线权重。不会上传或部署。
                      </p>
                      <Button
                        disabled={busy || !meta?.labeled}
                        onClick={() =>
                          run(async () => {
                            setNote("本地训练中…");
                            const d = await api("train", { name, steps });
                            await refresh();
                            setNote(
                              d.kind +
                                " · " +
                                d.device +
                                " · " +
                                d.steps +
                                " 步 · 末步损失 " +
                                d.loss.toFixed(5),
                            );
                          })
                        }
                      >
                        开始离线训练
                      </Button>
                    </>
                  ) : (
                    <>
                      <p>
                        使用本段模型回看训练样本。下表误差为每轴平均绝对误差，不代表真实抓取效果。
                      </p>
                      <Button
                        disabled={busy || !meta?.trained}
                        onClick={() =>
                          run(async () => {
                            setNote("正在计算…");
                            const d = await api("predict", { name });
                            setPred(d.pred);
                            setMae(d.mae);
                            setNote(
                              d.kind +
                                " 已生成 " +
                                d.pred.length +
                                " 帧七轴预测",
                            );
                          })
                        }
                      >
                        离线推理
                      </Button>
                      {pred.length > 0 && (
                        <Button
                          variant="outline"
                          onClick={() =>
                            download(
                              [
                                [
                                  "time_s",
                                  ...targets
                                    .slice(1)
                                    .map((t) =>
                                      t.replace("target", "predicted"),
                                    ),
                                ],
                                ...pred.map((p, i) => [rows[i].t, ...p]),
                              ],
                              name + "_predictions",
                            )
                          }
                        >
                          导出预测
                        </Button>
                      )}
                    </>
                  )}
                </>
              )}
            </CardContent>
          </Card>
          <Card className="bg-sky-50/70 border-sky-300 text-slate-800">
            <CardHeader>
              <CardTitle>{live.length ? "采集反馈" : "离线回放"}</CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              {!live.length && frame && (
                <>
                  {frame.jpeg && (
                    <img
                      className="mx-auto rounded-lg"
                      alt="相机记录"
                      src={"data:image/jpeg;base64," + frame.jpeg}
                    />
                  )}
                  <input
                    aria-label="回放帧"
                    className="w-full"
                    type="range"
                    min="0"
                    max={rows.length - 1}
                    value={index}
                    onChange={(e) => {
                      play(false);
                      setIndex(Number(e.target.value));
                    }}
                  />
                  <div className="flex gap-4 items-center">
                    <Button
                      disabled={busy}
                      onClick={() => {
                        if (index === rows.length - 1) setIndex(0);
                        play(!playing);
                      }}
                    >
                      {playing ? "暂停" : "播放"}
                    </Button>
                    <span>
                      {index + 1} / {rows.length} 帧 · {frame.t.toFixed(3)} s
                    </span>
                  </div>
                </>
              )}
              <div className="overflow-x-auto">
                <table className="w-full text-right text-sm tabular-nums">
                  <thead>
                    <tr>
                      <th className="text-left">轴</th>
                      <th>实测</th>
                      <th>目标</th>
                      {pred.length > 0 && (
                        <>
                          <th>预测</th>
                          <th>平均误差</th>
                        </>
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {axes.map((a, i) => (
                      <tr key={a} className="border-b border-sky-200">
                        <td className="text-left py-3">{a}</td>
                        <td>
                          {num(live.length ? live[i] : frame?.state[i], i)}
                        </td>
                        <td>
                          {!live.length && frame?.action
                            ? num(frame.action[i], i)
                            : "—"}
                        </td>
                        {pred.length > 0 && (
                          <>
                            <td>{num(pred[index]?.[i], i)}</td>
                            <td>{num(mae[i], i)}</td>
                          </>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {!frame && !live.length && (
                <p>尚无可回放的记录。请先录制或导入示教文件。</p>
              )}
            </CardContent>
          </Card>
        </div>
      </main>
    </div>
  );
}
