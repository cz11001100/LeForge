import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Loader2, Play, Square } from "lucide-react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  ReferenceLine,
  Legend,
  ResponsiveContainer,
} from "recharts";
import { useApi } from "@/contexts/ApiContext";
import {
  datasetVideoUrl,
  getDatasetEpisodes,
  getDatasetEpisodeSeries,
  getDatasetVideoWindow,
  DatasetEpisodesInfo,
  EpisodeSeries,
  ReplayStatus,
  getReplayStatus,
  replayCameraUrl,
  startReplay,
  stopReplay,
} from "@/lib/replayApi";

const JOINT_COLORS = ["#22d3ee", "#a78bfa", "#f472b6", "#facc15", "#4ade80", "#fb923c"];

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  repoId: string;
  review?: { revision: string; episode: number; camera?: string | null; frame: number };
  onBoundary?: (key: "start" | "stop", value: number) => void;
}

const DatasetViewer: React.FC<Props> = ({ open, onOpenChange, repoId, review, onBoundary }) => {
  const { baseUrl, fetchWithHeaders } = useApi();
  const [info, setInfo] = useState<DatasetEpisodesInfo | null>(null);
  const [episode, setEpisode] = useState<number | null>(null);
  const [camera, setCamera] = useState<string>("");
  const [series, setSeries] = useState<EpisodeSeries | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [replayStatus, setReplayStatus] = useState<ReplayStatus | null>(null);
  const [replayLoading, setReplayLoading] = useState(false);
  const [replayError, setReplayError] = useState<string | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const windowRef = useRef<{ from: number; to: number }>({ from: 0, to: 0 });
  const [frame, setFrame] = useState(review?.frame ?? 0);
  const cursor = useRef(frame);
  const [videoError, setVideoError] = useState(false);
  const [imageError, setImageError] = useState(false);
  const embedded = !!review && !!info?.images?.includes(camera);
  const stillImage = review && camera && (embedded || videoError)
    ? baseUrl + "/dataset-quality/frame?" + new URLSearchParams({
        repo_id: repoId, episode: String(episode), camera,
        frame: String(frame), source_revision: review.revision,
      })
    : "";
  const [seriesError, setSeriesError] = useState(false);
  const length = info?.episodes.find((e) => e.episode_index === episode)?.length ?? 0;

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setInfo(null);
    setSeries(null);
    getDatasetEpisodes(baseUrl, fetchWithHeaders, repoId, controller.signal)
      .then((r) => {
        const cameras = review ? [...r.cameras, ...(r.images ?? [])] : r.cameras;
        setInfo({ ...r, cameras });
        if (r.episodes.length) setEpisode(review?.episode ?? r.episodes[0].episode_index);
        setCamera(review?.camera && cameras.includes(review.camera) ? review.camera : cameras[0] ?? "");
      })
      .catch((e) => !controller.signal.aborted && setError(String(e?.message ?? e)))
      .finally(() => !controller.signal.aborted && setLoading(false));
    return () => controller.abort();
  }, [open, repoId, baseUrl, fetchWithHeaders, review]);

  useEffect(() => {
    if (!open || episode == null) return;
    const controller = new AbortController();
    setSeries(null);
    setSeriesError(false);
    getDatasetEpisodeSeries(baseUrl, fetchWithHeaders, repoId, episode, controller.signal, review?.frame)
      .then(setSeries)
      .catch(() => !controller.signal.aborted && setSeriesError(true));
    return () => controller.abort();
  }, [open, repoId, episode, baseUrl, fetchWithHeaders, review]);

  // v3 packs many episodes into one mp4: seek to the episode's window on
  // metadata load, and loop back to the window start when it ends.
  useEffect(() => {
    if (!open || episode == null || !camera || embedded) return;
    const controller = new AbortController();
    windowRef.current = { from: 0, to: 0 };
    setVideoError(false);
    getDatasetVideoWindow(baseUrl, fetchWithHeaders, repoId, episode, camera, controller.signal)
      .then((w) => {
        windowRef.current = { from: w.from_timestamp, to: w.to_timestamp };
        const v = videoRef.current;
        if (v && w.to_timestamp > w.from_timestamp) {
          const seek = () => {
            if (controller.signal.aborted) return;
            v.currentTime = w.from_timestamp + (review && info ? cursor.current / info.fps : 0);
            if (!review) v.play().catch(() => {});
          };
          if (v.readyState >= 1) seek();
          else v.addEventListener("loadedmetadata", seek, { once: true });
        }
      })
      .catch(() => !controller.signal.aborted && setVideoError(true));
    return () => controller.abort();
  }, [open, repoId, episode, camera, baseUrl, fetchWithHeaders, review, info, embedded]);

  useEffect(() => {
    if (!open || review) return;
    let cancelled = false;
    const poll = async () => {
      try {
        const next = await getReplayStatus(baseUrl, fetchWithHeaders);
        if (!cancelled) setReplayStatus(next);
      } catch {
        /* dataset viewing still works if replay is unavailable */
      }
    };
    void poll();
    const id = setInterval(poll, 1000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [open, baseUrl, fetchWithHeaders, review]);

  const handleStartReplay = async () => {
    if (episode == null) return;
    setReplayLoading(true);
    setReplayError(null);
    try {
      await startReplay(baseUrl, fetchWithHeaders, {
        repo_id: repoId,
        episode,
        backend: "sim",
        sim_task: info?.episodes.find((e) => e.episode_index === episode)?.tasks[0] ?? "",
      });
      setReplayStatus(await getReplayStatus(baseUrl, fetchWithHeaders));
    } catch (e) {
      setReplayError(e instanceof Error ? e.message : String(e));
    } finally {
      setReplayLoading(false);
    }
  };

  const handleStopReplay = async () => {
    setReplayLoading(true);
    try {
      await stopReplay(baseUrl, fetchWithHeaders);
      setReplayStatus(await getReplayStatus(baseUrl, fetchWithHeaders));
    } catch (e) {
      setReplayError(e instanceof Error ? e.message : String(e));
    } finally {
      setReplayLoading(false);
    }
  };

  const handleOpenChange = (next: boolean) => {
    if (!review && !next && replayStatus?.replay_active) void stopReplay(baseUrl, fetchWithHeaders);
    onOpenChange(next);
  };

  const moveCursor = (index: number) => {
    cursor.current = Math.min(Math.max(0, index), Math.max(0, length - 1));
    setFrame(cursor.current);
  };

  const seekFrame = (index: number) => {
    moveCursor(index);
    const v = videoRef.current;
    if (v && info && windowRef.current.to > windowRef.current.from) {
      v.pause();
      v.currentTime = windowRef.current.from + cursor.current / info.fps;
    }
  };

  const onTimeUpdate = () => {
    const v = videoRef.current;
    const { from, to } = windowRef.current;
    if (v && to > from) {
      if (v.currentTime >= to || v.currentTime < from - 0.001) v.currentTime = from;
      if (review && info) moveCursor(Math.floor((v.currentTime - from) * info.fps + 0.001));
    }
  };

  const chartData = useMemo(() => {
    if (!series) return [];
    return series.frames.map((f, i) => {
      const row: Record<string, number | null> = { frame: f };
      series.joint_names.forEach((_, j) => {
        row[`a_${j}`] = series.action[i]?.[j] ?? null;
      });
      (series.state_names ?? series.joint_names).forEach((_, j) => {
        row[`s_${j}`] = series.state[i]?.[j] ?? null;
      });
      return row;
    });
  }, [series]);

  const shortCam = (c: string) => c.replace("observation.images.", "");

  return (
    <Dialog open={open} onOpenChange={handleOpenChange}>
      <DialogContent className="bg-sky-100 border-sky-200 text-slate-900 sm:max-w-[960px] max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle className="text-slate-900 text-center text-xl font-bold">
            {review ? "录像与关节复核" : "数据集可视化 Dataset Viewer"} · {repoId}
          </DialogTitle>
        </DialogHeader>

        {!review && <div className="rounded-lg border border-sky-300 bg-sky-50 p-3">
          <div className="flex flex-wrap items-center gap-3">
            <div>
              <div className="text-sm font-semibold text-slate-900">SimRobot replay</div>
              <div className="text-xs text-slate-600">Replay this episode's actions in the SO-101 MuJoCo scene.</div>
            </div>
            <div className="ml-auto">
              {replayStatus?.replay_active ? (
                <Button variant="destructive" size="sm" onClick={handleStopReplay} disabled={replayLoading}>
                  <Square className="mr-1 h-3.5 w-3.5" />
                  Stop replay
                </Button>
              ) : (
                <Button size="sm" onClick={handleStartReplay} disabled={episode == null || replayLoading}>
                  {replayLoading ? <Loader2 className="mr-1 h-3.5 w-3.5 animate-spin" /> : <Play className="mr-1 h-3.5 w-3.5" />}
                  Replay in simulation
                </Button>
              )}
            </div>
          </div>
          {replayError && <div className="mt-2 text-xs text-red-700">{replayError}</div>}
          {replayStatus?.replay_active && (
            <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
              {(replayStatus.camera_names ?? ["up", "side", "wrist"]).map((name) => (
                <div key={name} className="overflow-hidden rounded border border-sky-300 bg-sky-100">
                  <img src={replayCameraUrl(baseUrl, name)} alt={`${name} replay`} className="aspect-[4/3] w-full object-cover" />
                  <div className="px-2 py-1 text-xs text-slate-700">{name}</div>
                </div>
              ))}
            </div>
          )}
        </div>}

        {loading && (
          <div className="flex items-center justify-center gap-2 py-10 text-slate-600">
            <Loader2 className="w-5 h-5 animate-spin" /> 加载中…
          </div>
        )}
        {error && <div className="text-red-700 text-sm py-4">{error}</div>}

        {info && episode != null && (
          <div className="space-y-4">
            <div className="flex flex-wrap items-center gap-3">
              <Select
                disabled={!!review}
                value={String(episode)}
                onValueChange={(v) => setEpisode(Number(v))}
              >
                <SelectTrigger className="w-[220px] bg-sky-50 border-sky-300 text-slate-900">
                  <SelectValue />
                </SelectTrigger>
                <SelectContent className="bg-sky-50 border-sky-300 text-slate-900 max-h-72">
                  {info.episodes.map((e) => (
                    <SelectItem key={e.episode_index} value={String(e.episode_index)}>
                      第 {e.episode_index} 集 · {e.length} 帧
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              <div className="flex flex-wrap gap-2">
                {info.cameras.map((c) => (
                  <Button
                    key={c}
                    size="sm"
                    variant={camera === c ? "default" : "outline"}
                    onClick={() => {
                      if (c === camera) return;
                      setVideoError(false);
                      setImageError(false);
                      setCamera(c);
                    }}
                    className={
                      camera === c
                        ? "bg-cyan-600 hover:bg-cyan-700 text-white"
                        : "border-sky-300 text-slate-700 hover:bg-sky-200"
                    }
                  >
                    {shortCam(c)}
                  </Button>
                ))}
              </div>
              {info.episodes.find((e) => e.episode_index === episode)?.tasks[0] && (
                <span className="text-xs text-slate-600 truncate">
                  {info.episodes.find((e) => e.episode_index === episode)?.tasks[0]}
                </span>
              )}
            </div>

            {videoError && <p className="text-sm text-amber-800">
              {review ? "浏览器无法播放录像，已切换到逐帧预览。" : "录像或时间窗不可读，请切换相机或检查浏览器解码支持。"}
            </p>}
            {stillImage && <>
              <img key={stillImage} src={stillImage} alt={shortCam(camera) + " · 第 " + frame + " 帧"}
                className="mx-auto max-h-[420px] rounded-lg object-contain"
                onError={() => setImageError(true)} onLoad={() => setImageError(false)} />
              {imageError && <p className="text-red-700">此帧无法读取，请尝试相邻帧或刷新质检记录。</p>}
            </>}
            {camera && !stillImage && (
              <video
                ref={videoRef}
                key={`${episode}-${camera}`}
                controls
                muted
                playsInline
                preload="auto"
                src={datasetVideoUrl(baseUrl, repoId, episode, camera)}
                onTimeUpdate={onTimeUpdate}
                onError={() => setVideoError(true)}
                onSeeked={onTimeUpdate}
                className="w-full max-h-[420px] rounded-lg border border-sky-300 bg-sky-50"
              />
            )}

            {review && (
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <Button size="sm" variant="outline" onClick={() => seekFrame(frame - 1)} disabled={frame <= 0}>上一帧</Button>
                <input aria-label="定位帧" type="range" min={0} max={Math.max(0, length - 1)} value={frame}
                  onChange={(e) => seekFrame(Number(e.target.value))} className="min-w-28 flex-1 accent-cyan-700" />
                <span className="tabular-nums">{frame} / {length - 1}</span>
                <Button size="sm" variant="outline" onClick={() => seekFrame(frame + 1)} disabled={frame >= length - 1}>下一帧</Button>
                {onBoundary && (["start", "stop"] as const).map((key) => (
                  <Button key={key} size="sm" onClick={() => {
                    onBoundary(key, key === "start" ? frame : frame + 1);
                    onOpenChange(false);
                  }}>{key === "start" ? "设为首帧" : "设为末帧"}</Button>
                ))}
              </div>
            )}
            {seriesError && <p className="text-sm text-red-700">关节曲线读取失败。</p>}
            {series && chartData.length > 0 && (
              <div className="space-y-2">
                <div className="text-sm text-slate-700">关节曲线（实线=动作，虚线=状态）</div>
                <div className="bg-sky-50/60 border border-sky-300 rounded-lg p-3">
                  <ResponsiveContainer width="100%" height={260}>
                    <LineChart data={chartData} margin={{ top: 5, right: 10, bottom: 5, left: 0 }}>
                      <XAxis dataKey="frame" type="number" domain={["dataMin", "dataMax"]} stroke="#64748b" fontSize={11} />
                      {review && <ReferenceLine x={frame} stroke="#be123c" strokeWidth={2} />}
                      <YAxis stroke="#64748b" fontSize={11} />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#e0f2fe",
                          border: "1px solid #7dd3fc",
                          borderRadius: 8,
                          fontSize: 12,
                        }}
                      />
                      <Legend wrapperStyle={{ fontSize: 11 }} />
                      {series.joint_names.map((name, j) => (
                        <Line
                          key={`a_${j}`}
                          type="linear"
                          dataKey={`a_${j}`}
                          name={name}
                          stroke={JOINT_COLORS[j % JOINT_COLORS.length]}
                          dot={false}
                          strokeWidth={1.5}
                        />
                      ))}
                      {series.state.length > 0 &&
                        (series.state_names ?? series.joint_names).map((name, j) => (
                          <Line
                            key={`s_${j}`}
                            type="linear"
                            dataKey={`s_${j}`}
                            name={`${name} (state)`}
                            stroke={JOINT_COLORS[j % JOINT_COLORS.length]}
                            strokeDasharray="4 3"
                            dot={false}
                            strokeWidth={1}
                            legendType="none"
                          />
                        ))}
                    </LineChart>
                  </ResponsiveContainer>
                </div>
              </div>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
};

export default DatasetViewer;
