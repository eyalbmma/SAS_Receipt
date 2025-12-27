import type { UsageInfo } from "../types/receipt";

interface UsageBadgeProps {
  usage: UsageInfo | null;
}

export function UsageBadge({ usage }: UsageBadgeProps) {
  if (!usage) {
    return (
      <div className="text-xs px-3 py-1 rounded-full bg-slate-100 text-slate-500">
        Loading...
      </div>
    );
  }

  return (
    <div className="text-xs px-3 py-1 rounded-full bg-slate-100 text-slate-700 flex items-center gap-2">
      <span>{usage.plan === "free" ? "Free plan" : usage.plan}</span>
      <span>
        {usage.free_receipts_used} / {usage.free_limit} used
      </span>
      {usage.remaining_free === 0 && (
        <span className="ml-1 text-red-600 font-semibold">Limit reached</span>
      )}
    </div>
  );
}

