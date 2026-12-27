/**
 * Teleop input modes.
 *
 * `TeleopMode` is the global input device shared by teleoperation and dataset
 * recording. `joint_sliders` is a simulation-only mode: the simulation page's
 * right-hand panel owns it and it is stored separately so recording never
 * receives a mode its keyboard/leader inputs cannot drive.
 */
export type TeleopMode = "leader" | "keyboard_joint" | "keyboard_ee" | "sim_expert";
export type SimControlMode = TeleopMode | "joint_sliders";

const STORAGE_KEY = "leforge.teleopMode";
const SIM_STORAGE_KEY = "leforge.simControlMode";

export const TELEOP_MODE_LABELS: Record<SimControlMode, string> = {
  joint_sliders: "Joint sliders 关节滑块",
  leader: "Leader arm 主臂",
  keyboard_joint: "Keyboard (Joint) 键盘关节",
  keyboard_ee: "Keyboard (EE) 键盘末端",
  sim_expert: "Sim expert 自动专家",
};

/** The simulator also supports scripted control without physical devices. */
export const SIM_CONTROL_MODES: SimControlMode[] = [
  "joint_sliders",
  "sim_expert",
  "leader",
  "keyboard_joint",
  "keyboard_ee",
];

export const getTeleopMode = (): TeleopMode => {
  try {
    const stored = localStorage.getItem(STORAGE_KEY);
    return stored === "keyboard_ee" || stored === "keyboard_joint"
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

export const getSimControlMode = (): SimControlMode => {
  try {
    const stored = localStorage.getItem(SIM_STORAGE_KEY);
    return SIM_CONTROL_MODES.includes(stored as SimControlMode)
      ? (stored as SimControlMode)
      : "joint_sliders";
  } catch {
    return "joint_sliders";
  }
};

export const saveSimControlMode = (mode: SimControlMode): void => {
  try {
    localStorage.setItem(SIM_STORAGE_KEY, mode);
  } catch {
    // Storage may be unavailable; the in-memory choice still applies to this page.
  }
};

/** Sliders only drive the live preview. Keep scripted control off hardware. */
export const getRecordingMode = (backend: "hardware" | "sim"): TeleopMode => {
  if (backend === "sim") {
    const mode = getSimControlMode();
    if (mode !== "joint_sliders") return mode;
  }
  return getTeleopMode();
};
