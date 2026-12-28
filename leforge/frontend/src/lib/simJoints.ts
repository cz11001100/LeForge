/** SO-101 joint metadata shared by the simulation control panel. */

export type JointName =
  | "shoulder_pan"
  | "shoulder_lift"
  | "elbow_flex"
  | "wrist_flex"
  | "wrist_roll"
  | "gripper";

export interface JointMeta {
  badge: string;
  label: string;
  unit: string;
}

export const SO101_JOINT_NAMES: JointName[] = [
  "shoulder_pan",
  "shoulder_lift",
  "elbow_flex",
  "wrist_flex",
  "wrist_roll",
  "gripper",
];

export const JOINT_META: Record<JointName, JointMeta> = {
  shoulder_pan: { badge: "J1", label: "肩转 Shoulder pan", unit: "°" },
  shoulder_lift: { badge: "J2", label: "肩升降 Shoulder lift", unit: "°" },
  elbow_flex: { badge: "J3", label: "肘 Elbow flex", unit: "°" },
  wrist_flex: { badge: "J4", label: "腕俯仰 Wrist flex", unit: "°" },
  wrist_roll: { badge: "J5", label: "腕转 Wrist roll", unit: "°" },
  gripper: { badge: "J6", label: "夹爪 Gripper", unit: "%" },
};

/** Action-unit bounds matching leforge/leforge/sim/so101-tabletop-mujoco/layout.json. */
export const DEFAULT_JOINT_LIMITS: Record<JointName, [number, number]> = {
  shoulder_pan: [-109.27, 110.73],
  shoulder_lift: [-119.32, 100.68],
  elbow_flex: [-82.72, 110.88],
  wrist_flex: [-99.14, 120.86],
  wrist_roll: [-157.13, 162.87],
  gripper: [0, 100],
};

export const DEFAULT_HOME: Record<JointName, number> = {
  shoulder_pan: -4.66,
  shoulder_lift: -102.73,
  elbow_flex: 91.82,
  wrist_flex: 72.48,
  wrist_roll: -2.68,
  gripper: 36.22,
};

/** URDF joint names broadcast on `/ws/joint-data` -> motor names. */
export const URDF_JOINT_TO_MOTOR: Record<string, JointName> = {
  Rotation: "shoulder_pan",
  Pitch: "shoulder_lift",
  Elbow: "elbow_flex",
  Wrist_Pitch: "wrist_flex",
  Wrist_Roll: "wrist_roll",
  Jaw: "gripper",
};

export interface JointControlInfo {
  joints: { name: JointName; min: number; max: number; unit: string }[];
  home: Partial<Record<JointName, number>>;
  teleop_mode?: string;
  active?: boolean;
}
