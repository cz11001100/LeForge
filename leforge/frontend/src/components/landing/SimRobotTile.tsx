import React, { useState } from "react";
import { Bot } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { modelOptionLabel, useRobotModels, type RobotModel } from "@/lib/robotModels";
import RobotModelImportDialog from "@/components/RobotModelImportDialog";

interface SimRobotTileProps {
  model: string;
  onModelChange: (model: string) => void;
  onTeleop: () => void;
}

/** SIM-board Robot tile: pick the simulated arm model, no calibration/ports. */
const SimRobotTile: React.FC<SimRobotTileProps> = ({ model, onModelChange, onTeleop }) => {
  const { models, refresh: refreshModels } = useRobotModels();
  const [importOpen, setImportOpen] = useState(false);
  const options: RobotModel[] = models.some((m) => m.id === model)
    ? models
    : [...models, { id: model, name: model, kind: "serial" }];
  return (
    <div className="forge-tile flex flex-col gap-2 relative">
      <div className="flex items-center gap-1.5 h-10">
        <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-slate-100">
          <Bot className="h-4 w-4 text-slate-700" />
        </span>
        <h3 className="font-semibold text-lg tracking-tight text-left whitespace-nowrap min-[1800px]:text-[15px]">机器人 Robot</h3>
      </div>

      <div className="flex items-stretch gap-2">
        <div className="min-w-0 flex-1">
          <Select
            value={model}
            onValueChange={(value) => {
              if (value === "__import__") {
                setImportOpen(true);
                return;
              }
              onModelChange(value);
            }}
          >
            <SelectTrigger className="bg-sky-50 border-sky-300 px-2 text-xs text-slate-900 hover:bg-sky-200">
              <SelectValue />
            </SelectTrigger>
            <SelectContent className="bg-sky-50 border-sky-300 text-slate-900">
              {options.map((m) => (
                <SelectItem key={m.id} value={m.id}>
                  {modelOptionLabel(m)}
                </SelectItem>
              ))}
              <SelectItem value="__import__">＋ 新建机械臂型号…</SelectItem>
            </SelectContent>
          </Select>
        </div>

        <Button
          onClick={onTeleop}
          className="shrink-0 bg-yellow-500 hover:bg-yellow-600 text-[#1b1405]"
        >
          Teleoperation
        </Button>
      </div>
      <RobotModelImportDialog
        open={importOpen}
        onOpenChange={setImportOpen}
        onImported={async (m) => {
          await refreshModels();
          onModelChange(m.id);
        }}
      />
    </div>
  );
};

export default SimRobotTile;
