import { useState, useEffect, useRef, useCallback } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { NumberInput } from "@/components/ui/number-input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { Switch } from "@/components/ui/switch";
import {
  ArrowLeft,
  Settings,
  Activity,
  CheckCircle,
  XCircle,
  AlertCircle,
  Loader2,
  Play,
  Square,
  Circle,
  Camera,
  ShieldQuestion,
  Scale,
} from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import Logo from "@/components/Logo";
import PortDetectionButton from "@/components/ui/PortDetectionButton";
import PortDetectionModal from "@/components/ui/PortDetectionModal";
import { useApi } from "@/contexts/ApiContext";
import { isMotorRangeComplete } from "@/lib/calibrationTargets";
import CameraConfiguration, {
  CameraConfig,
} from "@/components/recording/CameraConfiguration";

const DISCONTINUITY_ERROR_PREFIX = "Motor discontinuity detected";

interface CalibrationStatus {
  calibration_active: boolean;
  status: string; // "idle", "connecting", "recording", "completed", "error", "stopping"
  device_type: string | null;
  error: string | null;
  message: string;
  step: number;
  total_steps: number;
  current_positions: Record<string, number> | null;
  recorded_ranges: Record<
    string,
    { min: number; max: number; current: number }
  > | null;
}

interface CalibrationRequest {
  device_type: string; // "robot" or "teleop"
  port: string;
  config_file: string;
  robot_name: string | null;
}

interface GravityLiveStatus {
  active: boolean;
  error: string | null;
  gain_deg_per_nm: number;
  hz: number;
  backup_pending?: boolean;
  backup_device?: { port: string; config_file: string } | null;
  recovery?: string | null;
  p_values?: Record<string, {original: number; applied: number}>;
  joints: Record<
    string,
    { deg: number; torque_nm: number; offset_deg: number; requested_offset_deg: number; offset_limited: boolean; position_limited: boolean }
  >;
}

interface RobotRecord {
  name: string;
  leader_port: string;
  follower_port: string;
  leader_config: string;
  follower_config: string;
  cameras: CameraConfig[];
  is_clean: boolean;
}

const Calibration = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const robotName =
    (location.state as { robot_name?: string } | null)?.robot_name ?? null;
  const { toast } = useToast();
  const { baseUrl, fetchWithHeaders } = useApi();

  const consoleRef = useRef<HTMLDivElement>(null);

  const [deviceType, setDeviceType] = useState<string>("teleop");
  const [port, setPort] = useState<string>("");
  const [permissionPassword, setPermissionPassword] = useState<string>("");
  const [permissionBusy, setPermissionBusy] = useState(false);
  const [permissionResult, setPermissionResult] = useState<{
    ok: boolean;
    message: string;
  } | null>(null);
  const [robot, setRobot] = useState<RobotRecord | null>(null);
  const [cameras, setCameras] = useState<CameraConfig[]>([]);
  // Off by default so merely opening the calibration page never grabs a camera.
  // The user explicitly starts a scan, which is when cameras are turned on,
  // enumerated, and the browser permission prompt is requested.
  const [camerasActive, setCamerasActive] = useState(false);
  const cameraSaveTimerRef = useRef<NodeJS.Timeout | null>(null);

  const fetchRobot = useCallback(async (): Promise<RobotRecord | null> => {
    if (!robotName) return null;
    try {
      const res = await fetchWithHeaders(
        `${baseUrl}/robots/${encodeURIComponent(robotName)}`
      );
      if (!res.ok) return null;
      const data = await res.json();
      const r = (data.robot as RobotRecord | null) ?? null;
      setRobot(r);
      return r;
    } catch (e) {
      console.error("Failed to load robot record:", e);
      return null;
    }
  }, [robotName, baseUrl, fetchWithHeaders]);

  // Initial fetch + form prefill on arrival.
  useEffect(() => {
    if (!robotName) return;
    let cancelled = false;
    (async () => {
      const r = await fetchRobot();
      if (!r || cancelled) return;
      // Default to the first incomplete side in the checklist (leader, then follower).
      const defaultDevice = !r.leader_config
        ? "teleop"
        : !r.follower_config
        ? "robot"
        : "teleop";
      setDeviceType(defaultDevice);
      setPort(
        defaultDevice === "teleop"
          ? r.leader_port || ""
          : r.follower_port || ""
      );
      setCameras(r.cameras ?? []);
    })();
    return () => {
      cancelled = true;
    };
  }, [robotName, fetchRobot]);

  // Persist camera changes back to the robot record (debounced).
  const handleCamerasChange = (next: CameraConfig[]) => {
    setCameras(next);
    if (!robotName) return;
    if (cameraSaveTimerRef.current) {
      clearTimeout(cameraSaveTimerRef.current);
    }
    cameraSaveTimerRef.current = setTimeout(async () => {
      try {
        await fetchWithHeaders(
          `${baseUrl}/robots/${encodeURIComponent(robotName)}`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ cameras: next }),
          }
        );
      } catch (e) {
        console.error("Failed to save cameras to robot record:", e);
      }
    }, 500);
  };

  useEffect(() => {
    return () => {
      if (cameraSaveTimerRef.current) {
        clearTimeout(cameraSaveTimerRef.current);
      }
    };
  }, []);

  const [showPortDetection, setShowPortDetection] = useState(false);
  const [detectionRobotType, setDetectionRobotType] = useState<
    "leader" | "follower"
  >("leader");

  const [calibrationStatus, setCalibrationStatus] = useState<CalibrationStatus>(
    {
      calibration_active: false,
      status: "idle",
      device_type: null,
      error: null,
      message: "",
      step: 0,
      total_steps: 1,
      current_positions: null,
      recorded_ranges: null,
    }
  );
  const [isPolling, setIsPolling] = useState(false);

  const [gravityLive, setGravityLive] = useState<GravityLiveStatus>({
    active: false,
    error: null,
    gain_deg_per_nm: 3.0,
    hz: 0,
    joints: {},
  });
  const gravityJoints = ["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"] as const;
  const [jointSettings, setJointSettings] = useState<Record<string, {gain_deg_per_nm: number; zero_deg: number; direction: number; p_coefficient?: number}>>(() => Object.fromEntries(["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"].map(j => [j, {gain_deg_per_nm: 3, zero_deg: 0, direction: 1}])));
  const [gravityBusy, setGravityBusy] = useState(false);
  const [leaderConfigs, setLeaderConfigs] = useState<string[]>([]);
  const [gravityConfig, setGravityConfig] = useState<string>("");
  const gravityActiveRef = useRef(false);
  useEffect(() => {
    gravityActiveRef.current = gravityLive.active;
  }, [gravityLive.active]);

  useEffect(() => {
    let cancelled = false;
    const pull = () => {
      fetchWithHeaders(`${baseUrl}/gravity-live/status`)
        .then((r) => r.json())
        .then((d) => {
          if (!cancelled) setGravityLive(d);
        })
        .catch(() => {});
    };
    pull();
    const id = setInterval(pull, 500);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [baseUrl, fetchWithHeaders]);

  useEffect(() => {
    return () => {
      if (gravityActiveRef.current) {
        fetchWithHeaders(`${baseUrl}/gravity-live/stop`, { method: "POST" }).catch(
          (e) => console.error("Failed to stop gravity compensation on unmount:", e)
        );
      }
    };
  }, [baseUrl, fetchWithHeaders]);

  useEffect(() => {
    let cancelled = false;
    fetchWithHeaders(`${baseUrl}/get-configs`)
      .then((r) => r.json())
      .then((d) => {
        if (cancelled) return;
        const list: string[] = Array.isArray(d?.leader_configs) ? d.leader_configs : [];
        setLeaderConfigs(list);
        setGravityConfig((prev) => prev || list[0] || "");
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [baseUrl, fetchWithHeaders]);

  useEffect(() => {
    if (robot?.leader_config) setGravityConfig(robot.leader_config);
  }, [robot?.leader_config]);

  const gravitySettingsKey = gravityConfig && (deviceType === "teleop" ? port : robot?.leader_port || port)
    ? `leforge:gravity:v1:${encodeURIComponent(gravityConfig.replace(/\.json$/, ""))}:${encodeURIComponent(deviceType === "teleop" ? port : robot?.leader_port || port)}` : "";
  useEffect(() => {
    if (!gravitySettingsKey) return;
    const defaults = Object.fromEntries(["shoulder_pan", "shoulder_lift", "elbow_flex", "wrist_flex", "wrist_roll"].map(j => [j, {gain_deg_per_nm: 3, zero_deg: 0, direction: 1}]));
    try {
      const raw = localStorage.getItem(gravitySettingsKey);
      setJointSettings(raw ? {...defaults, ...JSON.parse(raw)} : defaults);
    } catch { setJointSettings(defaults); }
  }, [gravitySettingsKey]);

  const handleToggleGravityLive = async () => {
    if (gravityBusy) return;
    setGravityBusy(true);
    try {
      if (gravityActiveRef.current) {
        const stopResponse = await fetchWithHeaders(`${baseUrl}/gravity-live/stop`, { method: "POST" });
        if (!stopResponse.ok) { const d = await stopResponse.json(); throw new Error(d.detail || "停止失败"); }
        toast({ title: "重力补偿", description: "已停止" });
      } else {
        const configFile = (gravityConfig || robot?.leader_config || "").replace(/\.json$/, "");
        const leaderPort =
          deviceType === "teleop" ? port : robot?.leader_port || port;
        if (gravitySettingsKey) localStorage.setItem(gravitySettingsKey, JSON.stringify(jointSettings));
        const res = await fetchWithHeaders(`${baseUrl}/gravity-live/start`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            port: leaderPort,
            config_file: configFile,
            joint_settings: jointSettings,
          }),
        });
        const data = await res.json();
        if (!res.ok) {
          throw new Error(data?.detail || data?.message || "启动失败");
        }
        toast({ title: "重力补偿", description: data.message || "已启动" });
      }
    } catch (e) {
      toast({
        title: "重力补偿失败",
        description: e instanceof Error ? e.message : String(e),
        variant: "destructive",
      });
    } finally {
      setGravityBusy(false);
    }
  };



  // Mirror calibration_active into a ref so the unmount cleanup below can read
  // the latest value without re-firing on every status change.
  const calibrationActiveRef = useRef(false);
  useEffect(() => {
    calibrationActiveRef.current = calibrationStatus.calibration_active;
  }, [calibrationStatus.calibration_active]);

  // If the user leaves this page (back arrow, browser back, programmatic nav)
  // while calibration is running, the backend singleton stays active and the
  // next Start request fails with "Calibration already active". Stop it on
  // unmount as a catch-all.
  useEffect(() => {
    return () => {
      if (calibrationActiveRef.current) {
        fetchWithHeaders(`${baseUrl}/stop-calibration`, { method: "POST" }).catch(
          (e) => console.error("Failed to stop calibration on unmount:", e)
        );
      }
    };
  }, [baseUrl, fetchWithHeaders]);

  const pollStatus = async () => {
    try {
      const response = await fetchWithHeaders(`${baseUrl}/calibration-status`);
      if (response.ok) {
        const status = await response.json();
        setCalibrationStatus(status);

        if (
          !status.calibration_active &&
          (status.status === "completed" ||
            status.status === "error" ||
            status.status === "idle")
        ) {
          setIsPolling(false);
        }
      }
    } catch (error) {
      console.error("Error polling status:", error);
    }
  };

  const handleStartCalibration = async () => {
    if (!robotName) {
      toast({
        title: "No robot selected",
        description: "Open Calibration from a robot's gear icon on the Landing page.",
        variant: "destructive",
      });
      return;
    }
    if (!port) {
      toast({
        title: "Missing port",
        description: "Set the device's serial port before starting.",
        variant: "destructive",
      });
      return;
    }

    const request: CalibrationRequest = {
      device_type: deviceType,
      port: port,
      config_file: robotName,
      robot_name: robotName,
    };

    // Optimistically mark as active so the unmount cleanup will fire even if
    // the user navigates away before the backend reports calibration_active=true.
    // Reverted below if the start request fails.
    calibrationActiveRef.current = true;

    try {
      const response = await fetchWithHeaders(`${baseUrl}/start-calibration`, {
        method: "POST",
        body: JSON.stringify(request),
      });

      const result = await response.json();

      if (result.success) {
        toast({
          title: "Calibration Started",
          description: `Calibration started for ${deviceType}`,
        });
        setIsPolling(true);
      } else {
        calibrationActiveRef.current = false;
        toast({
          title: "Calibration Failed",
          description: result.message || "Failed to start calibration",
          variant: "destructive",
        });
      }
    } catch (error) {
      calibrationActiveRef.current = false;
      console.error("Error starting calibration:", error);
      toast({
        title: "Error",
        description: "Failed to start calibration",
        variant: "destructive",
      });
    }
  };

  const handleStopCalibration = async () => {
    try {
      const response = await fetchWithHeaders(`${baseUrl}/stop-calibration`, {
        method: "POST",
      });

      const result = await response.json();

      if (result.success) {
        // The 200ms polling interval will pick up the stopped state.
        toast({
          title: "Calibration Stopped",
          description: "Calibration has been stopped",
        });
      } else {
        toast({
          title: "Error",
          description: result.message || "Failed to stop calibration",
          variant: "destructive",
        });
      }
    } catch (error) {
      console.error("Error stopping calibration:", error);
      toast({
        title: "Error",
        description: "Failed to stop calibration",
        variant: "destructive",
      });
    }
  };

  const handleCompleteStep = async () => {
    if (!calibrationStatus.calibration_active) return;

    try {
      const response = await fetchWithHeaders(
        `${baseUrl}/complete-calibration-step`,
        { method: "POST" }
      );

      const data = await response.json();

      if (data.success) {
        toast({
          title: "Step Completed",
          description: data.message,
        });
      } else {
        toast({
          title: "Step Failed",
          description: data.message || "Could not complete step",
          variant: "destructive",
        });
      }
    } catch (error) {
      console.error("Error completing step:", error);
      toast({
        title: "Error",
        description: "Could not complete calibration step",
        variant: "destructive",
      });
    }
  };

  useEffect(() => {
    if (!isPolling) return;
    // Single stable interval. Reads calibration_active from the ref each tick so
    // the interval doesn't tear down/recreate on every status change.
    pollStatus();
    const interval = setInterval(() => {
      pollStatus();
    }, 200);
    return () => clearInterval(interval);
    // pollStatus is stable enough — it only reads via fetchWithHeaders + setState.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [isPolling]);

  // Load default port when device type changes (skip when arriving from a tile —
  // the robot-record prefill above wins)
  useEffect(() => {
    const loadDefaultPort = async () => {
      if (!deviceType) return;
      if (robotName) return;

      try {
        const robotType = deviceType === "robot" ? "follower" : "leader";
        const response = await fetchWithHeaders(
          `${baseUrl}/robot-port/${robotType}`
        );
        const data = await response.json();
        if (data.status === "success") {
          const portToUse = data.saved_port || data.default_port;
          if (portToUse) {
            setPort(portToUse);
          }
        }
      } catch (error) {
        console.error("Error loading default port:", error);
      }
    };

    loadDefaultPort();
  }, [deviceType, robotName, baseUrl, fetchWithHeaders]);

  const handleDeviceTypeChange = (next: string) => {
    setDeviceType(next);
    if (!robot) return;
    setPort(
      next === "teleop" ? robot.leader_port || "" : robot.follower_port || ""
    );
  };

  // Refresh the robot record when a calibration completes so the checklist
  // flips to ✓ for the side that was just saved, and advance Device Type to
  // the next still-incomplete side (or stay on the current side if both done).
  useEffect(() => {
    if (calibrationStatus.status !== "completed") return;
    (async () => {
      const r = await fetchRobot();
      if (!r) return;
      const nextDevice = !r.leader_config
        ? "teleop"
        : !r.follower_config
        ? "robot"
        : "teleop";
      setDeviceType(nextDevice);
      setPort(
        nextDevice === "teleop"
          ? r.leader_port || ""
          : r.follower_port || ""
      );
    })();
  }, [calibrationStatus.status, fetchRobot]);

  const handlePortDetection = () => {
    const robotType = deviceType === "robot" ? "follower" : "leader";
    setDetectionRobotType(robotType);
    setShowPortDetection(true);
  };

  // A re-plugged arm comes back root:dialout 0660, so every connect fails on
  // permissions. Run the chmod here instead of making the user open a terminal;
  // the password goes to this one request and is cleared either way.
  const handleFixPortPermission = async () => {
    if (!port || !permissionPassword || permissionBusy) return;
    setPermissionBusy(true);
    setPermissionResult(null);
    try {
      const res = await fetchWithHeaders(`${baseUrl}/fix-port-permission`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ port, password: permissionPassword }),
      });
      const data = await res.json();
      setPermissionResult({
        ok: !!data.success,
        message: data.message || "Failed to change permissions.",
      });
    } catch {
      setPermissionResult({
        ok: false,
        message: "Could not reach the backend server.",
      });
    } finally {
      setPermissionPassword("");
      setPermissionBusy(false);
    }
  };

  // Write the port for the current side straight into the robot record, so a
  // re-detected USB port (which shuffles on reboot/reconnect) sticks without
  // needing a full re-calibration. Mirrors the camera write-back above.
  const persistPort = useCallback(
    async (nextPort: string) => {
      if (!robotName || !nextPort) return;
      const field = deviceType === "robot" ? "follower_port" : "leader_port";
      // Skip redundant writes when the value already matches the record.
      if (robot && robot[field] === nextPort) return;
      try {
        const res = await fetchWithHeaders(
          `${baseUrl}/robots/${encodeURIComponent(robotName)}`,
          {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ [field]: nextPort }),
          }
        );
        const data = await res.json();
        if (data.robot) setRobot(data.robot);
      } catch (e) {
        console.error("Failed to save port to robot record:", e);
      }
    },
    [robotName, deviceType, robot, baseUrl, fetchWithHeaders]
  );

  const handlePortDetected = (detectedPort: string) => {
    setPort(detectedPort);
    persistPort(detectedPort);
  };

  const getStatusDisplay = () => {
    switch (calibrationStatus.status) {
      case "idle":
        return {
          color: "bg-sky-300",
          icon: <Settings className="w-4 h-4" />,
          text: "Idle",
        };
      case "connecting":
        return {
          color: "bg-yellow-500",
          icon: <Loader2 className="w-4 h-4 animate-spin" />,
          text: "Connecting",
        };
      case "recording":
        return {
          color: "bg-purple-500",
          icon: <Activity className="w-4 h-4" />,
          text: "Recording Ranges",
        };
      case "completed":
        return {
          color: "bg-green-500",
          icon: <CheckCircle className="w-4 h-4" />,
          text: "Completed",
        };
      case "error":
        return {
          color: "bg-red-500",
          icon: <XCircle className="w-4 h-4" />,
          text: "Error",
        };
      case "stopping":
        return {
          color: "bg-orange-500",
          icon: <Square className="w-4 h-4" />,
          text: "Stopping",
        };
      default:
        return {
          color: "bg-sky-300",
          icon: <Settings className="w-4 h-4" />,
          text: "Unknown",
        };
    }
  };

  const statusDisplay = getStatusDisplay();

  return (
    <div className="leforge-page min-h-screen text-slate-900 p-4 lg:p-8">
      <div className="max-w-[1200px] mx-auto">
        <div className="flex items-center gap-4 mb-6">
          <Button
            variant="ghost"
            size="icon"
            onClick={() => navigate(-1)}
            className="text-slate-600 hover:text-slate-900 hover:bg-sky-200"
          >
            <ArrowLeft className="w-5 h-5" />
          </Button>
          <div className="flex items-center gap-3">
            <Logo iconOnly />
            <h1 className="text-3xl font-bold">
              {robotName ? `标定 Calibrate "${robotName}"` : "设备标定 Device Calibration"}
            </h1>
          </div>
        </div>

        {!robotName && (
          <Alert className="mb-6 bg-amber-100 border-amber-300 text-amber-700">
            <AlertCircle className="h-4 w-4" />
            <AlertDescription>
              Open Calibration from a robot's gear icon on the Landing page.
              Each robot has its own calibration; running this page directly is
              not supported.
            </AlertDescription>
          </Alert>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <Card className="bg-sky-50/70 border-sky-300 backdrop-blur-sm">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-slate-800">
                <Settings className="w-5 h-5 text-blue-700" />
                配置 Configuration
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-6">
              <div className="space-y-2">
                <Label
                  htmlFor="deviceType"
                  className="text-sm font-medium text-slate-700"
                >
                  Device Type *
                </Label>
                <Select
                  value={deviceType}
                  onValueChange={handleDeviceTypeChange}
                >
                  <SelectTrigger className="bg-sky-200 border-sky-300 text-slate-900 rounded-md">
                    <SelectValue placeholder="Select device type" />
                  </SelectTrigger>
                  <SelectContent className="bg-sky-50 border-sky-300 text-slate-900">
                    <SelectItem value="teleop" className="hover:bg-sky-200">
                      Teleoperator (Leader)
                    </SelectItem>
                    <SelectItem value="robot" className="hover:bg-sky-200">
                      Robot (Follower)
                    </SelectItem>
                  </SelectContent>
                </Select>
              </div>

              <div className="space-y-2">
                <Label
                  htmlFor="port"
                  className="text-sm font-medium text-slate-700"
                >
                  Port *
                </Label>
                <div className="flex gap-2">
                  <Input
                    id="port"
                    value={port}
                    onChange={(e) => setPort(e.target.value)}
                    onBlur={(e) => persistPort(e.target.value)}
                    placeholder="/dev/tty.usbmodem..."
                    className="bg-sky-200 border-sky-300 text-slate-900 rounded-md flex-1"
                  />
                  <PortDetectionButton
                    onClick={handlePortDetection}
                    robotType={deviceType === "robot" ? "follower" : "leader"}
                    className="border-sky-300 hover:border-blue-500 text-slate-600 hover:text-blue-700 bg-sky-200 hover:bg-sky-200"
                  />
                </div>
              </div>

              <Separator className="bg-sky-200" />

              <div className="flex flex-col gap-3">
                {!calibrationStatus.calibration_active ? (
                  <Button
                    onClick={handleStartCalibration}
                    className="w-full bg-blue-600 hover:bg-blue-700 text-white rounded-full py-6 text-lg"
                    disabled={!robotName || !deviceType || !port}
                  >
                    <Play className="w-5 h-5 mr-2" />
                    Start Calibration
                  </Button>
                ) : (
                  <Button
                    onClick={handleStopCalibration}
                    variant="destructive"
                    className="w-full rounded-full py-6 text-lg"
                  >
                    <Square className="w-5 h-5 mr-2" />
                    Cancel Calibration
                  </Button>
                )}
              </div>

              {robot && (
                <div className="space-y-2 pt-2">
                  <div className="text-sm font-medium text-slate-700">
                    Robot calibration
                  </div>
                  <div className="flex items-center gap-2 text-sm">
                    {robot.leader_config ? (
                      <CheckCircle className="w-4 h-4 text-green-700" />
                    ) : (
                      <Circle className="w-4 h-4 text-slate-600" />
                    )}
                    <span
                      className={
                        robot.leader_config ? "text-slate-800" : "text-slate-600"
                      }
                    >
                      Leader (Teleoperator)
                    </span>
                  </div>
                  <div className="flex items-center gap-2 text-sm">
                    {robot.follower_config ? (
                      <CheckCircle className="w-4 h-4 text-green-700" />
                    ) : (
                      <Circle className="w-4 h-4 text-slate-600" />
                    )}
                    <span
                      className={
                        robot.follower_config
                          ? "text-slate-800"
                          : "text-slate-600"
                      }
                    >
                      Follower (Robot)
                    </span>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>

          <Card className="bg-sky-50/70 border-sky-300 backdrop-blur-sm">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-slate-800">
                <Activity className="w-5 h-5 text-teal-700" />
                状态 Status
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <div className="flex items-center justify-between p-3 bg-sky-100/70 rounded-md">
                <span className="text-slate-700">Status:</span>
                <Badge
                  className={`${statusDisplay.color} text-slate-900 rounded-md`}
                >
                  {statusDisplay.icon}
                  <span className="ml-2">{statusDisplay.text}</span>
                </Badge>
              </div>

              <div className="bg-sky-100/70 p-4 rounded-lg border border-sky-300 space-y-3">
                <h4 className="font-semibold text-slate-800 flex items-center gap-2">
                  <Scale className="w-4 h-4 text-purple-700" />
                  重力补偿 Gravity compensation
                </h4>

                <div className="space-y-1">
                  <Label className="text-sm font-medium text-slate-700">
                    标定 Config
                  </Label>
                  <Select
                    value={gravityConfig}
                    onValueChange={setGravityConfig}
                    disabled={gravityLive.active}
                  >
                    <SelectTrigger className="bg-sky-200 border-sky-300 text-slate-900 rounded-md">
                      <SelectValue placeholder="选择标定…" />
                    </SelectTrigger>
                    <SelectContent className="bg-sky-50 border-sky-300 text-slate-900">
                      {leaderConfigs.map((c) => (
                        <SelectItem key={c} value={c}>
                          {c.replace(/\.json$/, "")}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                </div>

                <p className="text-xs text-slate-600">模型角 = 方向 ×（舵机角 − 零位）。设置在启动时生效；先托住机械臂并验证方向。</p>
                {gravityJoints.map((joint) => (
                  <div key={joint} className="grid grid-cols-4 gap-1 text-xs items-center">
                    <span>{joint}</span>
                    {(["gain_deg_per_nm", "zero_deg"] as const).map((field) => (
                      <label key={field}>{field === "zero_deg" ? "零位 °" : "增益 °/N·m"}
                        <NumberInput integer={false} value={jointSettings[joint][field]} disabled={gravityLive.active} onChange={(v) => { if (v !== undefined) setJointSettings(prev => ({...prev, [joint]: {...prev[joint], [field]: v}})); }} />
                      </label>
                    ))}
                    <label>方向<select disabled={gravityLive.active} value={jointSettings[joint].direction} onChange={e => setJointSettings(prev => ({...prev, [joint]: {...prev[joint], direction: Number(e.target.value)}}))}><option value={1}>+1</option><option value={-1}>-1</option></select></label>
                  </div>
                ))}
                <p className="text-xs text-slate-600">可选：设置承重关节的舵机 P 系数（1–255）；留空保持原值。原值会备份，停止后恢复。先设置一个关节。</p>
                {(["shoulder_lift", "elbow_flex", "wrist_flex"] as const).map(joint => (
                  <label key={joint} className="flex gap-2 text-xs items-center">{joint} P
                    <input type="number" min={1} max={255} step={1} disabled={gravityLive.active} value={jointSettings[joint].p_coefficient ?? ""} placeholder="不修改" className="w-24 bg-sky-200 rounded p-1" onChange={e => { const value = e.target.value; setJointSettings(prev => ({...prev, [joint]: {...prev[joint], p_coefficient: value === "" ? undefined : Number(value)}})); }} />
                  </label>
                ))}
                {gravityLive.recovery && <p className="text-xs">{gravityLive.recovery}</p>}
                {Object.entries(gravityLive.p_values ?? {}).map(([joint, v]) => <p key={joint} className="text-xs">{joint} P：原值 {v.original} → 设置值 {v.applied}</p>)}
                {gravityLive.backup_pending && !gravityLive.active && <div className="text-sm text-red-700">存在待恢复备份：{gravityLive.backup_device?.port} / {gravityLive.backup_device?.config_file}。请确认连接的是原机械臂，托住机械臂后点击恢复。
                  <Button disabled={gravityBusy || gravityLive.active} onClick={async () => {
                    setGravityBusy(true);
                    try {
                      const res = await fetchWithHeaders(`${baseUrl}/gravity-live/start`, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({port: deviceType === "teleop" ? port : robot?.leader_port || port, config_file:(gravityConfig || robot?.leader_config || "").replace(/\.json$/, ""), restore_only:true})});
                      const data = await res.json(); if (!res.ok) throw new Error(data.detail || "恢复失败");
                      toast({title:"正在恢复", description:"请查看恢复状态"});
                    } catch (e) { toast({title:"恢复失败", description:e instanceof Error ? e.message : String(e), variant:"destructive"}); } finally { setGravityBusy(false); }
                  }}>恢复原参数</Button></div>}
                <div className="flex items-end gap-2">
                  <Button
                    onClick={handleToggleGravityLive}
                    disabled={gravityBusy || (gravityLive.backup_pending && !gravityLive.active)}
                    className={`shrink-0 rounded-md ${
                      gravityLive.active
                        ? "bg-red-500 hover:bg-red-600 text-white"
                        : "bg-purple-600 hover:bg-purple-700 text-white"
                    }`}
                  >
                    {gravityBusy ? (
                      <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                    ) : (
                      <Play className="w-4 h-4 mr-2" />
                    )}
                    {gravityLive.active ? "停止 Stop" : "启动 Start"}
                  </Button>
                </div>

                {gravityLive.error && (
                  <Alert className="bg-red-100 border-red-300 text-red-700">
                    <XCircle className="h-4 w-4" />
                    <AlertDescription>{gravityLive.error}</AlertDescription>
                  </Alert>
                )}

                {gravityLive.active && (
                  <div className="space-y-1 text-sm text-slate-700 font-mono">
                    {Object.entries(gravityLive.joints).map(([joint, j]) => (
                      <div key={joint} className="flex justify-between">
                        <span>{joint}</span>
                        <span>
                          {j.torque_nm.toFixed(2)} N·m · 偏置{" "}
                          {j.offset_deg.toFixed(2)}°（请求 {(j.requested_offset_deg ?? j.offset_deg).toFixed(2)}°）{j.offset_limited ? " · 偏置限幅" : ""}{j.position_limited ? " · 位置限幅" : ""}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {calibrationStatus.status === "recording" &&
                calibrationStatus.recorded_ranges && (
                  <div className="space-y-3">
                    <div className="flex items-center gap-2">
                      <Activity className="w-4 h-4 text-purple-700" />
                      <span className="text-sm font-medium text-slate-700">
                        Live Position Data
                      </span>
                    </div>
                    <div className="bg-sky-50 rounded-lg p-4 border border-sky-300">
                      <div className="space-y-3">
                        {Object.entries(calibrationStatus.recorded_ranges).map(
                          ([motor, range]) => {
                            const totalRange = range.max - range.min;
                            const currentOffset = range.current - range.min;
                            const progressPercent =
                              totalRange > 0
                                ? (currentOffset / totalRange) * 100
                                : 50;
                            const rangeComplete = isMotorRangeComplete(
                              calibrationStatus.device_type,
                              motor,
                              totalRange
                            );

                            return (
                              <div key={motor} className="space-y-2">
                                <div className="flex items-center justify-between">
                                  <div className="flex items-center gap-2">
                                    <span className="text-slate-900 font-semibold text-sm">
                                      {motor}
                                    </span>
                                    {rangeComplete && (
                                      <CheckCircle
                                        className="w-4 h-4 text-green-700"
                                        aria-label="Range complete"
                                      />
                                    )}
                                  </div>
                                  <span className="text-slate-700 text-xs font-mono">
                                    {range.current}
                                  </span>
                                </div>
                                <div className="relative">
                                  <div className="w-full bg-sky-200 rounded-full h-3">
                                    <div
                                      className="bg-sky-300 h-3 rounded-full relative"
                                      style={{ width: "100%" }}
                                    >
                                      <div
                                        className={`absolute top-0 w-1 h-3 rounded-full transition-all duration-100 ${
                                          rangeComplete
                                            ? "bg-green-400"
                                            : "bg-yellow-400"
                                        }`}
                                        style={{
                                          left: `${Math.max(
                                            0,
                                            Math.min(100, progressPercent)
                                          )}%`,
                                          transform: "translateX(-50%)",
                                        }}
                                      />
                                    </div>
                                  </div>
                                  <div className="flex justify-between text-xs text-slate-600 mt-1">
                                    <span>{range.min}</span>
                                    <span>{range.max}</span>
                                  </div>
                                </div>
                              </div>
                            );
                          }
                        )}
                      </div>
                    </div>
                  </div>
                )}

              {calibrationStatus.status === "connecting" && (
                <Alert className="bg-yellow-100 border-yellow-300 text-yellow-700">
                  <AlertCircle className="h-4 w-4" />
                  <AlertDescription>
                    Connecting to the device. Please ensure it's connected.
                  </AlertDescription>
                </Alert>
              )}

              {calibrationStatus.status === "recording" && (() => {
                const ranges = calibrationStatus.recorded_ranges ?? {};
                const motors = Object.entries(ranges);
                const allComplete =
                  motors.length > 0 &&
                  motors.every(([motor, range]) =>
                    isMotorRangeComplete(
                      calibrationStatus.device_type,
                      motor,
                      range.max - range.min
                    )
                  );
                return (
                  <div className="space-y-3">
                    <div className="flex justify-center">
                      <Button
                        onClick={handleCompleteStep}
                        disabled={!calibrationStatus.calibration_active}
                        className={`px-8 py-3 rounded-full transition-colors ${
                          allComplete
                            ? "bg-green-600 hover:bg-green-700"
                            : "bg-orange-500 hover:bg-orange-600"
                        }`}
                      >
                        {allComplete ? (
                          <CheckCircle className="w-4 h-4 mr-2" />
                        ) : (
                          <AlertCircle className="w-4 h-4 mr-2" />
                        )}
                        Save Calibration
                      </Button>
                    </div>
                    <Alert className="bg-purple-100 border-purple-300 text-purple-700">
                      <Activity className="h-4 w-4" />
                      <AlertDescription>
                        <strong>Important:</strong> Move EACH joint through its
                        full range. A check appears next to each joint once its
                        range is wide enough.
                      </AlertDescription>
                    </Alert>
                  </div>
                );
              })()}

              {calibrationStatus.status === "completed" && (
                <Alert className="bg-green-100 border-green-300 text-green-700">
                  <CheckCircle className="h-4 w-4" />
                  <AlertDescription>
                    Calibration completed successfully!
                  </AlertDescription>
                </Alert>
              )}

              {calibrationStatus.status === "error" &&
                calibrationStatus.error &&
                (calibrationStatus.error.startsWith(
                  DISCONTINUITY_ERROR_PREFIX
                ) ? (
                  <Alert className="bg-red-100 border-red-300 text-red-700">
                    <XCircle className="h-4 w-4" />
                    <AlertDescription>
                      <div className="font-semibold text-base mb-1">
                        Motor discontinuity detected
                      </div>
                      <div>
                        Make sure to start the calibration with the robot in a
                        middle position — all joints in the middle of their
                        ranges.
                      </div>
                    </AlertDescription>
                  </Alert>
                ) : (
                  <Alert className="bg-red-100 border-red-300 text-red-700">
                    <XCircle className="h-4 w-4" />
                    <AlertDescription>
                      <strong>Error:</strong> {calibrationStatus.error}
                    </AlertDescription>
                  </Alert>
                ))}

              <div className="bg-sky-100/70 p-4 rounded-lg border border-sky-300 space-y-3">
                <h4 className="font-semibold text-slate-800 flex items-center gap-2">
                  <ShieldQuestion className="w-4 h-4 text-blue-700" />
                  端口权限 Port permission
                </h4>

                <div className="flex items-center gap-2 text-sm">
                  <code className="bg-sky-50 border border-sky-300 rounded-md px-2 py-1 text-slate-800">
                    sudo chmod 666
                  </code>
                  <span className="font-mono text-slate-800 truncate">
                    {port || "—"}
                  </span>
                </div>

                <div className="space-y-2">
                  <Label
                    htmlFor="sudoPassword"
                    className="text-sm font-medium text-slate-700"
                  >
                    sudo 密码
                  </Label>
                  <Input
                    id="sudoPassword"
                    type="password"
                    value={permissionPassword}
                    onChange={(e) => setPermissionPassword(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") handleFixPortPermission();
                    }}
                    autoComplete="off"
                    className="bg-sky-200 border-sky-300 text-slate-900 rounded-md"
                  />
                </div>

                <Button
                  onClick={handleFixPortPermission}
                  disabled={!port || !permissionPassword || permissionBusy}
                  variant="secondary"
                  className="w-full bg-sky-200 hover:bg-sky-300 text-slate-900 rounded-md"
                >
                  {permissionBusy ? (
                    <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                  ) : (
                    <Play className="w-4 h-4 mr-2" />
                  )}
                  执行 Run
                </Button>

                {permissionResult && (
                  <Alert
                    className={
                      permissionResult.ok
                        ? "bg-green-100 border-green-300 text-green-700"
                        : "bg-red-100 border-red-300 text-red-700"
                    }
                  >
                    {permissionResult.ok ? (
                      <CheckCircle className="h-4 w-4" />
                    ) : (
                      <XCircle className="h-4 w-4" />
                    )}
                    <AlertDescription>{permissionResult.message}</AlertDescription>
                  </Alert>
                )}
              </div>
            </CardContent>
          </Card>
        </div>

        {robotName && (
          <Card className="bg-sky-50/70 border-sky-300 backdrop-blur-sm mt-6">
            <CardHeader className="flex-row items-center justify-between space-y-0">
              <CardTitle className="flex items-center gap-2 text-slate-800">
                <Settings className="w-5 h-5 text-blue-700" />
                已连接相机 Attached cameras
              </CardTitle>
              <div className="flex items-center gap-2">
                <Label
                  htmlFor="cameras-toggle"
                  className="text-sm text-slate-600 cursor-pointer"
                >
                  {camerasActive ? "On" : "Off"}
                </Label>
                <Switch
                  id="cameras-toggle"
                  checked={camerasActive}
                  onCheckedChange={setCamerasActive}
                  className="data-[state=checked]:bg-green-500"
                  aria-label="Turn cameras on or off"
                />
              </div>
            </CardHeader>
            <CardContent>
              {camerasActive ? (
                <CameraConfiguration
                  cameras={cameras}
                  onCamerasChange={handleCamerasChange}
                />
              ) : (
                <div className="rounded-lg border border-sky-300 bg-sky-100/60 p-6 text-center space-y-3">
                  <Camera className="w-10 h-10 mx-auto text-slate-600" />
                  <div className="space-y-1">
                    <p className="text-slate-800 font-medium">Cameras are off</p>
                    <p className="text-sm text-slate-600 max-w-md mx-auto">
                      Turn cameras on to scan for connected devices and preview
                      them. The browser may briefly open a camera to read device
                      labels, and configured cameras stay active while previews
                      are visible; your browser will ask for camera permission.
                      Nothing is recorded.
                    </p>
                    {cameras.length > 0 && (
                      <p className="text-xs text-slate-600 pt-1">
                        {cameras.length} camera
                        {cameras.length === 1 ? "" : "s"} saved to this robot.
                      </p>
                    )}
                  </div>
                  <p className="flex items-center justify-center gap-1.5 text-xs text-slate-600">
                    <ShieldQuestion className="w-3.5 h-3.5" />
                    You'll be asked to grant camera access.
                  </p>
                </div>
              )}
            </CardContent>
          </Card>
        )}
      </div>

      <PortDetectionModal
        open={showPortDetection}
        onOpenChange={setShowPortDetection}
        robotType={detectionRobotType}
        onPortDetected={handlePortDetected}
      />
    </div>
  );
};

export default Calibration;
