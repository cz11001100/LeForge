import { ChevronRight, Film, ScanLine } from "lucide-react";
import { Button } from "@/components/ui/button";
import { categories, initialMark, statuses, type Episode, type Mark } from "@/lib/datasetQuality";

const short = (name: string) => name.replace("observation.images.", "");
const field = "rounded-md border border-sky-300 bg-white px-2 py-1.5 text-sm";

interface Props {
  row: Episode;
  disabled: boolean;
  scan: () => void;
  watch: (frame: number, camera?: string | null) => void;
  edit: (change: Partial<Mark>) => void;
}

export default function QualityDetails({ row, disabled, scan, watch, edit }: Props) {
  const { report, episode, length } = row;
  const mark = initialMark(row);
  const hasStateTime = report?.clocks.some((key) => /^(observation\.)?state[._]timestamp(_ns)?$/.test(key));
  const hasActionTime = report?.clocks.some((key) => /^action[._]timestamp(_ns)?$/.test(key));
  const valid = Number.isInteger(mark.start) && Number.isInteger(mark.stop) &&
    mark.start >= 0 && mark.start < mark.stop && mark.stop <= length;
  return (
    <div className="min-w-0 space-y-3 p-4 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <h4 className="mr-auto font-semibold">第 {episode} 集 · {length} 帧</h4>
        <Button size="sm" variant="outline" disabled={disabled} onClick={scan}>
          <ScanLine />{report ? "重新检查" : "检查本集"}
        </Button>
        <Button size="sm" disabled={length <= 0} onClick={() => watch(valid ? mark.start : 0)}>
          <Film />录像与关节曲线
        </Button>
      </div>
      {row.structure.map((detail) => <p key={detail} className="text-red-800">{detail}</p>)}
      {!report && <p className="text-slate-600">尚未检查本集内容。点击「检查本集」读取动作、状态和画面。</p>}
      {report && (
        <>
          {report.issues.length === 0 && !row.structure.length &&
            <p className="text-emerald-800">本集在已检项目中未发现异常。</p>}
          {(!hasStateTime || !hasActionTime) &&
            <p className="text-xs text-slate-600">本集缺少{!hasStateTime && !hasActionTime ? "关节状态和动作" : !hasStateTime ? "关节状态" : "动作"}的独立时间戳，无法验证两路采集时差。</p>}
          <div className="max-h-64 space-y-1 overflow-y-auto">
            {report.issues.map((item) => (
              <button key={item.kind + "/" + item.camera} type="button" disabled={!length}
                className="flex w-full items-start gap-2 rounded-md bg-amber-50 p-2 text-left text-amber-950 hover:bg-amber-100"
                onClick={() => watch(item.frame, item.camera)}>
                <span className="shrink-0 font-medium">{categories[item.group]}</span>
                <span className="min-w-0 flex-1 break-words">
                  {item.camera && short(item.camera) + " · "}{item.detail} · {item.count} 次
                </span>
                <span className="shrink-0 text-cyan-800">首处 {item.frame} 帧</span>
                <ChevronRight className="mt-0.5 h-4 w-4 shrink-0" />
              </button>
            ))}
          </div>
          <details className="rounded-lg bg-sky-50 p-2 text-xs text-slate-700">
            <summary className="cursor-pointer font-medium">检查范围、阈值与时间偏差 · {new Date(report.checked_at).toLocaleString()}</summary>
            <div className="mt-2 space-y-1 break-words">
              <p>画质间隔 {report.settings.image_stride} 帧 · 暗帧均值 ≤ {report.settings.black_mean} · 模糊方差 &lt; {report.settings.blur_variance}</p>
              <p>动作跳变 {report.settings.action_jump ?? "自动"} · 状态跳变 {report.settings.state_jump ?? "自动"} · 时间容差 {report.settings.tolerance_ms} ms</p>
              {Object.entries(report.cameras).map(([camera, stats]) => (
                <p key={camera}>{short(camera)} · 解码 {stats.decoded} 帧 · 画质抽检 {stats.sampled} 帧</p>
              ))}
              <p>可用时间轴 · {report.clocks.map(short).join("、")}</p>
              {report.offsets.map(({ left, right, max_ms }) => (
                <div key={left + "/" + right} className="flex justify-between gap-2">
                  <span>{short(left)} ↔ {short(right)}</span><span className="shrink-0">最大 {max_ms} ms</span>
                </div>
              ))}
            </div>
          </details>
        </>
      )}
      <fieldset disabled={disabled} className="space-y-3 border-t border-sky-200 pt-3">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-medium">复核标记</span>
          {(Object.keys(statuses) as Mark["status"][]).map((status) => (
            <Button key={status} size="sm" variant={mark.status === status ? "default" : "outline"}
              aria-pressed={mark.status === status} onClick={() => edit({ status })}>{statuses[status]}</Button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <label>首帧 <input className={field + " w-24"} type="number" min={0} max={length - 1}
            value={Number.isNaN(mark.start) ? "" : mark.start}
            onChange={(e) => edit({ start: e.target.valueAsNumber })} /></label>
          <label>末帧 <input className={field + " w-24"} type="number" min={0} max={length - 1}
            value={Number.isNaN(mark.stop) ? "" : mark.stop - 1}
            onChange={(e) => edit({ stop: e.target.valueAsNumber + 1 })} /></label>
          <button type="button" className="text-cyan-800 underline" onClick={() => edit({ start: 0, stop: length })}>恢复整集</button>
          {valid ? <span className="text-slate-600">含两端，共 {mark.stop - mark.start} 帧</span>
            : <span className="text-red-700">请检查起止帧（0 至 {length - 1}）</span>}
        </div>
        <input aria-label="复核备注" placeholder="添加复核备注（仅本机保存）" className={field + " w-full"}
          maxLength={500} value={mark.note} onChange={(e) => edit({ note: e.target.value })} />
      </fieldset>
    </div>
  );
}
