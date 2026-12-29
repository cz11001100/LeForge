import React, { useState } from "react";
import { AlertTriangle, Bot, Loader2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Dialog, DialogContent, DialogFooter } from "@/components/ui/dialog";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import DialogHeading from "@/components/ui/DialogHeading";
import { useApi } from "@/contexts/ApiContext";
import { useToast } from "@/hooks/use-toast";
import type { RobotModel, RobotModelKind } from "@/lib/robotModels";

interface Props {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onImported?: (model: RobotModel) => void | Promise<void>;
}

/** Parse "joint:1" lines into the motors table. */
const parseMotors = (text: string): { name: string; id: number }[] => {
  const out: { name: string; id: number }[] = [];
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    const m = line.match(/^([A-Za-z0-9_.-]+)\s*[:：]\s*(\d+)$/);
    if (!m) throw new Error(`电机表行格式不对（应为 关节名:ID）：${line}`);
    out.push({ name: m[1], id: Number(m[2]) });
  }
  return out;
};

/** Parse movable joint names and referenced mesh basenames from URDF text. */
const parseUrdf = (text: string): { joints: string[]; meshes: string[] } => {
  const doc = new DOMParser().parseFromString(text, "application/xml");
  if (doc.querySelector("parsererror")) throw new Error("URDF 不是合法的 XML");
  const joints = Array.from(doc.querySelectorAll("joint"))
    .filter((j) => (j.getAttribute("type") || "").trim().toLowerCase() !== "fixed")
    .map((j) => (j.getAttribute("name") || "").trim())
    .filter(Boolean);
  const meshes = new Set<string>();
  doc.querySelectorAll("mesh").forEach((m) => {
    const fn = (m.getAttribute("filename") || "").trim();
    if (!fn) return;
    const base = fn.split(/[\\/]/).pop();
    if (base) meshes.add(base);
  });
  return { joints, meshes: Array.from(meshes) };
};

const slugifyModelId = (raw: string): string =>
  raw
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .slice(0, 32);

const RobotModelImportDialog: React.FC<Props> = ({ open, onOpenChange, onImported }) => {
  const { baseUrl } = useApi();
  const { toast } = useToast();
  const [modelId, setModelId] = useState("");
  const [name, setName] = useState("");
  const [kind, setKind] = useState<RobotModelKind>("serial");
  const [motorsText, setMotorsText] = useState("");
  const [urdfFile, setUrdfFile] = useState<File | null>(null);
  const [urdfJoints, setUrdfJoints] = useState<string[]>([]);
  const [urdfMeshes, setUrdfMeshes] = useState<string[]>([]);
  const [meshFiles, setMeshFiles] = useState<File[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const reset = () => {
    setModelId("");
    setName("");
    setKind("serial");
    setMotorsText("");
    setUrdfFile(null);
    setUrdfJoints([]);
    setUrdfMeshes([]);
    setMeshFiles([]);
    setError(null);
  };

  const handleUrdfFile = async (file: File | null) => {
    setUrdfFile(file);
    setUrdfJoints([]);
    setUrdfMeshes([]);
    if (!file) return;
    try {
      const { joints, meshes } = parseUrdf(await file.text());
      setUrdfJoints(joints);
      setUrdfMeshes(meshes);
      if (joints.length > 0) {
        setMotorsText(joints.map((n, i) => `${n}:${i + 1}`).join("\n"));
      }
      const stem = file.name.replace(/\.urdf$/i, "");
      if (!name.trim()) setName(stem);
      if (!modelId.trim()) {
        const slug = slugifyModelId(stem);
        if (/^[a-z][a-z0-9_]{1,31}$/.test(slug)) setModelId(slug);
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const handleSubmit = async () => {
    setError(null);
    let motors: { name: string; id: number }[] = [];
    try {
      if (kind === "serial") motors = parseMotors(motorsText);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return;
    }
    if (kind === "serial" && motors.length === 0) {
      setError("串口机型请选择 URDF（自动识别关节）或填写关节电机表");
      return;
    }
    setSubmitting(true);
    try {
      const manifest =
        kind === "serial"
          ? { id: modelId.trim(), name: name.trim(), kind, motors }
          : { id: modelId.trim(), name: name.trim(), kind };
      const form = new FormData();
      form.append("manifest", JSON.stringify(manifest));
      if (urdfFile) form.append("urdf", urdfFile);
      for (const f of meshFiles) form.append("meshes", f);
      const res = await fetch(`${baseUrl}/robot-models/import`, {
        method: "POST",
        body: form,
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok || data.status !== "success") {
        setError(data.message || `导入失败（HTTP ${res.status}）`);
        return;
      }
      const model = data.model as RobotModel;
      toast({ title: "已新建型号", description: model.name || model.id });
      reset();
      onOpenChange(false);
      await onImported?.(model);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSubmitting(false);
    }
  };

  const addMS6MTPreset = async () => {
    setSubmitting(true);
    setError(null);
    try {
      const res = await fetch(`${baseUrl}/robot-models/presets/ms6mt`, { method: "POST" });
      const data = await res.json();
      if (!res.ok || data.status !== "success") throw new Error(data.message || "添加失败");
      reset();
      onOpenChange(false);
      await onImported?.(data.model as RobotModel);
      toast({ title: "已添加 QKM MS6MT", description: "可选择该型号并配置连接。" });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSubmitting(false);
    }
  };

  const selectedMeshNames = new Set(meshFiles.map((f) => f.name.toLowerCase()));
  const missingMeshes = urdfMeshes.filter((m) => !selectedMeshNames.has(m.toLowerCase()));

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!submitting) onOpenChange(next);
      }}
    >
      <DialogContent className="flex w-[calc(100%-1.5rem)] flex-col gap-0 overflow-hidden border-sky-200 bg-sky-100 p-0 text-slate-900 sm:max-w-[560px]">
        <DialogHeading
          icon={<Bot className="h-4 w-4 text-blue-600" />}
          iconClassName="bg-blue-100"
          title="新建机械臂型号 New arm model"
          description="选 URDF 自动识别关节与网格；也可只登记型号清单。"
        />

        <div className="space-y-4 px-6 py-5">
          <div className="rounded-md border border-sky-300 bg-sky-50 p-3 text-sm text-slate-700">
            <p>已有适配：QKM MS6MT（以太网与专属仿真）。</p>
            <Button type="button" variant="outline" className="mt-2" disabled={submitting} onClick={() => void addMS6MTPreset()}>
              添加 MS6MT
            </Button>
          </div>
          <p className="text-xs text-slate-600">也可登记其他型号。导入模型资料后，连接和控制功能需对应适配后才可使用。</p>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-2">
              <Label htmlFor="rm-id" className="text-sm font-medium text-slate-700">
                型号 ID
              </Label>
              <Input
                id="rm-id"
                value={modelId}
                onChange={(e) => setModelId(e.target.value)}
                placeholder="my_arm"
                disabled={submitting}
                className="bg-sky-50 border-sky-300 text-slate-900"
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="rm-name" className="text-sm font-medium text-slate-700">
                显示名称
              </Label>
              <Input
                id="rm-name"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="My Arm"
                disabled={submitting}
                className="bg-sky-50 border-sky-300 text-slate-900"
              />
            </div>
          </div>

          <div className="space-y-2">
            <Label className="text-sm font-medium text-slate-700">连接类型 / 标定方式</Label>
            <Select
              value={kind}
              onValueChange={(v) => setKind(v as RobotModelKind)}
              disabled={submitting}
            >
              <SelectTrigger className="bg-sky-50 border-sky-300 text-slate-900">
                <SelectValue />
              </SelectTrigger>
              <SelectContent className="bg-sky-50 border-sky-300 text-slate-900">
                <SelectItem value="serial">USB TTL 串口（舵机总线，可标定）</SelectItem>
                <SelectItem value="ethernet">以太网（控制柜 / SDK，如 MS6MT）</SelectItem>
                <SelectItem value="other">其他连接（CAN / ROS2 等，不做网页标定）</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {kind === "serial" && (
            <div className="space-y-2">
              <Label htmlFor="rm-motors" className="text-sm font-medium text-slate-700">
                {urdfJoints.length > 0
                  ? "关节电机表（已从 URDF 识别，可改舵机 ID）"
                  : "关节电机表（每行 关节名:ID）"}
              </Label>
              <textarea
                id="rm-motors"
                value={motorsText}
                onChange={(e) => setMotorsText(e.target.value)}
                placeholder={"shoulder_pan:1\nshoulder_lift:2"}
                disabled={submitting}
                rows={4}
                className="w-full rounded-md border border-sky-300 bg-sky-50 px-3 py-2 font-mono text-sm text-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sky-400"
              />
            </div>
          )}

          <div className="space-y-2">
            <Label htmlFor="rm-urdf" className="text-sm font-medium text-slate-700">
              URDF 文件（可选）
            </Label>
            <Input
              id="rm-urdf"
              type="file"
              accept=".urdf"
              disabled={submitting}
              onChange={(e) => void handleUrdfFile(e.target.files?.[0] ?? null)}
              className="bg-sky-50 border-sky-300 text-slate-900 file:text-slate-800"
            />
          </div>

          <div className="space-y-2">
            <Label htmlFor="rm-meshes" className="text-sm font-medium text-slate-700">
              网格文件（可选，可多选 STL / DAE / OBJ）
            </Label>
            <Input
              id="rm-meshes"
              type="file"
              accept=".stl,.STL,.dae,.DAE,.obj,.OBJ,.ply,.PLY"
              multiple
              disabled={submitting}
              onChange={(e) => setMeshFiles(Array.from(e.target.files ?? []))}
              className="bg-sky-50 border-sky-300 text-slate-900 file:text-slate-800"
            />
            {missingMeshes.length > 0 ? (
              <p className="text-xs text-amber-600">
                URDF 引用了未选择的网格：{missingMeshes.join("、")}
              </p>
            ) : null}
          </div>

          {error ? (
            <Alert className="bg-red-100 border-red-300 text-red-700">
              <AlertTriangle className="h-4 w-4" />
              <AlertDescription className="break-all">{error}</AlertDescription>
            </Alert>
          ) : null}
        </div>

        <DialogFooter className="border-t border-sky-200/70 bg-sky-100/60 px-6 py-3">
          <Button
            variant="outline"
            disabled={submitting}
            onClick={() => onOpenChange(false)}
            className="border-sky-400 text-slate-600 hover:bg-sky-200 hover:text-slate-900"
          >
            取消
          </Button>
          <Button
            onClick={handleSubmit}
            disabled={!modelId.trim() || !name.trim() || submitting}
            className="bg-green-600 text-white hover:bg-green-700 disabled:opacity-40"
          >
            {submitting ? (
              <Loader2 className="w-4 h-4 mr-2 animate-spin" />
            ) : (
              <Bot className="w-4 h-4 mr-2" />
            )}
            {submitting ? "导入中…" : "导入型号"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
};

export default RobotModelImportDialog;
