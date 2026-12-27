import {
  getSimControlMode,
  getTeleopMode,
  saveSimControlMode,
  setTeleopMode,
  TELEOP_MODE_LABELS,
  type SimControlMode,
} from "@/lib/teleopMode";
import type { RobotRecord } from "@/hooks/useRobots";

export interface TeleopStartDeps {
  baseUrl: string;
  fetchWithHeaders: (url: string, options?: RequestInit) => Promise<Response>;
  navigate: (path: string) => void;
  toast: (opts: {
    title: string;
    description?: string;
    variant?: "default" | "destructive";
  }) => unknown;
}

export async function startTeleoperation(
  deps: TeleopStartDeps,
  requestBody: Record<string, unknown>,
  label: string,
  opts: { destination?: string; title?: string } = {},
): Promise<boolean> {
  const { baseUrl, fetchWithHeaders, navigate, toast } = deps;
  const destination = opts.destination ?? "/teleoperation";
  const startedTitle = opts.title ?? "Teleoperation Started";
  try {
    const res = await fetchWithHeaders(`${baseUrl}/move-arm`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(requestBody),
    });
    const data = await res.json();
    // The backend returns HTTP 200 with `{ success: false }` for logical
    // failures (arm not connected, already active), so gate on `data.success`
    // — not just `res.ok` — or we'd navigate to an empty teleop screen.
    if (res.ok && data.success) {
      toast({
        title: startedTitle,
        description: data.message || `Started teleoperation for ${label}.`,
      });
      navigate(destination);
      return true;
    }
    toast({
      title: "Error Starting Teleoperation",
      description: data.message || "Failed to start.",
      variant: "destructive",
    });
    return false;
  } catch {
    toast({
      title: "Connection Error",
      description: "Could not connect to the backend server.",
      variant: "destructive",
    });
    return false;
  }
}

const storedLeaderValue = (key: string): string => {
  try {
    return localStorage.getItem(key) || "";
  } catch {
    return "";
  }
};

export async function startSimTeleoperation(
  deps: TeleopStartDeps,
  robot: RobotRecord | null,
): Promise<boolean> {
  const globalMode = getTeleopMode();
  // The simulation page remembers the leader port/calibration it last used;
  // a configured robot record fills in until that choice exists.
  const leaderPort = storedLeaderValue("leforge.simLeaderPort") || robot?.leader_port || "";
  const leaderConfig = storedLeaderValue("leforge.simLeaderConfig") || robot?.leader_config || "";
  const leaderReady = !!leaderPort && !!leaderConfig;
  let simMode: SimControlMode = getSimControlMode();
  // A saved leader choice without a configured leader falls back to the slider
  // panel instead of blocking the landing page.
  if (simMode === "leader" && !leaderReady) simMode = "joint_sliders";
  saveSimControlMode(simMode);
  // Dataset recording reads the global input mode, which must stay one of the
  // keyboard/leader modes; keep SIM recording usable when no leader is set up.
  if (globalMode === "leader" && !leaderReady) setTeleopMode("keyboard_joint");
  return startTeleoperation(
    deps,
    {
      backend: "sim",
      leader_port: simMode === "leader" ? leaderPort : "",
      follower_port: "",
      leader_config: simMode === "leader" ? leaderConfig : "",
      follower_config: "",
      teleop_mode: simMode,
    },
    `the SO-101 simulator (${TELEOP_MODE_LABELS[simMode]})`,
    { destination: "/simulation", title: "Simulation Started" },
  );
}
