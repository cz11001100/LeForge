import React from "react";
import UrdfViewer from "@/components/UrdfViewer";
import { cn } from "@/lib/utils";

interface TeleopStageProps {
  /** Camera panel contents (feed tiles); omit to show the 3D view alone. */
  cameras?: React.ReactNode;
  className?: string;
}

/** The teleoperation page's stage: live 3D robot view plus an optional camera panel. */
const TeleopStage: React.FC<TeleopStageProps> = ({ cameras, className }) => (
  <div className={cn("flex-1 min-h-0 flex flex-col gap-3 lg:flex-row lg:gap-4", className)}>
    <div className="flex-1 min-w-0 min-h-0 overflow-hidden rounded-lg border border-sky-200 bg-sky-50">
      <UrdfViewer />
    </div>
    {cameras ? (
      <div className="shrink-0 lg:w-72 xl:w-80 min-h-0 flex flex-col gap-3 rounded-lg border border-sky-300 bg-sky-100 p-4">
        <h2 className="shrink-0 text-xl font-medium text-slate-800">相机 Cameras</h2>
        <div className="flex-1 min-h-0 flex flex-col gap-3 overflow-y-auto">
          {cameras}
        </div>
      </div>
    ) : null}
  </div>
);

export default TeleopStage;
