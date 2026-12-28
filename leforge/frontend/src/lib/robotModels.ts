import { useCallback, useEffect, useState } from "react";
import { useApi } from "@/contexts/ApiContext";

/** Arm family ("型号") as served by GET /robot-models. */
export type RobotModelKind = "serial" | "ethernet" | "other";

export interface RobotModelMotor {
  name: string;
  id: number;
  model?: string;
}

export interface RobotModel {
  id: string;
  name: string;
  kind: RobotModelKind;
  builtin?: boolean;
  description?: string;
  motors?: RobotModelMotor[];
  calibration_targets?: {
    teleop?: Record<string, number>;
    robot?: Record<string, number>;
  };
  urdf?: string | null;
  meshes?: string[];
}

export const DEFAULT_ROBOT_MODEL = "so101";

export const FALLBACK_MODELS: RobotModel[] = [
  { id: "so101", name: "SO-100 / SO-101", kind: "serial", builtin: true },
  { id: "ms6mt", name: "QKM MS6MT", kind: "ethernet", builtin: true },
];

export const modelKindLabel = (kind: RobotModelKind): string =>
  kind === "ethernet"
    ? "以太网 SDK"
    : kind === "other"
      ? "其他连接"
      : "USB TTL 串口";

/** "SO-100 / SO-101 · 串口舵机" style option label. */
export const modelOptionLabel = (m: RobotModel): string =>
  `${m.name} · ${modelKindLabel(m.kind)}`;

/** List models from the backend; keeps the built-in fallback until loaded. */
export const useRobotModels = () => {
  const { baseUrl, fetchWithHeaders } = useApi();
  const [models, setModels] = useState<RobotModel[]>(FALLBACK_MODELS);

  const refresh = useCallback(async () => {
    try {
      const res = await fetchWithHeaders(`${baseUrl}/robot-models`);
      if (!res.ok) return;
      const data = await res.json();
      if (Array.isArray(data.models) && data.models.length > 0) {
        setModels(data.models as RobotModel[]);
      }
    } catch {
      /* keep the fallback list */
    }
  }, [baseUrl, fetchWithHeaders]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return { models, refresh };
};
