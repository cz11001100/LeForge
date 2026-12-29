import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { Activity, Settings, XCircle, Loader2, Play, Square, CheckCircle } from "lucide-react";
import { useApi } from "@/contexts/ApiContext";

function CalibrationCard({ status = false, children }: { status?: boolean; children: React.ReactNode }) {
  return (
    <Card className="bg-sky-50/70 border-sky-300 backdrop-blur-sm">
      <CardHeader>
        <CardTitle className="flex items-center gap-2 text-slate-800">
          {status ? <Activity className="w-5 h-5 text-teal-700" /> : <Settings className="w-5 h-5 text-blue-700" />}
          {status ? "状态 Status" : "配置 Configuration"}
        </CardTitle>
      </CardHeader>
      <CardContent className={status ? "space-y-4" : "space-y-6"}>{children}</CardContent>
    </Card>
  );
}

export default function MS6MTConnection({name}:{name:string}) {
  const ref=useRef<WebSocket|null>(null);
  const [status,setStatus]=useState("未连接");
  const [error,setError]=useState("");
  const [data,setData]=useState<{pose:[number,number,number,number,number,number,number|null],sampled:number,info:{jaw_warning?:string,power:number,home:number,moving:number,firmware:string}}|null>(null);
  const {wsBaseUrl}=useApi();
  const closing=useRef(false);
  const releasing=status==="正在释放…";
  useEffect(()=>{
    const leave=()=>ref.current?.close();
    window.addEventListener("pagehide",leave);
    return ()=>{window.removeEventListener("pagehide",leave);leave();ref.current=null};
  },[]);
  const toggle=()=>{
    const active=ref.current;
    if(active){
      closing.current=true;setStatus("正在释放…");setData(null);
      if(active.readyState===WebSocket.OPEN)active.send("disconnect");
      else active.close();
      return;
    }
    closing.current=false;setError("");setStatus("连接中…");
    const url=new URL(wsBaseUrl);
    if(["127.0.0.1","localhost"].includes(location.hostname) && location.port==="8000")url.host=location.host;
    const ws=new WebSocket(url.origin+"/ws/ms6mt/"+encodeURIComponent(name));
    ref.current=ws;
    let timer:number;
    const finish=(message:string)=>{
      window.clearTimeout(timer);
      if(ref.current!==ws)return;
      ref.current=null;ws.close();setData(null);setError(message);
      setStatus(message?"已断开":"控制权已释放");
    };
    const watchdog=()=>{
      window.clearTimeout(timer);
      timer=window.setTimeout(()=>finish("反馈超时，请核对控制柜登录状态。"),10000);
    };
    watchdog();
    ws.onopen=()=>{if(ref.current===ws)ws.send("monitor")};
    ws.onmessage=e=>{
      if(ref.current!==ws)return;
      const msg=JSON.parse(e.data);
      if(msg.error || msg.released){finish(msg.error||"");return}
      if(msg.info?.mode!=="monitor" || !Array.isArray(msg.pose) || msg.pose.length!==7 ||
          !msg.pose.slice(0,6).every(Number.isFinite) || !Number.isFinite(msg.sampled) ||
          (msg.info.jaw_warning ? msg.pose[6]!==null : !Number.isFinite(msg.pose[6]))){
        finish("未收到完整七轴反馈，请检查服务版本。");return;
      }
      if(ws.readyState!==WebSocket.OPEN)return;
      if(closing.current)return;
      setData(msg);setStatus(msg.info.jaw_warning?"臂体已连接 · J7 未就绪":"七轴已连接 · 只读");watchdog();
      ws.send("next");
    };
    ws.onclose=()=>finish("连接中断，未收到释放确认，请核对控制柜。");
  };
  const connecting = status === "连接中…";
  const field = "bg-sky-200 border-sky-300 text-slate-900 rounded-md";
  const label = "text-sm font-medium text-slate-700";

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
      <CalibrationCard>
        <div className="space-y-2">
          <Label className={label} htmlFor="ms-device">设备类型 Device Type</Label>
          <Input id="ms-device" className={field} readOnly value="QKM MS6MT · PGIA-140-80" />
        </div>
        <div className="grid grid-cols-3 gap-3">
          <div className="col-span-2 space-y-2">
            <Label className={label} htmlFor="ms-host">控制柜 IP</Label>
            <Input id="ms-host" className={field} readOnly value="192.168.10.200" />
          </div>
          <div className="space-y-2">
            <Label className={label} htmlFor="ms-port">TCP 端口</Label>
            <Input id="ms-port" className={field} readOnly value="2094" />
          </div>
        </div>
        <Separator className="bg-sky-200" />
        <Button
          variant={data || connecting ? "destructive" : "default"}
          className={`w-full rounded-full py-6 text-lg ${!data && !connecting ? "bg-blue-600 hover:bg-blue-700 text-white" : ""}`}
          disabled={releasing}
          onClick={toggle}
        >
          {releasing ? <Loader2 className="w-5 h-5 mr-2 animate-spin" /> :
            data || connecting ? <Square className="w-5 h-5 mr-2" /> : <Play className="w-5 h-5 mr-2" />}
          {releasing ? status : data ? "断开连接" : connecting ? "取消连接" : "连接机械臂"}
        </Button>
        <div className="space-y-2 pt-2 text-sm text-slate-700">
          <div className="font-medium">连接信息 Connection</div>
          <p>Pallas SDK · 以太网 · 机器人 1</p>
          <p>连接时临时获取控制权，断开时自动释放。仅读取反馈，不上电、不发送动作。</p>
          <p className="text-slate-600">夹爪由控制柜通过 COM1 读取，电脑仅使用网口。</p>
        </div>
      </CalibrationCard>
      <CalibrationCard status>
        <div className="flex items-center justify-between p-3 bg-sky-100/70 rounded-md">
          <span className="text-slate-700">Status:</span>
          <Badge role="status" className={`rounded-md text-slate-900 ${error ? "bg-red-200" : data ? "bg-green-200" : "bg-sky-300"}`}>
            {error ? <XCircle className="h-4 w-4" /> :
              connecting || releasing ? <Loader2 className="h-4 w-4 animate-spin" /> :
              data ? <CheckCircle className="h-4 w-4" /> : <Settings className="h-4 w-4" />}
            <span className="ml-2">{status}</span>
          </Badge>
        </div>
        {error && <Alert variant="destructive"><XCircle className="h-4 w-4" /><AlertDescription>{error}</AlertDescription></Alert>}
        <div className="space-y-3">
          <div className="flex items-center gap-2 text-sm font-medium text-slate-700">
            <Activity className="w-4 h-4 text-purple-700" />关节反馈 Joint feedback
          </div>
          <dl className="bg-sky-50 rounded-lg p-4 border border-sky-300 space-y-3">
            {Array.from({ length: 7 }, (_, i) => {
              const value = data?.pose[i];
              return (
                <div key={i} className="flex items-center justify-between">
                  <dt className="text-slate-900 font-semibold text-sm">{i === 6 ? "J7 夹爪开度" : "J" + (i + 1)}</dt>
                  <dd className="text-slate-700 text-sm font-mono">
                    {value == null ? "—" : i === 6 ? value.toFixed(1) + " mm" : value.toFixed(3) + "°"}
                  </dd>
                </div>
              );
            })}
          </dl>
        </div>
        {data?.info.jaw_warning && <Alert className="border-amber-500"><AlertDescription>
          {data.info.jaw_warning} 当前只显示 J1–J6。页面不会自动初始化夹爪，未就绪时无法录制七轴数据。
        </AlertDescription></Alert>}
        {data && <div className="text-sm text-slate-700 space-y-1">
          <p>上电 {data.info.power === 1 ? "是" : "否"}　回零 {data.info.home === 1 ? "是" : "否"}　运动 {["停止","准备","运动中"][data.info.moving] ?? "未知"}</p>
          <p>采样时间 {new Date(data.sampled * 1000).toLocaleTimeString("zh-CN", { hour12: false })}</p>
        </div>}
      </CalibrationCard>
    </div>
  );
}

