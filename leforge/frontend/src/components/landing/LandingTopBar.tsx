import React from "react";
import { ForgeMark } from "@/components/Logo";
import HfAuthChip from "./HfAuthChip";
import type { WorldMode } from "@/lib/worldMode";

interface LandingTopBarProps {
  mode: WorldMode;
  onModeChange: (mode: WorldMode) => void;
}

const MODES: { key: WorldMode | "sim2real"; label: string; disabled?: boolean }[] = [
  { key: "real", label: "REAL" },
  { key: "sim", label: "SIM" },
  { key: "sim2real", label: "sim2real", disabled: true },
];

const LandingTopBar: React.FC<LandingTopBarProps> = ({ mode, onModeChange }) => {
  const activeIndex = Math.max(0, MODES.findIndex((m) => m.key === mode));

  return (
    <header className="sticky top-0 z-30 w-full border-b border-sky-200/60 bg-sky-100/60 backdrop-blur-xl supports-[backdrop-filter]:bg-sky-100/45">
      <div className="mx-auto flex h-12 max-w-[1680px] items-center justify-between px-4">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <ForgeMark className="h-6 w-auto" />
            <span className="text-lg font-semibold tracking-tight text-slate-900">
              LeForge
            </span>
          </div>
          <div
            role="group"
            aria-label="Mode"
            className="relative grid grid-cols-3 items-center rounded-full border border-sky-300/60 bg-sky-100/70 p-0.5 text-[11px] font-medium"
          >
            <span
              aria-hidden="true"
              className="pointer-events-none absolute inset-y-0.5 left-0.5 w-[calc((100%-4px)/3)] rounded-full bg-sky-200 transition-transform duration-200 ease-out"
              style={{ transform: `translateX(${activeIndex * 100}%)` }}
            />
            {MODES.map((m) => {
              const active = mode === m.key;
              return (
                <button
                  key={m.key}
                  type="button"
                  disabled={m.disabled}
                  aria-pressed={active}
                  onClick={() => {
                    if (m.disabled || m.key === mode) return;
                    onModeChange(m.key as WorldMode);
                  }}
                  className={`relative z-10 rounded-full px-2.5 py-1 text-center transition-colors ${
                    m.disabled
                      ? "cursor-not-allowed text-slate-600/50"
                      : active
                        ? "text-slate-900"
                        : "text-slate-600 hover:text-slate-800"
                  }`}
                >
                  {m.label}
                </button>
              );
            })}
          </div>
        </div>
        <HfAuthChip />
      </div>
    </header>
  );
};

export default LandingTopBar;
