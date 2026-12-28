import React, { useCallback, useEffect, useRef, useState } from "react";
import { Crosshair, RotateCcw } from "lucide-react";
import { useNavigate, useSearchParams } from "react-router-dom";
import MS6MTJog from "@/components/control/MS6MTJog";
import { Button } from "@/components/ui/button";
import VisualizerPanel from "@/components/control/VisualizerPanel";
import TeleopCameraPanel from "@/components/control/TeleopCameraPanel";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useToast } from "@/hooks/use-toast";
import { useApi } from "@/contexts/ApiContext";
import { getTeleopMode, setTeleopMode, TELEOP_MODE_LABELS } from "@/lib/teleopMode";
import type { TeleopMode } from "@/lib/teleopMode";

const TeleoperationPage = () => {
  const navigate = useNavigate();
  const { toast } = useToast();
  const { baseUrl, fetchWithHeaders } = useApi();

  const [mode, setMode] = useState<TeleopMode>(() => getTeleopMode());
  const [switching, setSwitching] = useState(false);
  const [backend, setBackend] = useState("hardware");
  const [simCameras, setSimCameras] = useState<string[]>([]);
  const [resetting, setResetting] = useState(false);
  const [recoveringBalls, setRecoveringBalls] = useState(false);

  useEffect(() => {
    let cancelled = false;
    fetchWithHeaders(`${baseUrl}/teleoperation-status`)
      .then((res) => res.json())
      .then((data) => {
        if (cancelled) return;
        setBackend(data?.backend ?? "hardware");
        setSimCameras(Array.isArray(data?.cameras) ? data.cameras : []);
      })
      .catch(() => {
        /* The teleop page still works if status is temporarily unavailable. */
      });
    return () => {
      cancelled = true;
    };
  }, [baseUrl, fetchWithHeaders]);

  // Stop teleoperation exactly once, however the user leaves, so the back
  // button, an in-app link, and the unmount safety net can't double-stop or
  // double-toast.
  const stoppedRef = useRef(false);
  const stopTeleoperation = useCallback(async () => {
    if (stoppedRef.current) return;
    stoppedRef.current = true;
    try {
      const res = await fetchWithHeaders(`${baseUrl}/stop-teleoperation`, {
        method: "POST",
      });
      const data = await res.json();
      if (data?.success) {
        toast({
          title: "Teleoperation stopped",
          description: "The arm was disconnected cleanly.",
        });
      }
    } catch {
      /* best-effort */
    }
  }, [baseUrl, fetchWithHeaders, toast]);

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
        sessionStorage.setItem("leforge:teleop-stopped", "1");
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
  }, [baseUrl, stopTeleoperation]);

  // The mode is global: persist it, then let the backend restart the running
  // session so teleoperation and recording stay on the same input device.
  // The UI is optimistic, so every failure path has to put the old mode back —
  // otherwise the page shows one input device while the backend keeps driving
  // the other one, and keyboard control silently stops working.
  const handleModeChange = useCallback(
    async (next: TeleopMode) => {
      if (next === mode || switching) return;
      const previous = mode;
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
    <div className="min-h-screen bg-sky-50 flex items-center justify-center p-2 sm:p-4">
      <div className="w-full h-[95vh] flex">
        <VisualizerPanel
          onGoBack={handleGoBack}
          className="lg:w-full"
          rightSlot={<TeleopCameraPanel backend={backend} cameras={simCameras} />}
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
                  <SelectItem value="sim_expert">{TELEOP_MODE_LABELS.sim_expert}</SelectItem>
                </SelectContent>
              </Select>
            </>
          }
        />
      </div>
    </div>
  );
};

const Twin = React.lazy(()=>import("@/components/control/MS6MTTwin"));
const Simulation = React.lazy(()=>import("@/components/control/MS6MTSimulation"));

export default function TeleoperationRoute() {
  const [params] = useSearchParams();
  const twin = params.get("twin");
  if(twin) return <React.Suspense fallback={<div>加载数字孪生…</div>}><Twin key={twin} name={twin}/></React.Suspense>;
  if (params.get("simulation") === "ms6mt") {
    return <React.Suspense fallback={<div>正在加载 MuJoCo 仿真…</div>}><Simulation /></React.Suspense>;
  }
  const name = params.get("ms6mt");
  return name ? <MS6MTJog name={name} /> : <TeleoperationPage />;
}
