import { useEffect, useState } from "react";
import { useApi } from "@/contexts/ApiContext";
import { JointName, URDF_JOINT_TO_MOTOR } from "@/lib/simJoints";

export type MotorAngles = Partial<Record<JointName, number>>;

/**
 * Subscribe to the teleoperation joint broadcasts for the simulation sidebar.
 * Values arrive in radians keyed by URDF joint name and are exposed as motor
 * degrees (gripper stays 0-100) so they match the backend's action units.
 */
export const useJointTelemetry = (enabled = true) => {
  const { wsBaseUrl } = useApi();
  const [motors, setMotors] = useState<MotorAngles>({});
  const [connected, setConnected] = useState(false);
  const [hz, setHz] = useState(0);

  useEffect(() => {
    if (!enabled) return;
    let closed = false;
    let socket: WebSocket | null = null;
    let retryTimer: number | undefined;
    let lastAt = 0;
    let rate = 0;

    const connect = () => {
      if (closed) return;
      try {
        socket = new WebSocket(`${wsBaseUrl}/ws/joint-data`);
      } catch {
        retryTimer = window.setTimeout(connect, 1500);
        return;
      }
      socket.onopen = () => setConnected(true);
      socket.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data) as {
            type?: string;
            joints?: Record<string, number>;
          };
          if (data?.type !== "joint_update" || !data.joints) return;
          const next: MotorAngles = {};
          for (const [urdfName, motor] of Object.entries(URDF_JOINT_TO_MOTOR)) {
            const rad = data.joints[urdfName];
            if (typeof rad === "number" && Number.isFinite(rad)) {
              next[motor] = (rad * 180) / Math.PI;
            }
          }
          setMotors((prev) => ({ ...prev, ...next }));
          const now = performance.now();
          if (lastAt) {
            const dt = (now - lastAt) / 1000;
            if (dt > 0 && dt < 2) {
              const instant = 1 / dt;
              rate = rate ? rate * 0.8 + instant * 0.2 : instant;
              setHz(Math.round(rate * 10) / 10);
            }
          }
          lastAt = now;
        } catch {
          /* ignore malformed frames */
        }
      };
      socket.onclose = () => {
        setConnected(false);
        socket = null;
        if (!closed) retryTimer = window.setTimeout(connect, 1000);
      };
      socket.onerror = () => setConnected(false);
    };

    connect();
    return () => {
      closed = true;
      if (retryTimer) window.clearTimeout(retryTimer);
      if (socket) {
        socket.onclose = null;
        socket.close(1000);
      }
      setConnected(false);
    };
  }, [enabled, wsBaseUrl]);

  return { motors, connected, hz };
};
