/** Explicitly supported workflows. Imported metadata does not supply a driver. */
export type RobotWorkflow = "so101" | "ms6mt" | "unsupported";

export function realRobotWorkflow(model: string | undefined): RobotWorkflow {
  if (model === "so101") return "so101";
  if (model === "ms6mt") return "ms6mt";
  return "unsupported";
}

export function simRobotWorkflow(model: string | undefined): RobotWorkflow {
  if (model === "so101") return "so101";
  if (model === "ms6mt") return "ms6mt";
  return "unsupported";
}
