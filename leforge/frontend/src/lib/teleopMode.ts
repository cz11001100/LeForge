/**
 * Global teleop input mode.
 *
 * Both teleoperation and dataset recording read this setting. The teleoperation
 * page is where the user switches it; the choice survives reloads and is sent
 * with every start request so the two flows stay in sync.
 */
export type TeleopMode = "leader" | "keyboard_joint" | "keyboard_ee" | "sim_expert";

const STORAGE_KEY = "leforge.teleopMode";

export const TELEOP_MODE_LABELS: Record<TeleopMode, string> = {
  leader: "Leader arm",
  keyboard_joint: "Keyboard (Joint)",
  keyboard_ee: "Keyboard (EE)",
  sim_expert: "Sim expert",
};

export const getTeleopMode = (): TeleopMode => {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    return stored === "keyboard_ee" || stored === "keyboard_joint" || stored === "sim_expert"
      ? stored
      : "leader";
  } catch {
    return "leader";
  }
};

export const setTeleopMode = (mode: TeleopMode): void => {
  try {
    localStorage.setItem(STORAGE_KEY, mode);
  } catch {
    // Storage may be unavailable; the in-memory choice still applies to this page.
  }
};
