import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { ArrowLeft, Loader2, Scale } from "lucide-react";
import { useApi } from "@/contexts/ApiContext";
import { apiRequest } from "@/lib/apiClient";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { NumberInput } from "@/components/ui/number-input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import Logo from "@/components/Logo";
import GravityLivePanel from "@/components/GravityLivePanel";

interface JointInfo {
  name: string;
  label: string;
  limit_deg: [number, number];
  default_range_deg: [number, number];
  child_dir_deg: number | null;
}

interface SolveResult {
  joint: string;
  label: string;
  range_deg: [number, number];
  samples_deg: number[];
  gravity_torque_nm: number[];
  spring_torque_nm: number[];
  residual_nm: number[];
  spring: {
    k_n_per_mm: number;
    free_len_mm: number;
    length_min_mm: number;
    length_max_mm: number;
    max_stretch: number;
    anchor_a: { r_mm: number; phi_deg: number };
    anchor_b: { r_mm: number; phi_deg: number };
  };
  metrics: {
    max_gravity_nm: number;
    max_residual_nm: number;
    rms_residual_nm: number;
    gravity_at_zero_nm: number;
  };
  child_dir_deg: number | null;
}

const TorqueChart: React.FC<{ result: SolveResult }> = ({ result }) => {
  const W = 620;
  const H = 280;
  const pad = { l: 52, r: 14, t: 14, b: 36 };
  const xs = result.samples_deg;
  const x0 = xs[0];
  const x1 = xs[xs.length - 1];
  const all = [...result.gravity_torque_nm, ...result.spring_torque_nm, ...result.residual_nm];
  const yMax = Math.max(0.05, ...all.map(Math.abs)) * 1.12;
  const sx = (v: number) => pad.l + ((v - x0) / (x1 - x0)) * (W - pad.l - pad.r);
  const sy = (v: number) => pad.t + ((yMax - v) / (2 * yMax)) * (H - pad.t - pad.b);
  const path = (ys: number[]) =>
    ys.map((y, i) => `${i === 0 ? "M" : "L"}${sx(xs[i]).toFixed(1)},${sy(y).toFixed(1)}`).join(" ");
  const xTicks = 5;
  const yTicks = [-1, -0.5, 0, 0.5, 1].map((f) => f * yMax);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full">
      {yTicks.map((v) => (
        <g key={v}>
          <line x1={pad.l} x2={W - pad.r} y1={sy(v)} y2={sy(v)} stroke="#cbd5e1" strokeWidth={v === 0 ? 1.2 : 0.6} />
          <text x={pad.l - 6} y={sy(v) + 4} textAnchor="end" fontSize={10} fill="#475569">
            {v.toFixed(2)}
          </text>
        </g>
      ))}
      {Array.from({ length: xTicks + 1 }, (_, i) => {
        const v = x0 + ((x1 - x0) * i) / xTicks;
        return (
          <g key={i}>
            <line x1={sx(v)} x2={sx(v)} y1={pad.t} y2={H - pad.b} stroke="#e2e8f0" strokeWidth={0.6} />
            <text x={sx(v)} y={H - pad.b + 14} textAnchor="middle" fontSize={10} fill="#475569">
              {v.toFixed(0)}°
            </text>
          </g>
        );
      })}
      <path d={path(result.gravity_torque_nm)} fill="none" stroke="#e4572e" strokeWidth={2} />
      <path d={path(result.spring_torque_nm)} fill="none" stroke="#2563eb" strokeWidth={2} />
      <path d={path(result.residual_nm)} fill="none" stroke="#2e933c" strokeWidth={2} />
      <text x={W - pad.r} y={pad.t + 10} textAnchor="end" fontSize={11} fill="#475569">
        纵轴 N·m · 横轴关节角
      </text>
      <g fontSize={11}>
        <line x1={pad.l + 8} x2={pad.l + 26} y1={H - 10} y2={H - 10} stroke="#e4572e" strokeWidth={2} />
        <text x={pad.l + 30} y={H - 6} fill="#334155">重力矩</text>
        <line x1={pad.l + 82} x2={pad.l + 100} y1={H - 10} y2={H - 10} stroke="#2563eb" strokeWidth={2} />
        <text x={pad.l + 104} y={H - 6} fill="#334155">弹簧力矩</text>
        <line x1={pad.l + 170} x2={pad.l + 188} y1={H - 10} y2={H - 10} stroke="#2e933c" strokeWidth={2} />
        <text x={pad.l + 192} y={H - 6} fill="#334155">残余</text>
      </g>
    </svg>
  );
};

const AnchorDiagram: React.FC<{ result: SolveResult }> = ({ result }) => {
  const S = 240;
  const c = S / 2;
  const { anchor_a, anchor_b } = result.spring;
  const rMax = Math.max(anchor_a.r_mm, anchor_b.r_mm, 20) + 8;
  const sc = (c - 26) / rMax;
  const pt = (r: number, phiDeg: number) => {
    const rad = (phiDeg * Math.PI) / 180;
    return { x: c + r * sc * Math.cos(rad), y: c - r * sc * Math.sin(rad) };
  };
  const A = pt(anchor_a.r_mm, anchor_a.phi_deg);
  const B = pt(anchor_b.r_mm, anchor_b.phi_deg);
  const dir = result.child_dir_deg ?? 0;
  const tip = pt(rMax, dir);
  return (
    <svg viewBox={`0 0 ${S} ${S}`} className="w-full max-w-[260px]">
      <line x1={12} x2={S - 12} y1={c} y2={c} stroke="#e2e8f0" strokeWidth={1} />
      <line x1={c} x2={c} y1={12} y2={S - 12} stroke="#e2e8f0" strokeWidth={1} />
      <text x={S - 16} y={c - 4} fontSize={10} fill="#94a3b8">x</text>
      <text x={c + 4} y={16} fontSize={10} fill="#94a3b8">y</text>
      <line x1={c} y1={c} x2={tip.x} y2={tip.y} stroke="#94a3b8" strokeWidth={6} strokeLinecap="round" opacity={0.5} />
      <text x={tip.x} y={tip.y} fontSize={10} fill="#64748b" textAnchor="middle">子连杆</text>
      <line x1={A.x} y1={A.y} x2={B.x} y2={B.y} stroke="#8c3b8c" strokeWidth={2} strokeDasharray="5 3" />
      <circle cx={c} cy={c} r={4} fill="#334155" />
      <circle cx={A.x} cy={A.y} r={6} fill="#e4572e" />
      <text x={A.x + 8} y={A.y - 6} fontSize={11} fill="#b23a1a" fontWeight={600}>A</text>
      <circle cx={B.x} cy={B.y} r={6} fill="#2563eb" />
      <text x={B.x + 8} y={B.y + 14} fontSize={11} fill="#1d4ed8" fontWeight={600}>B</text>
      <text x={10} y={S - 8} fontSize={9} fill="#94a3b8">
        零位系 · 虚线=弹簧 · 灰箭头=子连杆
      </text>
    </svg>
  );
};

const Stat: React.FC<{ label: string; value: string }> = ({ label, value }) => (
  <div className="rounded-md border border-sky-200 bg-sky-50 px-3 py-2">
    <div className="text-xs text-slate-600">{label}</div>
    <div className="text-base font-semibold text-slate-900 tabular-nums">{value}</div>
  </div>
);

const GravityComp: React.FC = () => {
  const navigate = useNavigate();
  const location = useLocation();
  const selected = location.state as { leader_port?: string; leader_config?: string } | null;
  const { baseUrl, fetchWithHeaders } = useApi();

  const [workspace, setWorkspace] = useState<"live" | "spring">("live");
  const [liveActive, setLiveActive] = useState(false);
  const [joints, setJoints] = useState<JointInfo[]>([]);
  const [joint, setJoint] = useState<string>("shoulder_lift");
  const [minDeg, setMinDeg] = useState<number>(0);
  const [maxDeg, setMaxDeg] = useState<number>(0);
  const [solving, setSolving] = useState(false);
  const [result, setResult] = useState<SolveResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    apiRequest<{ joints: JointInfo[] }>(baseUrl, fetchWithHeaders, "/gravity-comp/joints")
      .then((data) => {
        setJoints(data.joints);
        const first = data.joints.find((j) => j.name === "shoulder_lift") ?? data.joints[0];
        if (first) {
          setJoint(first.name);
          setMinDeg(first.default_range_deg[0]);
          setMaxDeg(first.default_range_deg[1]);
        }
      })
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
  }, [baseUrl, fetchWithHeaders]);

  const selectJoint = (name: string) => {
    setJoint(name);
    setResult(null);
    setError(null);
    const info = joints.find((j) => j.name === name);
    if (info) {
      setMinDeg(info.default_range_deg[0]);
      setMaxDeg(info.default_range_deg[1]);
    }
  };

  const solve = async () => {
    setSolving(true);
    setError(null);
    try {
      const data = await apiRequest<SolveResult>(baseUrl, fetchWithHeaders, "/gravity-comp/solve", {
        method: "POST",
        body: { joint, min_deg: minDeg, max_deg: maxDeg },
      });
      setResult(data);
    } catch (e) {
      setResult(null);
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSolving(false);
    }
  };

  const info = joints.find((j) => j.name === joint);

  return (
    <div className="leforge-page min-h-screen text-slate-900 p-4 lg:p-8">
      <div className="max-w-[1200px] mx-auto">
        <div className="flex flex-wrap items-center gap-3 mb-5">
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
            <h1 className="text-2xl font-bold">重力补偿 <span className="hidden sm:inline text-lg font-normal text-slate-500">Gravity Compensation</span></h1>
          </div>
          <div className="sm:ml-auto flex flex-wrap gap-1 rounded-xl border border-sky-300 bg-sky-100/70 p-1.5 w-fit" role="group" aria-label="重力补偿方式">
            <Button variant={workspace === "live" ? "default" : "ghost"} onClick={() => setWorkspace("live")} aria-pressed={workspace === "live"}>实时补偿与标定</Button>
            <Button variant={workspace === "spring" ? "default" : "ghost"} onClick={() => setWorkspace("spring")} aria-pressed={workspace === "spring"}>弹簧求解</Button>
          </div>
        </div>
        <div hidden={workspace !== "live"}>
          <GravityLivePanel initialPort={selected?.leader_port} initialConfig={selected?.leader_config} onActiveChange={setLiveActive} />
        </div>
        <div hidden={workspace !== "spring"}>
        {liveActive && <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-300 bg-amber-50 px-4 py-3 text-sm text-amber-900"><span>实时补偿仍在运行。</span><Button size="sm" variant="outline" onClick={() => setWorkspace("live")}>返回实时控制</Button></div>}
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <Card className="bg-sky-50/70 border-sky-300 backdrop-blur-sm lg:col-span-1">
            <CardHeader>
              <CardTitle className="flex items-center gap-2 text-slate-800">
                <Scale className="w-5 h-5 text-blue-700" />
                弹簧求解 Spring
              </CardTitle>
            </CardHeader>
            <CardContent className="space-y-4">
              <p className="text-sm text-slate-500">用于估算额外机械弹簧的力矩曲线，辅助选型和安装。不控制舵机，也不参与实时补偿。</p>
              <div className="space-y-2">
                <Label className="text-sm font-medium text-slate-700">关节 Joint</Label>
                <Select value={joint} onValueChange={selectJoint}>
                  <SelectTrigger className="bg-sky-200 border-sky-300 text-slate-900">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent className="bg-sky-50 border-sky-300 text-slate-900">
                    {joints.map((j) => (
                      <SelectItem key={j.name} value={j.name}>
                        {j.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                {info && (
                  <div className="text-xs text-slate-500">
                    行程 {info.limit_deg[0]}° ~ {info.limit_deg[1]}°
                  </div>
                )}
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div className="space-y-1">
                  <Label className="text-sm font-medium text-slate-700">区间起 °</Label>
                  <NumberInput
                    integer={false}
                    value={minDeg}
                    onChange={(v) => setMinDeg(v ?? 0)}
                    className="bg-sky-200 border-sky-300 text-slate-900"
                  />
                </div>
                <div className="space-y-1">
                  <Label className="text-sm font-medium text-slate-700">区间止 °</Label>
                  <NumberInput
                    integer={false}
                    value={maxDeg}
                    onChange={(v) => setMaxDeg(v ?? 0)}
                    className="bg-sky-200 border-sky-300 text-slate-900"
                  />
                </div>
              </div>

              <Button
                onClick={solve}
                disabled={solving || joints.length === 0}
                className="w-full bg-blue-600 hover:bg-blue-700 text-white"
              >
                {solving && <Loader2 className="mr-2 h-4 w-4 animate-spin" />}
                求解弹簧
              </Button>

              {error && (
                <div className="rounded-md border border-red-300 bg-red-50 px-3 py-2 text-sm text-red-700">
                  {error}
                </div>
              )}

              {result && (
                <div className="space-y-2">
                  <Stat label="刚度 k (N/mm)" value={result.spring.k_n_per_mm.toFixed(2)} />
                  <Stat label="原长 L0 (mm)" value={result.spring.free_len_mm.toFixed(1)} />
                  <Stat
                    label="工作长度 (mm)"
                    value={`${result.spring.length_min_mm.toFixed(0)} ~ ${result.spring.length_max_mm.toFixed(0)}（伸长 ${result.spring.max_stretch.toFixed(1)}×）`}
                  />
                  <Stat
                    label="挂点 A（父侧 r / φ）"
                    value={`${result.spring.anchor_a.r_mm.toFixed(0)}mm / ${result.spring.anchor_a.phi_deg.toFixed(0)}°`}
                  />
                  <Stat
                    label="挂点 B（子侧 r / φ）"
                    value={`${result.spring.anchor_b.r_mm.toFixed(0)}mm / ${result.spring.anchor_b.phi_deg.toFixed(0)}°`}
                  />
                  <Stat
                    label="残余力矩 最大 / RMS (N·m)"
                    value={`${result.metrics.max_residual_nm.toFixed(3)} / ${result.metrics.rms_residual_nm.toFixed(3)}`}
                  />
                  <Stat
                    label="原始最大重力矩 (N·m)"
                    value={result.metrics.max_gravity_nm.toFixed(3)}
                  />
                </div>
              )}
            </CardContent>
          </Card>

          <Card className="bg-sky-50/70 border-sky-300 backdrop-blur-sm lg:col-span-2">
            <CardHeader>
              <CardTitle className="text-slate-800">力矩曲线 Torque</CardTitle>
            </CardHeader>
            <CardContent>
              {result ? (
                <TorqueChart result={result} />
              ) : (
                <div className="flex h-[280px] items-center justify-center text-sm text-slate-500">
                  选择关节和区间后点击「求解弹簧」
                </div>
              )}
            </CardContent>
          </Card>
        </div>

        {result && (
          <div className="grid grid-cols-1 lg:grid-cols-3 gap-6 mt-6">
            <Card className="bg-sky-50/70 border-sky-300 backdrop-blur-sm">
              <CardHeader>
                <CardTitle className="text-slate-800">挂点示意 Anchors</CardTitle>
              </CardHeader>
              <CardContent className="flex justify-center">
                <AnchorDiagram result={result} />
              </CardContent>
            </Card>

            <Card className="bg-sky-50/70 border-sky-300 backdrop-blur-sm lg:col-span-2">
              <CardHeader>
                <CardTitle className="text-slate-800">复现步骤 Steps</CardTitle>
              </CardHeader>
              <CardContent className="text-sm text-slate-700">
                <ol className="list-decimal space-y-2 pl-5">
                  <li>
                    备料：张力弹簧/橡皮筋，刚度 k、原长 L0 取求解值；工作长度在 Lmin~Lmax 内，伸长不超过 {result.spring.max_stretch} 倍原长
                  </li>
                  <li>
                    在关节平面内装挂点：A 点固定在父侧连杆（r={result.spring.anchor_a.r_mm}mm, φ={result.spring.anchor_a.phi_deg}°），B 点固定在子侧连杆（r={result.spring.anchor_b.r_mm}mm, φ={result.spring.anchor_b.phi_deg}°），M3 螺丝/扎带/打印挂钩
                  </li>
                  <li>φ 从关节零位局部 x 轴起算；子连杆方向见挂点示意图灰箭头</li>
                  <li>先把关节放到区间中位再挂弹簧，确认全区间受拉不松垮</li>
                  <li>区间内多点松手验证：应缓慢回落而非快速砸下；偏差大时微调挂点半径 1~2mm 重算</li>
                  <li>软件无需改动：沿用原标定/遥操作/录制流程</li>
                </ol>
                <div className="mt-3 text-xs text-slate-500">
                  力矩按 SO-101 URDF 质量模型计算，其余关节取零位；实际以称重/手感为准
                </div>
              </CardContent>
            </Card>
          </div>
        )}
        </div>
      </div>
    </div>
  );
};

export default GravityComp;
