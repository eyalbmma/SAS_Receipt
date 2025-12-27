export type ParseMode = "vision" | "fast";

export interface ReceiptItem {
  description: string;
  qty: number | null;
  unit_price: number | null;
  line_total: number | null;
}

export interface Receipt {
  id?: number;
  mode?: "fast" | "vision";
  merchant_name: string | null;
  purchase_date: string | null;
  total_amount: number | null;
  currency: string | null;
  category: string | null;
  items?: ReceiptItem[];
  created_at?: string;
  source?: string; // "cache" if from DB, undefined/null if newly processed
  original_filename?: string | null;
  uploaded_filename?: string | null; // The filename that was uploaded (may differ from original_filename)
  is_duplicate?: boolean;
  existing_receipt_id?: string | null;
  existing_filename?: string | null;
  low_confidence?: boolean;
  warnings?: string[];
  // FAST mode fields
  raw_text?: string;
  anchors?: {
    merchant_line?: string | null;
    date_line?: string | null;
    total_line?: string | null;
    currency_line?: string | null;
  } | null;
  client_total_ms?: number | null;
}

export interface UsageInfo {
  plan: string;
  free_receipts_used: number;
  free_limit: number;
  remaining_free: number;
}

