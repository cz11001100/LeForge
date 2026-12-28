"""MS6MT local tabletop simulator. No hardware drivers or robot factory."""
from functools import lru_cache
from math import atan2, sqrt, cos, sin, acos, pi, degrees
from pathlib import Path
import numpy as np

HOME = [-90., -90., -60., -120., 90., 0., 100.]
SCENE = Path(__file__).resolve().parents[2] / "leforge/sim/ms6mt-tabletop-mujoco/scene.xml"
CUBES = [(-.315,-.415),(-.155,-.54),(0,-.43),(-.114,-.305)]
TRAY = [(.19,-.505),(.28,-.505),(.19,-.415),(.28,-.415)]


@lru_cache(maxsize=1)
def model():
    import mujoco
    return mujoco.MjModel.from_xml_path(str(SCENE))


def vertical(x, y, z, gap):
    """Elbow-down branch, TCP 152 mm past J6. Base raised on 46 mm fixture."""
    reach = sqrt(x*x+y*y-.135**2)
    yaw = atan2(y,x)-atan2(-reach,-.135)
    u,v = .1145-reach,-.090-z
    a,b = .45,.3975
    q3 = -acos((u*u+v*v-a*a-b*b)/(2*a*b))
    q2 = atan2(v,u)-atan2(b*sin(q3),a+b*cos(q3))
    return [degrees(yaw)-90,degrees(q2),degrees(q3),-270-degrees(q2+q3),90,degrees(yaw),gap]


def controls(pose):
    return np.r_[np.radians(pose[:6]), [pose[6]/2000]*2]


class Table:
    def __init__(self):
        import mujoco
        self.mj = mujoco
        self.model = model()
        self.d = mujoco.MjData(self.model)
        self.reset()

    def reset(self):
        self.mj.mj_resetData(self.model,self.d)
        self.goal = np.array(HOME)
        self.d.qpos[:8] = self.d.ctrl[:] = controls(HOME)
        self.mj.mj_forward(self.model,self.d)
        self.paused = False
        self.queue = []
        self.phase = ""
        self.elapsed = 0.
        self.notice = ""

    def demo(self):
        self.reset()
        for i, ((x,y),(tx,ty)) in enumerate(zip(CUBES, TRAY)):
            def add(label, duration, pose):
                self.queue.append((f"{i+1}/4 · {label}",duration,np.asarray(pose)))
            add("对准方块",1.7 if i==0 else 1.45,vertical(x,y,.19,88))
            add("下降",1.,vertical(x,y,.029,88))
            add("夹紧",.65,vertical(x,y,.029,38))
            add("提起",1.,vertical(x,y,.19,38))
            add("移至托盘",1.8,vertical(tx,ty,.19,38))
            add("放下",.95,vertical(tx,ty,.04,38))
            add("松开",.55,vertical(tx,ty,.04,84))
            add("撤回",.85,vertical(tx,ty,.19,84))
        self.queue.append(("返回初始姿态",1.7,np.array(HOME)))

    def translate(self, axis, distance):
        """Move the requested TCP along a world axis using the model's site Jacobian."""
        scratch = self.mj.MjData(self.model)
        scratch.qpos[:8] = controls(self.goal)
        self.mj.mj_forward(self.model, scratch)
        target = scratch.site_xpos[0].copy()
        target[axis] += distance
        jac = np.empty((6, self.model.nv))
        for _ in range(10):
            err = target - scratch.site_xpos[0]
            if np.linalg.norm(err) < 1e-5:
                self.goal[:6] = np.degrees(scratch.qpos[:6])
                return
            self.mj.mj_jacSite(self.model, scratch, jac[:3], jac[3:], 0)
            j = jac[:, :6]
            dq = j.T @ np.linalg.solve(j @ j.T + .0001*np.eye(6), np.r_[err, [0.]*3])
            scratch.qpos[:6] += dq
            if np.max(abs(scratch.qpos[:6])) > pi or np.max(abs(dq)) > .15:
                break
            self.mj.mj_forward(self.model, scratch)
        self.notice = "此方向接近限位或奇异位置，请调整关节。"

    def command(self, msg):
        op = msg["op"]
        self.notice = ""
        if op == "reset":
            self.reset()
        elif op == "pause":
            self.paused = not self.paused
        elif op == "demo":
            self.demo()
        elif op == "cancel":
            self.queue.clear()
            self.phase = ""
            self.goal = self.pose().clip([-180]*6+[0],[180]*6+[100])
        elif op == "translate":
            axis, mm = msg.get("axis"), msg.get("mm")
            if type(axis) is not int or not 0 <= axis < 3 or type(mm) is not int or abs(mm) not in (2,10):
                raise ValueError("无效的仿真位移。")
            if not self.queue:
                self.translate(axis,mm/1000)
        elif op == "target":
            values = msg["pose"]
            if not isinstance(values,list) or len(values)!=7 or not all(type(v) in (int,float) for v in values):
                raise ValueError("需要七维仿真目标。")
            q = np.asarray(values,dtype=float)
            if not np.isfinite(q).all() or np.max(np.abs(q[:6]))>180 or not 0<=q[6]<=100:
                raise ValueError("仿真目标越界。")
            if not self.queue:
                self.goal = q
        else:
            raise ValueError("仿真不支持该操作。")

    def pose(self):
        return np.r_[np.degrees(self.d.qpos[:6]),sum(self.d.qpos[6:8])*1000]

    def step(self, ticks):
        if self.paused:
            return
        while ticks>0:
            n=min(ticks,5)
            dt=n*self.model.opt.timestep
            if self.queue:
                self.phase,duration,end=self.queue[0]
                if not self.elapsed:
                    self.start=self.goal
                self.elapsed+=dt
                t=min(1.,self.elapsed/duration)
                self.goal=self.start+(end-self.start)*(t*t*(3-2*t))
                if t>=1:
                    self.queue.pop(0)
                    self.elapsed=0.
                    if not self.queue:
                        self.phase=""
            delta=controls(self.goal)-self.d.ctrl
            rate=np.array([1.75]*6+[.06,.06])*dt
            self.d.ctrl[:]+=np.clip(delta,-rate,rate)
            self.mj.mj_step(self.model,self.d,nstep=n)
            ticks-=n

    def frame(self):
        pos=self.d.xpos[1:]
        objects=pos[-4:]
        inside=(abs(objects[:,0]-.235)<.103)&(abs(objects[:,1]+.46)<.103)&(objects[:,2]<.065)&(objects[:,2]>.01)
        return dict(sim=True,notice=self.notice,pose=self.pose().round(3).tolist(),goal=self.goal.round(3).tolist(),
                    bodies=np.c_[pos,self.d.xquat[1:]].round(7).tolist(),tcp=self.d.site_xpos[0].tolist(),
                    score=int(inside.sum()),paused=self.paused,phase=self.phase,time=round(self.d.time,2))
