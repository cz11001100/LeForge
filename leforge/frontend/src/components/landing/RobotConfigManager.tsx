import { realRobotWorkflow } from "@/lib/robotWorkflows";
import React from "react";
import { useNavigate } from "react-router-dom";
import { useApi } from "@/contexts/ApiContext";
import { useToast } from "@/hooks/use-toast";
import { RobotRecord } from "@/hooks/useRobots";
import { getTeleopMode } from "@/lib/teleopMode";
import { startTeleoperation } from "@/lib/teleopStart";
import RobotTile from "./RobotTile";

interface RobotConfigManagerProps {
  selectedName: string | null;
  selectedRecord: RobotRecord | null;
  availableNames: string[];
  records: Record<string, RobotRecord>;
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
  records,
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

  const deps = { baseUrl, fetchWithHeaders, navigate, toast };

  const handleConfigure = (name: string) => {
    navigate("/calibration", { state: { robot_name: name } });
  };

  const handleTeleop = (robot: RobotRecord) => {
    if (robot.teleop_type === "pico") {
      toast({ title: "PICO 遥操尚未启用", description: "请先在标定页面使用 PICO 输入预览。", variant: "destructive" });
      return;
    }
    if (realRobotWorkflow(robot.model) === "ms6mt") {
      navigate("/teleoperation?ms6mt=" + encodeURIComponent(robot.name));
      return;
    }
    if (realRobotWorkflow(robot.model) !== "so101") {
      toast({ title: "当前型号尚未接入遥操作", variant: "destructive" });
      return;
    }
    void startTeleoperation(
      deps,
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

  return (
    <RobotTile
      robot={selectedRecord}
      selectedName={selectedName}
      availableNames={availableNames}
      records={records}
      isLoading={isLoading}
      onSelect={selectRobot}
      onCreateNew={createRobot}
      onConfigure={handleConfigure}
      onTeleop={handleTeleop}
      onGravityComp={() => navigate("/gravity-comp", { state: { leader_port: selectedRecord?.leader_port, leader_config: selectedRecord?.leader_config } })}
      onDelete={deleteRobot}
    />
  );
};

export default RobotConfigManager;
