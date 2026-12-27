import assert from "node:assert/strict";
import { after, beforeEach, test } from "node:test";
import { createServer } from "vite";

const vite = await createServer({
  server: { middlewareMode: true, ws: false, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true },
  mode: "test",
});
after(() => vite.close());
const modes = await vite.ssrLoadModule("/src/lib/teleopMode.ts");
const { startSimTeleoperation } = await vite.ssrLoadModule("/src/lib/teleopStart.ts");
const storage = new Map();
const original = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
Object.defineProperty(globalThis, "localStorage", {
  configurable: true,
  value: { getItem: (k) => storage.get(k) ?? null, setItem: (k, v) => storage.set(k, v) },
});
beforeEach(() => storage.clear());
after(() => {
  if (original) Object.defineProperty(globalThis, "localStorage", original);
  else delete globalThis.localStorage;
});

async function startSim() {
  let body;
  const ok = await startSimTeleoperation({
    baseUrl: "",
    fetchWithHeaders: async (url, options) => {
      assert.equal(url, "/move-arm");
      body = JSON.parse(options.body);
      return Response.json({ success: true });
    },
    toast: () => {},
    navigate: (path) => assert.equal(path, "/simulation"),
  }, null);
  assert.equal(ok, true);
  assert.equal(body.backend, "sim");
  return body.teleop_mode;
}

test("SIM starts with sliders and records using a supported input", async () => {
  assert.equal(await startSim(), "joint_sliders");
  assert.equal(modes.getRecordingMode("sim"), "keyboard_joint");
});

test("the SIM expert drives preview and recording without changing REAL input", async () => {
  modes.saveSimControlMode("sim_expert");
  assert.equal(await startSim(), "sim_expert");
  assert.equal(modes.getRecordingMode("sim"), "sim_expert");
  assert.equal(modes.getRecordingMode("hardware"), "leader");
  modes.setTeleopMode("keyboard_ee");
  modes.saveSimControlMode("joint_sliders");
  assert.equal(modes.getRecordingMode("sim"), "keyboard_ee");
});
