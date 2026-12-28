import GravityGauge from "./GravityGauge";
import { useEffect, useRef, useState } from "react";
import { ChevronDown, Loader2, Play, SlidersHorizontal, Square, XCircle } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { FollowHistory, FollowSummary, JointReadings } from "./GravityReports";
import { jointNames, type GravityLiveStatus } from "./gravityLive";
import { NumberInput } from "@/components/ui/number-input";
import "./GravityLivePanel.css";
import { useApi } from "@/contexts/ApiContext";
import { useToast } from "@/hooks/use-toast";

const tools = [
  { mode: "trial", label: "手动采样", help: "调整肩肘偏置，记录平衡姿态并拟合曲线" },
  { mode: "profile", label: "曲线补偿", help: "用已保存的曲线补偿，需先完成手动采样" },
  { mode: "passive", label: "被动采集", help: "所有关节须已断力矩，只读速度、电流和负载" },
  { mode: "pwm", label: "零 PWM 实验", help: "受支撑单轴零输出，仅比较拖动阻力" },
  { mode: "pulse", label: "PWM 短脉冲", help: "受支撑单轴验证正反响应，不是重力补偿" },
  { mode: "powered", label: "通电诊断", help: "支撑下单轴保持 20 秒，检查负载反馈重复性" },
] as const;

export default function GravityLivePanel({
  initialPort = "",
  initialConfig = "",
  onActiveChange,
}: {
  initialPort?: string;
  initialConfig?: string;
  onActiveChange?: (active: boolean) => void;
}) {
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
  const gravityJoints = Object.keys(jointNames);
  const [jointSettings, setJointSettings] = useState<
    Record<
      string,
      {
        gain_deg_per_nm: number;
        zero_deg: number;
        direction: number;
        p_coefficient?: number;
        i_coefficient?: number;
        d_coefficient?: number;
      }
    >
  >(() =>
    Object.fromEntries(
      ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"].map((j) => [
        j,
        { gain_deg_per_nm: 3, zero_deg: 0, direction: 1 },
      ]),
    ),
  );
  const [gravityBusy, setGravityBusy] = useState(false);
  const [statusAvailable, setStatusAvailable] = useState(false);
  const [mode, setMode] = useState<"model" | "observe" | (typeof tools)[number]["mode"]>("model");
  const currentTool = tools.find((tool) => tool.mode === mode);
  function selectMode(next: typeof mode) {
    setMode(next);
    setDiagnosticSupported(false);
    setPulseCutReady(false);
  }
  const diagnosticOnly = mode === "powered" || mode === "passive";
  const gravityObserve = mode === "observe" || diagnosticOnly;
  const empiricalMode = mode === "trial" || mode === "profile" ? mode : "off";
  const [poweredJoint, setPoweredJoint] = useState("all");
  const [followHz, setFollowHz] = useState(50);
  const [diagnosticJoint, setDiagnosticJoint] = useState("");
  const [diagnosticSupported, setDiagnosticSupported] = useState(false);
  const [pulseDirection, setPulseDirection] = useState("");
  const [pulseCutReady, setPulseCutReady] = useState(false);
  const modelFollow = mode === "model";
  const followRates = gravityLive.follow_rates_hz ?? [50];
  const rateUnavailable = modelFollow && !followRates.includes(followHz);
  const [trialOffsets, setTrialOffsets] = useState({ shoulder_lift: 0, elbow_flex: 0 });
  const [samples, setSamples] = useState<
    Array<{ positions: Record<string, number>; offsets: Record<string, number> }>
  >([]);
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
        .then((r) => {
          if (!r.ok) throw new Error();
          return r.json();
        })
        .then((d) => {
          if (!cancelled) {
            setStatusAvailable(true);
            setGravityLive(d);
            if (d.active) {
              if (d.port) setPort(d.port);
              setMode(
                d.pwm_zero_joint
                  ? d.pwm_pulse_direction ? "pulse" : "pwm"
                  : d.diagnostic_only
                    ? d.diagnostic_powered_joint
                      ? "powered"
                      : "passive"
                    : d.observe_only
                      ? "observe"
                      : d.empirical_mode === "trial" || d.empirical_mode === "profile"
                        ? d.empirical_mode
                        : "model",
              );
              if (d.diagnostic_powered_joint || d.pwm_zero_joint)
                setDiagnosticJoint(d.diagnostic_powered_joint || d.pwm_zero_joint);
              if (d.follow_hz && !d.observe_only && d.empirical_mode === "off") {
                setFollowHz(d.follow_hz);
                const runJoints = Object.keys(d.run_settings ?? {});
                setPoweredJoint(runJoints.length === 1 ? runJoints[0] : "all");
              }
              if (d.config_file) setGravityConfig(d.config_file);
            }
          }
        })
        .catch(() => {
          if (!cancelled) setStatusAvailable(false);
        });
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
        fetchWithHeaders(`${baseUrl}/gravity-live/stop`, { method: "POST" }).catch((e) =>
          console.error("Failed to stop gravity compensation on unmount:", e),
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

  useEffect(() => {
    if (initialConfig) setGravityConfig(initialConfig);
  }, [initialConfig]);

  const gravitySettingsKey =
    gravityConfig && port
      ? `leforge:gravity:v1:${encodeURIComponent(gravityConfig.replace(/\.json$/, ""))}:${encodeURIComponent(port)}`
      : "";
  useEffect(() => {
    setDiagnosticSupported(false);
    if (!gravitySettingsKey) return;
    setSamples([]);
    setSampleHash("");
    setDirectionStarts({});
    setConfirmedDirections({});
    const defaults = Object.fromEntries(
      ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"].map((j) => [
        j,
        { gain_deg_per_nm: 3, zero_deg: 0, direction: 1 },
      ]),
    );
    try {
      const raw = localStorage.getItem(gravitySettingsKey);
      setJointSettings(raw ? { ...defaults, ...JSON.parse(raw) } : defaults);
    } catch {
      setJointSettings(defaults);
    }
  }, [gravitySettingsKey]);

  const handleToggleGravityLive = async () => {
    if (gravityBusy) return;
    setGravityBusy(true);
    try {
      if (gravityActiveRef.current) {
        const stopResponse = await fetchWithHeaders(`${baseUrl}/gravity-live/stop`, { method: "POST" });
        if (!stopResponse.ok) {
          const d = await stopResponse.json();
          throw new Error(d.detail || "停止失败");
        }
        toast({ title: "重力补偿", description: "已停止" });
      } else {
        const configFile = gravityConfig.replace(/\.json$/, "");

        if (gravitySettingsKey) localStorage.setItem(gravitySettingsKey, JSON.stringify(jointSettings));
        const res = await fetchWithHeaders(`${baseUrl}/gravity-live/start`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            port,
            config_file: configFile,
            joint_settings:
              empiricalMode === "off"
                ? jointSettings
                : Object.fromEntries(
                    Object.entries(jointSettings).map(([j, setting]) => [
                      j,
                      { ...setting, p_coefficient: undefined, i_coefficient: undefined, d_coefficient: undefined },
                    ]),
                  ),
            pwm_zero_joint: mode === "pwm" || mode === "pulse" ? diagnosticJoint : null,
            pwm_zero_supported_arm: (mode === "pwm" || mode === "pulse") && diagnosticSupported,
            pwm_pulse_direction: mode === "pulse" ? pulseDirection : null,
            pwm_pulse_power_cut_ready: mode === "pulse" && pulseCutReady,
            observe_only: gravityObserve,
            diagnostic_only: gravityObserve && diagnosticOnly,
            diagnostic_powered_joint:
              gravityObserve && diagnosticOnly && mode === "powered" ? diagnosticJoint : null,
            empirical_mode: gravityObserve ? "off" : empiricalMode,
            trial_offsets: trialOffsets,
            follow_hz: modelFollow ? followHz : undefined,
            enabled_joints: modelFollow && poweredJoint !== "all" ? [poweredJoint] : undefined,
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

  const locked = gravityLive.active || gravityBusy;
  const loadedJoints = ["shoulder_lift", "elbow_flex", "wrist_flex"];
  const pidKeys = ["p_coefficient", "i_coefficient", "d_coefficient"] as const;
  const pidText = (pid: Record<string, number>) =>
    ["P", "I", "D"].map((k) => pid[k + "_Coefficient"] ?? "—").join(" / ");
  const currentRun =
    gravityLive.port === port &&
    gravityLive.config_file?.replace(/\.json$/, "") === gravityConfig.replace(/\.json$/, "");
  const display =
    currentRun &&
    gravityLive.empirical_mode === empiricalMode &&
    !!gravityLive.observe_only === gravityObserve &&
    !!gravityLive.diagnostic_only === diagnosticOnly
      ? gravityLive
      : {
          ...gravityLive,
          timing: null,
          run_timing: null,
          motion_summary: {},
          joints: {},
          follow_archive: null,
          follow_archive_error: null,
        };
  const selectedJoints = gravityLive.active
    ? Object.keys(gravityLive.run_settings ?? {})
    : poweredJoint === "all"
      ? loadedJoints
      : [poweredJoint];
  const noOffset =
    modelFollow &&
    selectedJoints.length > 0 &&
    selectedJoints.every(
      (j) =>
        (gravityLive.active
          ? gravityLive.run_settings?.[j]?.gain_deg_per_nm
          : jointSettings[j].gain_deg_per_nm) === 0,
    );
  const missingPidSupport =
    modelFollow &&
    !gravityLive.pid_supported &&
    selectedJoints.some((j) => pidKeys.some((k) => jointSettings[j]?.[k] !== undefined));
  const blocked =
    !statusAvailable ||
    !port.trim() ||
    !gravityConfig ||
    rateUnavailable ||
    missingPidSupport ||
    gravityLive.backup_pending !== false ||
    (modelFollow && poweredJoint !== "all" && !gravityLive.joint_selection_supported) ||
    (gravityObserve && !gravityLive.observe_supported) ||
    (diagnosticOnly && !gravityLive.diagnostic_supported) ||
    ((mode === "pwm" || mode === "pulse") && (!gravityLive.pwm_zero_supported || !diagnosticJoint || !diagnosticSupported)) ||
    (mode === "pulse" && (!gravityLive.pwm_pulse_supported || !pulseDirection || !pulseCutReady)) ||
    (mode === "powered" &&
      (!gravityLive.powered_diagnostic_supported || !diagnosticJoint || !diagnosticSupported)) ||
    (empiricalMode !== "off" && !gravityLive.empirical_supported);

  return (
    <div className="gc-panel">
      <section className="gc-box gc-toolbar">
        <div className="gc-controls">
          <label>
            主臂串口
            <Input
              value={port}
              disabled={locked}
              placeholder="/dev/ttyACM0"
              onChange={(e) => setPort(e.target.value)}
            />
          </label>
          <label>
            标定配置
            <select
              value={gravityConfig.replace(/\.json$/, "")}
              disabled={locked}
              onChange={(e) => setGravityConfig(e.target.value)}
            >
              {!gravityConfig && <option value="">请选择</option>}
              {[
                ...new Set([...leaderConfigs, gravityConfig].filter(Boolean).map((c) => c.replace(/\.json$/, ""))),
              ].map((c) => (
                <option key={c} value={c}>
                  {c}
                </option>
              ))}
            </select>
          </label>
          <div className="gc-mode">
            <span>操作</span>
            <div className="gc-switch" role="group" aria-label="操作">
              <button
                type="button"
                disabled={locked}
                aria-pressed={modelFollow}
                onClick={() => selectMode("model")}
              >
                位置跟随
              </button>
              <button
                type="button"
                disabled={locked}
                aria-pressed={mode === "observe"}
                onClick={() => selectMode("observe")}
              >
                仅看角度
              </button>
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <button type="button" disabled={locked} aria-pressed={!!currentTool}>
                    {currentTool?.label ?? "更多工具"}
                    <ChevronDown size={14} />
                  </button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end" className="max-w-[92vw] w-80 p-2">
                  {tools.map(({ mode: key, label, help }, i) => (
                    <div key={key}>
                      {i === 0 && (
                        <DropdownMenuLabel className="text-xs text-muted-foreground">实机标定</DropdownMenuLabel>
                      )}
                      {i === 2 && (
                        <>
                          <DropdownMenuSeparator />
                          <DropdownMenuLabel className="text-xs text-muted-foreground">反馈诊断</DropdownMenuLabel>
                        </>
                      )}
                      <DropdownMenuItem
                        disabled={locked}
                        onSelect={() => selectMode(key)}
                        className="flex-col items-start gap-1 py-2"
                      >
                        <strong>{label}</strong>
                        <span className="text-xs opacity-80">{help}</span>
                      </DropdownMenuItem>
                    </div>
                  ))}
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          </div>
          <div className="gc-action">
            <span role="status" className={gravityLive.active ? "gc-highlight" : ""}>
              {!statusAvailable ? "状态未知" : gravityLive.active ? "● 运行中" : "○ 已停止"}
            </span>
            <Button
              onClick={handleToggleGravityLive}
              variant={gravityLive.active ? "destructive" : "default"}
              disabled={gravityBusy || (!gravityLive.active && blocked)}
            >
              {gravityBusy ? <Loader2 className="animate-spin" /> : gravityLive.active ? <Square /> : <Play />}
              {gravityLive.active
                ? "停止"
                : mode === "observe"
                  ? "开始观察"
                  : mode === "passive"
                    ? "开始采集"
                    : "通电启动"}
            </Button>
          </div>
        </div>
        <p className="gc-warning">
          启停前托稳整个主臂，保持从臂断开。
          {modelFollow
            ? "仅选中关节通电。"
            : mode === "pwm" || mode === "pulse"
              ? "实验不能支撑重量，须随时能独立切断舵机电源。"
              : mode === "powered"
                ? "仅选中关节保持当前位置，须有机械支撑。"
                : mode === "passive"
                  ? "请先确认全部关节已断力矩。"
                  : gravityObserve
                    ? "启动时关闭力矩，只看角度，不提供支撑。"
                    : "肩、肘、腕通电，肩肘使用标定偏置。"}
        </p>
        {!statusAvailable && <p role="alert">正在连接后台，暂时无法确认主臂状态。</p>}
        {missingPidSupport && <p role="alert">当前后台不支持 PID 设置，请更新后台。</p>}
        {modelFollow &&
          (rateUnavailable || (poweredJoint !== "all" && !gravityLive.joint_selection_supported)) && (
            <p role="alert">后台不支持所选频率或单关节测试，请检查后台版本。</p>
          )}
        {gravityLive.backup_pending && !gravityLive.active && (
          <div className="text-sm text-red-700">
            存在待恢复备份：{gravityLive.backup_device?.port} / {gravityLive.backup_device?.config_file}
            。请确认连接的是原机械臂，托住机械臂后点击恢复。
            <Button
              disabled={gravityBusy || gravityLive.active}
              onClick={async () => {
                setGravityBusy(true);
                try {
                  const res = await fetchWithHeaders(`${baseUrl}/gravity-live/start`, {
                    method: "POST",
                    headers: { "Content-Type": "application/json" },
                    body: JSON.stringify({
                      port: port,
                      config_file: gravityConfig.replace(/\.json$/, ""),
                      restore_only: true,
                    }),
                  });
                  const data = await res.json();
                  if (!res.ok) throw new Error(data.detail || "恢复失败");
                  toast({ title: "正在恢复", description: "请查看恢复状态" });
                } catch (e) {
                  toast({
                    title: "恢复失败",
                    description: e instanceof Error ? e.message : String(e),
                    variant: "destructive",
                  });
                } finally {
                  setGravityBusy(false);
                }
              }}
            >
              恢复原参数
            </Button>
          </div>
        )}
        {gravityLive.active && gravityLive.diagnostic_only && gravityLive.diagnostics?.meta?.powered_joint && (
          <div className="rounded-lg border border-amber-400 p-3 text-base font-semibold" role="status">
            {gravityLive.diagnostics.count === 0
              ? "等待保持稳定，请充分托住"
              : ["充分托住", "缓慢减小托力", "恢复托力", "再次减小托力"][
                  Math.min(3, Math.floor(gravityLive.diagnostics.duration_s / 5))
                ]}
            <span className="ml-3 tabular-nums">{gravityLive.diagnostics.duration_s.toFixed(1)} / 20 秒</span>
            <p className="text-xs mt-1">始终保留防坠支撑，结束前接稳主臂。停止时断力矩。</p>
          </div>
        )}
        {gravityLive.error && (
          <Alert className="bg-red-100 border-red-300 text-red-700">
            <XCircle className="h-4 w-4" />
            <AlertDescription>{gravityLive.error}</AlertDescription>
          </Alert>
        )}
      </section>
      {currentRun && gravityLive.recovery && (
        <div className="gc-feedback">
          <strong>
            {!gravityLive.active && "上次运行 · "}
            {gravityLive.recovery}
          </strong>
          {Object.entries(gravityLive.pid_values ?? {}).map(([j, v]) => (
            <span key={j}>
              {jointNames[j]} PID 原值 {pidText(v.original)} → 试验值 {pidText(v.applied)}
            </span>
          ))}
          {!Object.keys(gravityLive.pid_values ?? {}).length &&
            Object.entries(gravityLive.p_values ?? {}).map(([j, v]) => (
              <span key={j}>
                {jointNames[j]} P 原值 {v.original} → 试验值 {v.applied}
              </span>
            ))}
        </div>
      )}

      {modelFollow && (
        <div className="gc-columns">
          <section className="gc-box">
            <h3>
              <SlidersHorizontal size={17} />
              跟随设置<small>{gravityLive.active ? "本次运行" : "下次启动生效"}</small>
            </h3>
            <div className="gc-pair">
              <label>
                通电关节
                <select
                  value={selectedJoints.length === 1 ? selectedJoints[0] : "all"}
                  disabled={locked}
                  onChange={(e) => setPoweredJoint(e.target.value)}
                >
                  <option value="all">肩、肘、腕</option>
                  {loadedJoints.map((j) => (
                    <option key={j} value={j}>
                      仅{jointNames[j]} · {j}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                跟随频率
                <select
                  value={gravityLive.active ? (gravityLive.follow_hz ?? 50) : followHz}
                  disabled={locked || followRates.length < 2}
                  onChange={(e) => setFollowHz(Number(e.target.value))}
                >
                  {followRates.map((hz) => (
                    <option key={hz} value={hz}>
                      {hz} Hz · {1000 / hz} ms
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <div className="gc-scroll">
              <table className="gc-settings">
                <thead>
                  <tr>
                    <th>关节</th>
                    <th>增益 °/N·m</th>
                    <th>P</th>
                    <th>I</th>
                    <th>D</th>
                  </tr>
                </thead>
                <tbody>
                  {selectedJoints.map((j) => (
                    <tr key={j}>
                      <td title={j}>{jointNames[j]}</td>
                      <td>
                        <Input
                          type="number"
                          step="any"
                          min={0}
                          max={20}
                          disabled={locked}
                          aria-label={j + " 增益"}
                          value={
                            gravityLive.active
                              ? (gravityLive.run_settings?.[j]?.gain_deg_per_nm ?? "")
                              : jointSettings[j].gain_deg_per_nm
                          }
                          onChange={(e) =>
                            setJointSettings((prev) => ({
                              ...prev,
                              [j]: { ...prev[j], gain_deg_per_nm: Number(e.target.value) },
                            }))
                          }
                        />
                      </td>
                      {pidKeys.map((k) => (
                        <td key={k}>
                          <Input
                            type="number"
                            min={k === "p_coefficient" ? 1 : 0}
                            max={255}
                            step={1}
                            aria-label={j + " " + k[0].toUpperCase()}
                            placeholder="原值"
                            disabled={locked}
                            value={
                              (gravityLive.active
                                ? gravityLive.pid_values?.[j]?.applied[k[0].toUpperCase() + "_Coefficient"]
                                : jointSettings[j][k]) ?? ""
                            }
                            onChange={(e) => {
                              const v = e.target.value;
                              setJointSettings((prev) => ({
                                ...prev,
                                [j]: { ...prev[j], [k]: v === "" ? undefined : Number(v) },
                              }));
                            }}
                          />
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="gc-note">
              {noOffset
                ? "增益为 0，舵机仍通电跟随，但不提供重力补偿。"
                : "按模型重力矩计算位置偏置，增益决定补偿量。"}{" "}
              PID 留空保留原值，停止后恢复并读回。
            </p>
          </section>
          <FollowSummary live={display} />
        </div>
      )}
      {(mode === "pwm" || mode === "pulse") && (
        <section className="gc-box space-y-3">
          <h3>
            {mode === "pulse" ? "原厂 PWM 短脉冲实验" : "原厂零 PWM 实验"}<small>{mode === "pulse" ? "单关节 · 单次 150 毫秒" : "单关节 · 最长 20 秒"}</small>
          </h3>
          <p>
            {mode === "pulse" ? "单次 1% 指令短脉冲，仅验证编码器响应方向；不提供持续重力补偿。方向 A、B 的物理方向尚未确认。软件计时不能保证主机死机或通信中断后自动停止，必须能独立切断舵机电源。" : "选择肩或肘。程序备份原参数，断力矩切换模式，写入并读回零输出后使能该轴。期间只读取，结束自动断力矩并恢复。零输出无法托住机械臂。"}
          </p>
          <label>
            实验关节{" "}
            <select
              value={diagnosticJoint}
              disabled={locked}
              onChange={(e) => {
                setDiagnosticJoint(e.target.value);
                setDiagnosticSupported(false);
              }}
            >
              <option value="">选择关节</option>
              <option value="shoulder_lift">肩 shoulder_lift</option>
              <option value="elbow_flex">肘 elbow_flex</option>
            </select>
          </label>
          {mode === "pulse" && <>
            <label>脉冲方向 <select value={pulseDirection} disabled={locked} onChange={(e) => setPulseDirection(e.target.value)}>
              <option value="">选择方向</option><option value="A">A</option><option value="B">B</option>
            </select></label>
            <label className="flex gap-2 items-center"><input type="checkbox" checked={pulseCutReady} disabled={locked} onChange={(e) => setPulseCutReady(e.target.checked)} />已确认能立即独立切断主臂舵机电源</label>
          </>}
          <label className="flex gap-2 items-center">
            <input
              type="checkbox"
              checked={diagnosticSupported}
              disabled={locked}
              onChange={(e) => setDiagnosticSupported(e.target.checked)}
            />
            已固定底座并持续托住整个主臂，急停和断电可立即操作
          </label>
          {gravityLive.active && gravityLive.pwm_zero_joint && (
            <p role="status">
              {mode === "pulse" ? "短脉冲实验" : `零输出实验 · 剩余 ${gravityLive.pwm_zero_remaining ?? "—"} 秒`} · 已记录{" "}
              {gravityLive.pwm_zero_sample_count ?? 0} 帧
            </p>
          )}
          {mode === "pulse" && currentRun && gravityLive.pwm_pulse_result && <p role="status">方向 {gravityLive.pwm_pulse_result.direction}：编码器变化 {gravityLive.pwm_pulse_result.delta_deg}°。微小变化可能处于编码器分辨率或手部支撑误差范围。</p>}
          {currentRun && gravityLive.pwm_zero_archive && (
            <p className="gc-note break-all">
              本次记录已保存 · {gravityLive.pwm_zero_sample_count ?? 0} 帧 · {gravityLive.pwm_zero_archive}
            </p>
          )}
          {currentRun && gravityLive.pwm_zero_archive_error && (
            <p role="alert">实验记录保存失败 · {gravityLive.pwm_zero_archive_error}</p>
          )}
          <p className="gc-note">
            记录角度及速度、电流、负载原始反馈。各项依次读取，不能直接换算为手部阻力或关节力矩。
          </p>
          {!gravityLive.pwm_zero_supported && <p role="alert">后台尚不支持此实验，请重启后台。</p>}
        </section>
      )}
      {diagnosticOnly && !gravityLive.diagnostic_supported && (
        <p className="text-sm text-red-700">后台尚不支持被动诊断，请重启后台。</p>
      )}
      {diagnosticOnly && (
        <div className="gc-box space-y-3">
          {mode === "powered" ? (
            <>
              <p className="text-amber-700">
                请用机械支撑托住主臂：仅选中关节通电保持当前角度，其余关节断力矩。每 5
                秒按提示切换托力，保持姿态。最多 20 秒，结束时关闭该关节力矩。
              </p>
              <label className="flex flex-wrap items-center gap-2">
                通电关节
                <select
                  className="h-9 rounded border border-sky-300 bg-sky-200 px-2 text-slate-900"
                  value={diagnosticJoint}
                  disabled={locked}
                  onChange={(e) => {
                    setDiagnosticJoint(e.target.value);
                    setDiagnosticSupported(false);
                  }}
                >
                  <option value="">选择关节</option>
                  <option value="shoulder_lift">肩 shoulder_lift</option>
                  <option value="elbow_flex">肘 elbow_flex</option>
                </select>
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={diagnosticSupported}
                  disabled={gravityLive.active}
                  onChange={(e) => setDiagnosticSupported(e.target.checked)}
                />
                已固定底座并用支撑托住整个机械臂
              </label>
              {!gravityLive.powered_diagnostic_supported && (
                <p className="text-red-700">后台尚不支持通电诊断，请重启后台。</p>
              )}
            </>
          ) : (
            <p className="text-xs text-slate-500">
              全舵机必须已断力矩，连接前先托住主臂；只读不发运动指令。断力矩电流不等于重力矩。最长 3 分钟。
            </p>
          )}
          <p className="text-xs text-slate-500">
            完成后自动保存到本机，亦可下载 CSV；开始新的诊断会替换页面中的上一组数据。
          </p>
        </div>
      )}
      {gravityObserve && !gravityLive.observe_supported && (
        <p className="text-sm text-red-700">后台尚不支持观察模式，请先重启后台。</p>
      )}
      <JointReadings live={display} />
      {modelFollow && <FollowHistory port={port} config={gravityConfig} live={display} />}
      {currentRun &&
        diagnosticOnly &&
        !!gravityLive.diagnostic_powered_joint === (mode === "powered") &&
        (gravityLive.diagnostic_only ||
          (gravityLive.diagnostics?.count ?? 0) > 0 ||
          gravityLive.diagnostics?.meta?.error) && (
          <div className="space-y-3 rounded-lg border border-sky-300 bg-sky-50/50 p-4 text-sm text-slate-700">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="font-semibold text-slate-800">
                {gravityLive.diagnostics?.meta?.mode === "powered_hold"
                  ? `通电保持诊断 · ${gravityLive.diagnostics?.meta?.powered_joint ?? ""}`
                  : "被动诊断数据"}
              </h3>
              <span>
                {gravityLive.diagnostics?.count ?? 0} 组 · {gravityLive.diagnostics?.duration_s ?? 0} 秒
              </span>
            </div>
            <p className="text-xs text-slate-500">
              各寄存器顺序读取，不是同时采样；速度、电流和负载为解码后的寄存器值，不是经过标定的物理力矩。
            </p>
            {gravityLive.diagnostics?.meta?.error && (
              <p className="text-red-700">{gravityLive.diagnostics.meta.error}</p>
            )}
            {gravityLive.diagnostics?.meta?.end_reason === "time_limit" && (
              <p>
                已到 {gravityLive.diagnostics?.meta?.mode === "powered_hold" ? "20 秒" : "3 分钟"}上限，采集结束。
              </p>
            )}
            {Object.entries(gravityLive.diagnostics?.joints ?? {}).map(([joint, fields]) => (
              <div key={joint} className="rounded-md border border-sky-200 px-3 py-2 text-xs">
                <span className="font-mono">{joint}</span> · 角度范围 {fields.position_deg?.min?.toFixed(1) ?? "—"}
                ° ～ {fields.position_deg?.max?.toFixed(1) ?? "—"}° · 电流读取成功{" "}
                {fields.Present_Current?.count ?? 0}/{gravityLive.diagnostics?.count ?? 0} · 负载读取成功{" "}
                {fields.Present_Load?.count ?? 0}/{gravityLive.diagnostics?.count ?? 0}
              </div>
            ))}
            {Object.entries(gravityLive.diagnostics?.joints ?? {}).map(([joint, fields]) => {
              if (gravityLive.diagnostics?.meta?.powered_joint !== joint) return null;
              const current = fields.Present_Current;
              const load = fields.Present_Load;
              if (!current?.count || !load?.count) return <p key={joint}>等待电流和负载反馈</p>;
              const flat = current.min === current.max && load.min === load.max;
              return (
                <div key={joint} className="space-y-1 rounded-md border border-sky-300 p-3">
                  <p>
                    通电轴反馈范围 · 电流 {current.min} ～ {current.max} · 负载 {load.min} ～ {load.max}（原始值）
                  </p>
                  <p>
                    {flat
                      ? "两项反馈均无变化，无法据此区分负载。"
                      : "请对比不同支撑条件下的重复读数，单次波动不足以估算重力矩。"}
                  </p>
                </div>
              );
            })}
            {gravityLive.diagnostics?.repeatability && (
              <div className="space-y-1">
                <b>重复性初筛 · {gravityLive.diagnostics.repeatability.verdict}</b>
                {gravityLive.diagnostics.repeatability.windows?.map((w, i) => (
                  <p key={i}>
                    {w.start ?? i * 5 + 3}–{w.end ?? i * 5 + 5} 秒 · {i % 2 ? "减托" : "托住"} · 负载中位数{" "}
                    {w.load} · 关节角 {w.angle}°
                  </p>
                ))}
                {gravityLive.diagnostics.repeatability.changes && (
                  <p>两次负载变化（原始值） {gravityLive.diagnostics.repeatability.changes.join(" / ")}</p>
                )}
              </div>
            )}
            {!gravityLive.active &&
              gravityLive.diagnostics?.repeatability &&
              gravityLive.diagnostics.meta.started_utc &&
              gravityLive.diagnostics.meta.powered_joint && (
                <GravityGauge
                  key={gravityLive.diagnostics.meta.started_utc}
                  started={gravityLive.diagnostics.meta.started_utc}
                  archive={gravityLive.diagnostics.meta.archive_path}
                  joint={gravityLive.diagnostics.meta.powered_joint}
                  report={gravityLive.diagnostics.repeatability}
                />
              )}
            {Object.entries(gravityLive.diagnostics?.meta?.field_errors ?? {}).some(([, count]) => count > 0) && (
              <p className="text-amber-700">部分寄存器读取失败，CSV 中对应字段为空；请检查连接和舵机支持情况。</p>
            )}
            <Button
              variant="outline"
              size="sm"
              disabled={gravityLive.active || !gravityLive.diagnostics?.count}
              onClick={async () => {
                try {
                  const response = await fetchWithHeaders(`${baseUrl}/gravity-live/diagnostics.csv`);
                  if (!response.ok) throw new Error("下载失败");
                  const blob = await response.blob();
                  const url = URL.createObjectURL(blob);
                  const link = document.createElement("a");
                  link.href = url;
                  link.download = "gravity-diagnostics.csv";
                  link.click();
                  setTimeout(() => URL.revokeObjectURL(url), 1000);
                } catch (e) {
                  toast({
                    title: "下载失败",
                    description: e instanceof Error ? e.message : String(e),
                    variant: "destructive",
                  });
                }
              }}
            >
              下载诊断 CSV
            </Button>
          </div>
        )}
      {!modelFollow && !diagnosticOnly && mode !== "pwm" && mode !== "pulse" && (
        <section className="gc-box space-y-3">
          {currentTool && (
            <h3>
              {currentTool.label}
              <small>肩 / 肘</small>
            </h3>
          )}
          {!gravityLive.empirical_supported && <p className="text-red-700">后台尚不支持实机标定，请重启后台。</p>}
          {mode === "observe" && (
            <details>
              <summary>可选 · 确认肩肘方向（仅手动采样需要）</summary>
              <p>开始观察后，逐轴记录起点，再单独抬高对应连杆至少 10° 并确认。</p>
              {(["shoulder_lift", "elbow_flex"] as const).map((j) => (
                <div
                  key={j}
                  className="flex gap-2 items-center flex-wrap rounded-md border border-sky-200 px-3 py-2"
                >
                  <span className="min-w-32 font-mono text-xs">{j}</span>
                  <Button
                    size="sm"
                    disabled={!gravityLive.active || !gravityLive.observe_only || !gravityLive.joints[j]}
                    onClick={() => setDirectionStarts((p) => ({ ...p, [j]: gravityLive.joints[j].deg }))}
                  >
                    记录起点
                  </Button>
                  <Button
                    size="sm"
                    disabled={
                      !gravityLive.active ||
                      !gravityLive.observe_only ||
                      directionStarts[j] === undefined ||
                      !gravityLive.joints[j]
                    }
                    onClick={() => {
                      const delta = gravityLive.joints[j].deg - directionStarts[j];
                      if (Math.abs(delta) < 10) {
                        toast({
                          title: "移动不足",
                          description: "请仅抬高该关节至少 10°",
                          variant: "destructive",
                        });
                        return;
                      }
                      setConfirmedDirections((p) => ({ ...p, [j]: Math.sign(delta) }));
                    }}
                  >
                    抬高后确认
                  </Button>
                  <span>
                    {confirmedDirections[j]
                      ? `抬高时读数${confirmedDirections[j] > 0 ? "增加" : "减少"}`
                      : "未确认"}
                  </span>
                </div>
              ))}
              <p className="gc-note">确认两个关节后停止，选择「更多工具 → 手动采样」。</p>
            </details>
          )}
          {mode === "trial" && (
            <>
              {(!confirmedDirections.shoulder_lift || !confirmedDirections.elbow_flex) && (
                <p className="gc-warning">记录样本前，请先在「仅看角度」中完成肩、肘方向确认。</p>
              )}
              <p>
                托稳主臂，分别调整肩、肘的偏置（±2°）。每次调整须停止后重启。稳定托住 1
                秒且偏置到位后记录样本；移动多个姿态时请保持腕角近似不变。
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 items-end">
                {empiricalMode === "trial" &&
                  (["shoulder_lift", "elbow_flex"] as const).map((j) => (
                    <label key={j} className="space-y-1">
                      <span className="block text-xs font-mono">{j} 偏置 °</span>
                      <Input
                        type="number"
                        step="0.1"
                        min="-2"
                        max="2"
                        disabled={gravityLive.active}
                        value={trialOffsets[j]}
                        onChange={(e) => setTrialOffsets((p) => ({ ...p, [j]: Number(e.target.value) }))}
                      />
                    </label>
                  ))}
              </div>
              <div className="flex flex-wrap gap-2">
                <Button
                  size="sm"
                  disabled={
                    !gravityLive.active ||
                    gravityLive.observe_only ||
                    gravityLive.empirical_mode !== "trial" ||
                    !gravityLive.calibration_hash ||
                    !gravityLive.sample_stable ||
                    !confirmedDirections.shoulder_lift ||
                    !confirmedDirections.elbow_flex
                  }
                  onClick={() => {
                    if (sampleHash && sampleHash !== gravityLive.calibration_hash) {
                      toast({ title: "标定已变化", description: "请清除旧样本", variant: "destructive" });
                      return;
                    }
                    const names = ["shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"];
                    if (
                      names.some(
                        (j) =>
                          !gravityLive.joints[j] ||
                          gravityLive.joints[j].position_limited ||
                          gravityLive.joints[j].offset_limited ||
                          (["shoulder_lift", "elbow_flex"].includes(j) &&
                            Math.abs(
                              (gravityLive.joints[j].offset_deg ?? 0) -
                                (gravityLive.joints[j].requested_offset_deg ?? 0),
                            ) > 0.1),
                      )
                    ) {
                      toast({ title: "不能采样", description: "数据缺失或关节限幅", variant: "destructive" });
                      return;
                    }
                    setSampleHash(gravityLive.calibration_hash!);
                    setSamples((p) => [
                      ...p,
                      {
                        positions: Object.fromEntries(names.map((j) => [j, gravityLive.joints[j].deg])),
                        offsets: Object.fromEntries(
                          ["shoulder_lift", "elbow_flex"].map((j) => [j, gravityLive.joints[j].offset_deg ?? 0]),
                        ),
                      },
                    ]);
                  }}
                >
                  记录当前样本
                </Button>
                <Button
                  size="sm"
                  disabled={gravityLive.active || samples.length < 6}
                  onClick={async () => {
                    try {
                      const portValue = port;
                      const res = await fetchWithHeaders(`${baseUrl}/gravity-live/fit`, {
                        method: "POST",
                        headers: { "Content-Type": "application/json" },
                        body: JSON.stringify({
                          port: portValue,
                          config_file: gravityConfig.replace(/\.json$/, ""),
                          calibration_hash: sampleHash,
                          directions: confirmedDirections,
                          samples,
                        }),
                      });
                      const data = await res.json();
                      if (!res.ok) throw new Error(data.detail || "拟合失败");
                      toast({
                        title: "曲线已保存",
                        description: `样本 ${data.sample_count}，误差 ${data.rmse_deg.map((n: number) => n.toFixed(2)).join(" / ")}°`,
                      });
                    } catch (e) {
                      toast({
                        title: "拟合失败",
                        description: e instanceof Error ? e.message : String(e),
                        variant: "destructive",
                      });
                    }
                  }}
                >
                  拟合并保存
                </Button>
                <Button
                  size="sm"
                  disabled={gravityLive.active}
                  onClick={() => {
                    setSamples([]);
                    setSampleHash("");
                  }}
                >
                  清除样本
                </Button>
              </div>
              <p>
                已采样 {samples.length}；需要至少 6 个姿态、肩肘各跨
                20°，且姿态覆盖二维范围。曲线仅在采样点附近使用，超出则偏置渐变为零。
              </p>
            </>
          )}
          {mode === "profile" && <p>使用当前主臂与标定配置保存的曲线。超出样本范围时偏置逐渐归零。</p>}
          {gravityLive.empirical_mode === "profile" && gravityLive.active && (
            <p>{gravityLive.empirical_in_range ? "曲线覆盖当前姿态" : "当前姿态超出曲线覆盖，偏置渐变为零"}</p>
          )}
        </section>
      )}
      {(modelFollow || mode === "observe") && (
        <details className="gc-box">
          <summary>{modelFollow ? "高级设置 · 零位、方向与实验预设" : "高级设置 · 模型零位与方向"}</summary>
          <div className="mt-4 space-y-4">
            <p className="text-xs text-slate-600">
              模型角 = 方向 ×（舵机角 − 零位）。设置在启动时生效；先托住机械臂并验证方向。
            </p>
            <div className="overflow-x-auto rounded-lg border border-sky-300">
              <div className="min-w-[480px]">
                <div className="grid grid-cols-[minmax(140px,1.5fr)_1fr_90px] gap-3 px-3 py-2 text-xs font-medium text-slate-500">
                  <span>关节 Joint</span>
                  <span>零位 °</span>
                  <span>方向</span>
                </div>
                {gravityJoints.map((joint) => (
                  <div
                    key={joint}
                    className="grid grid-cols-[minmax(140px,1.5fr)_1fr_90px] gap-3 items-center border-t border-sky-200 px-3 py-2 text-sm"
                  >
                    <span className="font-mono text-xs text-slate-700">{joint}</span>
                    {(["zero_deg"] as const).map((field) => (
                      <NumberInput
                        key={field}
                        aria-label={`${joint} ${field === "zero_deg" ? "零位" : "增益"}`}
                        integer={false}
                        value={
                          ((gravityLive.active && gravityLive.run_settings?.[joint]) || jointSettings[joint])[
                            field
                          ]
                        }
                        disabled={gravityLive.active}
                        onChange={(v) => {
                          if (v !== undefined)
                            setJointSettings((prev) => ({ ...prev, [joint]: { ...prev[joint], [field]: v } }));
                        }}
                      />
                    ))}
                    <select
                      aria-label={`${joint} 方向`}
                      className="h-10 w-full rounded-md border border-sky-300 bg-sky-200 px-2 text-sm text-slate-900 disabled:opacity-50"
                      disabled={gravityLive.active}
                      value={
                        ((gravityLive.active && gravityLive.run_settings?.[joint]) || jointSettings[joint])
                          .direction
                      }
                      onChange={(e) =>
                        setJointSettings((prev) => ({
                          ...prev,
                          [joint]: { ...prev[joint], direction: Number(e.target.value) },
                        }))
                      }
                    >
                      <option value={1}>+1</option>
                      <option value={-1}>−1</option>
                    </select>
                  </div>
                ))}
              </div>
            </div>
            <div className="space-y-3">
              {modelFollow && (
                <>
                  <p className="text-xs text-slate-600">
                    预设来自 Phospho 的 6V SO-100 示例，会改写肩、肘、腕三行的增益和 PID。请核实后再启动。
                  </p>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={gravityLive.active || !gravityLive.pid_supported}
                    onClick={() =>
                      setJointSettings((prev) => {
                        const next = { ...prev };
                        for (const m of ["shoulder_lift", "elbow_flex", "wrist_flex"])
                          next[m] = {
                            ...prev[m],
                            p_coefficient: m === "wrist_flex" ? 3 : 6,
                            i_coefficient: 0,
                            d_coefficient: 9,
                            gain_deg_per_nm: m === "wrist_flex" ? 5.73 : 11.46,
                          };
                        return next;
                      })
                    }
                  >
                    填入 Phospho 6V 实验预设
                  </Button>
                </>
              )}
            </div>
          </div>
        </details>
      )}
    </div>
  );
}
