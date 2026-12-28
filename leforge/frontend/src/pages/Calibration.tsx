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
  Plus,
} from "lucide-react";
import { useToast } from "@/hooks/use-toast";
import Logo from "@/components/Logo";
import PortDetectionButton from "@/components/ui/PortDetectionButton";
import PortDetectionModal from "@/components/ui/PortDetectionModal";
import { useApi } from "@/contexts/ApiContext";
import {
  DEFAULT_ROBOT_MODEL,
  modelOptionLabel,
  useRobotModels,
  type RobotModel,
  type RobotModelKind,
} from "@/lib/robotModels";
import RobotModelImportDialog from "@/components/RobotModelImportDialog";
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

interface RobotRecord {
  model?: string;
  name: string;
  leader_port: string;
  follower_port: string;
  leader_config: string;
  follower_config: string;
  cameras: CameraConfig[];
  is_clean: boolean;
}

function CalibrationCard({ status = false, children }: { status?: boolean; children: React.ReactNode }) {
  return (
    <Card className="bg-sky-50/70 border-sky-300 backdrop-blur-sm">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-slate-800">
          {status ? <Activity className="w-5 h-5 text-teal-700" /> : <Settings className="w-5 h-5 text-blue-700" />}
          {status ? "状态 Status" : "配置 Configuration"}
        </CardTitle>
      </CardHeader>
      <CardContent className={status ? "space-y-4" : "space-y-6"}>{children}</CardContent>
    </Card>
  );
}

function MS6MTConnection({name}:{name:string}) {
  const ref=useRef<WebSocket|null>(null);
  const [status,setStatus]=useState("未连接");
  const [error,setError]=useState("");
  const [data,setData]=useState<{pose:[number,number,number,number,number,number,number|null],sampled:number,info:{jaw_warning?:string,power:number,home:number,moving:number,firmware:string}}|null>(null);
  const {wsBaseUrl}=useApi();
  const closing=useRef(false);
  const releasing=status==="正在释放…";
  useEffect(()=>{
    const leave=()=>ref.current?.close();
    window.addEventListener("pagehide",leave);
    return ()=>{window.removeEventListener("pagehide",leave);leave();ref.current=null};
  },[]);
  const toggle=()=>{
    const active=ref.current;
    if(active){
      closing.current=true;setStatus("正在释放…");setData(null);
      if(active.readyState===WebSocket.OPEN)active.send("disconnect");
      else active.close();
      return;
    }
    closing.current=false;setError("");setStatus("连接中…");
    const url=new URL(wsBaseUrl);
    if(["127.0.0.1","localhost"].includes(location.hostname) && location.port==="8000")url.host=location.host;
    const ws=new WebSocket(url.origin+"/ws/ms6mt/"+encodeURIComponent(name));
    ref.current=ws;
    let timer:number;
    const finish=(message:string)=>{
      window.clearTimeout(timer);
      if(ref.current!==ws)return;
      ref.current=null;ws.close();setData(null);setError(message);
      setStatus(message?"已断开":"控制权已释放");
    };
    const watchdog=()=>{
      window.clearTimeout(timer);
      timer=window.setTimeout(()=>finish("反馈超时，请核对控制柜登录状态。"),10000);
    };
    watchdog();
    ws.onopen=()=>{if(ref.current===ws)ws.send("monitor")};
    ws.onmessage=e=>{
      if(ref.current!==ws)return;
      const msg=JSON.parse(e.data);
      if(msg.error || msg.released){finish(msg.error||"");return}
      if(msg.info?.mode!=="monitor" || !Array.isArray(msg.pose) || msg.pose.length!==7 ||
          !msg.pose.slice(0,6).every(Number.isFinite) || !Number.isFinite(msg.sampled) ||
          (msg.info.jaw_warning ? msg.pose[6]!==null : !Number.isFinite(msg.pose[6]))){
        finish("未收到完整七轴反馈，请检查服务版本。");return;
      }
      if(ws.readyState!==WebSocket.OPEN)return;
      if(closing.current)return;
      setData(msg);setStatus(msg.info.jaw_warning?"臂体已连接 · J7 未就绪":"七轴已连接 · 只读");watchdog();
      ws.send("next");
    };
    ws.onclose=()=>finish("连接中断，未收到释放确认，请核对控制柜。");
  };
  const connecting = status === "连接中…";
  const field = "bg-sky-200 border-sky-300 text-slate-900 rounded-md";
  const label = "text-sm font-medium text-slate-700";

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      <CalibrationCard>
        <div className="space-y-2">
          <Label className={label} htmlFor="ms-device">设备类型 Device Type</Label>
          <Input id="ms-device" className={field} readOnly value="QKM MS6MT · PGIA-140-80" />
        </div>
        <div className="grid grid-cols-3 gap-3">
          <div className="col-span-2 space-y-2">
            <Label className={label} htmlFor="ms-host">控制柜 IP</Label>
            <Input id="ms-host" className={field} readOnly value="192.168.10.200" />
          </div>
          <div className="space-y-2">
            <Label className={label} htmlFor="ms-port">TCP 端口</Label>
            <Input id="ms-port" className={field} readOnly value="2094" />
          </div>
        </div>
        <Separator className="bg-sky-200" />
        <Button
          variant={data || connecting ? "destructive" : "default"}
          className={`w-full rounded-full py-6 text-lg ${!data && !connecting ? "bg-blue-600 hover:bg-blue-700 text-white" : ""}`}
          disabled={releasing}
          onClick={toggle}
        >
          {releasing ? <Loader2 className="w-5 h-5 mr-2 animate-spin" /> :
            data || connecting ? <Square className="w-5 h-5 mr-2" /> : <Play className="w-5 h-5 mr-2" />}
          {releasing ? status : data ? "断开连接" : connecting ? "取消连接" : "连接机械臂"}
        </Button>
        <div className="space-y-2 pt-2 text-sm text-slate-700">
          <div className="font-medium">连接信息 Connection</div>
          <p>Pallas SDK · 以太网 · 机器人 1</p>
          <p>连接时临时获取控制权，断开时自动释放。仅读取反馈，不上电、不发送动作。</p>
          <p className="text-slate-600">夹爪由控制柜通过 COM1 读取，电脑仅使用网口。</p>
        </div>
      </CalibrationCard>
      <CalibrationCard status>
        <div className="flex items-center justify-between p-3 bg-sky-100/70 rounded-md">
          <span className="text-slate-700">Status:</span>
          <Badge role="status" className={`rounded-md text-slate-900 ${error ? "bg-red-200" : data ? "bg-green-200" : "bg-sky-300"}`}>
            {error ? <XCircle className="h-4 w-4" /> :
              connecting || releasing ? <Loader2 className="h-4 w-4 animate-spin" /> :
              data ? <CheckCircle className="h-4 w-4" /> : <Settings className="h-4 w-4" />}
            <span className="ml-2">{status}</span>
          </Badge>
        </div>
        {error && <Alert variant="destructive"><XCircle className="h-4 w-4" /><AlertDescription>{error}</AlertDescription></Alert>}
        <div className="space-y-3">
          <div className="flex items-center gap-2 text-sm font-medium text-slate-700">
            <Activity className="w-4 h-4 text-purple-700" />关节反馈 Joint feedback
          </div>
          <dl className="bg-sky-50 rounded-lg p-4 border border-sky-300 space-y-3">
            {Array.from({ length: 7 }, (_, i) => {
              const value = data?.pose[i];
              return (
                <div key={i} className="flex items-center justify-between">
                  <dt className="text-slate-900 font-semibold text-sm">{i === 6 ? "J7 夹爪开度" : "J" + (i + 1)}</dt>
                  <dd className="text-slate-700 text-sm font-mono">
                    {value == null ? "—" : i === 6 ? value.toFixed(1) + " mm" : value.toFixed(3) + "°"}
                  </dd>
                </div>
              );
            })}
          </dl>
        </div>
        {data?.info.jaw_warning && <Alert className="border-amber-500"><AlertDescription>
          {data.info.jaw_warning} 当前只显示 J1–J6。页面不会自动初始化夹爪，未就绪时无法录制七轴数据。
        </AlertDescription></Alert>}
        {data && <div className="text-sm text-slate-700 space-y-1">
          <p>上电 {data.info.power === 1 ? "是" : "否"}　回零 {data.info.home === 1 ? "是" : "否"}　运动 {["停止","准备","运动中"][data.info.moving] ?? "未知"}</p>
          <p>采样时间 {new Date(data.sampled * 1000).toLocaleTimeString("zh-CN", { hour12: false })}</p>
        </div>}
      </CalibrationCard>
    </div>
  );
}

const Calibration = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const robotName =
    (location.state as { robot_name?: string } | null)?.robot_name ?? new URLSearchParams(location.search).get("robot") ?? localStorage.getItem("leforge.selectedRobot");
  const { toast } = useToast();
  const { baseUrl, fetchWithHeaders } = useApi();
  const { models: robotModels, refresh: refreshRobotModels } = useRobotModels();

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
  const [modelImportOpen, setModelImportOpen] = useState(false);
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

  const currentModelId = robot?.model || DEFAULT_ROBOT_MODEL;
  const currentModel = robotModels.find((m) => m.id === currentModelId);
  const currentKind: RobotModelKind =
    currentModel?.kind ?? (currentModelId === "ms6mt" ? "ethernet" : "serial");
  const modelOptions: RobotModel[] = robotModels.some((m) => m.id === currentModelId)
    ? robotModels
    : [...robotModels, { id: currentModelId, name: currentModelId, kind: currentKind }];

  const handleModelChange = async (nextModel: string) => {
    if (!robotName || !nextModel || nextModel === currentModelId) return;
    try {
      const res = await fetchWithHeaders(
        `${baseUrl}/robots/${encodeURIComponent(robotName)}`,
        { method: "POST", body: JSON.stringify({ model: nextModel }) }
      );
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        toast({
          title: "切换型号失败",
          description: data.message || `HTTP ${res.status}`,
          variant: "destructive",
        });
        return;
      }
      await fetchRobot();
      toast({ title: "已切换机械臂型号", description: nextModel });
    } catch (e) {
      toast({
        title: "切换型号失败",
        description: e instanceof Error ? e.message : String(e),
        variant: "destructive",
      });
    }
  };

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

        {robotName && robot && (
          <div className="mb-6 flex flex-wrap items-end gap-3">
            <div className="space-y-2">
              <Label className="text-sm font-medium text-slate-700">
                机械臂型号 Robot Model
              </Label>
              <Select value={currentModelId} onValueChange={handleModelChange}>
                <SelectTrigger className="w-72 bg-sky-200 border-sky-300 text-slate-900 rounded-md">
                  <SelectValue placeholder="选择机械臂型号" />
                </SelectTrigger>
                <SelectContent className="bg-sky-50 border-sky-300 text-slate-900">
                  {modelOptions.map((m) => (
                    <SelectItem key={m.id} value={m.id} className="hover:bg-sky-200">
                      {modelOptionLabel(m)}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <Button
              variant="outline"
              onClick={() => setModelImportOpen(true)}
              className="border-sky-300 text-slate-700 hover:bg-sky-200 hover:text-slate-900"
            >
              <Plus className="w-4 h-4 mr-1" />
              新建型号…
            </Button>
          </div>
        )}

        {robotName && robot?.name !== robotName ? <p className="text-slate-700">正在读取机器人配置…</p> :
        robot?.model === "ms6mt" ? <MS6MTConnection key={robot.name} name={robot.name} /> :
        currentKind !== "serial" ? (
          <Card className="bg-sky-50/70 border-sky-300 backdrop-blur-sm">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-slate-800">
                <Settings className="w-5 h-5 text-blue-700" />
                {currentModel?.name || currentModelId}
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-3 text-sm text-slate-700">
              <p>
                {currentKind === "ethernet"
                  ? "以太网 / SDK 机型，标定由厂商控制台管理，不在本页做舵机行程标定。"
                  : "该连接类型暂不支持网页舵机标定。"}
              </p>
            </CardContent>
          </Card>
        ) :
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <CalibrationCard>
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
          </CalibrationCard>

          <CalibrationCard status>
              <div className="flex items-center justify-between p-3 bg-sky-100/70 rounded-md">
                <span className="text-slate-700">Status:</span>
                <Badge
                  className={`${statusDisplay.color} text-slate-900 rounded-md`}
                >
                  {statusDisplay.icon}
                  <span className="ml-2">{statusDisplay.text}</span>
                </Badge>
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
                              totalRange,
                              currentModel?.calibration_targets?.[deviceType]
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
                      range.max - range.min,
                      currentModel?.calibration_targets?.[deviceType]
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
          </CalibrationCard>
        </div>}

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

      <RobotModelImportDialog
        open={modelImportOpen}
        onOpenChange={setModelImportOpen}
        onImported={async (model) => {
          await refreshRobotModels();
          await handleModelChange(model.id);
        }}
      />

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
