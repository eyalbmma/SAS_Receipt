import { useState, useEffect } from "react";
import type { Receipt } from "../types/receipt";
import { getReceipts } from "../api/client";
import { ReceiptCard } from "../components/ReceiptCard";

export function ReceiptsPage() {
  const [allReceipts, setAllReceipts] = useState<Receipt[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [merchantFilter, setMerchantFilter] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");

  useEffect(() => {
    setLoading(true);
    setError(null);
    getReceipts()
      .then((receipts) => {
        setAllReceipts(receipts);
      })
      .catch((err) => {
        const message = err instanceof Error ? err.message : "Failed to load receipts";
        if (
          message === "MISSING_OR_INVALID_PHONE" ||
          message === "INVALID_PHONE"
        ) {
          setError("Missing or invalid phone number. Please enter a valid phone to view receipts.");
        } else if (message === "SERVER_ERROR") {
          setError("Server error while loading receipts. Please try again.");
        } else {
          setError(message);
        }
      })
      .finally(() => {
        setLoading(false);
      });
  }, []);

  const categories = Array.from(
    new Set(allReceipts.map((r) => r.mode !== "fast" && r.category ? r.category : null).filter((c): c is string => c !== null))
  );

  const filteredReceipts = allReceipts.filter((receipt) => {
    // FAST receipts: return true for now (no structured fields to filter by)
    if (receipt.mode === "fast") {
      // Optionally filter by raw_text if merchantFilter is provided
      if (merchantFilter && receipt.raw_text) {
        return receipt.raw_text.toLowerCase().includes(merchantFilter.toLowerCase());
      }
      return true;
    }

    // FULL/VISION receipts: use existing structured field filtering
    if (merchantFilter) {
      const matchesMerchant = receipt.merchant_name
        ?.toLowerCase()
        .includes(merchantFilter.toLowerCase());
      if (!matchesMerchant) return false;
    }

    if (categoryFilter !== "all") {
      if (receipt.category !== categoryFilter) return false;
    }

    if (dateFrom && receipt.purchase_date) {
      const receiptDate = new Date(receipt.purchase_date);
      const fromDate = new Date(dateFrom);
      if (receiptDate < fromDate) return false;
    }

    if (dateTo && receipt.purchase_date) {
      const receiptDate = new Date(receipt.purchase_date);
      const toDate = new Date(dateTo);
      toDate.setHours(23, 59, 59, 999);
      if (receiptDate > toDate) return false;
    }

    return true;
  });

  if (loading) {
    return (
      <div className="text-center py-12">
        <p className="text-slate-500">Loading receipts...</p>
      </div>
    );
  }

  if (error) {
    return (
      <div className="rounded-md bg-red-50 border border-red-200 px-4 py-2 text-sm text-red-700">
        {error}
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-800 mb-2">My Receipts</h1>
        <p className="text-slate-600">View and filter your receipt history</p>
      </div>

      <div className="bg-white rounded-xl shadow-sm p-4">
        <div className="mb-4 flex flex-wrap gap-3 items-end">
          <div className="flex-1 min-w-[200px]">
            <label className="block text-xs text-slate-500 mb-1">Merchant</label>
            <input
              type="text"
              value={merchantFilter}
              onChange={(e) => setMerchantFilter(e.target.value)}
              placeholder="Filter by merchant..."
              className="w-full px-3 py-2 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-transparent text-sm"
            />
          </div>
          <div className="min-w-[150px]">
            <label className="block text-xs text-slate-500 mb-1">Category</label>
            <select
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="w-full px-3 py-2 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-transparent text-sm"
            >
              <option value="all">All</option>
              {categories.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </div>
          <div className="min-w-[150px]">
            <label className="block text-xs text-slate-500 mb-1">Date From</label>
            <input
              type="date"
              value={dateFrom}
              onChange={(e) => setDateFrom(e.target.value)}
              className="w-full px-3 py-2 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-transparent text-sm"
            />
          </div>
          <div className="min-w-[150px]">
            <label className="block text-xs text-slate-500 mb-1">Date To</label>
            <input
              type="date"
              value={dateTo}
              onChange={(e) => setDateTo(e.target.value)}
              className="w-full px-3 py-2 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-emerald-500 focus:border-transparent text-sm"
            />
          </div>
        </div>
        <div className="text-xs text-slate-500">
          Showing {filteredReceipts.length} of {allReceipts.length} receipts
        </div>
      </div>

      {filteredReceipts.length === 0 ? (
        <div className="text-center py-12 bg-white rounded-xl shadow-sm">
          <p className="text-slate-500">
            {allReceipts.length === 0
              ? "No receipts found. Upload your first receipt to get started."
              : "No receipts match your filters."}
          </p>
        </div>
      ) : (
        <div className="grid gap-4">
          {filteredReceipts.map((receipt, index) => (
            <ReceiptCard key={receipt.id || index} receipt={receipt} />
          ))}
        </div>
      )}
    </div>
  );
}

