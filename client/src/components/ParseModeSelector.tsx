import type { ParseMode } from "../types/receipt";

interface ParseModeSelectorProps {
  value: ParseMode;
  onChange: (mode: ParseMode) => void;
}

export function ParseModeSelector({ value, onChange }: ParseModeSelectorProps) {
  return (
    <div>
      <label className="block text-xs text-slate-500 mb-2">Parse Mode</label>
      <div className="flex gap-2">
        <button
          type="button"
          onClick={() => onChange("vision")}
          className={`flex-1 px-3 py-2 text-sm font-medium rounded-lg transition-colors ${
            value === "vision"
              ? "bg-emerald-500 text-white"
              : "bg-slate-100 text-slate-700 hover:bg-slate-200"
          }`}
        >
          Vision
        </button>
        <button
          type="button"
          onClick={() => onChange("fast")}
          className={`flex-1 px-3 py-2 text-sm font-medium rounded-lg transition-colors ${
            value === "fast"
              ? "bg-emerald-500 text-white"
              : "bg-slate-100 text-slate-700 hover:bg-slate-200"
          }`}
        >
          Fast
        </button>
      </div>
    </div>
  );
}

