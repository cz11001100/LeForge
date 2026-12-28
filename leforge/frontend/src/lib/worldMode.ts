/**
 * REAL / SIM board selection from the top-bar switch. REAL drives the physical
 * robot; SIM drives the MuJoCo simulator and needs no calibration or serial
 * ports — only a robot model to simulate, chosen from /robot-models.
 */
import { DEFAULT_ROBOT_MODEL } from "@/lib/robotModels";

export type WorldMode = "real" | "sim";

const WORLD_KEY = "leforge.worldMode";
const SIM_MODEL_KEY = "leforge.simRobotModel";

// Earlier builds stored the display names; map them onto /robot-models ids.
const LEGACY_SIM_MODELS: Record<string, string> = {
  "SO-ARM101": "so101",
  "MS6MT_TH6": "ms6mt",
};

export const getWorldMode = (): WorldMode => {
  try {
    return localStorage.getItem(WORLD_KEY) === "sim" ? "sim" : "real";
  } catch {
    return "real";
  }
};

export const saveWorldMode = (mode: WorldMode): void => {
  try {
    localStorage.setItem(WORLD_KEY, mode);
  } catch {
    // Storage may be unavailable; the in-memory choice still applies.
  }
};

export const getSimRobotModel = (): string => {
  try {
    const raw = localStorage.getItem(SIM_MODEL_KEY);
    if (!raw) return DEFAULT_ROBOT_MODEL;
    return LEGACY_SIM_MODELS[raw] ?? raw;
  } catch {
    return DEFAULT_ROBOT_MODEL;
  }
};

export const saveSimRobotModel = (model: string): void => {
  try {
    localStorage.setItem(SIM_MODEL_KEY, model);
  } catch {
    // Storage may be unavailable; the in-memory choice still applies.
  }
};
