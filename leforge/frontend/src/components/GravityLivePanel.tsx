import { useEffect, useRef, useState } from "react";
import { Loader2, Play, Scale, XCircle } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { NumberInput } from "@/components/ui/number-input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useApi } from "@/contexts/ApiContext";
import { useToast } from "@/hooks/use-toast";

interface GravityLiveStatus {
  active: boolean;
  port?: string;
  config_file?: string;
  error: string | null;
  gain_deg_per_nm: number;
  hz: number;
  observe_only?: boolean;
  observe_supported?: boolean;
  empirical_supported?: boolean;
  calibration_hash?: string;
  empirical_mode?: "off" | "trial" | "profile";
  empirical_in_range?: boolean | null;
  sample_stable?: boolean;
  backup_pending?: boolean;
  backup_device?: { port: string; config_file: string } | null;
  recovery?: string | null;
  p_values?: Record<string, {original: number; applied: number}>;
  joints: Record<
    string,
    { deg: number; model_deg?: number; torque_nm?: number; offset_deg?: number; requested_offset_deg?: number; offset_limited?: boolean; position_limited?: boolean }
  >;
}

export default function GravityLivePanel({ initialPort = "", initialConfig = "", onActiveChange }: { initialPort?: string; initialConfig?: string; onActiveChange?: (active: boolean) => void }) {
  const { baseUrl, fetchWithHeaders } = useApi();
  const { toast } = useToast();
  const [port, setPort] = useState(initialPort);
  const [gravityLive, setGravityLive] = useState<GravityLiveStatus>({
    active: false,
    error: null,
    gain_deg_per_nm: 3.0,
    hz: 0,
    joints: {},
  });
  const gravityJoints = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"] as const;
  const [jointSettings, setJointSettings] = useState<Record<string, {gain_deg_per_nm: number; zero_deg: number; direction: number; p_coefficient?: number}>>(() => Object.fromEntries(["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"].map(j => [j, {gain_deg_per_nm: 3, zero_deg: 0, direction: 1}])));
  const [gravityBusy, setGravityBusy] = useState(false);
  const [gravityObserve, setGravityObserve] = useState(false);
  const [empiricalMode, setEmpiricalMode] = useState<"off" | "trial" | "profile">("off");
  const [trialOffsets, setTrialOffsets] = useState({shoulder_lift: 0, elbow_flex: 0});
  const [samples, setSamples] = useState<Array<{positions: Record<string, number>; offsets: Record<string, number>}>>([]);
  const [sampleHash, setSampleHash] = useState("");
  const [directionStarts, setDirectionStarts] = useState<Record<string, number>>({});
  const [confirmedDirections, setConfirmedDirections] = useState<Record<string, number>>({});
  const [leaderConfigs, setLeaderConfigs] = useState<string[]>([]);
  const [gravityConfig, setGravityConfig] = useState<string>("");
  const gravityActiveRef = useRef(false);
  useEffect(() => {
    gravityActiveRef.current = gravityLive.active;
    onActiveChange?.(gravityLive.active);
  }, [gravityLive.active, onActiveChange]);

  useEffect(() => {
    let cancelled = false;
    const pull = () => {
      fetchWithHeaders(`${baseUrl}/gravity-live/status`)
        .then((r) => r.json())
        .then((d) => {
          if (!cancelled) {
            setGravityLive(d);
            if (d.active) {
              if (d.port) setPort(d.port);
              if (d.config_file) setGravityConfig(d.config_file);
            }
          }
        })
        .catch(() => {});
    };
    pull();
    const id = setInterval(pull, 500);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [baseUrl, fetchWithHeaders]);

  useEffect(() => {
    return () => {
      if (gravityActiveRef.current) {
        fetchWithHeaders(`${baseUrl}/gravity-live/stop`, { method: "POST" }).catch(
          (e) => console.error("Failed to stop gravity compensation on unmount:", e)
        );
      }
    };
  }, [baseUrl, fetchWithHeaders]);

  useEffect(() => {
    let cancelled = false;
    fetchWithHeaders(`${baseUrl}/get-configs`)
      .then((r) => r.json())
      .then((d) => {
        if (cancelled) return;
        const list: string[] = Array.isArray(d?.leader_configs) ? d.leader_configs : [];
        setLeaderConfigs(list);
        setGravityConfig((prev) => prev || list[0] || "");
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [baseUrl, fetchWithHeaders]);

  useEffect(() => { if (initialConfig) setGravityConfig(initialConfig); }, [initialConfig]);

  const gravitySettingsKey = gravityConfig && port
    ? `leforge:gravity:v1:${encodeURIComponent(gravityConfig.replace(/\.json$/, ""))}:${encodeURIComponent(port)}` : "";
  useEffect(() => {
    if (!gravitySettingsKey) return;
    setSamples([]); setSampleHash(""); setDirectionStarts({}); setConfirmedDirections({});
    const defaults = Object.fromEntries(["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"].map(j => [j, {gain_deg_per_nm: 3, zero_deg: 0, direction: 1}]));
    try {
      const raw = localStorage.getItem(gravitySettingsKey);
      setJointSettings(raw ? {...defaults, ...JSON.parse(raw)} : defaults);
    } catch { setJointSettings(defaults); }
  }, [gravitySettingsKey]);

  const handleToggleGravityLive = async () => {
    if (gravityBusy) return;
    setGravityBusy(true);
    try {
      if (gravityActiveRef.current) {
        const stopResponse = await fetchWithHeaders(`${baseUrl}/gravity-live/stop`, { method: "POST" });
        if (!stopResponse.ok) { const d = await stopResponse.json(); throw new Error(d.detail || "停止失败"); }
        toast({ title: "重力补偿", description: "已停止" });
      } else {
        const configFile = gravityConfig.replace(/\.json$/, "");
        const leaderPort =
          port;
        if (gravitySettingsKey) localStorage.setItem(gravitySettingsKey, JSON.stringify(jointSettings));
        const res = await fetchWithHeaders(`${baseUrl}/gravity-live/start`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            port: leaderPort,
            config_file: configFile,
            joint_settings: empiricalMode === "off" ? jointSettings : Object.fromEntries(Object.entries(jointSettings).map(([j, setting]) => [j, {...setting, p_coefficient: undefined}])),
            observe_only: gravityObserve,
            empirical_mode: gravityObserve ? "off" : empiricalMode,
            trial_offsets: trialOffsets,
          }),
        });
        const data = await res.json();
        if (!res.ok) {
          throw new Error(data?.detail || data?.message || "启动失败");
        }
        toast({ title: "重力补偿", description: data.message || "已启动" });
      }
    } catch (e) {
      toast({
        title: "重力补偿失败",
        description: e instanceof Error ? e.message : String(e),
        variant: "destructive",
      });
    } finally {
      setGravityBusy(false);
    }
  };



  return (
              <div className="bg-sky-100/70 p-5 sm:p-6 rounded-xl border border-sky-300 space-y-6">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div><h2 className="font-semibold text-xl text-slate-800 flex items-center gap-2"><Scale className="w-5 h-5 text-purple-700" />实时补偿与标定</h2><p className="mt-1 text-sm text-slate-500">连接主臂，观察关节并采集补偿数据。</p></div>
                  <span className={`rounded-full px-3 py-1 text-xs font-medium ${gravityLive.active ? "bg-emerald-100 text-emerald-700" : "bg-slate-200 text-slate-600"}`}>{gravityLive.active ? (gravityLive.observe_only ? "观察中" : "运行中") : "已停止"}</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div className="space-y-1"><Label htmlFor="gravity-port">主臂串口 Leader port</Label><Input id="gravity-port" value={port} onChange={e => setPort(e.target.value)} disabled={gravityLive.active} placeholder="例如 /dev/ttyACM0" /></div>
                <div className="space-y-1">
                  <Label className="text-sm font-medium text-slate-700">
                    标定 Config
                  </Label>
                  <Select
                    value={gravityConfig}
                    onValueChange={setGravityConfig}
                    disabled={gravityLive.active}
                  >
                    <SelectTrigger className="bg-sky-200 border-sky-300 text-slate-900 rounded-md">
                      <SelectValue placeholder="选择标定…" />
                    </SelectTrigger>
                    <SelectContent className="bg-sky-50 border-sky-300 text-slate-900">
                      {leaderConfigs.map((c) => (
                        <SelectItem key={c} value={c}>
                          {c.replace(/\.json$/, "")}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                </div>

                {gravityLive.backup_pending === undefined && <p className="text-sm text-red-700">后台版本过旧或状态尚未加载，不能确认舵机参数功能。请刷新页面或重启后台。</p>}
                {gravityLive.recovery && <p className="text-xs">{gravityLive.recovery}</p>}
                {Object.entries(gravityLive.p_values ?? {}).map(([joint, v]) => <p key={joint} className="text-xs">{joint} P：原值 {v.original} → 设置值 {v.applied}</p>)}
                {gravityLive.backup_pending && !gravityLive.active && <div className="text-sm text-red-700">存在待恢复备份：{gravityLive.backup_device?.port} / {gravityLive.backup_device?.config_file}。请确认连接的是原机械臂，托住机械臂后点击恢复。
                  <Button disabled={gravityBusy || gravityLive.active} onClick={async () => {
                    setGravityBusy(true);
                    try {
                      const res = await fetchWithHeaders(`${baseUrl}/gravity-live/start`, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({port: port, config_file:gravityConfig.replace(/\.json$/, ""), restore_only:true})});
                      const data = await res.json(); if (!res.ok) throw new Error(data.detail || "恢复失败");
                      toast({title:"正在恢复", description:"请查看恢复状态"});
                    } catch (e) { toast({title:"恢复失败", description:e instanceof Error ? e.message : String(e), variant:"destructive"}); } finally { setGravityBusy(false); }
                  }}>恢复原参数</Button></div>}
                <div className="space-y-3 rounded-lg border border-sky-300 bg-sky-50/50 p-4">
                <label className="flex gap-2 text-sm items-center text-slate-700"><input type="checkbox" checked={gravityObserve} disabled={gravityLive.active} onChange={e => setGravityObserve(e.target.checked)} />仅观察角度（舵机断力矩，需要托住机械臂）</label>
                {gravityObserve && !gravityLive.observe_supported && <p className="text-sm text-red-700">后台尚不支持观察模式，请先重启后台。</p>}
                <div className="flex flex-wrap items-center gap-3">
                  <Button
                    onClick={handleToggleGravityLive}
                    disabled={gravityBusy || (!gravityLive.active && (gravityLive.backup_pending !== false || (gravityObserve && !gravityLive.observe_supported) || (empiricalMode !== "off" && !gravityLive.empirical_supported)))}
                    className={`min-w-36 rounded-md ${
                      gravityLive.active
                        ? "bg-red-500 hover:bg-red-600 text-white"
                        : "bg-purple-600 hover:bg-purple-700 text-white"
                    }`}
                  >
                    {gravityBusy ? (
                      <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                    ) : (
                      <Play className="w-4 h-4 mr-2" />
                    )}
                    {gravityLive.active ? "停止 Stop" : "启动 Start"}
                  </Button>
                </div>

                {gravityLive.error && (
                  <Alert className="bg-red-100 border-red-300 text-red-700">
                    <XCircle className="h-4 w-4" />
                    <AlertDescription>{gravityLive.error}</AlertDescription>
                  </Alert>
                )}

                {gravityLive.active && (
                  <div className="space-y-1 rounded-lg border border-sky-300 bg-sky-50/60 p-3 text-sm text-slate-700 font-mono">
                    {Object.entries(gravityLive.joints).map(([joint, j]) => (
                      <div key={joint} className="flex flex-wrap justify-between gap-x-3 gap-y-1 py-1">
                        <span>{joint}</span>
                        <span>
                          舵机 {j.deg.toFixed(1)}° · 模型 {(j.model_deg ?? j.deg).toFixed(1)}°
                          {j.torque_nm !== undefined && <> · 重力矩 {j.torque_nm.toFixed(2)} N·m{!gravityLive.observe_only && <> · 偏置 {(j.offset_deg ?? 0).toFixed(2)}°（请求 {(j.requested_offset_deg ?? j.offset_deg ?? 0).toFixed(2)}°）{j.offset_limited ? " · 偏置限幅" : ""}{j.position_limited ? " · 位置限幅" : ""}</>}</>}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
                </div>

                <div className="border border-sky-300 bg-sky-50/50 rounded-lg p-4 space-y-3 text-sm text-slate-700">
                  <h3 className="font-semibold text-base text-slate-800">实机标定 <span className="text-sm font-normal text-slate-500">肩 / 肘</span></h3>
                  {!gravityLive.empirical_supported && <p className="text-red-700">后台尚不支持实机标定，请重启后台。</p>}
                  <p>先使用观察模式：分别记录起点，再仅抬高对应连杆并记录终点。此方向用于确认读数，曲线使用舵机角，不依赖 URDF 零位。</p>
                  {(["shoulder_lift", "elbow_flex"] as const).map(j => <div key={j} className="flex gap-2 items-center flex-wrap rounded-md border border-sky-200 px-3 py-2"><span className="min-w-32 font-mono text-xs">{j}</span>
                    <Button size="sm" disabled={!gravityLive.active || !gravityLive.observe_only || !gravityLive.joints[j]} onClick={() => setDirectionStarts(p => ({...p, [j]: gravityLive.joints[j].deg}))}>记录起点</Button>
                    <Button size="sm" disabled={!gravityLive.active || !gravityLive.observe_only || directionStarts[j] === undefined || !gravityLive.joints[j]} onClick={() => {const delta = gravityLive.joints[j].deg - directionStarts[j]; if (Math.abs(delta) < 10) {toast({title:"移动不足", description:"请仅抬高该关节至少 10°", variant:"destructive"}); return;} setConfirmedDirections(p => ({...p, [j]: Math.sign(delta)}));}}>抬高后确认</Button>
                    <span>{confirmedDirections[j] ? `抬高时读数${confirmedDirections[j] > 0 ? "增加" : "减少"}` : "未确认"}</span></div>)}
                  <p>试验模式：先停止观察并托住机械臂；只启用肩、肘的手动位置偏置（±2°）。每次调整须停止后重启。稳定托住 1 秒且偏置到位后记录样本；移动多个姿态时请保持腕角近似不变。</p>
                  <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 items-end">
                    <label className="space-y-1"><span className="block text-xs font-medium">补偿模式</span><select className="h-10 w-full rounded-md border border-sky-300 bg-sky-200 px-3 text-sm text-slate-900 disabled:opacity-50" disabled={gravityLive.active} value={empiricalMode} onChange={e => setEmpiricalMode(e.target.value as "off" | "trial" | "profile")}><option value="off">原模型</option><option value="trial">手动试验</option><option value="profile">已保存曲线</option></select></label>
                    {empiricalMode === "trial" && (["shoulder_lift", "elbow_flex"] as const).map(j => <label key={j} className="space-y-1"><span className="block text-xs font-mono">{j} 偏置 °</span><Input type="number" step="0.1" min="-2" max="2" disabled={gravityLive.active} value={trialOffsets[j]} onChange={e => setTrialOffsets(p => ({...p, [j]: Number(e.target.value)}))} /></label>)}
                  </div>
                  <div className="flex flex-wrap gap-2"><Button size="sm" disabled={!gravityLive.active || gravityLive.observe_only || gravityLive.empirical_mode !== "trial" || !gravityLive.calibration_hash || !gravityLive.sample_stable || !confirmedDirections.shoulder_lift || !confirmedDirections.elbow_flex} onClick={() => {
                    if (sampleHash && sampleHash !== gravityLive.calibration_hash) {toast({title:"标定已变化", description:"请清除旧样本", variant:"destructive"}); return;}
                    const names = ["shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"]; if (names.some(j => !gravityLive.joints[j] || gravityLive.joints[j].position_limited || gravityLive.joints[j].offset_limited || (["shoulder_lift", "elbow_flex"].includes(j) && Math.abs((gravityLive.joints[j].offset_deg ?? 0) - (gravityLive.joints[j].requested_offset_deg ?? 0)) > 0.1))) {toast({title:"不能采样", description:"数据缺失或关节限幅", variant:"destructive"}); return;}
                    setSampleHash(gravityLive.calibration_hash!); setSamples(p => [...p, {positions:Object.fromEntries(names.map(j => [j, gravityLive.joints[j].deg])), offsets:Object.fromEntries(["shoulder_lift", "elbow_flex"].map(j => [j, gravityLive.joints[j].offset_deg ?? 0]))}]);
                  }}>记录当前样本</Button>
                  <Button size="sm" disabled={gravityLive.active || samples.length < 6} onClick={async () => { try {const portValue = port; const res = await fetchWithHeaders(`${baseUrl}/gravity-live/fit`, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({port:portValue, config_file:gravityConfig.replace(/\.json$/, ""), calibration_hash:sampleHash, directions:confirmedDirections, samples})}); const data = await res.json(); if (!res.ok) throw new Error(data.detail || "拟合失败"); toast({title:"曲线已保存", description:`样本 ${data.sample_count}，误差 ${data.rmse_deg.map((n:number) => n.toFixed(2)).join(" / ")}°`});} catch(e) {toast({title:"拟合失败", description:e instanceof Error ? e.message : String(e), variant:"destructive"});}}}>拟合并保存</Button>
                  <Button size="sm" disabled={gravityLive.active} onClick={() => {setSamples([]); setSampleHash("");}}>清除样本</Button></div>
                  <p>已采样 {samples.length}；需要至少 6 个姿态、肩肘各跨 20°，且姿态覆盖二维范围。曲线仅在采样点附近使用，超出则偏置渐变为零。</p>
                  {gravityLive.empirical_mode === "profile" && gravityLive.active && <p>{gravityLive.empirical_in_range ? "曲线覆盖当前姿态" : "当前姿态超出曲线覆盖，偏置渐变为零"}</p>}
                </div>
                <details className="rounded-lg border border-sky-300 bg-sky-50/50 p-4">
                  <summary className="cursor-pointer text-sm font-semibold text-slate-800">高级设置 · 关节映射与舵机 P 系数</summary>
                  <div className="mt-4 space-y-4">
                <p className="text-xs text-slate-600">模型角 = 方向 ×（舵机角 − 零位）。设置在启动时生效；先托住机械臂并验证方向。</p>
                <div className="overflow-x-auto rounded-lg border border-sky-300">
                  <div className="min-w-[480px]">
                    <div className="grid grid-cols-[minmax(140px,1.5fr)_1fr_1fr_90px] gap-3 px-3 py-2 text-xs font-medium text-slate-500"><span>关节 Joint</span><span>增益 °/N·m</span><span>零位 °</span><span>方向</span></div>
                    {gravityJoints.map((joint) => (
                      <div key={joint} className="grid grid-cols-[minmax(140px,1.5fr)_1fr_1fr_90px] gap-3 items-center border-t border-sky-200 px-3 py-2 text-sm">
                        <span className="font-mono text-xs text-slate-700">{joint}</span>
                        {(["gain_deg_per_nm", "zero_deg"] as const).map((field) => (
                          <NumberInput key={field} aria-label={`${joint} ${field === "zero_deg" ? "零位" : "增益"}`} integer={false} value={jointSettings[joint][field]} disabled={gravityLive.active} onChange={(v) => { if (v !== undefined) setJointSettings(prev => ({...prev, [joint]: {...prev[joint], [field]: v}})); }} />
                        ))}
                        <select aria-label={`${joint} 方向`} className="h-10 w-full rounded-md border border-sky-300 bg-sky-200 px-2 text-sm text-slate-900 disabled:opacity-50" disabled={gravityLive.active} value={jointSettings[joint].direction} onChange={e => setJointSettings(prev => ({...prev, [joint]: {...prev[joint], direction: Number(e.target.value)}}))}><option value={1}>+1</option><option value={-1}>−1</option></select>
                      </div>
                    ))}
                  </div>
                </div>
                <p className="text-xs text-slate-600">可选：设置承重关节的舵机 P 系数（1–255）；留空保持原值。原值会备份，停止后恢复。先设置一个关节。</p>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">{(["shoulder_lift", "elbow_flex", "wrist_flex"] as const).map(joint => (
                  <label key={joint} className="space-y-1 text-xs text-slate-700"><span className="block font-mono">{joint} P</span>
                    <Input type="number" min={1} max={255} step={1} disabled={gravityLive.active} value={jointSettings[joint].p_coefficient ?? ""} placeholder="不修改" onChange={e => { const value = e.target.value; setJointSettings(prev => ({...prev, [joint]: {...prev[joint], p_coefficient: value === "" ? undefined : Number(value)}})); }} />
                  </label>
                ))}</div>
                  </div>
                </details>

              </div>

  );
}
