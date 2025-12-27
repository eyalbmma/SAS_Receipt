import type { Receipt, UsageInfo, ParseMode } from "../types/receipt";

export const API_BASE_URL =
  import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";

  

export const PHONE_KEY = "user_phone";
export const PHONE_REGEX = /^\+[1-9]\d{7,14}$/;

/**
 * Get a stored phone from localStorage and validate it.
 * Throws an Error with message "MISSING_OR_INVALID_PHONE" if missing/invalid.
 */
export function getStoredPhone(): string {
  const raw = localStorage.getItem(PHONE_KEY) ?? "";
  const phone = raw.trim();

  if (!PHONE_REGEX.test(phone)) {
    throw new Error("MISSING_OR_INVALID_PHONE");
  }

  return phone;
}

export function setStoredPhone(phone: string) {
  localStorage.setItem(PHONE_KEY, phone.trim());
}

export function clearStoredPhone() {
  localStorage.removeItem(PHONE_KEY);
}

/**
 * Safe helper to read the phone without throwing.
 * Returns null if missing/invalid.
 */
export function tryGetStoredPhone(): string | null {
  try {
    return getStoredPhone();
  } catch {
    return null;
  }
}

async function apiFetch(
  path: string,
  options: RequestInit = {},
  requirePhone = true,
): Promise<Response> {
  const headers: HeadersInit = {
    ...(options.headers || {}),
  };

  if (requirePhone) {
    const phone = getStoredPhone(); // may throw MISSING_OR_INVALID_PHONE
    (headers as Record<string, string>)["X-User-Phone"] = phone;
  }

  return fetch(`${API_BASE_URL}${path}`, {
    ...options,
    headers,
  });
}

async function handleResponse<T>(
  res: Response,
  defaultMessage: string,
): Promise<T> {
  if (res.ok) {
    return res.json() as Promise<T>;
  }

  let detail: unknown;
  try {
    const data = await res.json();
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    detail = (data as any)?.detail ?? data;
  } catch {
    // ignore JSON parse failure
  }

  // Normalize by status
  if (res.status === 400) {
    throw new Error("INVALID_PHONE");
  }

  if (res.status === 429) {
    throw new Error("RATE_LIMIT");
  }

  if (res.status >= 500 && res.status <= 599) {
    throw new Error("SERVER_ERROR");
  }

  const message =
    typeof detail === "string" && detail.length > 0 ? detail : defaultMessage;

  throw new Error(message);
}

export async function getUsage(): Promise<UsageInfo> {
  const res = await apiFetch("/api/usage");
  return handleResponse<UsageInfo>(res, "Failed to fetch usage");
}

export async function getReceipts(): Promise<Receipt[]> {
  const res = await apiFetch("/api/receipts");
  return handleResponse<Receipt[]>(res, "Failed to fetch receipts");
}

export interface ServerErrorInfo {
  filename?: string;
  code?: string;
  message?: string;
  error_message?: string; // Legacy field for backward compatibility
  details?: Record<string, unknown>;
}

export interface ParseReceiptsResponse {
  receipts?: Receipt[];
  errors?: ServerErrorInfo[];
  timings?: Record<string, unknown>;
}

export interface ParseReceiptsApiResult {
  success: boolean;
  status: number;
  data?: ParseReceiptsResponse;
  error?: string;
}

export async function parseReceipts(
  files: File[],
  parseMode: ParseMode = "vision",
  debugTimings = false
): Promise<ParseReceiptsApiResult> {
  const formData = new FormData();
  files.forEach((file) => formData.append("files", file));

  try {
    let url = `/api/receipts/parse?parse_mode=${parseMode}`;
    if (debugTimings) {
      url += `&debug_timings=1`;
    }
    const res = await apiFetch(url, {
      method: "POST",
      body: formData,
    });

    // Handle 200 (success) and 422 (validation errors with structured response)
    if (res.status === 200 || res.status === 422) {
      let parsedData: Receipt[] | ParseReceiptsResponse;
      try {
        parsedData = await res.json();
      } catch (parseError) {
        // If JSON parsing fails, treat as network/server error
        return {
          success: false,
          status: res.status,
          error: "network_or_server_error",
        };
      }

      // Normalize to ParseReceiptsResponse format
      let normalizedData: ParseReceiptsResponse;
      if (Array.isArray(parsedData)) {
        // Old format: array of receipts
        normalizedData = { receipts: parsedData };
      } else {
        // New format: { receipts, errors }
        normalizedData = parsedData as ParseReceiptsResponse;
      }

      // Ensure each receipt includes the mode field based on parseMode
      if (normalizedData.receipts) {
        normalizedData.receipts = normalizedData.receipts.map((receipt) => {
          // If receipt already has mode, keep it (server-set)
          if ('mode' in receipt && receipt.mode) {
            return receipt;
          }
          // Otherwise, assign mode based on what we requested
          // Fast mode receipts must have raw_text
          if (parseMode === "fast" && 'raw_text' in receipt) {
            return { ...receipt, mode: "fast" } as Receipt;
          }
          // Vision mode receipts (default, mode is optional)
          return { ...receipt, mode: "vision" } as Receipt;
        });
      }

      return {
        success: true,
        status: res.status,
        data: normalizedData,
      };
    }

    // Handle real network/server errors (5xx, or other non-200/422 statuses)
    if (res.status >= 500 && res.status <= 599) {
      return {
        success: false,
        status: res.status,
        error: "network_or_server_error",
      };
    }

    // For other status codes, try to parse error message
    let errorMessage = "network_or_server_error";
    try {
      const errorData = await res.json();
      if (typeof errorData === "object" && errorData !== null) {
        const detail = (errorData as any)?.detail;
        if (typeof detail === "string") {
          errorMessage = detail;
        }
      }
    } catch {
      // Ignore JSON parse failure, use default error
    }

    return {
      success: false,
      status: res.status,
      error: errorMessage,
    };
  } catch (fetchError) {
    // Network error (fetch failed, no response)
    return {
      success: false,
      status: 0,
      error: "network_or_server_error",
    };
  }
}

