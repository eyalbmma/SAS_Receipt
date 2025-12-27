import { NavLink } from "react-router-dom";
import type { UsageInfo } from "../types/receipt";
import { UsageBadge } from "./UsageBadge";

interface LayoutProps {
  children: React.ReactNode;
  usage: UsageInfo | null;
}

export function Layout({ children, usage }: LayoutProps) {
  return (
    <div className="min-h-screen bg-slate-100">
      <header className="bg-white shadow-sm">
        <div className="max-w-5xl mx-auto px-4 py-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <span className="font-semibold text-lg text-slate-800">ReceiptFlow</span>
            <span className="text-xs px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-700">
              BETA
            </span>
          </div>
          <nav className="flex items-center gap-4 text-sm">
            <NavLink
              to="/"
              className={({ isActive }) =>
                `px-3 py-1 rounded-md transition-colors ${
                  isActive
                    ? "bg-emerald-100 text-emerald-700 font-medium"
                    : "text-slate-600 hover:text-slate-800 hover:bg-slate-100"
                }`
              }
            >
              Upload
            </NavLink>
            <NavLink
              to="/receipts"
              className={({ isActive }) =>
                `px-3 py-1 rounded-md transition-colors ${
                  isActive
                    ? "bg-emerald-100 text-emerald-700 font-medium"
                    : "text-slate-600 hover:text-slate-800 hover:bg-slate-100"
                }`
              }
            >
              My Receipts
            </NavLink>
            <UsageBadge usage={usage} />
          </nav>
        </div>
      </header>

      <main className="bg-slate-100 min-h-screen">
        <div className="max-w-5xl mx-auto px-4 py-6">
          {children}
        </div>
      </main>
    </div>
  );
}

