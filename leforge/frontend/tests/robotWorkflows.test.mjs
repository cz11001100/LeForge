import { test } from "node:test";
import { strict as assert } from "node:assert";
import { realRobotWorkflow, simRobotWorkflow } from "../src/lib/robotWorkflows.ts";

test("REAL and SIM choose only their explicitly supported models", () => {
  for (const select of [realRobotWorkflow, simRobotWorkflow]) {
    assert.equal(select("so101"), "so101");
    assert.equal(select("ms6mt"), "ms6mt");
    assert.equal(select("imported_arm"), "unsupported");
    assert.equal(select(undefined), "unsupported");
  }
});
