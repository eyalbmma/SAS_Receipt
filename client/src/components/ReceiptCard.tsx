import { useState } from "react";
import type { Receipt } from "../types/receipt";
import { ReceiptItemsList } from "./ReceiptItemsList";

interface ReceiptCardProps {
  receipt: Receipt;
}

export function ReceiptCard({ receipt }: ReceiptCardProps) {
  const [isExpanded, setIsExpanded] = useState(false);
  const [showRawText, setShowRawText] = useState(false);
  
  const isFast = receipt.mode === "fast";

  const formatDate = (dateString: string | null) => {
    if (!dateString) return "Unknown date";
    try {
      const date = new Date(dateString);
      return date.toLocaleDateString("en-US", {
        year: "numeric",
        month: "short",
        day: "numeric",
      });
    } catch {
      return dateString;
    }
  };

  const formatDateTime = (dateString: string | null | undefined) => {
    if (!dateString) return null;
    try {
      const date = new Date(dateString);
      return date.toLocaleString("en-US", {
        year: "numeric",
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch {
      return null;
    }
  };

  const isDuplicate = receipt.is_duplicate === true;

  // Handle FAST receipts with compact UI
  if (isFast) {
    return (
      <div
        className={`rounded-xl shadow-sm p-4 flex flex-col gap-3 ${
          isDuplicate
            ? "bg-[#fffbe6] border-l-4 border-[#facc15]"
            : "bg-white"
        }`}
      >
        <div className="flex justify-between items-start gap-2">
          <div className="flex-1">
            <div className="flex items-center gap-2 mb-1">
              <h3
                className={`font-semibold ${
                  isDuplicate ? "text-[#854d0e]" : "text-slate-800"
                }`}
              >
                {receipt.anchors?.merchant_line ?? "Unknown merchant"}
              </h3>
              <span className="text-xs px-2 py-0.5 rounded-full bg-yellow-100 text-yellow-700 font-medium">
                FAST mode – may be incomplete
              </span>
            </div>
            <p
              className={`text-xs mt-1 ${
                isDuplicate ? "text-[#854d0e]" : "text-slate-500"
              }`}
            >
              {receipt.anchors?.date_line ?? "Unknown date"}
            </p>
            {(receipt.uploaded_filename || receipt.original_filename) && (
              <p
                className={`text-xs mt-1 ${
                  isDuplicate ? "text-[#854d0e]" : "text-slate-500"
                }`}
              >
                Uploaded file: {receipt.uploaded_filename || receipt.original_filename}
              </p>
            )}
            {receipt.client_total_ms !== null && receipt.client_total_ms !== undefined && (
              <p
                className={`text-xs mt-1 ${
                  isDuplicate ? "text-[#854d0e]" : "text-slate-500"
                }`}
              >
                Processed in {(receipt.client_total_ms / 1000).toFixed(1)}s
              </p>
            )}
            {receipt.raw_text && (
              <button
                onClick={() => setShowRawText(!showRawText)}
                className="text-xs text-emerald-600 hover:text-emerald-700 font-medium mt-2"
              >
                {showRawText ? "Hide Raw Text" : "Show Raw Text"}
              </button>
            )}
          </div>
        </div>

        {showRawText && receipt.raw_text && (
          <div className="border-t border-slate-200 pt-3">
            <pre className="text-xs text-slate-600 bg-slate-50 p-3 rounded border border-slate-200 whitespace-pre-wrap break-words max-h-64 overflow-auto">
              {receipt.raw_text}
            </pre>
          </div>
        )}

        {receipt.items && receipt.items.length > 0 && (
          <ReceiptItemsList items={receipt.items} currency={receipt.currency} />
        )}

        {receipt.created_at && (
          <p className="text-xs text-slate-400 mt-1">
            Added: {formatDateTime(receipt.created_at)}
          </p>
        )}
      </div>
    );
  }

  // Handle VISION receipts with existing UI
  return (
    <div
      className={`rounded-xl shadow-sm p-4 flex flex-col gap-3 ${
        isDuplicate
          ? "bg-[#fffbe6] border-l-4 border-[#facc15]"
          : "bg-white"
      }`}
    >
      <div className="flex justify-between items-start gap-2">
        <div className="flex-1">
          <h3
            className={`font-semibold ${
              isDuplicate ? "text-[#854d0e]" : "text-slate-800"
            }`}
          >
            {receipt.merchant_name || "Unknown merchant"}
          </h3>
          <p
            className={`text-xs mt-1 ${
              isDuplicate ? "text-[#854d0e]" : "text-slate-500"
            }`}
          >
            {formatDate(receipt.purchase_date)}
          </p>
          {(receipt.uploaded_filename || receipt.original_filename) && (
            <p
              className={`text-xs mt-1 ${
                isDuplicate ? "text-[#854d0e]" : "text-slate-500"
              }`}
            >
              Uploaded file: {receipt.uploaded_filename || receipt.original_filename}
            </p>
          )}
          {receipt.source === "cache" && !isDuplicate && (
            <p className="text-xs text-yellow-700 mt-1 font-medium">
              ⚠ Already processed (from cache)
            </p>
          )}
          {isDuplicate && receipt.existing_filename && (
            <p className="text-xs text-[#854d0e] mt-1 font-medium">
              ⚠ This receipt is identical to {receipt.existing_filename}. It was already processed.
            </p>
          )}
        </div>
        <div className="flex flex-col items-end gap-1">
          {receipt.category && (
            <span className="text-xs px-2 py-1 rounded-full bg-emerald-100 text-emerald-700 whitespace-nowrap">
              {receipt.category}
            </span>
          )}
        </div>
      </div>

      <div className="flex items-center justify-between">
        <p
          className={`text-sm ${
            isDuplicate ? "text-[#854d0e]" : "text-slate-700"
          }`}
        >
          Total:{" "}
          {receipt.total_amount !== null && receipt.total_amount !== undefined
            ? `${receipt.total_amount.toFixed(2)} ${receipt.currency ?? ""}`
            : "Unknown"}
        </p>
        {isDuplicate ? (
          <span
            className="text-xs text-slate-500 font-medium opacity-60 pointer-events-none"
            style={{ opacity: 0.6 }}
          >
            Duplicate – cannot be opened
          </span>
        ) : (
          receipt.items &&
          receipt.items.length > 0 && (
            <button
              onClick={() => setIsExpanded(!isExpanded)}
              className="text-xs text-emerald-600 hover:text-emerald-700 font-medium"
            >
              {isExpanded ? "Hide Details" : "Show Details"}
            </button>
          )
        )}
      </div>

      {receipt.low_confidence === true && (
        <div className="bg-red-50 border border-red-200 rounded-lg p-3">
          <p className="text-sm text-red-700">
            ⚠️ This receipt looks inconsistent. Numbers may be unreliable.
            Please double-check the amounts or upload a clearer photo.
          </p>
          {receipt.warnings && receipt.warnings.length > 0 && (
            <ul className="mt-2 space-y-1">
              {receipt.warnings.map((warning, index) => (
                <li key={index} className="text-xs text-red-600">
                  • {warning}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {isExpanded && receipt.items && receipt.items.length > 0 && (
        <ReceiptItemsList items={receipt.items} currency={receipt.currency} />
      )}

      {receipt.created_at && (
        <p className="text-xs text-slate-400 mt-1">
          Added: {formatDateTime(receipt.created_at)}
        </p>
      )}
    </div>
  );
}

