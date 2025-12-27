import { useState, useEffect } from "react";
import type { Receipt } from "../types/receipt";
import { UploadArea } from "../components/UploadArea";
import { ReceiptCard } from "../components/ReceiptCard";
import { LoadingState } from "../components/LoadingState";
import { EmptyState } from "../components/EmptyState";
import { ErrorState } from "../components/ErrorState";
import { getReceipts } from "../api/client";
import type { ParseReceiptsResponse } from "../api/client";

// Utility function to download JSON
function downloadJson(data: unknown, baseName: string) {
  const json = JSON.stringify(data, null, 2);
  const blob = new Blob([json], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const timestamp = new Date().toISOString().replace(/[:.]/g, "-");
  const a = document.createElement("a");
  a.href = url;
  a.download = `${baseName}_${timestamp}.json`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

const AUTO_DOWNLOAD_QA_JSON = false;
const REFRESH_AFTER_UPLOAD = false;

interface UploadPageProps {
  reloadUsage?: () => void;
  phone?: string | null;
}

export function UploadPage({ reloadUsage, phone }: UploadPageProps) {
  const [receipts, setReceipts] = useState<Receipt[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [lastApiResponse, setLastApiResponse] = useState<ParseReceiptsResponse | null>(null);

  // Clear error when phone changes (user entered valid phone)
  useEffect(() => {
    if (phone) {
      setErrorMessage(null);
    }
  }, [phone]);

  // Load receipts from API on mount
  useEffect(() => {
    async function loadReceipts() {
      try {
        setIsLoading(true);
        setErrorMessage(null);

        const data = await getReceipts();
        setReceipts(data);
      } catch (err: any) {
        console.error(err);
        const message = err instanceof Error ? err.message : "Failed to load receipts";
        if (
          message === "MISSING_OR_INVALID_PHONE" ||
          message === "INVALID_PHONE"
        ) {
          // Only show error if phone is not valid (not in localStorage)
          if (!phone) {
            setErrorMessage("Missing or invalid phone number. Please enter a valid phone to continue.");
          } else {
            setErrorMessage(null);
          }
        } else {
          setErrorMessage(message);
        }
      } finally {
        setIsLoading(false);
      }
    }

    loadReceipts();
  }, [phone]);

  const handleParsed = (newReceipts: Receipt[]) => {
    // Filter out duplicates - never add duplicates to state
    const nonDuplicateReceipts = newReceipts.filter((r) => r.is_duplicate !== true);
    if (nonDuplicateReceipts.length > 0) {
      setReceipts((prev) => [...nonDuplicateReceipts, ...prev]);
    }
    setErrorMessage(null);
  };

  const handleApiResponse = (apiResponse: ParseReceiptsResponse | null) => {
    if (!apiResponse) return;
    // Store the full API response
    setLastApiResponse(apiResponse);
    // Automatically download the JSON file
    if (AUTO_DOWNLOAD_QA_JSON) {
      downloadJson(apiResponse, "parsed_receipts_batch");
    }
  };

  const handleAfterUpload = async () => {
    if (REFRESH_AFTER_UPLOAD) {
      try {
        const latestReceipts = await getReceipts();
        setReceipts(latestReceipts);
        setErrorMessage(null);
      } catch (err) {
        const message = err instanceof Error ? err.message : "Failed to refresh receipts";
        if (
          message === "MISSING_OR_INVALID_PHONE" ||
          message === "INVALID_PHONE"
        ) {
          setErrorMessage("Missing or invalid phone number. Please enter a valid phone to continue.");
        } else {
          setErrorMessage(message);
        }
      }
    }
    if (reloadUsage) {
      reloadUsage();
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-800 mb-2">Smart Receipt Parser</h1>
        <p className="text-slate-600">
          Upload receipt images and we'll extract merchant, date, totals & categories.
        </p>
      </div>

      <UploadArea
        onParsed={handleParsed}
        onError={(msg) => setErrorMessage(msg)}
        onAfterUpload={handleAfterUpload}
        onApiResponse={handleApiResponse}
      />

      {lastApiResponse && (
        <div className="mt-4 space-y-3">
          <div className="flex items-center gap-2">
            <button
              onClick={() => downloadJson(lastApiResponse, "parsed_receipts_batch")}
              className="px-3 py-1.5 text-sm bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-lg transition-colors"
            >
              📥 Download last JSON response
            </button>
            <span className="text-xs text-slate-500">
              Last response saved automatically
            </span>
          </div>
          {lastApiResponse.timings && (
            <div className="bg-slate-50 border border-slate-200 rounded-lg p-4">
              <h3 className="text-sm font-semibold text-slate-700 mb-2">Debug Timings</h3>
              <pre className="text-xs text-slate-600 overflow-x-auto bg-white p-3 rounded border border-slate-200">
                {JSON.stringify(lastApiResponse.timings, null, 2)}
              </pre>
            </div>
          )}
        </div>
      )}

      {isLoading ? (
        <LoadingState message="Loading receipts..." />
      ) : errorMessage ? (
        <ErrorState message={errorMessage} className="mt-4" />
      ) : receipts.length === 0 ? (
        <EmptyState />
      ) : (
        <div className="space-y-4">
          <h2 className="text-lg font-semibold text-slate-800">Parsed Receipts</h2>
          <div className="grid gap-4">
            {receipts.map((receipt, index) => (
              <ReceiptCard key={receipt.id || index} receipt={receipt} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

