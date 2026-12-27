/**
 * REAL / SIM board selection from the top-bar switch. REAL drives the physical
 * robot; SIM drives the SO-101 MuJoCo simulator and needs no calibration or
 * serial ports — only a robot model to simulate.
 */
export type WorldMode = "real" | "sim";

export const SIM_ROBOT_MODELS = ["SO-ARM101", "MS6MT_TH6"] as const;
export type SimRobotModel = (typeof SIM_ROBOT_MODELS)[number];

const WORLD_KEY = "leforge.worldMode";
const SIM_MODEL_KEY = "leforge.simRobotModel";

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

export const getSimRobotModel = (): SimRobotModel => {
  try {
    return localStorage.getItem(SIM_MODEL_KEY) === "MS6MT_TH6" ? "MS6MT_TH6" : "SO-ARM101";
  } catch {
    return "SO-ARM101";
  }
};

export const saveSimRobotModel = (model: SimRobotModel): void => {
  try {
    localStorage.setItem(SIM_MODEL_KEY, model);
  } catch {
    // Storage may be unavailable; the in-memory choice still applies.
  }
};
