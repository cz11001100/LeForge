import { realRobotWorkflow, simRobotWorkflow } from "@/lib/robotWorkflows";
import MS6MTPicker from "@/components/landing/MS6MTPicker";
import React, { useState, useRef, useEffect, useMemo, useCallback } from "react";
import { useNavigate, useLocation } from "react-router-dom";
import { ChevronsUpDown, Rocket, Database, Brain, Loader2, FlaskConical, Repeat2, Wifi, Joystick, Glasses } from "lucide-react";
import { Button } from "@/components/ui/button";
import { useToast } from "@/hooks/use-toast";
import LandingTopBar from "@/components/landing/LandingTopBar";
import Footer from "@/components/Footer";
import RobotConfigManager from "@/components/landing/RobotConfigManager";
import SimRobotTile from "@/components/landing/SimRobotTile";
import RecordingModal from "@/components/landing/RecordingModal";
import DatasetPicker from "@/components/landing/DatasetPicker";
import JobsSection from "@/components/jobs/JobsSection";
import InferenceModal from "@/components/landing/InferenceModal";
import EvaluationModal from "@/components/jobs/EvaluationModal";

import UsageInstructionsModal from "@/components/landing/UsageInstructionsModal";
import { useHfAuth } from "@/contexts/HfAuthContext";
import { useRobots } from "@/hooks/useRobots";
import { useDatasets } from "@/hooks/useDatasets";
import { useJobsChangedSignal } from "@/hooks/useJobsChangedSignal";
import { DatasetItem, pullHubDataset, getHubPullProgress } from "@/lib/replayApi";
import { CameraConfig } from "@/components/recording/CameraConfiguration";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@/components/ui/popover";
import {
  Command,
  CommandEmpty,
  CommandGroup,
  CommandItem,
  CommandList,
} from "@/components/ui/command";
import { isHostedSpace } from "@/lib/isHostedSpace";
import { getRecordingMode, setTeleopMode } from "@/lib/teleopMode";
import { startSimTeleoperation } from "@/lib/teleopStart";
import {
  WorldMode,
  getWorldMode,
  saveWorldMode,
  getSimRobotModel,
  saveSimRobotModel,
} from "@/lib/worldMode";
import { datasetIdForBoard, datasetMatchesBoard, jobMatchesBoard } from "@/lib/boardData";
import { useApi } from "@/contexts/ApiContext";
import { listJobs, JobRecord } from "@/lib/jobsApi";
import { groupImportedByRun, modelStepOf, variantsOf, ModelGroup } from "@/lib/modelGroups";

const ON_SPACE = isHostedSpace();

// Module-level cache keyed by API base: back-navigation to Landing seeds the
// imported-model list from the last fetch so the Deploy/Eval pickers render
// without a reload wait; the fetch still revalidates in the background.
const importedModelsCache = new Map<string, JobRecord[]>();

const Landing = () => {
  const [showUsageModal, setShowUsageModal] = useState(ON_SPACE);
  const { auth } = useHfAuth();
  const location = useLocation();

  const {
    selectedName,
    selectedRecord,
    availableNames,
    records: robotRecords,
    isLoading: isLoadingRobots,
    selectRobot,
    createRobot,
    updateTeleopType,
    deleteRobot,
  } = useRobots();

  const { datasets, loading: datasetsLoading, refresh: refreshDatasets } = useDatasets();

  const [savingCaptureMode, setSavingCaptureMode] = useState(false);
  const changeCaptureMode = async (type: "leader" | "pico") => {
    if (!selectedRecord || savingCaptureMode) return;
    setSavingCaptureMode(true);
    try {
      if (await updateTeleopType(selectedRecord.name, type)) {
        if (type === "leader") setTeleopMode("leader");
        if (type === "pico") toast({ title: "已选择 PICO VR", description: "当前支持输入预览，VR 采集尚未启用。" });
      }
    } finally {
      setSavingCaptureMode(false);
    }
  };

  const [worldMode, setWorldMode] = useState<WorldMode>(() => getWorldMode());
  const handleWorldModeChange = useCallback((mode: WorldMode) => {
    setWorldMode(mode);
    saveWorldMode(mode);
  }, []);
  // SIM board swaps the page wallpaper (WALL·E) via html[data-board="sim"].
  useEffect(() => {
    document.documentElement.dataset.board = worldMode;
  }, [worldMode]);
  // SIM and REAL data never mix: SIM sees only `local/` recordings, REAL the rest.
  const boardDatasets = useMemo(
    () => datasets.filter((d) => datasetMatchesBoard(d.repo_id, worldMode)),
    [datasets, worldMode],
  );

  // Recording modal state
  const [showRecordingModal, setShowRecordingModal] = useState(false);
  const [datasetName, setDatasetName] = useState("");
  const [singleTask, setSingleTask] = useState("");
  const [numEpisodes, setNumEpisodes] = useState(5);
  const [episodeTimeS, setEpisodeTimeS] = useState(60);
  const [resetTimeS, setResetTimeS] = useState(15);
  const [streamingEncoding, setStreamingEncoding] = useState(true);
  const [recordingBackend, setRecordingBackend] = useState<"hardware" | "sim">("hardware");
  const [recordingSimTarget, setRecordingSimTarget] = useState("grasp the red ball");
  const [resume, setResume] = useState(false);
  const [resumeRepoId, setResumeRepoId] = useState<string | null>(null); // Full repo_id for resume
  const [cameras, setCameras] = useState<CameraConfig[]>([]);
  const [emaEnabled, setEmaEnabled] = useState(true);
  const [emaAlpha, setEmaAlpha] = useState(0.5);

  // Deploy modal state
  const { baseUrl, fetchWithHeaders } = useApi();
  const [importedModels, setImportedModels] = useState<JobRecord[]>(
    () => importedModelsCache.get(baseUrl) ?? [],
  );
  const [deployModalOpen, setDeployModalOpen] = useState(false);
  const [deployJob, setDeployJob] = useState<JobRecord | null>(null);
  const [deployStep, setDeployStep] = useState<number | null>(null);
  const [deployGroup, setDeployGroup] = useState<ModelGroup | null>(null);
  const [deployPopoverOpen, setDeployPopoverOpen] = useState(false);
  const [evalModalOpen, setEvalModalOpen] = useState(false);
  const [evalJob, setEvalJob] = useState<JobRecord | null>(null);
  const [evalGroup, setEvalGroup] = useState<ModelGroup | null>(null);
  const [evalPopoverOpen, setEvalPopoverOpen] = useState(false);
  const [sshTraining, setSshTraining] = useState(false);
  const [sshDeploy, setSshDeploy] = useState(false);
  const [sshEvaluation, setSshEvaluation] = useState(false);

  // Collapse per-step imported jobs into one entry per training run so the
  // Deploy/Eval pickers mirror the model cards' checkpoint grouping. Only the
  // active board's models are listed (SIM hides REAL's and vice versa).
  const boardModels = useMemo(
    () => importedModels.filter((j) => jobMatchesBoard(j, worldMode)),
    [importedModels, worldMode],
  );
  const modelGroups = useMemo(() => groupImportedByRun(boardModels), [boardModels]);

  const refreshImportedModels = useCallback(async () => {
    try {
      const jobs = await listJobs(baseUrl, fetchWithHeaders, 100);
      const imported = jobs.filter((j) => j.runner === "imported");
      importedModelsCache.set(baseUrl, imported);
      setImportedModels(imported);
    } catch {
      // keep the cached list on transient failures
    }
  }, [baseUrl, fetchWithHeaders]);

  // Fetch on mount, and keep in sync afterwards: a checkpoint exported from
  // the jobs section registers a new imported record without remounting this
  // page, so the Deploy/Eval pickers would otherwise stay stale until reload.
  useEffect(() => {
    refreshImportedModels();
  }, [refreshImportedModels]);
  useJobsChangedSignal(refreshImportedModels);

  // Hub pull polling must not outlive this page: the progress endpoint is a
  // global singleton, and a late callback would toast on unrelated pages.
  const hubPullTimers = useRef<Set<number>>(new Set());
  const landingMounted = useRef(true);

  const navigate = useNavigate();
  const ms6mt = worldMode === "real" && realRobotWorkflow(selectedRecord?.model) === "ms6mt" && selectedRecord
    ? selectedRecord.name : null;
  const { toast } = useToast();

  const [simModel, setSimModel] = useState<string>(() => getSimRobotModel());
  const customSim = worldMode === "sim" && simRobotWorkflow(simModel) !== "so101";
  const unsupportedReal = worldMode === "real" && !!selectedRecord &&
    realRobotWorkflow(selectedRecord.model) === "unsupported";
  const unavailableWorkflow = customSim || unsupportedReal;
  const so101Record = realRobotWorkflow(selectedRecord?.model) === "so101" ? selectedRecord : null;
  const handleSimTeleop = () => {
    if (simRobotWorkflow(simModel) === "ms6mt") {
      navigate("/simulation", { state: { simModel } });
      return;
    }
    if (simRobotWorkflow(simModel) !== "so101") {
      toast({ title: "当前型号尚未提供仿真模型" });
      return;
    }
    void startSimTeleoperation({ baseUrl, fetchWithHeaders, navigate, toast }, so101Record);
  };
  const handleSimModelChange = useCallback((model: string) => {
    setSimModel(model);
    saveSimRobotModel(model);
  }, []);
  // The SIM board always records from the simulator; REAL keeps the selector.
  const effectiveRecordingBackend = worldMode === "sim" ? "sim" : recordingBackend;

  // Handle resume navigation from the Upload page: when arriving with
  // { resumeDataset: "user/name" }, pre-fill the modal for continuing that
  // dataset's recording session.
  const resumeHandledRef = useRef(false);
  useEffect(() => {
    const navState = location.state as { resumeDataset?: string; resumeTask?: string } | null;
    const resumeDatasetFromNav = navState?.resumeDataset;
    if (isLoadingRobots || ms6mt || unavailableWorkflow) return;
    if (resumeDatasetFromNav && !resumeHandledRef.current && !datasetsLoading) {
      resumeHandledRef.current = true;
      setResumeRepoId(resumeDatasetFromNav);
      const namePart = resumeDatasetFromNav.includes("/")
        ? resumeDatasetFromNav.split("/")[1]
        : resumeDatasetFromNav;
      setDatasetName(namePart);
      if (navState?.resumeTask) {
        setSingleTask(navState.resumeTask);
        if (datasetMatchesBoard(resumeDatasetFromNav, "sim")) {
          setRecordingBackend("sim");
          setRecordingSimTarget(navState.resumeTask);
        }
      }
      setResume(true);
      setShowRecordingModal(true);
      window.history.replaceState({}, "");
    }
  }, [location.state, datasetsLoading, isLoadingRobots, ms6mt, unavailableWorkflow]);

  useEffect(() => {
    landingMounted.current = true;
    return () => {
      landingMounted.current = false;
      hubPullTimers.current.forEach((timer) => window.clearInterval(timer));
      hubPullTimers.current.clear();
    };
  }, []);

  const openRecordingModal = () => {
    setCameras(selectedRecord ? [...(selectedRecord.cameras ?? [])] : []);
    setShowRecordingModal(true);
  };

  const handleRecordingModalClose = (open: boolean) => {
    setShowRecordingModal(open);
  };

  const handleTrainingClick = () =>
    navigate(ms6mt ? "/training?ms6mt=" + encodeURIComponent(ms6mt) : "/training", {
      state: { sshRunner: worldMode === "real" && !ms6mt && sshTraining },
    });

  const openHubViewer = (repoId: string, isPrivate: boolean) => {
    const spacePath = `/spaces/lerobot/visualize_dataset?path=${encodeURIComponent(`/${repoId}`)}`;
    const target = isPrivate
      ? `https://huggingface.co/login?next=${encodeURIComponent(spacePath)}`
      : `https://huggingface.co${spacePath}`;
    window.open(target, "_blank", "noopener,noreferrer");
  };

  const handleResumeDataset = (item: DatasetItem) => {
    // Store the full repo_id for resume, and extract the name for display
    setResumeRepoId(item.repo_id);
    const namePart = item.repo_id.includes("/")
      ? item.repo_id.split("/")[1]
      : item.repo_id;
    setDatasetName(namePart);
    setResume(true);
    openRecordingModal();
  };

  const handleOpenCustom = (repoId: string) => {
    // Custom-typed repo IDs are always treated as Hub paths. We don't know
    // privacy, so route through the login redirect to be safe.
    openHubViewer(repoId, true);
  };

  const handleImportHub = (repoId: string) => {
    if (!repoId) return;
    toast({ title: "开始导入", description: `从 Hub 下载 ${repoId}…` });
    pullHubDataset(baseUrl, fetchWithHeaders, repoId)
      .then((res) => {
        if (!landingMounted.current) return;
        if (!res.success) {
          toast({ title: "导入失败", description: res.message, variant: "destructive" });
          return;
        }
        if (res.already_local) {
          toast({ title: "已在本地", description: repoId });
          refreshDatasets();
          return;
        }
        const deadline = Date.now() + 10 * 60 * 1000;
        let consecutiveErrors = 0;
        let finished = false;
        const timer = window.setInterval(async () => {
          const stop = (title: string, message: string, destructive = false) => {
            if (finished) return;
            finished = true;
            window.clearInterval(timer);
            hubPullTimers.current.delete(timer);
            if (landingMounted.current) {
              toast({ title, description: message, variant: destructive ? "destructive" : undefined });
            }
          };
          try {
            const p = await getHubPullProgress(baseUrl, fetchWithHeaders);
            if (!landingMounted.current) {
              stop("导入已中断", "页面已离开，可到数据集页面确认导入结果");
              return;
            }
            // The backend keeps a single global progress record. Ignore other
            // repos' results instead of announcing the wrong dataset as ready.
            if (p.repo_id && p.repo_id !== repoId) return;
            consecutiveErrors = 0;
            if (!p.active && p.completed) {
              if (p.error) {
                stop("导入失败", p.error, true);
              } else {
                stop("导入完成", `${repoId} 已加入本地数据集`);
                refreshDatasets();
              }
            }
          } catch {
            consecutiveErrors += 1;
            if (consecutiveErrors >= 10) {
              stop("导入状态查询失败", "请到数据集页面确认是否导入成功", true);
            }
          }
          if (!finished && Date.now() > deadline) {
            stop("导入超时", "已等待 10 分钟，请到数据集页面确认导入结果", true);
          }
        }, 2000);
        hubPullTimers.current.add(timer);
      })
      .catch((e) =>
        toast({ title: "导入失败", description: String(e?.message ?? e), variant: "destructive" }),
      );
  };

  const handleCreateDataset = (name: string) => {
    setDatasetName(name);
    setResume(false);
    setResumeRepoId(null); // Clear any previous resume repo_id
    openRecordingModal();
  };

  const handleStartRecording = async () => {
    if (ms6mt || unavailableWorkflow || isLoadingRobots) return;
    const robot = worldMode === "sim" ? so101Record : selectedRecord;
    const backend = effectiveRecordingBackend;
    const teleopMode = getRecordingMode(backend);
    if (backend === "hardware" && robot?.teleop_type === "pico") {
      toast({ title: "PICO 录制尚未启用", description: "请先在标定页面使用 PICO 输入预览。", variant: "destructive" });
      return;
    }
    if (backend === "hardware" && !robot) {
      toast({
        title: "No robot selected",
        description: "Select or create a robot on the Landing page first.",
        variant: "destructive",
      });
      return;
    }
    if (backend === "hardware" && robot && !robot.is_clean) {
      toast({
        title: "Robot not ready",
        description: `${robot.name} is missing a calibration. Configure it before recording.`,
        variant: "destructive",
      });
      return;
    }
    if (backend === "sim" && teleopMode === "leader" && (!robot?.leader_port || !robot?.leader_config)) {
      toast({
        title: "Leader not configured",
        description: "Leader recording of the simulator needs a configured leader arm.",
        variant: "destructive",
      });
      return;
    }
    if (!datasetName || (backend !== "sim" && !singleTask)) {
      toast({
        title: "Missing dataset details",
        description: "Please enter a dataset name and task description.",
        variant: "destructive",
      });
      return;
    }

    // When resuming, use the stored full repo_id to ensure we connect to the
    // exact same dataset (with timestamp suffix). Otherwise, construct from
    // the active board: SIM recordings land under local/<name>, REAL under the
    // signed-in user's namespace.
    const datasetRepoId = resume && resumeRepoId
      ? resumeRepoId
      : datasetIdForBoard(
          backend === "sim" ? "sim" : "real",
          datasetName,
          auth.status === "authenticated" ? auth.username : null,
        );

    const cameraDict = cameras.reduce(
      (acc, cam) => {
        acc[cam.name] = {
          type: cam.type,
          camera_index: cam.camera_index,
          url: cam.url,
          width: cam.width,
          height: cam.height,
          fps: cam.fps,
          ...(cam.fourcc ? { fourcc: cam.fourcc } : {}),
          ...(cam.backend ? { backend: cam.backend } : {}),
          ...(cam.exposure !== undefined ? { exposure: cam.exposure } : {}),
          ...(cam.gain !== undefined ? { gain: cam.gain } : {}),
        };
        return acc;
      },
      {} as Record<
        string,
        {
          type: string;
          camera_index?: number;
          url?: string;
          width: number;
          height: number;
          fps?: number;
          fourcc?: string;
          backend?: string;
          exposure?: number;
          gain?: number;
        }
      >,
    );

    const recordingConfig = {
      backend,
      sim_task: backend === "sim" ? recordingSimTarget : "",
      leader_port: robot?.leader_port ?? "",
      follower_port: backend === "sim" ? "" : robot?.follower_port ?? "",
      leader_config: robot?.leader_config ?? "",
      follower_config: backend === "sim" ? "" : robot?.follower_config ?? "",
      dataset_repo_id: datasetRepoId,
      single_task: backend === "sim" ? recordingSimTarget : singleTask,
      num_episodes: numEpisodes,
      episode_time_s: episodeTimeS,
      reset_time_s: resetTimeS,
      fps: 30,
      video: true,
      push_to_hub: false,
      resume: resume,
      streaming_encoding: streamingEncoding,
      cameras: backend === "sim" ? {} : cameraDict,
      ema_alpha: backend === "sim" ? null : emaEnabled ? emaAlpha : null,
      teleop_mode: teleopMode,
    };

    setShowRecordingModal(false);
    navigate("/recording", { state: { recordingConfig } });
  };

  return (
    <div
      className="leforge-page min-h-screen text-slate-900 flex flex-col"
      style={{ ["--leforge-topbar-h" as string]: "48px" }}
    >
      <LandingTopBar mode={worldMode} onModeChange={handleWorldModeChange} />

      <div
        className="lg:sticky z-20 bg-sky-100/65 backdrop-blur-xl supports-[backdrop-filter]:bg-sky-100/45 border-b border-sky-200/60"
        style={{ top: "var(--leforge-topbar-h)" }}
      >
        <div className="forge-rise mx-auto max-w-[1680px] px-4 py-4 grid gap-3 grid-cols-1 md:grid-cols-2 lg:grid-cols-3 min-[1800px]:grid-cols-6">
          {worldMode === "sim" ? (
            <SimRobotTile
              model={simModel}
              onModelChange={handleSimModelChange}
              onTeleop={() => void handleSimTeleop()}
            />
          ) : (
            <RobotConfigManager
              selectedName={selectedName}
              selectedRecord={selectedRecord}
              availableNames={availableNames}
              records={robotRecords}
              isLoading={isLoadingRobots}
              selectRobot={selectRobot}
              createRobot={createRobot}
              deleteRobot={deleteRobot}
              emaEnabled={emaEnabled}
              emaAlpha={emaAlpha}
            />
          )}
          <div className="forge-tile flex flex-col gap-2">
            <h3 className="font-semibold text-lg tracking-tight text-left h-10 flex items-center gap-2 min-[1800px]:text-[15px]">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-purple-100">
                <Database className="h-4 w-4 text-purple-700" />
              </span>
              采集 Collection
              {worldMode === "real" && !ms6mt && !unsupportedReal && (
                <span className="ml-auto flex items-center gap-1" role="group" aria-label="采集方式">
                  <Button type="button" size="icon" variant="ghost" disabled={!selectedRecord || isLoadingRobots || savingCaptureMode}
                    className={`h-7 w-7 ${selectedRecord && selectedRecord.teleop_type !== "pico" ? "bg-blue-200 text-blue-800 hover:bg-blue-300" : "text-slate-700 hover:text-slate-900"}`}
                    aria-label="主臂 Leader 采集" aria-pressed={!!selectedRecord && selectedRecord.teleop_type !== "pico"}
                    title={selectedRecord ? "主臂 Leader 采集" : "请先选择机器人"}
                    onClick={() => void changeCaptureMode("leader")}>
                    <Joystick className="h-4 w-4" />
                  </Button>
                  <Button type="button" size="icon" variant="ghost" disabled={!selectedRecord || isLoadingRobots || savingCaptureMode}
                    className={`h-7 w-7 ${selectedRecord?.teleop_type === "pico" ? "bg-blue-200 text-blue-800 hover:bg-blue-300" : "text-slate-700 hover:text-slate-900"}`}
                    aria-label="PICO VR 采集" aria-pressed={selectedRecord?.teleop_type === "pico"}
                    title={selectedRecord ? "PICO VR 采集（采集功能尚未启用）" : "请先选择机器人"}
                    onClick={() => void changeCaptureMode("pico")}>
                    <Glasses className="h-4 w-4" />
                  </Button>
                </span>
              )}
            </h3>
            {unavailableWorkflow ? (
              <Button variant="outline" onClick={() => toast({ title: "当前型号尚未接入此流程" })}>
                暂未适配
              </Button>
            ) : ms6mt ? (
              <MS6MTPicker robot={ms6mt} kind="dataset" />
            ) : (
            <DatasetPicker
              datasets={boardDatasets}
              loading={datasetsLoading}
              onPickExisting={(item) => {
                if (item.source === "hub") {
                  openHubViewer(item.repo_id, item.private);
                } else {
                  handleResumeDataset(item);
                }
              }}
              onOpenCustom={handleOpenCustom}
              onImportHub={handleImportHub}
              onCreateNew={handleCreateDataset}
            >
              <Button
                variant="outline"
                role="combobox"
                className="w-full justify-between bg-sky-50 border-sky-300 text-slate-900 hover:bg-sky-200"
              >
                <span className="truncate text-slate-700 flex items-center gap-2">
                  {datasetsLoading ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      正在加载数据集…
                    </>
                  ) : boardDatasets.length === 0 ? (
                    "暂无数据集 — 点击新建…"
                  ) : (
                    "选择或新建数据集…"
                  )}
                </span>
                <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
              </Button>
            </DatasetPicker>
            )}
          </div>
          <div className="forge-tile flex flex-col gap-2">
            <h3 className="font-semibold text-lg tracking-tight text-left h-10 flex items-center gap-2 min-[1800px]:text-[15px]">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-green-100">
                <Brain className="h-4 w-4 text-green-700" />
              </span>
              模型 Model
              {worldMode === "real" && !ms6mt && !unsupportedReal && (
                <Button type="button" size="icon" variant="ghost"
                  className={`ml-auto h-7 w-7 ${sshTraining ? "bg-blue-200 text-blue-800 hover:bg-blue-300" : "text-slate-700 hover:text-slate-900"}`}
                  aria-label="SSH 训练模式" aria-pressed={sshTraining}
                  title={sshTraining ? "SSH 训练已开启" : "开启 SSH 训练"}
                  onClick={() => setSshTraining((enabled) => !enabled)}>
                  <Wifi className="h-4 w-4" />
                </Button>
              )}
            </h3>
            <Button
              disabled={unavailableWorkflow} title={unavailableWorkflow ? "当前型号暂未接入此训练流程" : undefined}
              onClick={handleTrainingClick}
              className="w-full bg-green-600 hover:bg-green-700 text-white"
            >
              Training
            </Button>
          </div>
          <div className="forge-tile flex flex-col gap-2">
            <h3 className="font-semibold text-lg tracking-tight text-left h-10 flex items-center gap-2 min-[1800px]:text-[15px]">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-cyan-100">
                <Rocket className="h-4 w-4 text-cyan-700" />
              </span>
              部署 Deploy
              {worldMode === "real" && !ms6mt && !unsupportedReal && (
                <Button type="button" size="icon" variant="ghost"
                  className={`ml-auto h-7 w-7 ${sshDeploy ? "bg-blue-200 text-blue-800 hover:bg-blue-300" : "text-slate-700 hover:text-slate-900"}`}
                  aria-label="远程推理模式" aria-pressed={sshDeploy}
                  title={sshDeploy ? "远程推理已开启（Zenoh）" : "开启远程推理（Zenoh）"}
                  onClick={() => setSshDeploy((enabled) => !enabled)}>
                  <Wifi className="h-4 w-4" />
                </Button>
              )}
            </h3>
            {unavailableWorkflow ? (
              <Button variant="outline" onClick={() => toast({ title: "当前型号尚未接入此流程" })}>
                暂未适配
              </Button>
            ) : ms6mt ? (
              <MS6MTPicker robot={ms6mt} kind="deploy" />
            ) : (
            <Popover
              open={deployPopoverOpen}
              onOpenChange={(open) => {
                setDeployPopoverOpen(open);
                if (open) refreshImportedModels();
              }}
            >
              <PopoverTrigger asChild>
                <Button
                  variant="outline"
                  role="combobox"
                  aria-expanded={deployPopoverOpen}
                  className="w-full justify-between bg-sky-50 border-sky-300 text-slate-900 hover:bg-sky-200"
                >
                  <span className="truncate text-slate-700 flex items-center gap-2">
                    {boardModels.length === 0 ? (
                      "暂无本地模型 — 先导入一个…"
                    ) : (
                      "选择模型…"
                    )}
                  </span>
                  <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
                </Button>
              </PopoverTrigger>
              <PopoverContent className="w-[--radix-popover-trigger-width] p-0 bg-sky-50 border-sky-300">
                <Command className="bg-sky-50 text-slate-900">
                  <CommandList>
                    <CommandEmpty className="py-4 text-sm text-slate-600 text-center">
                      未找到模型。
                    </CommandEmpty>
                    <CommandGroup>
                      {modelGroups.map((g) => (
                        <CommandItem
                          key={g.base}
                          value={g.base}
                          onSelect={() => {
                            const latest = g.members[0];
                            setDeployJob(latest);
                            setDeployGroup(g);
                            setDeployStep(modelStepOf(latest.name));
                            setDeployModalOpen(true);
                            setDeployPopoverOpen(false);
                          }}
                          className="text-slate-700 hover:bg-sky-200 hover:text-slate-900"
                        >
                          <span className="truncate">{g.base}</span>
                        </CommandItem>
                      ))}
                    </CommandGroup>
                  </CommandList>
                </Command>
              </PopoverContent>
            </Popover>
            )}
          </div>
          <div className="forge-tile flex flex-col gap-2">
            <h3 className="font-semibold text-lg tracking-tight text-left h-10 flex items-center gap-2 min-[1800px]:text-[15px]">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-purple-100">
                <FlaskConical className="h-4 w-4 text-purple-700" />
              </span>
              评估 Evaluation
              {worldMode === "real" && !ms6mt && !unsupportedReal && (
                <Button type="button" size="icon" variant="ghost"
                  className={`ml-auto h-7 w-7 ${sshEvaluation ? "bg-blue-200 text-blue-800 hover:bg-blue-300" : "text-slate-700 hover:text-slate-900"}`}
                  aria-label="SSH 评估模式" aria-pressed={sshEvaluation}
                  title={sshEvaluation ? "SSH 评估模式已选择（远端功能待接入）" : "选择 SSH 评估模式"}
                  onClick={() => setSshEvaluation((enabled) => !enabled)}>
                  <Wifi className="h-4 w-4" />
                </Button>
              )}
            </h3>
            {unavailableWorkflow ? (
              <Button variant="outline" onClick={() => toast({ title: "当前型号尚未接入此流程" })}>
                暂未适配
              </Button>
            ) : ms6mt ? (
              <MS6MTPicker robot={ms6mt} kind="evaluation" />
            ) : (
            <Popover
              open={evalPopoverOpen}
              onOpenChange={(open) => {
                setEvalPopoverOpen(open);
                if (open) refreshImportedModels();
              }}
            >
              <PopoverTrigger asChild>
                <Button
                  variant="outline"
                  role="combobox"
                  aria-expanded={evalPopoverOpen}
                  className="w-full justify-between bg-sky-50 border-sky-300 text-slate-900 hover:bg-sky-200"
                >
                  <span className="truncate text-purple-700 flex items-center gap-2">
                    {boardModels.length === 0 ? "暂无本地模型 — 先导入一个…" : "选择要评估的模型…"}
                  </span>
                  <ChevronsUpDown className="ml-2 h-4 w-4 shrink-0 opacity-50" />
                </Button>
              </PopoverTrigger>
              <PopoverContent className="w-[--radix-popover-trigger-width] p-0 bg-sky-50 border-sky-300">
                <Command className="bg-sky-50 text-slate-900">
                  <CommandList>
                    <CommandEmpty className="py-4 text-sm text-slate-600 text-center">
                      未找到模型。
                    </CommandEmpty>
                    <CommandGroup>
                      {modelGroups.map((g) => (
                        <CommandItem
                          key={g.base}
                          value={g.base}
                          onSelect={() => {
                            setEvalJob(g.members[0]);
                            setEvalGroup(g);
                            setEvalModalOpen(true);
                            setEvalPopoverOpen(false);
                          }}
                          className="text-slate-700 hover:bg-sky-200 hover:text-slate-900"
                        >
                          <span className="truncate">{g.base}</span>
                        </CommandItem>
                      ))}
                    </CommandGroup>
                  </CommandList>
                </Command>
              </PopoverContent>
            </Popover>
            )}
          </div>
          <div className="forge-tile flex flex-col gap-2">
            <h3 className="font-semibold text-lg tracking-tight text-left h-10 flex items-center gap-2 min-[1800px]:text-[15px]">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg bg-amber-100">
                <Repeat2 className="h-4 w-4 text-amber-700" />
              </span>
              回流 Data Feedback
            </h3>
            <Button variant="outline" disabled>功能开发中 Coming soon</Button>
          </div>
        </div>
      </div>

      <main className="mx-auto w-full max-w-[1680px] flex-1 px-4 py-6">
        <JobsSection board={worldMode} />
      </main>

      <Footer />

      <EvaluationModal
        open={!ms6mt && !unavailableWorkflow && evalModalOpen}
        onOpenChange={setEvalModalOpen}
        job={evalJob}
        group={evalGroup ? evalGroup.members : undefined}
        sshRequested={worldMode === "real" && sshEvaluation}
      />

      <UsageInstructionsModal
        open={showUsageModal}
        onOpenChange={setShowUsageModal}
        dismissible={!ON_SPACE}
      />

      <RecordingModal
        open={!ms6mt && !unavailableWorkflow && showRecordingModal}
        onOpenChange={handleRecordingModalClose}
        robot={worldMode === "sim" ? so101Record : selectedRecord}
        datasetName={datasetName}
        setDatasetName={setDatasetName}
        singleTask={singleTask}
        setSingleTask={setSingleTask}
        numEpisodes={numEpisodes}
        setNumEpisodes={setNumEpisodes}
        episodeTimeS={episodeTimeS}
        setEpisodeTimeS={setEpisodeTimeS}
        resetTimeS={resetTimeS}
        setResetTimeS={setResetTimeS}
        streamingEncoding={streamingEncoding}
        setStreamingEncoding={setStreamingEncoding}
        backend={effectiveRecordingBackend}
        setBackend={setRecordingBackend}
        backendLocked={worldMode === "sim"}
        simTarget={recordingSimTarget}
        setSimTarget={setRecordingSimTarget}
        resume={resume}
        setResume={setResume}
        emaEnabled={emaEnabled}
        setEmaEnabled={setEmaEnabled}
        emaAlpha={emaAlpha}
        setEmaAlpha={setEmaAlpha}
        onStart={handleStartRecording}
      />

      {deployJob ? (
        <InferenceModal
          open={!ms6mt && !unavailableWorkflow && deployModalOpen}
          onOpenChange={setDeployModalOpen}
          robot={worldMode === "sim" ? so101Record : selectedRecord}
          jobId={deployJob.id}
          initialStep={deployStep}
          variants={deployGroup ? variantsOf(deployGroup) : undefined}
          defaultBackend={worldMode === "sim" ? "sim" : "hardware"}
          initialRemoteEnabled={worldMode === "real" && sshDeploy}
          onRemoteEnabledChange={setSshDeploy}
        />
      ) : null}
    </div>
  );
};

export default Landing;
