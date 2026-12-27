import { getTeleopMode, setTeleopMode } from "@/lib/teleopMode";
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

export async function startSimTeleoperation(
  deps: TeleopStartDeps,
  robot: RobotRecord | null,
): Promise<boolean> {
  const requestedMode = getTeleopMode();
  const leaderReady = !!robot?.leader_port && !!robot?.leader_config;
  // Simulation never needs a follower. When no configured leader is available,
  // fall back to direct joint keys instead of blocking the user on the landing page.
  const simMode = requestedMode === "leader" && !leaderReady ? "keyboard_joint" : requestedMode;
  if (simMode !== requestedMode) setTeleopMode(simMode);
  return startTeleoperation(
    deps,
    {
      backend: "sim",
      leader_port: simMode === "leader" ? robot?.leader_port ?? "" : "",
      follower_port: "",
      leader_config: simMode === "leader" ? robot?.leader_config ?? "" : "",
      follower_config: "",
      teleop_mode: simMode,
    },
    simMode === "leader" ? "the SO-101 simulator with leader" : "the SO-101 simulator with keyboard",
    { destination: "/simulation", title: "Simulation Started" },
  );
}
