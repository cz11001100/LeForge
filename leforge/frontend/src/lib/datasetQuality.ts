export const categories = { structure: "结构", image: "画质", sync: "同步", motion: "运动" };
export const statuses = { pending: "待复核", keep: "保留", exclude: "排除" };

export type Mark = {
  status: keyof typeof statuses;
  note: string;
  start: number;
  stop: number; // Exclusive. The UI shows inclusive first/last frame numbers.
};

export type Settings = {
  image_stride: number;
  black_mean: number;
  blur_variance: number;
  tolerance_ms: number;
  action_jump: number | null;
  state_jump: number | null;
};

export type Report = {
  checked_at: string;
  settings: Settings;
  issues: {
    group: keyof typeof categories;
    kind: string;
    detail: string;
    camera: string | null;
    frame: number;
    count: number;
  }[];
  clocks: string[];
  offsets: { left: string; right: string; max_ms: number }[];
  cameras: Record<string, { decoded: number; sampled: number }>;
};

export type Episode = {
  episode: number;
  length: number;
  structure: string[];
  mark: Mark | null;
  report: Report | null;
};

export type Version = {
  id: number;
  name: string;
  created: string;
  compatible: boolean;
  episodes: number;
  frames: number;
};

export type Overview = {
  revision: string;
  generation: number;
  fps: number;
  cameras: string[];
  issues: string[];
  episodes: Episode[];
  versions: Version[];
};

export function initialMark(row: Episode): Mark {
  return row.mark ?? { status: "pending", note: "", start: 0, stop: row.length };
}

export function groups(row: Episode) {
  const result = new Set(row.report?.issues.map((i) => i.group));
  if (row.structure.length) result.add("structure");
  return [...result];
}

export function matches(row: Episode, filter: string, status: string, search: string) {
  const mark = initialMark(row);
  const query = search.trim().toLowerCase();
  if (status && mark.status !== status) return false;
  if (query && ![String(row.episode), mark.note, ...row.structure,
    ...(row.report?.issues.flatMap((i) => [i.detail, i.camera ?? ""]) ?? [])]
    .some((value) => value.toLowerCase().includes(query))) return false;
  if (filter === "unchecked") return !row.report;
  if (filter === "clear") return !!row.report && !groups(row).length;
  if (filter === "flagged") return !!groups(row).length;
  return !filter || groups(row).some((key) => key === filter);
}
