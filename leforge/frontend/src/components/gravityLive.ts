import type { Screening } from "./GravityGauge";

export const jointNames: Record<string, string> = {
  shoulder_pan: "底座",
  shoulder_lift: "肩",
  elbow_flex: "肘",
  wrist_flex: "腕",
  wrist_roll: "腕旋转",
};

export interface GravityLiveStatus {
  active: boolean;
  pwm_zero_supported?: boolean;
  pwm_pulse_supported?: boolean;
  pwm_pulse_direction?: "A" | "B" | null;
  pwm_pulse_result?: { direction: string; delta_deg: number } | null;
  pwm_zero_joint?: string | null;
  pwm_zero_remaining?: number | null;
  pwm_zero_archive?: string | null;
  pwm_zero_archive_error?: string | null;
  pwm_zero_sample_count?: number;
  port?: string;
  config_file?: string;
  error: string | null;
  gain_deg_per_nm: number;
  hz: number;
  observe_only?: boolean;
  observe_supported?: boolean;
  pid_supported?: boolean;
  joint_selection_supported?: boolean;
  timing_supported?: boolean;
  motion_summary_supported?: boolean;
  follow_rates_hz?: number[];
  follow_hz?: number;
  follow_archive?: string | null;
  follow_archive_error?: string | null;
  run_timing?: { intervals: number; hz: number; overruns: number; long_intervals: number } | null;
  run_settings?: Record<string, { gain_deg_per_nm: number; zero_deg: number; direction: number }>;
  motion_summary?: Record<
    string,
    {
      samples: number;
      mean_abs_error_deg: number;
      max_abs_error_deg: number;
      mean_speed_deg_s?: number;
      moving_s?: number;
    }
  >;
  timing?: {
    samples: number;
    interval: TimingStats;
    read: TimingStats;
    compute: TimingStats;
    write: TimingStats;
    overruns: number;
  } | null;
  empirical_supported?: boolean;
  diagnostic_supported?: boolean;
  powered_diagnostic_supported?: boolean;
  diagnostic_powered_joint?: string | null;
  diagnostic_only?: boolean;
  diagnostics?: {
    repeatability?: Screening;
    count: number;
    duration_s: number;
    meta: {
      started_utc?: string;
      archive_path?: string;
      mode?: string;
      powered_joint?: string | null;
      end_reason?: string | null;
      error?: string | null;
      field_errors?: Record<string, number>;
    };
    latest: Record<string, Record<string, number | undefined>>;
    joints: Record<string, Record<string, { count: number; min: number | null; max: number | null }>>;
  };
  calibration_hash?: string;
  empirical_mode?: "off" | "trial" | "profile";
  empirical_in_range?: boolean | null;
  sample_stable?: boolean;
  backup_pending?: boolean;
  backup_device?: { port: string; config_file: string } | null;
  recovery?: string | null;
  p_values?: Record<string, { original: number; applied: number }>;
  pid_values?: Record<string, { original: Record<string, number>; applied: Record<string, number> }>;
  joints: Record<
    string,
    {
      deg: number;
      model_deg?: number;
      torque_nm?: number;
      offset_deg?: number;
      requested_offset_deg?: number;
      offset_limited?: boolean;
      position_limited?: boolean;
      powered?: boolean;
      previous_goal_error_deg?: number;
    }
  >;
}

interface TimingStats {
  mean_ms: number;
  p95_ms: number;
  max_ms: number;
}
