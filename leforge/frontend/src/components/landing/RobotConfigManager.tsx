import React, { useState } from "react";
import { useNavigate } from "react-router-dom";
import { useApi } from "@/contexts/ApiContext";
import { useToast } from "@/hooks/use-toast";
import { RobotRecord } from "@/hooks/useRobots";
import { getTeleopMode, setTeleopMode } from "@/lib/teleopMode";
import RobotTile from "./RobotTile";

interface RobotConfigManagerProps {
  selectedName: string | null;
  selectedRecord: RobotRecord | null;
  availableNames: string[];
  isLoading: boolean;
  selectRobot: (name: string) => void;
  createRobot: (name: string, model?: string) => Promise<boolean>;
  deleteRobot: (name: string) => Promise<boolean>;
  emaEnabled: boolean;
  emaAlpha: number;
}

const RobotConfigManager: React.FC<RobotConfigManagerProps> = ({
  selectedName,
  selectedRecord,
  availableNames,
  isLoading,
  selectRobot,
  createRobot,
  deleteRobot,
  emaEnabled,
  emaAlpha,
}) => {
  const navigate = useNavigate();
  const { baseUrl, fetchWithHeaders } = useApi();
  const { toast } = useToast();

  const handleConfigure = (name: string) => {
    navigate("/calibration", { state: { robot_name: name } });
  };

  const startTeleoperation = async (requestBody: Record<string, unknown>, label: string) => {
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
          title: "Teleoperation Started",
          description: data.message || `Started teleoperation for ${label}.`,
        });
        navigate("/teleoperation");
      } else {
        toast({
          title: "Error Starting Teleoperation",
          description: data.message || "Failed to start.",
          variant: "destructive",
        });
      }
    } catch {
      toast({
        title: "Connection Error",
        description: "Could not connect to the backend server.",
        variant: "destructive",
      });
    }
  };

  const handleTeleop = (robot: RobotRecord) => {
    if (robot.model === "ms6mt") {
      navigate("/teleoperation?ms6mt=" + encodeURIComponent(robot.name));
      return;
    }
    void startTeleoperation(
      {
        backend: "hardware",
        leader_port: robot.leader_port,
        follower_port: robot.follower_port,
        leader_config: robot.leader_config,
        follower_config: robot.follower_config,
        ema_alpha: emaEnabled ? emaAlpha : null,
        teleop_mode: getTeleopMode(),
      },
      robot.name,
    );
  };

  const handleSimTeleop = () => {
    if (selectedRecord?.model === "ms6mt") {
      navigate("/teleoperation?simulation=ms6mt");
      return;
    }
    const requestedMode = getTeleopMode();
    const leaderReady = !!selectedRecord?.leader_port && !!selectedRecord.leader_config;
    // Simulation never needs a follower. When no configured leader is available,
    // fall back to direct joint keys instead of blocking the user on the landing page.
    const simMode = requestedMode === "leader" && !leaderReady ? "keyboard_joint" : requestedMode;
    if (simMode !== requestedMode) setTeleopMode(simMode);
    void startTeleoperation(
      {
        backend: "sim",
        leader_port: simMode === "leader" ? selectedRecord?.leader_port ?? "" : "",
        follower_port: "",
        leader_config: simMode === "leader" ? selectedRecord?.leader_config ?? "" : "",
        follower_config: "",
        teleop_mode: simMode,
      },
      simMode === "leader" ? "the SO-101 simulator with leader" : "the SO-101 simulator with keyboard",
    );
  };

  return (
    <RobotTile
      robot={selectedRecord}
      selectedName={selectedName}
      availableNames={availableNames}
      isLoading={isLoading}
      onSelect={selectRobot}
      onCreateNew={createRobot}
      onConfigure={handleConfigure}
      onTeleop={handleTeleop}
      onSimTeleop={handleSimTeleop}
      onDelete={deleteRobot}
    />
  );
};

export default RobotConfigManager;
