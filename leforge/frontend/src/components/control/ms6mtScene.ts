import * as T from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";

export interface SimFrame {
  sim: true;
  notice: string;
  pose: number[];
  goal: number[];
  bodies: number[][];
  score: number;
  phase: string;
  time: number;
  paused: boolean;
  tcp: number[];
}
export type View = "工作台" | "俯视" | "腕部";
const parts = [
  "base_link",
  ...Array.from({ length: 6 }, (_, i) => "J" + (i + 1) + "_Link"),
  "pgia_140_80",
  "pgia_fingertip",
];
const palette = [
  0x293f56, 0x167bc2, 0xe9eff6, 0xe9eff6, 0x167bc2, 0xdbe8f5, 0x26384c,
  0x49617c, 0x28496a,
];

export function createScene(canvas: HTMLCanvasElement, twin = false) {
  const renderer = new T.WebGLRenderer({
    canvas,
    antialias: true,
    alpha: false,
  });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.6));
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = T.PCFSoftShadowMap;
  const world = new T.Scene();
  world.background = new T.Color(0x15243a);
  const camera = new T.PerspectiveCamera(40, 1, 0.008, 30);
  camera.up.set(0, 0, 1);
  const controls = new OrbitControls(camera, canvas);
  controls.enableDamping = true;
  controls.dampingFactor = 0.14;
  controls.minDistance = 0.3;
  controls.maxDistance = 4;
  controls.maxPolarAngle = Math.PI * 0.49;
  const lamp = new T.DirectionalLight(0xfff5e2, 2.25);
  lamp.position.set(-1.2, -1.9, 3);
  lamp.castShadow = true;
  Object.assign(lamp.shadow.camera, {
    left: -1.25,
    right: 1.25,
    top: 1.25,
    bottom: -1.25,
    near: 0.1,
    far: 7,
  });
  lamp.shadow.mapSize.set(1024, 1024);
  lamp.shadow.bias = -0.0002;
  lamp.shadow.normalBias = 0.001;
  const rim = new T.DirectionalLight(0xb2d8ff, 1.5);
  rim.position.set(2, 1, 1);
  world.add(new T.HemisphereLight(0xf0f7ff, 0xb6c8eb, 1.65), lamp, rim);
  const body = (g: T.BufferGeometry, c: number, metalness = 0.05) => {
    const mat = new T.MeshStandardMaterial({
      color: c,
      roughness: 0.55,
      metalness,
    });
    const obj = new T.Mesh(g, mat);
    obj.castShadow = obj.receiveShadow = true;
    world.add(obj);
    return obj;
  };
  function box(
    x: number,
    y: number,
    z: number,
    a: number,
    b: number,
    c: number,
    color: number,
    r = 0.004,
  ) {
    const obj = body(new RoundedBoxGeometry(a, b, c, 2, r), color);
    obj.position.set(x, y, z);
    return obj;
  }
  box(0, -0.265, -0.042, 1.32, 1.16, 0.06, 0x344d66, 0.012);
  box(0, -0.265, -0.008, 1.32, 1.16, 0.016, 0xb3c4cf);
  const grid = new T.GridHelper(1.1, 22, 0x758b99, 0x91a6b7);
  grid.rotation.x = Math.PI / 2;
  grid.position.set(0, -0.265, 0.0002);
  world.add(grid);
  const floor = new T.GridHelper(12, 80, 0x2b405a, 0x22334a);
  floor.rotation.x = Math.PI / 2;
  floor.position.z = -0.42;
  world.add(floor);
  for (const x of [-0.585, 0.585])
    for (const y of [-0.765, 0.235])
      box(x, y, -0.24, 0.058, 0.058, 0.36, 0x344d66);
  box(0, 0, 0.023, 0.2, 0.2, 0.046, 0x34465c);
  for (const x of [-0.083, 0.083])
    for (const y of [-0.083, 0.083]) {
      const bolt = body(
        new T.CylinderGeometry(0.007, 0.007, 0.004, 12),
        0x9cb4c7,
        0.5,
      );
      bolt.rotation.x = Math.PI / 2;
      bolt.position.set(x, y, 0.048);
    }
  if (!twin) {
    box(0.235, -0.46, 0.0005, 0.215, 0.215, 0.001, 0x8ecdb9);
    for (const s of [-1, 1]) {
      box(0.235 + 0.11 * s, -0.46, 0.033, 0.012, 0.232, 0.066, 0x139977);
      box(0.235, -0.46 + 0.11 * s, 0.033, 0.208, 0.012, 0.066, 0x139977);
    }
  }
  const cubes = twin
    ? []
    : [0xee4147, 0x1975ec, 0xffaf14, 0x9863e8].map((c) =>
        box(0, 0, 0, 0.048, 0.048, 0.048, c, 0.003),
      );
  const loader = new STLLoader();
  let disposed = false;
  const abort = new AbortController();
  const nodes = Array.from({ length: 9 }, () => new T.Group());
  nodes.forEach((o) => {
    o.visible = !twin;
    world.add(o);
  });
  const loaded = Promise.all(
    parts.map(async (part, i) => {
      const res = await fetch("/simulation/ms6mt/mesh/" + part, {
        signal: abort.signal,
      });
      if (!res.ok) throw Error("缺少模型 " + part);
      const bytes = await res.arrayBuffer();
      if (disposed) return;
      const g = loader.parse(bytes);
      g.computeVertexNormals();
      const obj = body(g, palette[i], 0.19);
      if (i >= 7) obj.scale.setScalar(0.001);
      if (i === 0) obj.position.z = 0.046;
      else nodes[i - 1].add(obj);
      if (i === 8) nodes[8].add(obj.clone());
    }),
  );
  let view: View = "工作台";
  let frame: Pick<SimFrame, "bodies"> | undefined;
  const adjust = (next: View) => {
    view = next;
    controls.enabled = view !== "腕部";
    camera.fov = view === "腕部" ? 78 : 40;
    camera.updateProjectionMatrix();
    if (controls.enabled) {
      controls.target.set(0, -0.24, next === "俯视" ? 0 : 0.31);
      camera.position
        .copy(controls.target)
        .add(
          (next === "俯视"
            ? new T.Vector3(0, -0.001, 1.96)
            : new T.Vector3(1.03, -1.63, 0.86)
          ).multiplyScalar(Math.max(1, 1.15 / camera.aspect)),
        );
      controls.update();
    }
  };
  const resize = () => {
    const w = Math.max(1, canvas.clientWidth),
      h = Math.max(1, canvas.clientHeight);
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    adjust(view);
  };
  const observer = new ResizeObserver(resize);
  observer.observe(canvas);
  resize();
  // Preview cameras share the main WebGL context, geometry and physics frame.
  const views: View[] = ["工作台", "俯视", "腕部"];
  const previews = views.map((v) => {
    const c = new T.PerspectiveCamera(v === "腕部" ? 78 : 40, 4 / 3, .008, 30);
    c.up.set(0, 0, 1);
    if (v === "俯视") {
      c.position.set(0, -.241, 1.96);
      c.lookAt(0, -.24, 0);
    } else {
      c.position.set(1.03, -1.87, 1.17);
      c.lookAt(0, -.24, .31);
    }
    return c;
  });
  function wrist(c: T.PerspectiveCamera) {
    const palm = nodes[6];
    c.position.copy(new T.Vector3(0, -.044, -.092).applyQuaternion(palm.quaternion)).add(palm.position);
    c.up.copy(new T.Vector3(0, -1, 0).applyQuaternion(palm.quaternion));
    c.lookAt(new T.Vector3(0, .125, 0).applyQuaternion(palm.quaternion).add(palm.position));
  }
  let feeds: (CanvasRenderingContext2D | null)[] = [];
  let lastPreview = 0;
  function drawPreviews() {
    const now = performance.now();
    if (!feeds.length || now - lastPreview < 125 || document.hidden) return;
    lastPreview = now;
    const width = Math.min(400, canvas.width, Math.floor(canvas.height * 4 / 3));
    const height = Math.floor(width * .75);
    if (height < 1) return;
    const ratio = renderer.getPixelRatio();
    renderer.setViewport(0, 0, width / ratio, height / ratio);
    renderer.setScissor(0, 0, width / ratio, height / ratio);
    renderer.setScissorTest(true);
    try {
      wrist(previews[2]);
      feeds.forEach((ctx, i) => {
        if (!ctx) return;
        renderer.render(world, previews[i]);
        ctx.drawImage(canvas, 0, canvas.height - height, width, height, 0, 0, ctx.canvas.width, ctx.canvas.height);
      });
    } finally {
      renderer.setScissorTest(false);
      renderer.setViewport(0, 0, canvas.width / ratio, canvas.height / ratio);
    }
  }
  function draw() {
    if (frame) {
      [...nodes, ...cubes].forEach((node, i) => {
        node.visible = !!frame!.bodies[i];
        if (!node.visible) return;
        const [x, y, z, w, a, b, c] = frame!.bodies[i];
        node.position.set(x, y, z);
        node.quaternion.set(a, b, c, w);
      });
      if (view === "腕部") wrist(camera);
      drawPreviews();
    }
    if (controls.enabled) {
      camera.up.set(0, 0, 1);
      controls.update();
    }
    renderer.render(world, camera);
  }
  renderer.setAnimationLoop(draw);
  return {
    loaded,
    adjust,
    setPreviews: (targets: (HTMLCanvasElement | null)[]) => {
      feeds = targets.map(el => el?.getContext("2d") ?? null);
    },
    apply: (data: Pick<SimFrame, "bodies">) => {
      frame = data;
    },
    clear: () => {
      frame = undefined;
      nodes.forEach((o) => (o.visible = false));
    },
    dispose: () => {
      disposed = true;
      abort.abort();
      observer.disconnect();
      renderer.setAnimationLoop(null);
      controls.dispose();
      world.traverse((node) => {
        if (node instanceof T.Mesh || node instanceof T.LineSegments) {
          node.geometry.dispose();
          node.material.dispose();
        }
      });
      lamp.shadow.dispose();
      renderer.dispose();
    },
  };
}
