import React from "react";
import { Button } from "@/components/ui/button";
import { ArrowLeft } from "lucide-react";
import { cn } from "@/lib/utils";
import UrdfViewer from "../UrdfViewer";
import Logo from "@/components/Logo";

interface VisualizerPanelProps {
  onGoBack: () => void;
  className?: string;
  /** Page heading; REAL uses 遥操作 Teleoperation, SIM uses 仿真 Simulation. */
  title?: string;
  /** Optional content rendered as a column beside the 3D viewer (e.g. a camera panel). */
  viewer?: React.ReactNode;
  rightSlot?: React.ReactNode;
  /** Optional controls rendered on the right side of the header row. */
  headerExtra?: React.ReactNode;
}

const VisualizerPanel: React.FC<VisualizerPanelProps> = ({
  onGoBack,
  className,
  title = "遥操作 Teleoperation",
  viewer,
  rightSlot,
  headerExtra,
}) => {
  return (
    <div
      className={cn(
        "w-full p-2 sm:p-4 space-y-4 lg:space-y-0 lg:space-x-4 flex flex-col lg:flex-row min-h-0",
        className
      )}
    >
      <div className="bg-sky-100 rounded-lg p-4 flex-1 flex flex-col min-h-0">
        <div className="flex flex-wrap items-center gap-2 sm:gap-4 mb-4">
          <Button
            variant="ghost"
            size="icon"
            onClick={onGoBack}
            className="text-slate-600 hover:text-slate-900 hover:bg-sky-200 flex-shrink-0"
          >
            <ArrowLeft className="h-5 w-5" />
          </Button>
          <Logo iconOnly={true} />
          <div className="w-px h-6 bg-sky-200" />
          <h2 className="text-xl font-medium text-slate-800">{title}</h2>
          {headerExtra && <div className="ml-auto flex items-center gap-2">{headerExtra}</div>}
        </div>
        <div className="flex-1 bg-sky-50 rounded border border-sky-200 min-h-[50vh] lg:min-h-0">
          {viewer ?? <UrdfViewer />}
        </div>
      </div>
      {rightSlot && (
        <div className="lg:w-96 flex flex-col shrink-0 min-h-0">{rightSlot}</div>
      )}
    </div>
  );
};

export default VisualizerPanel;
