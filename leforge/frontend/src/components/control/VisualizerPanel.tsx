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
  /** Optional class overrides for the viewer wrapper (e.g. remove its frame). */
  viewerClassName?: string;
  rightSlot?: React.ReactNode;
  bottomSlot?: React.ReactNode;
  /** Optional controls rendered on the right side of the header row. */
  headerExtra?: React.ReactNode;
  forgeTheme?: boolean;
}

const VisualizerPanel: React.FC<VisualizerPanelProps> = ({
  onGoBack,
  className,
  title = "遥操作 Teleoperation",
  viewer,
  viewerClassName,
  rightSlot,
  bottomSlot,
  headerExtra,
  forgeTheme = false,
}) => {
  return (
    <div
      className={cn(
        "w-full p-2 sm:p-4 space-y-4 lg:space-y-0 lg:space-x-4 flex flex-col lg:flex-row min-h-0",
        className
      )}
    >
      <div className={cn("rounded-lg p-4 flex-1 flex flex-col min-h-0", forgeTheme ? "border border-border/60 bg-card/60 backdrop-blur-xl" : "bg-sky-100")}>
        <div className="flex flex-wrap items-center gap-2 sm:gap-4 mb-4">
          <Button
            variant="ghost"
            size="icon"
            onClick={onGoBack}
            className={cn("flex-shrink-0", forgeTheme ? "text-muted-foreground hover:text-foreground hover:bg-accent" : "text-slate-600 hover:text-slate-900 hover:bg-sky-200")}
          >
            <ArrowLeft className="h-5 w-5" />
          </Button>
          <Logo iconOnly={true} />
          <div className={cn("w-px h-6", forgeTheme ? "bg-border" : "bg-sky-200")} />
          <h2 className={cn("text-xl font-medium", forgeTheme ? "text-foreground" : "text-slate-800")}>{title}</h2>
          {headerExtra && <div className="ml-auto flex items-center gap-2">{headerExtra}</div>}
        </div>
        <div className={cn("flex-1 rounded border min-h-[50vh] lg:min-h-0", forgeTheme ? "bg-background/50 border-border/60" : "bg-sky-50 border-sky-200", viewerClassName)}>
          {viewer ?? <UrdfViewer />}
        </div>
        {bottomSlot && <div className="mt-3 shrink-0">{bottomSlot}</div>}
      </div>
      {rightSlot && (
        <div className="lg:w-96 flex flex-col shrink-0 min-h-0">{rightSlot}</div>
      )}
    </div>
  );
};

export default VisualizerPanel;
