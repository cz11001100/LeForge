import type { WorldMode } from "@/lib/worldMode";

/**
 * SIM recordings live under the reserved `local/` namespace so SIM and REAL
 * data never mix: SIM lists only `local/...`, REAL lists everything else.
 */
export const SIM_DATASET_PREFIX = "local/";

export const isSimDatasetId = (repoId: string | null | undefined): boolean =>
  typeof repoId === "string" && repoId.startsWith(SIM_DATASET_PREFIX);

export const datasetMatchesBoard = (
  repoId: string | null | undefined,
  board: WorldMode,
): boolean => isSimDatasetId(repoId) === (board === "sim");

/** A job/model belongs to the board of the dataset it was trained on. */
export const jobMatchesBoard = (
  job: { config?: { dataset_repo_id?: string } | null },
  board: WorldMode,
): boolean => datasetMatchesBoard(job.config?.dataset_repo_id, board);

/** Dataset repo id a recording lands under on the given board. */
export const datasetIdForBoard = (
  board: WorldMode,
  name: string,
  username?: string | null,
): string => {
  if (board === "sim") return `${SIM_DATASET_PREFIX}${name}`;
  return username ? `${username}/${name}` : name;
};
