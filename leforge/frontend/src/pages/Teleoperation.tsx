import { simRobotWorkflow } from "@/lib/robotWorkflows";
import React, { useCallback, useEffect, useRef, useState } from "react";
import { Crosshair, RotateCcw } from "lucide-react";
import { getSimRobotModel, saveWorldMode, saveSimRobotModel } from "@/lib/worldMode";
import { Navigate, useLocation, useNavigate, useSearchParams } from "react-router-dom";
const MS6MTJog = React.lazy(() => import("@/components/control/MS6MTJog"));
import { Button } from "@/components/ui/button";
import VisualizerPanel from "@/components/control/VisualizerPanel";
import TeleopCameraPanel from "@/components/control/TeleopCameraPanel";
import SimControlPanel, { LeaderParams } from "@/components/control/SimControlPanel";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useToast } from "@/hooks/use-toast";
import { useApi } from "@/contexts/ApiContext";
import {
  getSimControlMode,
  getTeleopMode,
  saveSimControlMode,
  setTeleopMode,
  SIM_CONTROL_MODES,
  TELEOP_MODE_LABELS,
} from "@/lib/teleopMode";
import type { SimControlMode, TeleopMode } from "@/lib/teleopMode";

const TeleoperationPage = ({ mode: board = "real" }: { mode?: "real" | "sim" }) => {
  const isSimBoard = board === "sim";
  const navigate = useNavigate();
  const { toast } = useToast();
  const { baseUrl, fetchWithHeaders } = useApi();

  const [mode, setMode] = useState<SimControlMode>(() =>
    isSimBoard ? getSimControlMode() : getTeleopMode(),
  );
  const [switching, setSwitching] = useState(false);
  const [backend, setBackend] = useState(isSimBoard ? "sim" : "hardware");
  const [simCameras, setSimCameras] = useState<string[]>([]);
  const [sessionActive, setSessionActive] = useState<boolean | null>(null);
  const [camEpoch, setCamEpoch] = useState(0);
  const [resetting, setResetting] = useState(false);
  const [recoveringBalls, setRecoveringBalls] = useState(false);
  const [followTelemetryTick, setFollowTelemetryTick] = useState(0);

  const refreshStatus = useCallback(async (): Promise<void> => {
    try {
      const res = await fetchWithHeaders(`${baseUrl}/teleoperation-status`);
      const data = await res.json();
      const active = !!data?.teleoperation_active;
      setSessionActive(active);
      setBackend(isSimBoard ? "sim" : (data?.backend ?? "hardware"));
      setSimCameras(Array.isArray(data?.cameras) ? data.cameras : []);
      if (isSimBoard && active && typeof data?.teleop_mode === "string") {
        const next = data.teleop_mode as SimControlMode;
        if (SIM_CONTROL_MODES.includes(next)) {
          setMode(next);
          saveSimControlMode(next);
        }
      }
    } catch {
      /* The teleop page still works if status is temporarily unavailable. */
      if (isSimBoard) setSessionActive(false);
    }
  }, [baseUrl, fetchWithHeaders, isSimBoard]);

  useEffect(() => {
    void refreshStatus();
  }, [refreshStatus]);

  // Stop teleoperation exactly once, however the user leaves, so the back
  // button, an in-app link, and the unmount safety net can't double-stop or
  // double-toast.
  const stoppedRef = useRef(false);
  const stopTeleoperation = useCallback(async (): Promise<boolean> => {
    if (stoppedRef.current) return false;
    stoppedRef.current = true;
    try {
      const res = await fetchWithHeaders(`${baseUrl}/stop-teleoperation`, {
        method: "POST",
      });
      const data = await res.json();
      if (data?.success) {
        toast({
          title: isSimBoard ? "Simulation stopped" : "Teleoperation stopped",
          description: isSimBoard
            ? "The simulator session was stopped."
            : "The arm was disconnected cleanly.",
        });
        if (isSimBoard) {
          setSessionActive(false);
          setCamEpoch((epoch) => epoch + 1);
        }
        return true;
      }
      stoppedRef.current = false;
      return false;
    } catch {
      stoppedRef.current = false;
      return false;
    }
  }, [baseUrl, fetchWithHeaders, toast, isSimBoard]);

  // Cover every exit path so a session can't keep running and block the next
  // start with "already active":
  //   - the back button awaits stopTeleoperation() then navigates (below);
  //   - any other in-app navigation unmounts this component → stop via cleanup;
  //   - a browser-level leave (URL change, reload, tab close) never runs React
  //     cleanup, so `pagehide` fires a keepalive stop that survives the unload
  //     and stashes a flag the next page reads to confirm the clean disconnect.
  //     It uses a bare fetch (no JSON Content-Type) so the request stays a CORS
  //     "simple request" and isn't dropped to a preflight mid-unload.
  useEffect(() => {
    const handlePageHide = () => {
      try {
        sessionStorage.setItem("leforge:teleop-stopped", isSimBoard ? "sim" : "1");
      } catch {
        /* sessionStorage may be unavailable; the stop below still runs */
      }
      fetch(`${baseUrl}/stop-teleoperation`, {
        method: "POST",
        keepalive: true,
      }).catch(() => {});
    };
    window.addEventListener("pagehide", handlePageHide);

    return () => {
      window.removeEventListener("pagehide", handlePageHide);
      stopTeleoperation();
    };
  }, [baseUrl, stopTeleoperation, isSimBoard]);

  // The mode is global: persist it, then let the backend restart the running
  // session so teleoperation and recording stay on the same input device.
  // The UI is optimistic, so every failure path has to put the old mode back —
  // otherwise the page shows one input device while the backend keeps driving
  // the other one, and keyboard control silently stops working.
  const handleModeChange = useCallback(
    async (next: TeleopMode) => {
      if (next === mode || switching) return;
      const previous = mode as TeleopMode;
      setTeleopMode(next);
      setMode(next);
      setSwitching(true);
      const rollback = () => {
        setTeleopMode(previous);
        setMode(previous);
      };
      try {
        const res = await fetchWithHeaders(`${baseUrl}/set-teleop-mode`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode: next }),
        });
        const data = await res.json();
        if (res.ok && data?.success) {
          toast({
            title: "Teleop mode",
            description: data.restarted
              ? `${TELEOP_MODE_LABELS[next]} is now active.`
              : data.message,
          });
        } else {
          rollback();
          toast({
            title: "Could not switch teleop mode",
            description: data?.message || "Failed to restart teleoperation.",
            variant: "destructive",
          });
        }
      } catch {
        rollback();
        toast({
          title: "Connection error",
          description: "Could not reach the backend to switch modes.",
          variant: "destructive",
        });
      } finally {
        setSwitching(false);
      }
    },
    [baseUrl, fetchWithHeaders, mode, switching, toast],
  );

  const persistSimMode = useCallback((next: SimControlMode) => {
    saveSimControlMode(next);
    if (next !== "joint_sliders" && next !== "sim_expert") setTeleopMode(next);
  }, []);

  const handleSimModeChange = useCallback(
    async (next: SimControlMode): Promise<boolean> => {
      if (switching) return false;
      if (next === mode) return true;
      // No running session: remember the mode and let Start bring it up.
      if (sessionActive !== true) {
        setMode(next);
        persistSimMode(next);
        return true;
      }
      setSwitching(true);
      try {
        const res = await fetchWithHeaders(`${baseUrl}/set-teleop-mode`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ mode: next }),
        });
        const data = await res.json();
        if (res.ok && data?.success) {
          setMode(next);
          persistSimMode(next);
          setCamEpoch((epoch) => epoch + 1);
          await refreshStatus();
          toast({
            title: "Simulation control mode",
            description: data.restarted
              ? `${TELEOP_MODE_LABELS[next]} is now active.`
              : data.message,
          });
          return true;
        }
        toast({
          title: "Could not switch simulation mode",
          description: data?.message || "Failed to restart the simulation session.",
          variant: "destructive",
        });
        await refreshStatus();
        return false;
      } catch {
        toast({
          title: "Connection error",
          description: "Could not reach the backend to switch modes.",
          variant: "destructive",
        });
        return false;
      } finally {
        setSwitching(false);
      }
    },
    [baseUrl, fetchWithHeaders, mode, persistSimMode, refreshStatus, sessionActive, switching, toast],
  );

  const connectSimLeader = useCallback(
    async (params: LeaderParams): Promise<boolean> => {
      if (switching) return false;
      if (!params.leader_port || !params.leader_config) return false;
      setSwitching(true);
      try {
        const active = sessionActive === true;
        const res = await fetchWithHeaders(
          `${baseUrl}${active ? "/set-teleop-mode" : "/move-arm"}`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(
              active
                ? {
                    mode: "leader",
                    leader_port: params.leader_port,
                    leader_config: params.leader_config,
                  }
                : {
                    backend: "sim",
                    teleop_mode: "leader",
                    leader_port: params.leader_port,
                    leader_config: params.leader_config,
                    follower_port: "",
                    follower_config: "",
                  },
            ),
          },
        );
        const data = await res.json();
        if (res.ok && data?.success) {
          stoppedRef.current = false;
          setMode("leader");
          persistSimMode("leader");
          if (active) {
            setCamEpoch((epoch) => epoch + 1);
            await refreshStatus();
          } else {
            setSessionActive(true);
            setBackend("sim");
            setSimCameras(Array.isArray(data?.cameras) ? data.cameras : []);
            setCamEpoch((epoch) => epoch + 1);
          }
          toast({
            title: active ? "Leader arm connected" : "Simulation started with leader",
            description: data?.message || `Leader arm on ${params.leader_port}.`,
          });
          return true;
        }
        toast({
          title: "Could not connect the leader arm",
          description: data?.message || "Failed to start leader teleoperation.",
          variant: "destructive",
        });
        await refreshStatus();
        return false;
      } catch {
        toast({
          title: "Connection error",
          description: "Could not reach the backend to connect the leader arm.",
          variant: "destructive",
        });
        return false;
      } finally {
        setSwitching(false);
      }
    },
    [baseUrl, fetchWithHeaders, persistSimMode, refreshStatus, sessionActive, switching, toast],
  );

  const startSimSession = useCallback(
    async (nextMode: SimControlMode, leader?: LeaderParams): Promise<boolean> => {
      if (switching) return false;
      if (nextMode === "leader") {
        if (!leader?.leader_port || !leader?.leader_config) {
          toast({
            title: "Leader not configured",
            description: "Select the leader port and calibration first.",
            variant: "destructive",
          });
          return false;
        }
        return connectSimLeader(leader);
      }
      setSwitching(true);
      try {
        const res = await fetchWithHeaders(`${baseUrl}/move-arm`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            backend: "sim",
            teleop_mode: nextMode,
            leader_port: "",
            follower_port: "",
            leader_config: "",
            follower_config: "",
          }),
        });
        const data = await res.json();
        if (res.ok && data?.success) {
          stoppedRef.current = false;
          setMode(nextMode);
          persistSimMode(nextMode);
          setSessionActive(true);
          setBackend("sim");
          setSimCameras(Array.isArray(data?.cameras) ? data.cameras : []);
          setCamEpoch((epoch) => epoch + 1);
          toast({
            title: "Simulation started",
            description: `${TELEOP_MODE_LABELS[nextMode]} is ready.`,
          });
          return true;
        }
        toast({
          title: "Could not start the simulation",
          description: data?.message || "Failed to start.",
          variant: "destructive",
        });
        return false;
      } catch {
        toast({
          title: "Connection error",
          description: "Could not reach the backend to start the simulation.",
          variant: "destructive",
        });
        return false;
      } finally {
        setSwitching(false);
      }
    },
    [baseUrl, connectSimLeader, fetchWithHeaders, persistSimMode, switching, toast],
  );

  const handleStopSim = useCallback(async () => {
    const stopped = await stopTeleoperation();
    if (!stopped) await refreshStatus();
  }, [refreshStatus, stopTeleoperation]);

  const handleReset = async () => {
    setResetting(true);
    try {
      const res = await fetchWithHeaders(`${baseUrl}/reset-teleoperation`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ seed: null }),
      });
      const data = await res.json();
      if (!res.ok || !data?.success) throw new Error(data?.message || "Reset failed");
      setFollowTelemetryTick((tick) => tick + 1);
      toast({ title: "Simulation reset requested", description: "The scene will reset on the next control tick." });
    } catch (e) {
      toast({ title: "Reset failed", description: e instanceof Error ? e.message : String(e), variant: "destructive" });
    } finally {
      setResetting(false);
    }
  };

  // A ball knocked off the table can be restored without moving the arm.
  const handleRecoverBalls = async () => {
    setRecoveringBalls(true);
    try {
      const res = await fetchWithHeaders(`${baseUrl}/reset-ball`, { method: "POST" });
      const data = await res.json();
      if (!res.ok || !data?.success) throw new Error(data?.message || "Recovery failed");
      toast({
        title: "Balls recovered",
        description: "The task balls are back at this episode's starting poses.",
      });
    } catch (e) {
      toast({
        title: "Could not recover the balls",
        description: e instanceof Error ? e.message : String(e),
        variant: "destructive",
      });
    } finally {
      setRecoveringBalls(false);
    }
  };

  // Switching windows can drop a key release on X11 and leave it stuck down.
  // The page tells the backend to clear held keys whenever it loses focus.
  useEffect(() => {
    const release = () => {
      fetch(`${baseUrl}/release-keys`, { method: "POST" }).catch(() => {});
    };
    const onVisibility = () => {
      if (document.hidden) release();
    };
    window.addEventListener("blur", release);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("blur", release);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [baseUrl]);

  const handleGoBack = async () => {
    await stopTeleoperation();
    navigate("/");
  };

  return (
    <div className="min-h-screen bg-sky-50 flex items-start lg:items-center justify-center p-2 sm:p-4">
      <div className="w-full flex lg:h-[95vh]">
        <VisualizerPanel
          onGoBack={handleGoBack}
          className="lg:w-full"
          title={isSimBoard ? "仿真 Simulation" : "遥操作 Teleoperation"}
          rightSlot={
            isSimBoard ? (
              <div className="flex flex-col gap-3 lg:min-h-0 lg:overflow-y-auto lg:pr-1">
                <SimControlPanel
                  mode={mode}
                  active={sessionActive}
                  switching={switching}
                  onModeChange={handleSimModeChange}
                  onConnectLeader={connectSimLeader}
                  onStart={startSimSession}
                  onStop={handleStopSim}
                  followTelemetryTick={followTelemetryTick}
                />
                <TeleopCameraPanel
                  key={`sim-cameras-${camEpoch}`}
                  backend="sim"
                  cameras={sessionActive ? simCameras : []}
                  fill={false}
                />
              </div>
            ) : (
              <TeleopCameraPanel backend={backend} cameras={simCameras} />
            )
          }
          headerExtra={
            <>
              {backend === "sim" && (
                <>
                  <span className="hidden rounded border border-sky-300 bg-sky-100 px-2 py-1 text-xs text-slate-700 md:inline">
                    MuJoCo SimRobot
                  </span>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={handleReset}
                    disabled={resetting}
                    className="h-8 border-sky-300 bg-sky-50 text-slate-800 hover:bg-sky-200"
                  >
                    <RotateCcw className="mr-1 h-3.5 w-3.5" />
                    Reset
                  </Button>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={handleRecoverBalls}
                    disabled={recoveringBalls}
                    title="把滚出桌面的球放回本集初始位置，机械臂保持当前姿态"
                    className="h-8 border-sky-300 bg-sky-50 text-slate-800 hover:bg-sky-200"
                  >
                    <Crosshair className="mr-1 h-3.5 w-3.5" />
                    Recover ball
                  </Button>
                </>
              )}
              {mode === "keyboard_joint" && (
                <span className="hidden text-xs text-slate-600 lg:inline">
                  ←→ 肩转 · ↓↑ 肩升降 · A/D 肘 · S/W 腕俯仰 · Q/E 腕转 · F/R 夹爪
                </span>
              )}
              {mode === "keyboard_ee" && (
                <span className="hidden text-xs text-slate-600 md:inline">
                  ↑↓ 前后 · ←→ 左右 · 左Shift 降 / 右Shift 升 · 左Ctrl 合 / 右Ctrl 开
                </span>
              )}
              {!isSimBoard && (
                <Select
                  value={mode}
                  onValueChange={(value) => {
                    handleModeChange(value as TeleopMode);
                    // Radix restores focus to the trigger after a selection; if
                    // it stays there, arrow keys drive the dropdown instead of
                    // the arm. Drop focus back to the page.
                    (document.activeElement as HTMLElement | null)?.blur();
                    requestAnimationFrame(() => {
                      (document.activeElement as HTMLElement | null)?.blur();
                    });
                  }}
                  disabled={switching}
                >
                  <SelectTrigger className="h-8 w-40 bg-sky-50 border-sky-300 text-slate-900">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent className="bg-sky-50 border-sky-300 text-slate-900">
                    <SelectItem value="leader">{TELEOP_MODE_LABELS.leader}</SelectItem>
                    <SelectItem value="keyboard_joint">{TELEOP_MODE_LABELS.keyboard_joint}</SelectItem>
                    <SelectItem value="keyboard_ee">{TELEOP_MODE_LABELS.keyboard_ee}</SelectItem>
                  </SelectContent>
                </Select>
              )}
            </>
          }
        />
      </div>
    </div>
  );
};

const Simulation = React.lazy(()=>import("@/components/control/MS6MTSimulation"));

export default function TeleoperationRoute({ mode }: { mode: "real" | "sim" }) {
  const [params] = useSearchParams();
  const location = useLocation();
  const simModel = location.state?.simModel ?? getSimRobotModel();
  const legacy = mode === "real" && params.get("simulation") === "ms6mt";
  useEffect(() => {
    if (legacy || mode === "sim") saveWorldMode("sim");
    if (legacy) saveSimRobotModel("ms6mt");
  }, [legacy, mode]);
  if (legacy) return <Navigate replace to="/simulation" state={{ simModel: "ms6mt" }} />;
  if (mode === "sim") {
    if (simRobotWorkflow(simModel) === "ms6mt") {
      return <React.Suspense fallback={<div>正在加载 MuJoCo 仿真…</div>}><Simulation /></React.Suspense>;
    }
    if (simRobotWorkflow(simModel) !== "so101") return <Navigate replace to="/" />;
    return <TeleoperationPage mode="sim" />;
  }
  const twin = params.get("twin");
  const name = params.get("ms6mt") || twin;
  return name ? <React.Suspense fallback={<div>加载遥操作…</div>}><MS6MTJog key={name} name={name} /></React.Suspense> : <TeleoperationPage mode={mode} />;
}
