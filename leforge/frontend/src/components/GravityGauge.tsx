import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";

export interface Screening {
  verdict: string;
  passed?: boolean;
  windows?: {start:number; end:number; load:number; angle:number}[];
  changes?: number[];
}

export default function GravityGauge({report, joint, started, archive}: {
  report: Screening; joint: string; started: string; archive?: string;
}) {
  const [inputs, setInputs] = useState(["", "", "", ""]);
  const [distance, setDistance] = useState("");
  const [unit, setUnit] = useState("N");
  const windows = report.windows;
  if (!windows || windows.length !== 4) return null;
  const forces = inputs.map(x => Number(x) * (unit === "kgf" ? 9.80665 : 1));
  const valid = inputs.every((x,i) => x.trim() && Number.isFinite(forces[i]) && forces[i] >= 0)
    && Number(distance) > 0 && Number(distance) <= 100;
  const differences = [forces[0]-forces[1], forces[2]-forces[3]];
  const slopes = differences.map((v,i) => (windows[2*i+1].load-windows[2*i].load)/(v*Number(distance)/100));
  const consistent = valid && differences.every(v => v > 0) && slopes.every(Number.isFinite)
    && Math.abs(slopes[0]-slopes[1]) <= 0.25 * Math.max(...slopes.map(Math.abs));
  const passed = consistent && report.passed;
  function download() {
    const rows = windows!.map((w,i) => ({
      ...w, force_N: forces[i], support_Nm: forces[i]*Number(distance)/100,
    }));
    const data = {started, joint, archive, horizontal_cm:Number(distance), rows, passed: Boolean(passed),
      verdict:report.verdict, raw_change_per_Nm: differences.every(v => v > 0) ? slopes : null};
    const url = URL.createObjectURL(new Blob([JSON.stringify(data,null,2)], {type:"application/json"}));
    const a = document.createElement("a");
    a.href = url;
    a.download = "gravity-gauge-" + started.replace(/[^0-9]/g,"").slice(0,14) + ".json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url),1000);
  }
  return <div className="space-y-3 border-t pt-3">
    <h4 className="font-semibold">拉力计辅助标定 · {joint}</h4>
    <p>竖直向上拉，填写关节轴心到拉力线的水平距离。只录入所选时段内稳定的读数。若支架同时承重或读数不稳，请重新测量。</p>
    <div className="flex flex-wrap gap-3 items-center">
      <label>水平力臂（cm）<Input type="number" min="0" max="100" step="any" value={distance} onChange={e=>setDistance(e.target.value)} /></label>
      <label>表头单位 <select value={unit} onChange={e=>{setUnit(e.target.value);setInputs(["","","",""]);}}><option>N</option><option>kgf</option></select></label>
    </div>
    {windows.map((w,i)=><label key={i} className="flex flex-wrap gap-2 items-center">
      {w.start.toFixed(1)}–{w.end.toFixed(1)} 秒 · {i%2 ? "减托" : "托住"} · 负载 {w.load}
      <Input className="w-28" type="number" min="0" step="any" placeholder={unit} value={inputs[i]} onChange={e=>setInputs(inputs.map((v,k)=>k===i?e.target.value:v))}/>
    </label>)}
    {valid && <p>{passed ? "两轮初筛通过" : "待复测，请核对托力和姿态"} · 两次支撑力矩减少量 {differences.map(v=>(v*Number(distance)/100).toFixed(3)).join(" / ")} N·m</p>}
    <Button size="sm" disabled={!valid} onClick={download}>导出拉力计标定记录 JSON</Button>
    <p className="text-xs">下一次采集前请导出。结果用于验证负载响应，需人工核对后再用于补偿。</p>
  </div>;
}
