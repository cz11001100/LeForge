"""MS6MT local observation recordings and offline dataset tools. No actuator API."""
import base64
import csv
import io
import json
import asyncio
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

import numpy as np
from fastapi import HTTPException, Request, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from .ms6mt_panel import Panel, _LOCAL, router, friendly
from lerobot.utils.constants import HF_LEROBOT_HOME

KEYS = [f"j{i}.pos" for i in range(1, 7)] + ["pgia_mm.pos"]
ROOT = Path(HF_LEROBOT_HOME) / "ms6mt"
IMAGE = "observation.images.front"
STATE = "observation.state"
CLOCK = "observation.elapsed_s"
TRAIN = threading.Lock()


def check_pose(values):
    x = np.asarray(values, dtype=np.float32)
    if x.shape != (7,) or not np.isfinite(x).all() or not 0 <= x[6] <= 100:
        raise ValueError("需要六个有限关节角和 0–100 mm 的夹爪开度。")
    return x


def resolve(name):
    if not re.fullmatch(r"(?:obs|demo)_[0-9]{8}_[0-9]{6}_[a-f0-9]{8}", name):
        raise ValueError("无效的数据集名称。")
    folder = ROOT / name
    if folder.resolve().parent != ROOT.resolve():
        raise ValueError("数据集目录错误。")
    return folder


def save(rows, task, source):
    """Preserve every original sample and its clock, never fabricate targets."""
    from lerobot.datasets.lerobot_dataset import LeRobotDataset
    if not task.strip():
        raise ValueError("任务不能为空。")
    if not 2 <= len(rows) <= 600:
        raise ValueError("每段需要 2–600 帧。")
    times = np.array([r[0] for r in rows], dtype=float)
    if not np.isfinite(times).all() or np.any(np.diff(times) <= 0):
        raise ValueError("时间戳必须严格递增。")
    times -= times[0]
    if not np.all(np.diff(times.astype(np.float32))>0):
        raise ValueError("时间戳精度不足。")
    fps = round((len(rows)-1) / times[-1])
    if not 1 <= fps <= 120:
        raise ValueError("平均采样频率须在 1–120 Hz 内。")
    labeled = rows[0][2] is not None
    images = rows[0][3] is not None
    for _, state, action, image in rows:
        check_pose(state)
        if labeled != (action is not None) or images != (image is not None):
            raise ValueError("帧字段不一致。")
        if labeled:
            target=check_pose(action)
            if np.any(np.abs(target[:6])>180):
                raise ValueError("目标超出当前离线模型的 ±180° 范围。")
    name = ("demo" if labeled else "obs") + datetime.now().strftime("_%Y%m%d_%H%M%S_") + secrets.token_hex(4)
    folder = resolve(name)
    spec = {"dtype":"float32", "shape":(7,), "names":KEYS}
    features = {STATE:spec.copy(), CLOCK:{"dtype":"float32","shape":(1,), "names":["seconds"]}}
    if labeled:
        features["action"] = spec.copy()
    if images:
        features[IMAGE] = {"dtype":"image","shape":rows[0][3].shape, "names":["height","width","channels"]}
    ds = LeRobotDataset.create(repo_id="ms6mt/"+name, root=folder, fps=fps, features=features,
                               robot_type="ms6mt", use_videos=False)
    try:
        for t, (_, state, action, image) in zip(times, rows, strict=True):
            frame = {STATE:check_pose(state), CLOCK:np.array([t],np.float32), "task":task}
            if labeled:
                frame["action"] = check_pose(action)
            if images:
                frame[IMAGE] = image
            ds.add_frame(frame)
        ds.save_episode()
    finally:
        ds.finalize()
    meta = dict(name=name,frames=len(rows),seconds=round(float(times[-1]),3),fps=fps,
                labeled=labeled,camera=images,task=task,source=source)
    (folder/"ms6mt.json").write_text(json.dumps(meta,ensure_ascii=False),encoding="utf8")
    return meta


def read(name):
    import pyarrow.parquet as pq
    from PIL import Image
    folder = resolve(name)
    meta = json.loads((folder/"ms6mt.json").read_text(encoding="utf8"))
    info = json.loads((folder/"meta/info.json").read_text(encoding="utf8"))
    for k in [STATE] + (["action"] if meta["labeled"] else []):
        if info["robot_type"] != "ms6mt" or info["features"][k]["names"] != KEYS:
            raise ValueError("七轴顺序或机型不匹配。")
    rows = []
    for file in sorted((folder/"data").rglob("*.parquet")):
        for sample in pq.read_table(file).to_pylist():
            image = None
            if meta["camera"]:
                image = np.asarray(Image.open(io.BytesIO(sample[IMAGE]["bytes"])).convert("RGB"))
            rows.append((float(np.asarray(sample[CLOCK]).item()),check_pose(sample[STATE]),
                         check_pose(sample["action"]) if meta["labeled"] else None,image))
    if len(rows)!=meta["frames"] or len(rows)<2 or not np.all(np.diff([r[0] for r in rows])>0):
        raise ValueError("数据集帧数或时间戳异常。")
    return meta,rows


HEADER = ["time_s"] + [f"j{i}_deg" for i in range(1,7)] + ["gap_mm"]
TARGET = ["target_"+k for k in HEADER[1:]]


def ingest(data):
    name = data.get("name","")
    text = data["csv"].lstrip("\ufeff")
    if len(text)>500000:
        raise ValueError("CSV 过大。")
    table = csv.reader(io.StringIO(text))
    header = next(table,[])
    expected = (HEADER[:1] if name else HEADER) + TARGET
    if header != expected:
        raise ValueError("表头应为 " + ",".join(expected))
    base = None
    if name:
        meta, base = read(name)
        if meta["labeled"]:
            raise ValueError("已有目标。")
    rows = []
    for i, row in enumerate(table):
        if len(row)!=len(header) or i>=600:
            raise ValueError(f"第 {i+2} 行字段数量错误或超过 600 帧。")
        values = list(map(float,row))
        t = values[0]
        if base is not None:
            if i>=len(base) or abs(base[i][0]-t)>0.0001:
                raise ValueError("目标时间与采样时间不匹配。")
            _, state, _, image = base[i]
        else:
            state,image = values[1:8],None
        rows.append((t,state,values[-7:],image))
    if base is not None and len(rows)!=len(base):
        raise ValueError("每帧都需要独立目标。")
    return save(rows,meta["task"] if name else data["task"][:120], name or "csv")


def replay(name):
    meta,rows = read(name)
    out=[]
    for t,state,action,image in rows:
        jpeg=None
        if image is not None:
            from PIL import Image
            buf=io.BytesIO()
            pic=Image.fromarray(image)
            pic.thumbnail((320,240))
            pic.save(buf,format="JPEG")
            jpeg=base64.b64encode(buf.getvalue()).decode()
        out.append(dict(t=t,state=state.tolist(),action=None if action is None else action.tolist(),jpeg=jpeg))
    return dict(meta=meta,rows=out)


def learn(name, steps, predict=False):
    """A bounded, offline LeRobot ACT run with vision, or a state-only MLP."""
    import torch
    from torch import nn
    from safetensors.torch import load_file, save_file
    meta,rows = read(name)
    if not meta["labeled"] or len(rows)<4:
        raise ValueError("训练需要至少四帧独立目标。")
    if type(steps)!=int or not 1<=steps<=500:
        raise ValueError("步数范围 1–500。")
    n=len(rows)
    paths=resolve(name)
    checkpoint=paths/"offline.safetensors"
    device="cuda" if torch.cuda.is_available() else "cpu"
    states=torch.tensor(np.stack([r[1] for r in rows]),device=device)
    targets=torch.tensor(np.stack([r[2] for r in rows]),device=device)
    vision=meta["camera"]
    kind="ACT" if vision else "MLP"
    if vision:
        from lerobot.configs.types import FeatureType,PolicyFeature
        from lerobot.policies.act.configuration_act import ACTConfig
        from lerobot.policies.act.modeling_act import ACTPolicy
        chunk=min(n,8)
        config=ACTConfig(device=device,chunk_size=chunk,n_action_steps=1,
            dim_model=128,dim_feedforward=512,n_encoder_layers=2,n_decoder_layers=1,
            n_vae_encoder_layers=2,pretrained_backbone_weights=None,
            input_features={STATE:PolicyFeature(FeatureType.STATE,(7,)),
                            IMAGE:PolicyFeature(FeatureType.VISUAL,(3,96,128))},
            output_features={"action":PolicyFeature(FeatureType.ACTION,(7,))})
        model=ACTPolicy(config)
    else:
        model=nn.Sequential(nn.Linear(7,64),nn.ReLU(),nn.Linear(64,64),nn.ReLU(),nn.Linear(64,7))
    model.to(device)
    def batch(ix):
        rgb=np.stack([rows[i][3] for i in ix.tolist()])
        image=torch.from_numpy(rgb).to(device).permute(0,3,1,2).float()/255
        image=nn.functional.interpolate(image,(96,128),mode="bilinear",align_corners=False)
        return {STATE:x[ix],IMAGE:image}
    if predict:
        saved=load_file(str(checkpoint),device=device)
        xm,xs,ym,ys=[saved.pop(k) for k in ("xm","xs","ym","ys")]
        model.load_state_dict(saved)
        x=(states-xm)/xs
        model.eval()
        with torch.inference_mode():
            parts=[]
            for ix in torch.arange(n,device=device).split(8):
                part=model.predict_action_chunk(batch(ix))[:,0] if vision else model(x[ix])
                parts.append(part*ys+ym)
            pred=torch.cat(parts)
            if pred.shape!=(n,7) or not torch.isfinite(pred).all():
                raise ValueError("模型输出无效。")
            return dict(kind=kind,pred=pred.tolist(),mae=(pred-targets).abs().mean(0).tolist())
    xm,xs=states.mean(0),states.std(0).clamp_min(.001)
    ym,ys=targets.mean(0),targets.std(0).clamp_min(.001)
    x,y=(states-xm)/xs,(targets-ym)/ys
    model.train()
    opt=torch.optim.AdamW(model.parameters(),lr=1e-4 if vision else 1e-3)
    for _ in range(steps):
        ix=torch.randint(n,(min(n,4),),device=device)
        if vision:
            ids=ix[:,None]+torch.arange(chunk,device=device)
            loss,_=model({**batch(ix),"action":y[ids.clamp_max(n-1)],"action_is_pad":ids>=n})
        else:
            loss=nn.functional.mse_loss(model(x[ix]),y[ix])
        if not torch.isfinite(loss):
            raise ValueError("训练损失异常。")
        opt.zero_grad()
        loss.backward()
        opt.step()
    tmp=checkpoint.with_suffix(".tmp")
    save_file({**model.state_dict(),"xm":xm,"xs":xs,"ym":ym,"ys":ys},str(tmp),
              metadata={"kind":kind,"steps":str(steps),"keys":json.dumps(KEYS)})
    tmp.replace(checkpoint)
    return dict(kind=kind,steps=steps,loss=float(loss.detach()),device=device)


def process(data):
    op=data["op"]
    if op=="list":
        items=[]
        for file in sorted(ROOT.glob("*/ms6mt.json"), key=lambda f:f.stat().st_mtime, reverse=True):
            items.append({**json.loads(file.read_text(encoding="utf8")),
                          "trained":(file.parent/"offline.safetensors").is_file()})
        return dict(items=items,header=HEADER+TARGET,targets=HEADER[:1]+TARGET)
    if op=="import":
        return ingest(data)
    if op=="replay":
        return replay(data["name"])
    if op in ("train","predict"):
        if not TRAIN.acquire(blocking=False):
            raise ValueError("已有离线模型任务。")
        try:
            return learn(data["name"],data.get("steps",1),op=="predict")
        finally:
            TRAIN.release()
    raise ValueError("未知操作。")


@router.post("/ms6mt/offline")
async def offline(request: Request):
    host=request.headers.get("host","")
    if not request.client or request.client.host not in _LOCAL or host.split(":")[0] not in _LOCAL or request.headers.get("origin")!="http://"+host:
        raise HTTPException(403)
    try:
        data=await request.json()
        return await run_in_threadpool(process,data)
    except Exception as exc:
        raise HTTPException(400,str(exc)[:320]) from exc


def sample_monitor(robot):
    # Time the completed seven-axis query and pair it with a fresh host-side frame.
    state=robot.positions()
    now=time.perf_counter()
    rgb=None
    if "front" in robot.cameras:
        camera=robot.cameras["front"]
        with camera.frame_lock:
            frame=camera.latest_frame
            stamp=camera.latest_timestamp
        if frame is None or stamp is None or abs(now-stamp)>.10:
            raise ValueError("相机与七轴反馈相差超过 100 ms，本段未保存。")
        rgb=frame.copy()
    return now,[state[k] for k in KEYS],rgb


@router.websocket("/ws/ms6mt-record/{name}")
async def capture(ws: WebSocket, name: str):
    from .utils.config import get_robot_record, is_valid_robot_name
    host=ws.headers.get("host","")
    if not ws.client or ws.client.host not in _LOCAL or host.split(":")[0] not in _LOCAL or ws.headers.get("origin")!="http://"+host:
        await ws.close(code=1008)
        return
    await ws.accept()
    panel=Panel()
    rows=[]
    try:
        record=get_robot_record(name) if is_valid_robot_name(name) else None
        if not record or record.get("model")!="ms6mt":
            raise ValueError("请先选择已保存的 MS6MT。")
        cfg=await asyncio.wait_for(ws.receive_json(),6)
        task=cfg["task"].strip()[:120]
        camera=cfg.get("camera")
        if not task or cfg["op"]!="record":
            raise ValueError("请填写任务。")
        try:
            await run_in_threadpool(panel.start,dict(mode="monitor",pgia=True,camera=camera))
            start=time.perf_counter()
            while True:
                stamp,pose,rgb=await run_in_threadpool(sample_monitor,panel.robot)
                elapsed=stamp-start
                if camera is not None and rgb is None:
                    raise ValueError("相机无图像。")
                rows.append((elapsed,pose,None,rgb))
                await asyncio.wait_for(ws.send_json(dict(pose=pose,elapsed=elapsed,count=len(rows))),3)
                op=await asyncio.wait_for(ws.receive_text(),6)
                if op=="discard":
                    rows.clear()
                    break
                if op=="save" or elapsed>=60 or len(rows)>= (180 if camera is not None else 600):
                    break
                if op!="next":
                    raise ValueError("只允许采集。")
                await asyncio.sleep(.08)
        finally:
            await run_in_threadpool(panel.close)
        await ws.send_json({"released":True})
        if rows:
            result=await run_in_threadpool(save,rows,task,"monitor")
            await ws.send_json({"saved":result})
    except WebSocketDisconnect:
        return
    except Exception as exc:
        try:
            await ws.send_json({"error":friendly(exc)})
        except (RuntimeError,WebSocketDisconnect):
            return
    finally:
        try:
            await ws.close()
        except (RuntimeError,WebSocketDisconnect):
            pass

# Six-axis teach observations are separate from seven-axis datasets: the jaw and
# actions are genuinely unknown, not zeros or synthetic targets.
TEACH_ROOT = Path(HF_LEROBOT_HOME) / "ms6mt_teach_observations"
TEACH_LIMIT = 1200


def teach_sample(robot, start):
    started = time.monotonic()
    values = robot.positions()
    completed = time.monotonic()
    joints = [float(values[f"j{i}.pos"]) for i in range(1, 7)]
    if not np.isfinite(joints).all():
        raise ValueError("六轴反馈包含无效数值。")
    try:
        mode = int(robot.arm.get_mode(timeout=600))
        mode_error = None
    except Exception as exc:
        mode, mode_error = None, friendly(exc)
    return {"elapsed_s": completed - start, "read_duration_s": completed - started,
            "host_time_unix_s": time.time(), "joints_deg": joints,
            "state": dict(robot.info), "controller_mode": mode, "mode_error": mode_error}


def save_teach(samples, robot_name, task):
    import os
    from datetime import timezone
    if len(samples) < 2 or len(samples) > TEACH_LIMIT:
        raise ValueError("需要 2 至 1200 帧有效六轴观测。")
    times = [s["elapsed_s"] for s in samples]
    if not all(np.isfinite(t) for t in times) or any(b <= a for a, b in zip(times, times[1:])):
        raise ValueError("采样时间无效，未保存。")
    TEACH_ROOT.mkdir(parents=True, exist_ok=True)
    path = TEACH_ROOT / ("teach_" + datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_") + secrets.token_hex(4) + ".json")
    payload = {"version": 1, "kind": "six_joint_observation", "robot": robot_name,
               "task": task, "joint_unit": "degree", "timestamps": "host, not controller-synchronized",
               "gripper": None, "actions": None, "samples": samples}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return {"path": str(path), "frames": len(samples), "seconds": round(times[-1]-times[0], 3)}


@router.websocket("/ws/ms6mt-teach-observe/{name}")
async def teach_observe(ws: WebSocket, name: str):
    from .utils.config import get_robot_record, is_valid_robot_name
    host = ws.headers.get("host", "")
    if not ws.client or ws.client.host not in _LOCAL or host.split(":")[0] not in _LOCAL or ws.headers.get("origin") != "http://" + host:
        await ws.close(code=1008)
        return
    await ws.accept()
    panel = Panel()
    samples = None
    try:
        record = get_robot_record(name) if is_valid_robot_name(name) else None
        if not record or record.get("model") != "ms6mt":
            raise ValueError("请先选择已保存的 MS6MT。")
        data = await asyncio.wait_for(ws.receive_json(), 6)
        if data != {"op": "observe"}:
            raise ValueError("只允许启动六轴只读观察。")
        await run_in_threadpool(panel.start, {"mode": "read", "pgia": False})
        start = time.monotonic()
        task = ""
        while True:
            frame = await run_in_threadpool(teach_sample, panel.robot, start)
            if samples is not None:
                if len(samples) < TEACH_LIMIT:
                    samples.append(frame)
            await asyncio.wait_for(ws.send_json({"frame": frame, "recording": samples is not None,
                                                 "count": len(samples) if samples is not None else 0}), 3)
            data = await asyncio.wait_for(ws.receive_json(), 6)
            op = data.get("op")
            if op == "next":
                await asyncio.sleep(.08)
            elif op == "record" and samples is None:
                task = str(data.get("task", "")).strip()[:120]
                if not task:
                    raise ValueError("请填写示教名称。")
                samples = []
            elif op == "save" and samples is not None:
                result = await run_in_threadpool(save_teach, samples, name, task)
                samples = None
                await asyncio.wait_for(ws.send_json({"saved": result}), 3)
            elif op == "discard" and samples is not None:
                samples = None
                await asyncio.wait_for(ws.send_json({"discarded": True}), 3)
            elif op == "disconnect":
                if samples is not None:
                    raise ValueError("录制尚未保存，已放弃本段。")
                break
            else:
                raise ValueError("当前状态不支持该操作。")
    except WebSocketDisconnect:
        pass
    except Exception as exc:
        try:
            await ws.send_json({"error": friendly(exc)})
        except (RuntimeError, WebSocketDisconnect):
            pass
    finally:
        try:
            await run_in_threadpool(panel.close)
        except Exception:
            try:
                await ws.send_json({"error": "关闭连接失败，请检查控制柜连接状态。"})
            except (RuntimeError, WebSocketDisconnect):
                pass
        try:
            await ws.close()
        except (RuntimeError, WebSocketDisconnect):
            pass
