import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ChevronDown,
  Gamepad2,
  Loader2,
  Play,
  RefreshCw,
  RotateCcw,
  SlidersHorizontal,
  Square,
} from "lucide-react";
import { useApi } from "@/contexts/ApiContext";
import { useRobots } from "@/hooks/useRobots";
import { useJointTelemetry } from "@/hooks/useJointTelemetry";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { NumberInput } from "@/components/ui/number-input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import {
  SIM_CONTROL_MODES,
  SimControlMode,
  TELEOP_MODE_LABELS,
} from "@/lib/teleopMode";
import {
  DEFAULT_HOME,
  DEFAULT_JOINT_LIMITS,
  JOINT_META,
  JointControlInfo,
  JointName,
  SO101_JOINT_NAMES,
} from "@/lib/simJoints";

export interface LeaderParams {
  leader_port: string;
  leader_config: string;
}

interface SimControlPanelProps {
  mode: SimControlMode;
  /** null while the initial status request is in flight. */
  active: boolean | null;
  switching: boolean;
  onModeChange: (mode: SimControlMode) => Promise<boolean>;
  onConnectLeader: (params: LeaderParams) => Promise<boolean>;
  onStart: (mode: SimControlMode, leader?: LeaderParams) => Promise<boolean>;
  onStop: () => Promise<void>;
  /** Bumped after a scene reset so the sliders follow the new arm pose. */
  followTelemetryTick?: number;
}

const LEADER_PORT_KEY = "leforge.simLeaderPort";
const LEADER_CONFIG_KEY = "leforge.simLeaderConfig";

const isSerialPort = (port: string): boolean =>
  /^COM\d+$/.test(port) ||
  /^\/dev\/tty\.(usb|serial)/.test(port) ||
  /^\/dev\/tty(ACM|USB)\d+$/.test(port);

const readStored = (key: string): string => {
  try {
    return localStorage.getItem(key) || "";
  } catch {
    return "";
  }
};

const writeStored = (key: string, value: string): void => {
  try {
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch {
    // Storage may be unavailable; the in-memory choice still applies.
  }
};

const SimControlPanel: React.FC<SimControlPanelProps> = ({
  mode,
  active,
  switching,
  onModeChange,
  onConnectLeader,
  onStart,
  onStop,
  followTelemetryTick = 0,
}) => {
  const { baseUrl, fetchWithHeaders } = useApi();
  const { selectedRecord } = useRobots();
  const { motors, connected, hz } = useJointTelemetry(true);

  const [limits, setLimits] = useState<Record<JointName, [number, number]>>(
    () => ({ ...DEFAULT_JOINT_LIMITS }),
  );
  const [home, setHome] = useState<Record<JointName, number>>(() => ({ ...DEFAULT_HOME }));
  const [jointsOpen, setJointsOpen] = useState(true);

  const [values, setValues] = useState<Record<JointName, number>>(() => ({ ...DEFAULT_HOME }));
  const valuesRef = useRef(values);
  valuesRef.current = values;
  const draggingRef = useRef<JointName | null>(null);
  const pendingRef = useRef<Record<string, number> | null>(null);
  const sendingRef = useRef(false);
  const resyncRef = useRef(true);
  const mountedRef = useRef(true);
  const [sendError, setSendError] = useState<string | null>(null);

  const [availablePorts, setAvailablePorts] = useState<string[]>([]);
  const [leaderConfigs, setLeaderConfigs] = useState<string[]>([]);
  const [leaderPort, setLeaderPort] = useState(
    () => readStored(LEADER_PORT_KEY) || selectedRecord?.leader_port || "",
  );
  const [leaderConfig, setLeaderConfig] = useState(
    () => readStored(LEADER_CONFIG_KEY) || selectedRecord?.leader_config || "",
  );
  const [leaderHint, setLeaderHint] = useState<string | null>(null);
  const [refreshingPorts, setRefreshingPorts] = useState(false);

  const leaderConnected = active === true && mode === "leader";
  const canDrag = active === true && mode === "joint_sliders" && !switching;

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  useEffect(() => {
    const endDrag = () => {
      draggingRef.current = null;
    };
    window.addEventListener("pointerup", endDrag);
    window.addEventListener("pointercancel", endDrag);
    window.addEventListener("blur", endDrag);
    return () => {
      window.removeEventListener("pointerup", endDrag);
      window.removeEventListener("pointercancel", endDrag);
      window.removeEventListener("blur", endDrag);
    };
  }, []);

  // Slider bounds and home pose come from the backend scene layout.
  useEffect(() => {
    let cancelled = false;
    fetchWithHeaders(`${baseUrl}/joint-control/info`)
      .then((res) => res.json())
      .then((data: JointControlInfo) => {
        if (cancelled || !Array.isArray(data?.joints)) return;
        setLimits((prev) => {
          const next = { ...prev };
          for (const joint of data.joints) {
            if (joint.name in next) {
              next[joint.name] = [joint.min, joint.max];
            }
          }
          return next;
        });
        if (data.home) {
          setHome((prev) => {
            const next = { ...prev };
            for (const name of SO101_JOINT_NAMES) {
              const value = data.home?.[name];
              if (typeof value === "number" && Number.isFinite(value)) next[name] = value;
            }
            return next;
          });
        }
      })
      .catch(() => {
        /* fall back to the bundled layout defaults */
      });
    return () => {
      cancelled = true;
    };
  }, [baseUrl, fetchWithHeaders, active]);

  const refreshPorts = useCallback(async () => {
    setRefreshingPorts(true);
    try {
      const res = await fetchWithHeaders(`${baseUrl}/available-ports`);
      const data = await res.json();
      const raw: string[] = Array.isArray(data?.ports) ? data.ports : [];
      const ports = raw.filter((port) => typeof port === "string" && isSerialPort(port));
      setAvailablePorts(ports);
      if (ports.length === 1) {
        setLeaderPort((prev) => {
          if (prev) return prev;
          writeStored(LEADER_PORT_KEY, ports[0]);
          return ports[0];
        });
      }
    } catch {
      /* keep the previously detected ports */
    } finally {
      setRefreshingPorts(false);
    }
  }, [baseUrl, fetchWithHeaders]);

  useEffect(() => {
    void refreshPorts();
    fetchWithHeaders(`${baseUrl}/get-configs`)
      .then((res) => res.json())
      .then((data) => {
        const list: string[] = Array.isArray(data?.leader_configs) ? data.leader_configs : [];
        const configs = list.filter((name) => typeof name === "string");
        setLeaderConfigs(configs);
        if (configs.length === 1) {
          setLeaderConfig((prev) => {
            if (prev) return prev;
            writeStored(LEADER_CONFIG_KEY, configs[0]);
            return configs[0];
          });
        }
      })
      .catch(() => {
        /* leader config select stays empty */
      });
  }, [baseUrl, fetchWithHeaders, refreshPorts]);

  useEffect(() => {
    if (selectedRecord?.leader_port && !leaderPort) setLeaderPort(selectedRecord.leader_port);
  }, [selectedRecord?.leader_port, leaderPort]);
  useEffect(() => {
    if (selectedRecord?.leader_config && !leaderConfig) setLeaderConfig(selectedRecord.leader_config);
  }, [selectedRecord?.leader_config, leaderConfig]);

  useEffect(() => {
    resyncRef.current = true;
    draggingRef.current = null;
    pendingRef.current = null;
  }, [mode, active, followTelemetryTick]);

  // Follow the live joint broadcast: read-only modes mirror the measured pose,
  // while slider mode keeps the user's target until a reset/external jump.
  useEffect(() => {
    if (Object.keys(motors).length === 0) return;
    const sliderActive = active === true && mode === "joint_sliders";
    setValues((prev) => {
      const next = { ...prev };
      let changed = false;
      if (resyncRef.current) {
        for (const name of SO101_JOINT_NAMES) {
          const measured = motors[name];
          if (typeof measured === "number" && Number.isFinite(measured)) {
            next[name] = measured;
            changed = true;
          }
        }
        resyncRef.current = false;
        return changed ? next : prev;
      }
      for (const name of SO101_JOINT_NAMES) {
        if (draggingRef.current === name) continue;
        const measured = motors[name];
        if (typeof measured !== "number" || !Number.isFinite(measured)) continue;
        if (!sliderActive) {
          if (Math.abs(prev[name] - measured) > 0.05) {
            next[name] = measured;
            changed = true;
          }
        } else if (!sendingRef.current && Math.abs(prev[name] - measured) > 25) {
          next[name] = measured;
          changed = true;
        }
      }
      return changed ? next : prev;
    });
  }, [motors, active, mode]);

  const sendTargets = useCallback(
    (patch: Partial<Record<JointName, number>>) => {
      const payload: Record<string, number> = {};
      for (const name of SO101_JOINT_NAMES) {
        const value = name in patch ? patch[name] : valuesRef.current[name];
        if (typeof value === "number" && Number.isFinite(value)) payload[name] = value;
      }
      pendingRef.current = payload;
      if (sendingRef.current) return;
      sendingRef.current = true;
      void (async () => {
        try {
          while (pendingRef.current) {
            const body = pendingRef.current;
            pendingRef.current = null;
            const res = await fetchWithHeaders(`${baseUrl}/joint-control/targets`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ joints: body }),
            });
            const data = await res.json().catch(() => ({}));
            if (!res.ok || !data?.success) {
              if (mountedRef.current) {
                setSendError(data?.message || "Failed to send joint target");
              }
              break;
            }
            if (mountedRef.current) setSendError(null);
            await new Promise((resolve) => window.setTimeout(resolve, 33));
          }
        } catch (error) {
          if (mountedRef.current) {
            setSendError(error instanceof Error ? error.message : String(error));
          }
        } finally {
          sendingRef.current = false;
        }
      })();
    },
    [baseUrl, fetchWithHeaders],
  );

  const handleJointChange = useCallback(
    (name: JointName, raw: number) => {
      if (!Number.isFinite(raw)) return;
      const [low, high] = limits[name];
      const value = Math.max(low, Math.min(high, raw));
      const next = { ...valuesRef.current, [name]: value };
      valuesRef.current = next;
      setValues(next);
      sendTargets({ [name]: value });
    },
    [limits, sendTargets],
  );

  const applyHome = () => {
    const next = { ...valuesRef.current };
    for (const name of SO101_JOINT_NAMES) next[name] = home[name];
    valuesRef.current = next;
    setValues(next);
    sendTargets(next);
  };

  const handleModeSelect = async (value: string) => {
    const next = value as SimControlMode;
    if (next === mode || switching) return;
    if (next === "leader") {
      if (!leaderPort || !leaderConfig) {
        setLeaderHint("请先在下方选择主臂端口和标定文件，再点击「接入主臂」。");
        return;
      }
      setLeaderHint(null);
      const ok = await onConnectLeader({ leader_port: leaderPort, leader_config: leaderConfig });
      if (!ok) setLeaderHint("接入主臂失败，请检查主臂连接、端口与标定。");
      (document.activeElement as HTMLElement | null)?.blur();
      return;
    }
    setLeaderHint(null);
    await onModeChange(next);
    (document.activeElement as HTMLElement | null)?.blur();
  };

  const handleConnectClick = async () => {
    if (!leaderPort || !leaderConfig) {
      setLeaderHint("请先选择主臂串口和标定文件。");
      return;
    }
    setLeaderHint(null);
    const ok = await onConnectLeader({ leader_port: leaderPort, leader_config: leaderConfig });
    if (!ok) setLeaderHint("接入主臂失败，请检查主臂连接、端口与标定。");
  };

  const handleStartClick = async () => {
    if (mode === "leader" && (!leaderPort || !leaderConfig)) {
      setLeaderHint("主臂模式需要先选择串口和标定文件。");
      return;
    }
    setLeaderHint(null);
    await onStart(
      mode,
      mode === "leader" ? { leader_port: leaderPort, leader_config: leaderConfig } : undefined,
    );
  };

  const portOptions = useMemo(() => {
    const options = new Set<string>();
    for (const port of availablePorts) options.add(port);
    if (leaderPort) options.add(leaderPort);
    if (selectedRecord?.leader_port) options.add(selectedRecord.leader_port);
    return Array.from(options).sort();
  }, [availablePorts, leaderPort, selectedRecord?.leader_port]);

  const configOptions = useMemo(() => {
    const options = new Set<string>();
    for (const config of leaderConfigs) options.add(config);
    if (leaderConfig) options.add(leaderConfig);
    if (selectedRecord?.leader_config) options.add(selectedRecord.leader_config);
    return Array.from(options);
  }, [leaderConfigs, leaderConfig, selectedRecord?.leader_config]);

  const stateLabel = active === null ? "…" : active ? "ENABLED" : "IDLE";
  const stateDetail =
    active === null
      ? "checking session"
      : active
        ? mode === "joint_sliders"
          ? "sending joint targets"
          : mode === "leader"
            ? "following leader arm"
            : mode === "sim_expert"
              ? "scripted grasp"
              : "keyboard input"
        : "session stopped";

  return (
    <div className="bg-sky-100 rounded-lg border border-sky-300 p-4 flex flex-col gap-3 shrink-0">
      <div className="flex items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 text-lg font-medium text-slate-800">
          <SlidersHorizontal className="h-4 w-4 text-sky-700" />
          关节控制 Joint control
        </h2>
        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[11px] font-medium ${
            active
              ? "border-emerald-300 bg-emerald-50 text-emerald-700"
              : "border-sky-300 bg-sky-50 text-slate-500"
          }`}
        >
          <span
            className={`h-1.5 w-1.5 rounded-full ${active ? "bg-emerald-500" : "bg-slate-400"}`}
          />
          {active ? "运行中" : "未运行"}
        </span>
      </div>

      <div className="rounded-md border border-sky-200 bg-sky-50/80 px-3 py-2 font-mono text-[11px] leading-5 text-slate-700">
        <div className="truncate">
          <span className="text-slate-500">state</span> {stateLabel} — {stateDetail}
        </div>
        <div className="truncate">
          <span className="text-slate-500">mode</span> {mode}
        </div>
        <div className="truncate">
          <span className="text-slate-500">comm</span>{" "}
          {active
            ? hz
              ? `${hz.toFixed(1)} Hz`
              : connected
                ? "connected"
                : "offline"
            : connected
              ? "idle"
              : "offline"}
        </div>
      </div>

      <div className="grid grid-cols-[52px_1fr] items-center gap-2">
        <Label className="text-xs text-slate-600">mode</Label>
        <Select value={mode} onValueChange={(value) => void handleModeSelect(value)} disabled={switching || active === null}>
          <SelectTrigger className="h-8 bg-sky-50 border-sky-300 text-xs text-slate-900">
            <SelectValue />
          </SelectTrigger>
          <SelectContent className="bg-sky-50 border-sky-300 text-slate-900">
            {SIM_CONTROL_MODES.map((item) => (
              <SelectItem key={item} value={item} className="text-xs">
                {TELEOP_MODE_LABELS[item]}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {active ? (
        <Button
          type="button"
          onClick={() => void onStop()}
          disabled={switching}
          className="h-8 w-full bg-blue-600 text-white hover:bg-blue-700"
        >
          {switching ? (
            <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
          ) : (
            <Square className="mr-1.5 h-3.5 w-3.5" />
          )}
          停止仿真 Stop
        </Button>
      ) : (
        <Button
          type="button"
          onClick={() => void handleStartClick()}
          disabled={
            switching ||
            active === null ||
            (mode === "leader" && (!leaderPort || !leaderConfig))
          }
          className="h-8 w-full bg-emerald-600 text-white hover:bg-emerald-700"
        >
          {switching ? (
            <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
          ) : (
            <Play className="mr-1.5 h-3.5 w-3.5" />
          )}
          启动仿真 Start
        </Button>
      )}

      <div
        className={`rounded-md border p-2.5 space-y-2 ${
          leaderConnected ? "border-emerald-300 bg-emerald-50/60" : "border-sky-200 bg-sky-50/70"
        }`}
      >
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-1.5 text-xs font-semibold text-slate-800">
            <Gamepad2 className="h-3.5 w-3.5 text-sky-700" />
            主臂 Leader arm
          </span>
          <span
            className={`inline-flex items-center gap-1 text-[10px] ${
              leaderConnected ? "text-emerald-700" : "text-slate-500"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                leaderConnected ? "bg-emerald-500" : "bg-slate-400"
              }`}
            />
            {leaderConnected ? "已接入" : "未接入"}
          </span>
        </div>

        <div className="grid grid-cols-[1fr_1fr_auto] gap-2">
          <div className="min-w-0 space-y-1">
            <Label className="text-[10px] text-slate-600">端口 Port</Label>
            <Select
              value={leaderPort || undefined}
              onValueChange={(value) => {
                setLeaderPort(value);
                writeStored(LEADER_PORT_KEY, value);
              }}
              disabled={switching || leaderConnected || portOptions.length === 0}
            >
              <SelectTrigger className="h-7 bg-white/80 border-sky-300 px-2 text-[11px] text-slate-900">
                <SelectValue placeholder="选择串口" />
              </SelectTrigger>
              <SelectContent className="bg-sky-50 border-sky-300 text-slate-900">
                {portOptions.map((port) => (
                  <SelectItem key={port} value={port} className="text-[11px]">
                    {port}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="min-w-0 space-y-1">
            <Label className="text-[10px] text-slate-600">标定 Calibration</Label>
            <Select
              value={leaderConfig || undefined}
              onValueChange={(value) => {
                setLeaderConfig(value);
                writeStored(LEADER_CONFIG_KEY, value);
              }}
              disabled={switching || leaderConnected || configOptions.length === 0}
            >
              <SelectTrigger className="h-7 bg-white/80 border-sky-300 px-2 text-[11px] text-slate-900">
                <SelectValue placeholder="选择标定" />
              </SelectTrigger>
              <SelectContent className="bg-sky-50 border-sky-300 text-slate-900">
                {configOptions.map((config) => (
                  <SelectItem key={config} value={config} className="text-[11px]">
                    {config.replace(/\.json$/, "")}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="flex items-end">
            <Button
              type="button"
              variant="outline"
              size="icon"
              onClick={() => void refreshPorts()}
              disabled={refreshingPorts || leaderConnected}
              title="刷新串口 Refresh ports"
              aria-label="Refresh serial ports"
              className="h-7 w-7 border-sky-300 bg-white/80 text-slate-600 hover:bg-sky-200"
            >
              <RefreshCw className={`h-3 w-3 ${refreshingPorts ? "animate-spin" : ""}`} />
            </Button>
          </div>
        </div>

        {configOptions.length === 0 && (
          <p className="text-[11px] text-amber-700">
            没有找到主臂标定文件，请先在标定页完成主臂标定。
          </p>
        )}
        {portOptions.length === 0 && (
          <p className="text-[11px] text-amber-700">
            未检测到串口，请连接主臂后点击刷新。
          </p>
        )}

        {leaderConnected ? (
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void onModeChange("joint_sliders")}
            disabled={switching}
            className="h-8 w-full border-sky-300 bg-sky-50 text-xs text-slate-800 hover:bg-sky-200"
          >
            断开主臂，改用关节滑块
          </Button>
        ) : (
          <Button
            type="button"
            size="sm"
            onClick={() => void handleConnectClick()}
            disabled={switching || !leaderPort || !leaderConfig}
            className="h-8 w-full bg-sky-600 text-xs text-white hover:bg-sky-700"
          >
            {switching ? (
              <Loader2 className="mr-1.5 h-3.5 w-3.5 animate-spin" />
            ) : (
              <Gamepad2 className="mr-1.5 h-3.5 w-3.5" />
            )}
            {active === false ? "接入主臂并启动" : "接入主臂"}
          </Button>
        )}

        {leaderHint && (
          <p className="flex items-start gap-1 text-[11px] text-amber-700">
            <AlertCircle className="mt-0.5 h-3 w-3 shrink-0" />
            <span>{leaderHint}</span>
          </p>
        )}
      </div>

      <div className="rounded-md border border-sky-200 bg-sky-50/70 p-2.5 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <button
            type="button"
            onClick={() => setJointsOpen((open) => !open)}
            className="flex items-center gap-1.5 text-xs font-semibold text-slate-800"
          >
            <ChevronDown
              className={`h-3.5 w-3.5 transition-transform ${jointsOpen ? "" : "-rotate-90"}`}
            />
            关节 Joints (deg / %)
          </button>
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={applyHome}
            disabled={!canDrag}
            title="将关节目标设为初始位姿 Home"
            className="h-6 px-2 text-[11px] text-slate-600 hover:bg-sky-200 hover:text-slate-900"
          >
            <RotateCcw className="mr-1 h-3 w-3" />
            回零位 Home
          </Button>
        </div>

        {jointsOpen && (
          <div className="space-y-2.5">
            {SO101_JOINT_NAMES.map((name) => {
              const meta = JOINT_META[name];
              const [low, high] = limits[name];
              const value = values[name];
              const step = name === "gripper" ? 1 : 0.1;
              return (
                <div key={name} className="space-y-1">
                  <div className="flex items-center gap-2 text-xs">
                    <span className="w-5 shrink-0 font-mono font-semibold text-slate-600">
                      {meta.badge}
                    </span>
                    <span className="min-w-0 flex-1 truncate text-slate-700">{meta.label}</span>
                    <NumberInput
                      integer={name === "gripper"}
                      step={step}
                      min={low}
                      max={high}
                      value={Number.isFinite(value) ? Number(value.toFixed(1)) : undefined}
                      onChange={(next) => {
                        if (next !== undefined) handleJointChange(name, next);
                      }}
                      disabled={!canDrag}
                      aria-label={`${meta.badge} ${meta.label}`}
                      className="h-6 w-16 border-sky-300 bg-white/80 px-1 text-right text-xs tabular-nums text-slate-900"
                    />
                    <span className="w-4 shrink-0 text-[10px] text-slate-500">{meta.unit}</span>
                  </div>
                  <div className="flex items-center gap-2">
                    <span className="w-8 shrink-0 text-right font-mono text-[10px] text-slate-500">
                      {low.toFixed(0)}
                    </span>
                    <input
                      type="range"
                      min={low}
                      max={high}
                      step={step}
                      value={Number.isFinite(value) ? value : 0}
                      disabled={!canDrag}
                      onPointerDown={() => {
                        draggingRef.current = name;
                      }}
                      onChange={(event) => handleJointChange(name, Number(event.target.value))}
                      aria-label={`${meta.badge} ${meta.label}`}
                      className="h-1.5 min-w-0 flex-1 cursor-pointer accent-sky-600 disabled:cursor-not-allowed disabled:opacity-50"
                    />
                    <span className="w-8 shrink-0 font-mono text-[10px] text-slate-500">
                      {high.toFixed(0)}
                    </span>
                  </div>
                </div>
              );
            })}
            {sendError && (
              <p className="flex items-start gap-1 text-[11px] text-amber-700">
                <AlertCircle className="mt-0.5 h-3 w-3 shrink-0" />
                <span>{sendError}</span>
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
};

export default SimControlPanel;
