import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { ChevronsUpDown, Plus } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { listMS6MTRecords, type Meta } from "@/components/MS6MTFlow";

const captions = {
  dataset: "选择或新建数据集…",
  resume: "选择要续录的数据集…",
  deploy: "选择模型…",
  evaluation: "选择要评估的模型…",
};

type Kind = keyof typeof captions;

export default function MS6MTPicker({ robot, kind }: { robot: string; kind: Kind }) {
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);
  const [records, setRecords] = useState<Meta[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const model = kind === "deploy" || kind === "evaluation";

  React.useEffect(() => {
    if (!open) return;
    let active = true;
    setLoading(true);
    setError("");
    setRecords([]);
    listMS6MTRecords()
      .then(items => {
        if (active) setRecords(items.filter(item => model ? item.trained : !item.labeled));
      })
      .catch(e => { if (active) setError(e.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [open, model, kind, robot]);

  function go(page: "training" | "recording" | "inference", record?: Meta) {
    const query = new URLSearchParams({ ms6mt: robot });
    if (record) query.set("dataset", record.name);
    if ((kind === "resume" || kind === "dataset") && record) {
      query.set("resume", "1");
      query.set("task", record.task);
    } else if (page === "recording" && !record) {
      query.set("new", "1");
    }
    setOpen(false);
    navigate("/" + page + "?" + query);
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <Button variant="outline" role="combobox" aria-expanded={open}
          className="w-full justify-between bg-sky-50 border-sky-300 text-slate-900 hover:bg-sky-200">
          <span className="truncate">{captions[kind]}</span>
          <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
        </Button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-80 max-w-[90vw] p-2 bg-sky-50 border-sky-300 text-slate-900 text-sm">
        {kind === "dataset" && (
          <Button variant="ghost" className="w-full justify-start" onClick={() => go("recording")}>
            <Plus className="mr-2 h-4 w-4" />新建录制或导入示教
          </Button>
        )}
        {kind === "resume" && <p className="p-2">沿用原任务录制新片段，原记录保持不变。</p>}
        {model && <p className="p-2">{kind === "deploy"
          ? "MS6MT 真机部署尚未开放。选择本地模型仅进入离线验证。"
          : "选择已训练的模型，离线对比预测和示教动作。"}</p>}
        {loading ? <p className="p-2">正在读取本地记录…</p> : error ? (
          <p role="alert" className="p-2 text-red-600">{error}</p>
        ) : !records.length ? (
          <p className="p-2 text-slate-600">{model ? "暂无已训练的 MS6MT 模型" :
            kind === "resume" ? "暂无可续录的监测记录" : "暂无 MS6MT 记录"}</p>
        ) : (
          <div className="max-h-64 overflow-y-auto">
            {records.map(record => (
              <button key={record.name} className="block rounded-md w-full text-left p-2 hover:bg-sky-200 focus:bg-sky-200"
                onClick={() => go(model ? "inference" : "recording", record)}>
                <span className="block truncate">{record.task}</span>
                <span className="block break-all text-xs text-slate-600">{record.name} · {record.frames} 帧</span>
              </button>
            ))}
          </div>
        )}
        {model && <Button variant="ghost" className="w-full justify-start" onClick={() => go("training")}>打开离线训练</Button>}
      </PopoverContent>
    </Popover>
  );
}
