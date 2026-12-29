import { useEffect, useState } from "react";
import { useApi } from "@/contexts/ApiContext";
import LinuxJog from "./MS6MTJogLinux";
import WindowsJog from "./MS6MTJogWindows";

export default function MS6MTJog({ name }: { name: string }) {
  const { baseUrl } = useApi();
  const [platform, setPlatform] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    setPlatform(null);
    fetch(`${baseUrl}/ms6mt-jog-platform`, { signal: controller.signal })
      .then(response => { if (!response.ok) throw new Error("platform"); return response.json(); })
      .then(data => setPlatform(data.platform))
      .catch(() => { if (!controller.signal.aborted) setPlatform("error"); });
    return () => controller.abort();
  }, [baseUrl]);
  if (platform === "linux") return <LinuxJog name={name} />;
  if (platform === "windows") return <WindowsJog name={name} />;
  if (platform === null) return <div>正在识别控制端系统…</div>;
  return <div role="alert">无法识别或不支持控制端系统，请检查 LeForge 后端。</div>;
}
