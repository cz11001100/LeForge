// Run from frontend with node tests/datasetQuality.test.mjs.
// Use the application's Vite resolver and React server renderer, without a browser or devices.
import assert from "node:assert/strict";
import { after, test } from "node:test";
import { Children, createElement, isValidElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";

const vite = await createServer({
  server: { middlewareMode: true, ws: false, hmr: false, watch: null },
  optimizeDeps: { noDiscovery: true },
  mode: "test",
});
after(() => vite.close());
const { matches, initialMark } = await vite.ssrLoadModule("/src/lib/datasetQuality.ts");
const { default: QualityDetails } = await vite.ssrLoadModule("/src/components/dataset/QualityDetails.tsx");

const row = { episode: 3, length: 124, structure: [], report: null, mark: null };
const camera = "observation.images.wrist";
const report = {
  settings: { image_stride: 10, black_mean: 8, blur_variance: 10, tolerance_ms: 15 },
  checked_at: "2026-12-25T00:00:00Z",
  issues: [{ group: "image", kind: "repeat", detail: "画面重复", camera, frame: 70, count: 7 }],
  clocks: ["timestamp", camera + " PTS"],
  offsets: [{ left: "timestamp", right: camera + " PTS", max_ms: 0.3 }],
  cameras: { [camera]: { decoded: 124, sampled: 14 } },
};

test("unchecked rows never pass as clear, and index errors are filterable before scanning", () => {
  assert.equal(matches(row, "clear", "", ""), false);
  assert.equal(matches(row, "unchecked", "pending", "3"), true);
  assert.equal(matches({ ...row, structure: ["缺少录像"] }, "structure", "", "录像"), true);
  assert.equal(matches({ ...row, report: { ...report, issues: [] } }, "clear", "", ""), true);
  assert.deepEqual(initialMark(row), { start: 0, stop: 124, note: "", status: "pending" });
});

test("issue, camera, mark and note filters compose", () => {
  const reviewed = { ...row, report, mark: { status: "keep", note: "夹爪等待", start: 3, stop: 80 } };
  assert.equal(matches(reviewed, "image", "keep", "WRIST"), true);
  assert.equal(matches(reviewed, "flagged", "keep", "等待"), true);
  assert.equal(matches(reviewed, "sync", "keep", ""), false);
  assert.equal(matches(reviewed, "", "exclude", ""), false);
});

function elements(tree) {
  if (!isValidElement(tree)) return [];
  return [tree, ...Children.toArray(tree.props.children).flatMap(elements)];
}

test("review controls link to the first affected camera frame and convert inclusive bounds", () => {
  const calls = [];
  const props = {
    row: { ...row, report }, disabled: false,
    watch: (...args) => calls.push(args), edit: (change) => calls.push(change),
  };
  const html = renderToStaticMarkup(createElement(QualityDetails, props));
  assert.match(html, /首处 70 帧/);
  assert.match(html, /解码 124 帧 · 画质抽检 14 帧/);
  assert.match(html, /最大 0.3 ms/);
  assert.match(html, /无法验证两路采集时差/);
  const controls = elements(QualityDetails(props));
  controls.find((e) => e.type === "button" && renderToStaticMarkup(e).includes("画面重复")).props.onClick();
  const [first, last] = controls.filter((e) => e.type === "input" && e.props.type === "number");
  assert.equal(last.props.value, 123);
  first.props.onChange({ target: { valueAsNumber: 48 } });
  last.props.onChange({ target: { valueAsNumber: 55 } });
  controls.find((e) => e.props.children === "保留").props.onClick();
  assert.deepEqual(calls, [[70, camera], { start: 48 }, { stop: 56 }, { status: "keep" }]);
});
