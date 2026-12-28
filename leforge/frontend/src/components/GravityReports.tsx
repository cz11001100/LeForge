import { useEffect, useState } from "react";
import { Activity, History, Radio } from "lucide-react";
import { useApi } from "@/contexts/ApiContext";
import { jointNames, type GravityLiveStatus } from "./gravityLive";

const format = (value?: number | null, digits = 2) =>
  typeof value === "number" && Number.isFinite(value) ? value.toFixed(digits) : "—";

interface RecordRow {
  joint: string;
  gain: number;
  pid: (number | null)[];
  samples: number;
  speed: number | null;
  mean: number;
  max: number;
}
interface FollowReport {
  ended: string;
  hz: number;
  rows: RecordRow[];
}

// At zero gain the last setpoint equals the last measured angle. A change in
// hand speed will therefore change this error even when resistance is identical.
function movementNote(reports: FollowReport[]) {
  const [last, previous] = reports;
  if (!last || last.rows.length !== 1 || last.rows[0].gain !== 0) return null;
  const current = last.rows[0];
  const baseline = previous?.rows[0];
  const explanation = "增益为 0 时，平均差反映每个周期拖过的角度，不能用来判断阻力。";
  if (
    !baseline ||
    previous.rows.length !== 1 ||
    baseline.gain !== 0 ||
    current.joint !== baseline.joint ||
    !current.speed ||
    !baseline.speed ||
    !previous.hz ||
    Math.abs(last.hz / previous.hz - 1) > 0.02
  )
    return explanation;
  const change = current.speed / baseline.speed - 1;
  return (
    "最近两次" +
    jointNames[current.joint] +
    "轴测试，移动均速" +
    (Math.abs(change) < 0.005
      ? "接近"
      : (change > 0 ? "提高 " : "下降 ") + format(Math.abs(change) * 100, 1) + "%") +
    "。" +
    explanation
  );
}

export function FollowHistory({ port, config, live }: { port: string; config: string; live: GravityLiveStatus }) {
  const { baseUrl, fetchWithHeaders } = useApi();
  const [reports, setReports] = useState<FollowReport[]>([]);
  const [message, setMessage] = useState("");
  useEffect(() => {
    let cancelled = false;
    setReports([]);
    if (!port || !config) {
      setMessage("填写串口并选择标定配置，查看对应的测试记录。");
      return;
    }
    setMessage("正在读取记录…");
    const query = new URLSearchParams({ port, config_file: config });
    const timer = setTimeout(async () => {
      try {
        const response = await fetchWithHeaders(baseUrl + "/gravity-live/history?" + query);
        if (!response.ok) throw new Error();
        const data: FollowReport[] = await response.json();
        if (!cancelled) {
          setReports(data);
          setMessage(data.length ? "" : "暂无移动记录。位置跟随结束后自动保存。");
        }
      } catch {
        if (!cancelled) setMessage("未能读取历史记录，请检查后台连接。");
      }
    }, 200);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [baseUrl, fetchWithHeaders, port, config, live.follow_archive, live.active]);
  return (
    <section className="gc-box">
      <h3>
        <History size={17} />
        跟随测试对比<small>最近 6 次 · 当前串口与配置</small>
      </h3>
      {message ? (
        <p className="gc-note">{message}</p>
      ) : (
        <>
          <div className="gc-scroll">
            <table>
              <thead>
                <tr>
                  <th>结束时间</th>
                  <th>关节</th>
                  <th>频率 Hz</th>
                  <th>P / I / D</th>
                  <th>增益</th>
                  <th>均速 °/s</th>
                  <th>平均差 °</th>
                  <th>最大差 °</th>
                  <th>样本</th>
                </tr>
              </thead>
              <tbody>
                {reports.flatMap((report) =>
                  report.rows.map((row) => (
                    <tr key={report.ended + row.joint}>
                      <td>
                        {new Date(report.ended).toLocaleString("zh-CN", {
                          month: "2-digit",
                          day: "2-digit",
                          hour: "2-digit",
                          minute: "2-digit",
                          second: "2-digit",
                          hour12: false,
                        })}
                      </td>
                      <td>{jointNames[row.joint]}</td>
                      <td>{format(report.hz, 1)}</td>
                      <td>{row.pid.map((v) => v ?? "—").join(" / ")}</td>
                      <td>{row.gain}</td>
                      <td>{format(row.speed)}</td>
                      <td>{format(row.mean, 3)}</td>
                      <td>{format(row.max, 3)}</td>
                      <td>{row.samples}</td>
                    </tr>
                  )),
                )}
              </tbody>
            </table>
          </div>
          <p className="gc-note">
            {movementNote(reports) ?? "位置差是上次目标与当前角度之差的绝对值，包含手动移动和补偿偏置。"} —
            表示未记录或未改写。
          </p>
        </>
      )}
      {live.follow_archive_error && <p role="alert">统计保存失败，{live.follow_archive_error}</p>}
      {live.follow_archive && (
        <details>
          <summary>查看本次报告路径</summary>
          <p className="break-all">{live.follow_archive}</p>
        </details>
      )}
    </section>
  );
}

export function FollowSummary({ live }: { live: GravityLiveStatus }) {
  const timing = live.timing;
  const full = live.run_timing;
  const motion = Object.entries(live.motion_summary ?? {});
  return (
    <section className="gc-box">
      <h3>
        <Activity size={17} />
        跟随诊断<small>{live.active ? "运行中" : timing ? "上次运行" : "等待启动"}</small>
      </h3>
      <dl className="gc-metrics">
        <div>
          <dt>实际频率</dt>
          <dd>
            {timing ? format(full?.hz ?? live.hz, 1) : "—"} <small>Hz</small>
          </dd>
        </div>
        <div>
          <dt>周期 P95</dt>
          <dd>
            {format(timing?.interval.p95_ms)} <small>ms</small>
          </dd>
        </div>
        <div>
          <dt>{full ? "全程超时" : "窗口超时"}</dt>
          <dd>
            {full?.overruns ?? timing?.overruns ?? "—"} <small>次</small>
          </dd>
        </div>
      </dl>
      {timing && (
        <p className="gc-note">
          目标 {live.follow_hz ?? 50} Hz ·{" "}
          {Object.entries(live.run_settings ?? {})
            .map(([j, v]) => jointNames[j] + " 增益 " + v.gain_deg_per_nm)
            .join("，")}
        </p>
      )}
      {timing && !motion.length && <p className="gc-note">尚无速度达到 2°/s 的移动样本。</p>}
      {motion.length > 0 && (
        <div className="gc-scroll">
          <table>
            <thead>
              <tr>
                <th>关节</th>
                <th>均速 °/s</th>
                <th>平均差 °</th>
                <th>最大差 °</th>
                <th>样本</th>
              </tr>
            </thead>
            <tbody>
              {motion.map(([joint, m]) => (
                <tr key={joint}>
                  <td>{jointNames[joint]}</td>
                  <td>{format(m.mean_speed_deg_s)}</td>
                  <td>{format(m.mean_abs_error_deg, 3)}</td>
                  <td>{format(m.max_abs_error_deg, 3)}</td>
                  <td>{m.samples}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {timing ? (
        <details>
          <summary>循环耗时与采样详情</summary>
          <p>
            最近 {timing.samples} 个周期的平均 / 最大间隔为 {timing.interval.mean_ms} / {timing.interval.max_ms}{" "}
            ms。
          </p>
          <p>
            读取 / 计算 / 写入 P95 为 {timing.read.p95_ms} / {timing.compute.p95_ms} / {timing.write.p95_ms}{" "}
            ms。主机耗时不含舵机实际响应时间。
          </p>
          {Object.entries(live.run_settings ?? {}).map(([j, v]) => (
            <p key={j}>
              {jointNames[j]}零位 {v.zero_deg}°，方向 {v.direction > 0 ? "+1" : "−1"}
            </p>
          ))}
          {full && (
            <p>
              全程 {full.intervals} 个间隔，超过目标周期 1.5 倍的有 {full.long_intervals} 个。
            </p>
          )}
          {motion.map(([j, m]) => (
            <p key={j}>
              {jointNames[j]}移动 {format(m.moving_s)} 秒，统计速度至少 2°/s 的样本。
            </p>
          ))}
        </details>
      ) : (
        <p className="gc-note">启动后显示实际周期和拖动时的位置差。停止后可在下方对比测试记录。</p>
      )}
    </section>
  );
}

export function JointReadings({ live }: { live: GravityLiveStatus }) {
  const recorded = Object.entries(live.joints);
  if (!recorded.length)
    return (
      <section className="gc-box">
        <h3>
          <Radio size={17} />
          关节角度
        </h3>
        <p className="gc-note">
          {live.active ? "正在读取关节角度…" : "点击「开始观察」后，实时显示各关节角度。停止后保留最后一帧。"}
        </p>
      </section>
    );
  return (
    <section className="gc-box">
      <h3>
        <Radio size={17} />
        {live.active ? "实时关节读数" : "停止前最后一帧"}
        <small>角度 ° · 模型重力矩 N·m</small>
      </h3>
      <div className="gc-scroll">
        <table>
          <thead>
            <tr>
              <th>关节</th>
              <th>状态</th>
              <th>舵机角</th>
              <th>模型角</th>
              <th>重力矩</th>
              <th>请求偏置</th>
              <th>下发偏置</th>
              <th>上次目标差</th>
            </tr>
          </thead>
          <tbody>
            {recorded.map(([joint, j]) => (
              <tr key={joint}>
                <td title={joint}>{jointNames[joint] ?? joint}</td>
                <td className={j.powered ? "gc-highlight" : ""}>
                  {live.pwm_zero_joint === joint && j.powered
                    ? "零 PWM 已使能"
                    : j.powered
                      ? [j.position_limited && "位置限幅", j.offset_limited && "偏置限幅"]
                          .filter(Boolean)
                          .join(" · ") || (live.active ? "已使能" : "曾使能")
                      : "只读"}
                </td>
                <td>{format(j.deg, 1)}</td>
                <td>{format(j.model_deg, 1)}</td>
                <td>{format(j.torque_nm, 3)}</td>
                <td>{j.powered ? format(j.requested_offset_deg, 3) : "—"}</td>
                <td>{j.powered ? format(j.offset_deg, 3) : "—"}</td>
                <td>{format(j.previous_goal_error_deg, 3)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}
