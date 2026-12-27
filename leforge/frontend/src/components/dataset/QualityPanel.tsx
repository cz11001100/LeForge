import { useEffect, useRef, useState } from "react";
import { ClipboardCheck, Loader2, RefreshCw, Save } from "lucide-react";
import { Button } from "@/components/ui/button";
import DatasetViewer from "@/components/datasets/DatasetViewer";
import { useApi } from "@/contexts/ApiContext";
import { apiRequest } from "@/lib/apiClient";
import {
  categories, groups, initialMark, matches, statuses,
  type Episode, type Mark, type Overview, type Report, type Settings, type Version,
} from "@/lib/datasetQuality";
import QualityDetails from "./QualityDetails";

const field = "h-9 min-w-0 rounded-md border border-sky-300 bg-white px-2 text-sm";
const defaults = {
  image_stride: ["画质间隔（帧）", "10"],
  tolerance_ms: ["同步容差（ms）", "15"],
  black_mean: ["暗帧均值上限", "8"],
  blur_variance: ["模糊方差下限", "10"],
  action_jump: ["动作跳变阈值", ""],
  state_jump: ["状态跳变阈值", ""],
};
type Saved = { generation: number; marks: Record<number, Mark> };
type Focus = { revision: string; episode: number; frame: number; camera?: string | null };
type Props = { repoId: string; active: boolean };

export default function QualityPanel({ repoId, active }: Props) {
  const { baseUrl, fetchWithHeaders } = useApi();
  const [data, setData] = useState<Overview>();
  const [reload, setReload] = useState(0);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [filter, setFilter] = useState("");
  const [status, setStatus] = useState("");
  const [search, setSearch] = useState("");
  const [current, setCurrent] = useState<number>();
  const [selected, setSelected] = useState<number[]>([]);
  const [edits, setEdits] = useState<Record<number, Mark>>({});
  const [focus, setFocus] = useState<Focus>();
  const [name, setName] = useState("");
  const [target, setTarget] = useState("");
  const [versionId, setVersionId] = useState<number>();
  const [scanning, setScanning] = useState(false);
  const stop = useRef(false);
  const settings = useRef<HTMLFormElement>(null);
  const [visited, setVisited] = useState(active);
  useEffect(() => { if (active) setVisited(true); }, [active]);
  useEffect(() => {
    if (!visited) return;
    const controller = new AbortController();
    setBusy("读取回合索引…");
    setError("");
    setMessage("");
    apiRequest<Overview>(baseUrl, fetchWithHeaders, "/dataset-quality?repo_id=" + encodeURIComponent(repoId),
      { signal: controller.signal, action: "读取本地质检记录" })
      .then((result) => {
        if (controller.signal.aborted) return;
        setData(result);
        setSelected([]);
        setEdits({});
        setVersionId(undefined);
      })
      .catch((e) => { if (!controller.signal.aborted) setError(String(e.message)); })
      .finally(() => { if (!controller.signal.aborted) setBusy(""); });
    return () => { controller.abort(); stop.current = true; };
  }, [baseUrl, fetchWithHeaders, repoId, visited, reload]);

  const rows = data?.episodes ?? [];
  const visible = rows.filter((row) => matches(row, filter, status, search));
  const activeRow = visible.find((row) => row.episode === current) ?? visible[0];
  const checked = visible.filter((row) => selected.includes(row.episode));
  const dirty = Object.keys(edits).length;
  const invalid = Object.entries(edits).filter(([ep, m]) =>
    !Number.isInteger(m.start) || !Number.isInteger(m.stop) || m.start < 0 || m.start >= m.stop ||
    m.stop > (rows.find((r) => r.episode === Number(ep))?.length ?? 0));
  const kept = rows.filter((r) => r.mark?.status === "keep");
  const version = data?.versions.find((v) => v.id === versionId) ?? data?.versions[0];
  const loaded = { repo_id: repoId, revision: data?.revision };

  function post<T>(route: string, body: object, action: string) {
    return apiRequest<T>(baseUrl, fetchWithHeaders, "/dataset-quality/" + route,
      { method: "POST", body: { ...loaded, ...body }, action });
  }
  async function run(action: string, operation: () => Promise<string>) {
    if (busy) return;
    setBusy(action);
    setError("");
    setMessage("");
    try { setMessage(await operation()); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    finally { setBusy(""); setScanning(false); }
  }

  function inspect(queue: Episode[]) {
    if (!settings.current || !queue.length) return;
    if (!settings.current.checkValidity()) {
      settings.current.querySelector("details")?.setAttribute("open", "");
      settings.current.reportValidity();
      return;
    }
    const values = new FormData(settings.current);
    const options = Object.fromEntries(Array.from(values, ([k, v]) => [k, v === "" ? null : Number(v)])) as Settings;
    stop.current = false;
    setScanning(true);
    void run("检查中", async () => {
      let done = 0;
      for (const row of queue) {
        if (stop.current) break;
        setBusy("检查第 " + row.episode + " 集 · " + (done + 1) + " / " + queue.length);
        const report = await post<Report>("scan", { episode: row.episode, settings: options }, "检查回合");
        setData((old) => old && ({ ...old, episodes: old.episodes.map((r) =>
          r.episode === row.episode ? { ...r, report } : r) }));
        done++;
      }
      return "已检查并保存 " + done + " 集" + (done < queue.length ? "，剩余回合未检查。" : "。");
    });
  }
  function change(list: Episode[], patch: Partial<Mark>) {
    setMessage("");
    setEdits((old) => {
      const next = { ...old };
      for (const row of list) next[row.episode] = { ...(old[row.episode] ?? initialMark(row)), ...patch };
      return next;
    });
  }
  function apply(saved: Saved) {
    setData((old) => old && ({ ...old, generation: saved.generation,
      episodes: old.episodes.map((row) => ({ ...row, mark: saved.marks[row.episode] ?? null })) }));
    setEdits({});
  }
  function save() {
    void run("保存复核", async () => {
      apply(await post<Saved>("review", { generation: data?.generation, episodes: edits }, "保存复核"));
      return "已保存 " + dirty + " 集复核记录。";
    });
  }
  function snapshot() {
    void run("保存版本", async () => {
      const versions = await post<Version[]>("versions", { generation: data?.generation, name }, "保存版本");
      setData((old) => old && ({ ...old, versions }));
      setName("");
      setVersionId(versions[0].id);
      return "已保存清洗方案，可恢复到草稿或生成独立数据集。";
    });
  }
  function restore(v: Version) {
    if (!window.confirm("将用「" + v.name + "」替换当前复核草稿。已保存的版本和源数据不变，继续吗？")) return;
    void run("恢复版本", async () => {
      apply(await post<Saved>("restore", { generation: data?.generation, version: v.id }, "恢复版本"));
      return "已恢复「" + v.name + "」的复核标记和裁剪范围。";
    });
  }
  function build(v: Version) {
    void run("生成本地数据集，正在重建索引、录像和统计…", async () => {
      const result = await post<{ repo_id: string; episodes: number; frames: number }>("build",
        { version: v.id, target: target.trim() }, "生成独立数据集");
      setTarget("");
      return "已生成 " + result.repo_id + " · " + result.episodes + " 集 · " + result.frames + " 帧。";
    });
  }

  return (
    <div className="rounded-xl border border-sky-300 bg-sky-50/90 text-sm text-slate-900">
      <div className="flex flex-wrap items-center gap-3 border-b border-sky-200 px-5 py-4">
        <ClipboardCheck className="h-5 w-5 text-cyan-800" />
        <h3 className="text-lg font-semibold">逐集质检与清洗</h3>
        {data && <span className="text-slate-600">
          已检 {rows.filter((r) => r.report).length} / {rows.length} 集 ·
          有提示 {rows.filter((r) => groups(r).length).length} 集 · 已保留 {kept.length} 集
        </span>}
        <Button className="ml-auto" variant="outline" size="sm" disabled={!!busy} onClick={() => {
          if (!dirty || window.confirm("刷新将放弃未保存的复核修改，继续吗？")) setReload((x) => x + 1);
        }}><RefreshCw />刷新</Button>
      </div>
      <div className="space-y-3 p-4">
        {(busy || message || error) && <div role="status" className={"flex flex-wrap items-center gap-2 break-all rounded-md p-2 " +
          (error ? "bg-red-100 text-red-800" : "bg-cyan-100 text-cyan-900")}>
          {busy && <Loader2 className="h-4 w-4 animate-spin" />}{busy || error || message}
          {scanning && <Button size="sm" variant="outline" onClick={() => { stop.current = true; }}>本集后停止</Button>}
        </div>}
        {data && <>
          {data.issues.map((issue, i) => <p key={i} className="text-red-800">{issue}</p>)}
          <p className="text-xs leading-5 text-slate-600">
            按集号逐集解码，默认每 10 帧和尾帧抽检画质。异常只提示复核，不自动排除回合。
            点击提示可定位到首次出现的帧。复核标记和裁剪范围需点击「保存复核」后生效。
          </p>
          <form ref={settings} onSubmit={(e) => e.preventDefault()}>
            <details>
              <summary className="cursor-pointer font-medium text-cyan-800">检查参数 · 跳变阈值使用原始单位，留空自动估算</summary>
              <fieldset disabled={!!busy} className="mt-2 grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-6">
                {Object.entries(defaults).map(([key, [label, value]]) => (
                  <label key={key} className="space-y-1 text-xs">{label}
                    <input className={field + " block w-full"} name={key} type="number" defaultValue={value}
                      required={!!value} placeholder="自动" step={key === "image_stride" ? 1 : "any"}
                      min={key === "image_stride" ? 1 : key.endsWith("_jump") || key === "tolerance_ms" ? 0.000001 : 0}
                      max={key === "black_mean" ? 255 : key === "image_stride" ? 10000 : key === "tolerance_ms" ? 1000 : undefined} />
                  </label>
                ))}
              </fieldset>
            </details>
          </form>
          <div className="flex flex-wrap items-center gap-2">
            <input className={field + " flex-1"} aria-label="搜索回合" placeholder="集号、异常、相机或备注" value={search}
              onChange={(e) => { setSearch(e.target.value); setSelected([]); }} />
            <select className={field} aria-label="质检筛选" value={filter} onChange={(e) => { setFilter(e.target.value); setSelected([]); }}>
              <option value="">全部回合</option><option value="unchecked">未检查</option>
              <option value="flagged">有提示</option><option value="clear">已检无提示</option>
              {Object.entries(categories).map(([k, v]) => <option key={k} value={k}>{v}异常</option>)}
            </select>
            <select className={field} aria-label="标记筛选" value={status} onChange={(e) => { setStatus(e.target.value); setSelected([]); }}>
              <option value="">全部标记</option>
              {Object.entries(statuses).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
            <Button size="sm" disabled={!checked.length || !!busy} onClick={() => inspect(checked)}>检查选中 ({checked.length})</Button>
            {(["keep", "exclude"] as const).map((s) => <Button key={s} size="sm" variant="outline" disabled={!checked.length || !!busy}
              onClick={() => change(checked, { status: s })}>批量{statuses[s]}</Button>)}
          </div>
          <div className="grid overflow-hidden rounded-lg border border-sky-200 bg-white lg:grid-cols-[minmax(260px,30%)_1fr]">
            <div className="border-b border-sky-200 lg:border-b-0 lg:border-r">
              <label className="flex items-center gap-2 bg-sky-100 px-3 py-2">
                <input type="checkbox" checked={!!visible.length && checked.length === visible.length}
                  onChange={(e) => setSelected(e.target.checked ? visible.map((r) => r.episode) : [])} />
                全选筛选结果 · {visible.length} 集
              </label>
              <div className="max-h-60 overflow-y-auto lg:max-h-[500px]">
                {visible.map((row) => {
                  const ep = row.episode;
                  const tags = groups(row);
                  return <div key={ep} className={"flex items-center gap-2 border-b border-sky-100 px-3 " +
                    (ep === activeRow?.episode ? "bg-cyan-100" : "hover:bg-sky-50")}>
                    <input type="checkbox" aria-label={"勾选第 " + ep + " 集"} checked={selected.includes(ep)}
                      onChange={(e) => setSelected(e.target.checked ? [...selected, ep] : selected.filter((x) => x !== ep))} />
                    <button className="min-w-0 flex-1 py-2 text-left" onClick={() => setCurrent(ep)}>
                      <span className="flex justify-between font-medium">
                        第 {ep} 集 · {row.length} 帧
                        <span>{edits[ep] && "*"}{statuses[(edits[ep] ?? initialMark(row)).status]}</span>
                      </span>
                      <span className={"text-xs " + (tags.length ? "text-amber-800" : "text-slate-500")}>
                        {tags.length ? tags.map((tag) => categories[tag]).join(" · ") : row.report ? "已检无提示" : "未检查"}
                      </span>
                    </button>
                  </div>;
                })}
              </div>
            </div>
            {activeRow ? <QualityDetails row={{ ...activeRow, mark: edits[activeRow.episode] ?? activeRow.mark }}
              disabled={!!busy} scan={() => inspect([activeRow])} edit={(patch) => change([activeRow], patch)}
              watch={(frame, camera) => setFocus({ revision: data.revision, episode: activeRow.episode, camera,
                frame: Math.min(Math.max(0, frame), Math.max(0, activeRow.length - 1)) })} />
              : <p className="p-5 text-slate-600">没有符合条件的回合。</p>}
          </div>
          <div className="flex flex-wrap items-center justify-end gap-2">
            {invalid.length > 0 && <span className="text-red-700">请修正第 {invalid[0][0]} 集的裁剪范围。</span>}
            {dirty > 0 && <Button size="sm" variant="outline" disabled={!!busy} onClick={() => setEdits({})}>放弃未保存修改</Button>}
            <Button size="sm" disabled={!!busy || !dirty || !!invalid.length} onClick={save}><Save />保存复核 ({dirty})</Button>
          </div>
          <div className="space-y-3 border-t border-sky-200 pt-4">
            <h4 className="font-semibold">清洗版本</h4>
            <p className="text-xs leading-5 text-slate-600">
              新版本只收录已保存为「保留」的片段，当前共 {kept.length} 集、{kept.reduce((n, r) => n + initialMark(r).stop - initialMark(r).start, 0)} 帧。
              待复核和排除的回合仍留在原数据集。保存版本只记录方案，不复制文件。
            </p>
            <div className="flex flex-wrap gap-2">
              <input className={field + " flex-1"} aria-label="版本名称" placeholder="版本名称" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
              <Button size="sm" onClick={snapshot} disabled={!kept.length || !!dirty || !name.trim() || !!busy}>保存新版本</Button>
            </div>
            {version && <>
              <div className="flex flex-wrap gap-2">
                <select aria-label="清洗版本" className={field + " flex-1"} value={version.id} onChange={(e) => setVersionId(Number(e.target.value))}>
                  {data.versions.map((v) => <option key={v.id} value={v.id}>
                    #{v.id} · {v.name} · {v.episodes} 集 / {v.frames} 帧 · {new Date(v.created).toLocaleString()}{!v.compatible && " · 源数据已变化"}
                  </option>)}
                </select>
                <Button size="sm" variant="outline" disabled={!!busy || !!dirty || !version.compatible} onClick={() => restore(version)}>恢复到草稿</Button>
              </div>
              <p className="text-xs text-slate-600">按所选版本重新编码 RGB 录像并重算统计，仅写入新的本地目录。大数据集请先评估计算和存储开销。</p>
              <div className="flex flex-wrap gap-2">
                <input aria-label="新数据集 ID" className={field + " flex-1"} placeholder="local/demo-clean" value={target} onChange={(e) => setTarget(e.target.value)} />
                <Button size="sm" disabled={!!busy || !target.trim() || !version.compatible} onClick={() => build(version)}>生成独立数据集</Button>
              </div>
            </>}
          </div>
        </>}
      </div>
      {focus && <DatasetViewer open repoId={repoId} review={focus} onOpenChange={(v) => { if (!v) setFocus(undefined); }}
        onBoundary={busy ? undefined : (key, value) => change(rows.filter((row) => row.episode === focus.episode), { [key]: value })} />}
    </div>
  );
}
