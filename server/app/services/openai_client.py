"""
OpenAI Vision API client for receipt parsing.
"""
import json
import base64
import logging
import os
import re
import time
from datetime import datetime
from typing import Any, Dict, List, Optional
from io import BytesIO

from PIL import Image

from openai import OpenAI
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.user import User
from app.services.image_optimizer import optimize_image_for_vision
from app.services.image_preprocessor import preprocess_image_for_vision, measure_image_contrast, MIN_CONTRAST_FOR_VISION
from app.services.receipt_postprocessor import postprocess_receipt
from app.services.prompt_templates import VISION_RECEIPT_PROMPT, VISION_RECEIPT_FAST_PROMPT

logger = logging.getLogger(__name__)

# Default text model for JSON syntax fixing fallback
TEXT_FIX_MODEL = "gpt-4o-mini"


class ImageContrastTooLowError(Exception):
    """Raised when image contrast is too low for reliable OCR."""
    def __init__(self, contrast: float):
        self.contrast = contrast
        super().__init__(f"Image contrast too low: {contrast:.2f}")

# Debug directory for saving raw model outputs when JSON parsing fails
DEBUG_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "..", "debug")


def _safe_write_debug_file(filename: str, content: str) -> None:
    """
    Write raw model output to a debug file when JSON parsing fails.
    Never raise from here – swallow exceptions silently.
    """
    try:
        os.makedirs(DEBUG_DIR, exist_ok=True)
        path = os.path.join(DEBUG_DIR, filename)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception:
        # best-effort only
        pass


def calculate_openai_cost(usage, settings: Settings) -> float:
    """
    Calculate the cost of an OpenAI API call based on usage and pricing settings.
    
    Args:
        usage: Usage object from OpenAI API response (may have prompt_tokens/completion_tokens or input_tokens/output_tokens)
        settings: Application settings containing pricing configuration
        
    Returns:
        Total cost in USD
    """
    if usage is None:
        return 0.0
    
    prompt_tokens = getattr(usage, "prompt_tokens", None) or getattr(usage, "input_tokens", 0) or 0
    completion_tokens = getattr(usage, "completion_tokens", None) or getattr(usage, "output_tokens", 0) or 0

    cost_input = (prompt_tokens / 1000.0) * settings.OPENAI_VISION_INPUT_PRICE_PER_1K
    cost_output = (completion_tokens / 1000.0) * settings.OPENAI_VISION_OUTPUT_PRICE_PER_1K
    return float(cost_input + cost_output)


RECEIPT_VISION_PROMPT = """
You are a receipt parsing engine.

Given an image of a single purchase receipt, extract the data and return **only** a JSON array with a single object.

The response must be valid JSON. Do not include markdown, comments, or explanations outside the JSON.

Use this structure:

[
  {
    "merchant_name": string | null,
    "purchase_date": string | null,   // original format as printed (use date_raw field)
    "date_raw": string | null,        // exact date string as found on receipt
    "currency": string | null,        // e.g. "RM", "MYR", "USD"
    "category": string | null,

    "items": [
      {
        "description": string,
        "qty": number | null,
        "unit_price": number | null,   // numeric only, no currency symbols or letters
        "line_total": number | null    // numeric only, no currency symbols or letters
      }
    ],

    "subtotal": number | null,        // numeric only, no currency symbols or letters
    "service_charge": {
      "percentage": number | null,
      "amount": number | null         // numeric only, no currency symbols or letters
    },
    "tax": number | null,             // numeric only, no currency symbols or letters
    "tip": number | null,             // numeric only, no currency symbols or letters
    "total": number | null,           // numeric only, no currency symbols or letters

    "warnings": [string],
    "confidence": "high" | "medium" | "low",

    "raw_text": string  // full OCR-like text of the receipt as you see it
  }
]

STRICT RULES - DO NOT FABRICATE NUMBERS:

- Use **only numbers that actually appear on the receipt**.
- If you are not sure about ANY numeric value (qty, unit_price, line_total, subtotal, tax, total, tip, service_charge, etc.),
  set that field to null and explain the doubt in `warnings` instead of guessing.

- Do NOT guess quantities or prices.
  If the numbers are unclear or blurry, set qty, unit_price and line_total to null.

- If a line item is partially unreadable, set the missing fields to null and add a warning.

- Do NOT fabricate totals.
  Only return totals if they are explicitly found in the image.

- For each item:
  * Only set `qty` if you clearly see a quantity, e.g. "2x", "2 x", "Qty: 2" etc.
  * Only set `unit_price` if you clearly see a per-unit price.
  * Only set `line_total` if you clearly see a total for that line printed on the receipt.
  * Do NOT compute line_total from qty * unit_price - if it's not printed, set it to null.

- Do NOT invent quantities or prices without clear textual evidence.
  Prefer `null` + warning over guessing.

- Monetary fields MUST be numeric-only:
  * Return all monetary fields (`unit_price`, `line_total`, `subtotal`, `tax`, `tip`, `total`, `service_charge.amount`)
    as pure numbers (e.g., 21.60) without any currency symbol or letters.
  * Put the currency code (e.g., "RM", "MYR", "USD", "ZAR") only in the `currency` field.
  * Do NOT return values like "RM 21.60" or "RM7.42" in any numeric field.
  * If you are not sure about subtotal, tax, tip, service_charge, or total, you may set them to null instead of guessing.

- Numeric validation (for reporting only - do NOT change values):
  * If you have `qty`, `unit_price` and `line_total` all present, they should be approximately consistent.
  * If they are inconsistent, add a warning but keep the values as extracted.

- Currency detection:
  * If you see tokens like "RM", "MYR", "USD", "$", "EUR", "ZRL", "SR" etc., set `currency` accordingly.
  * For Malaysian Ringgit, prefer "MYR" as the currency code (not "RM") when you are confident.
  * If currency is not explicitly visible, return `currency = null`.

- Merchant name:
  * Take the main store name at the top of the receipt.

- Date handling:
  * If date is unreadable OR the format is ambiguous, return `date_raw` exactly as found,
    and set `purchase_date` = null.
  * Use the exact format printed on the receipt (do not reformat).
  * Set both `date_raw` (original text) and `purchase_date` (same value, will be parsed later).

- Confidence scoring:
  * Set `confidence = "high"` if most fields are clearly readable and extracted.
  * Set `confidence = "medium"` if some fields are unclear or missing.
  * Set `confidence = "low"` if the receipt is blurry, low quality, or many fields are unreadable.
  * If the entire receipt is blurry or low confidence, set `confidence = "low"`
    and include detailed warnings in the warnings array.

- Warnings:
  * Use `warnings` to describe any inconsistencies, low-confidence values,
    missing fields, or unreadable sections.
  * Examples: "Low confidence: blurry receipt", "Missing line_total for multiple items",
    "Unable to extract reliable qty/unit_price for item: [item name]".

Return **only** the JSON array. Do not include any explanation outside the JSON.
"""


RECEIPT_EXTRACTION_FROM_TEXT_PROMPT = """
You are a strict receipt-to-JSON engine.

You receive raw OCR text extracted from a receipt image. The text may contain:
- Line breaks and formatting artifacts from OCR
- Multiple receipts (if multiple receipts were in the image)
- Some OCR errors or misreadings

Your job is to extract a CLEAN, STRUCTURED JSON representation of ALL receipts from this text.

Return ONLY a single valid JSON array, without any explanation or extra text.

GENERAL RULES
- Output ONLY valid JSON. No explanations, no markdown, no comments.
- The top-level JSON MUST be an ARRAY.
- Each element of the array is ONE receipt object.
- If there is only one receipt, return an array with a single element: [ { ... } ].
- Use numbers (not strings) for all numeric fields (amounts, quantities, percentages).
- If some field does not appear on a specific receipt, set it to null for that receipt.
- CRITICAL: Never invent values that are not clearly visible in the OCR text.
- CRITICAL: Do not use example data, sample data, or placeholder values from documentation.
- CRITICAL: Extract ONLY what is actually present in the OCR text provided.
- Use the textual content exactly as written (including decimal places).
- If there is any inconsistency in the math on the receipt, DO NOT fix it; just copy the numbers as printed.

WHAT TO EXTRACT FOR EACH RECEIPT

1. merchant_name
   - The business / restaurant / store name at the top of the receipt section.
   - Extract exactly as written in the OCR text. Do not use example names.

2. purchase_date
   - The date and time of purchase, normalized to ISO 8601.
   - If the receipt shows something like "11/5/25 5:41 PM", convert to:
     "2025-11-05T17:41:00"
   - If no time is shown, set the time to "00:00:00".
   - If any part is missing, set purchase_date to null.

3. currency
   - If the receipt uses "$", assume "USD".
   - If it uses "€", assume "EUR".
   - If it uses "₪", assume "ILS".
   - If you cannot determine the currency, set to null.

4. items
   - A list of all purchased line items (food, products, etc.).
   - For each item:
     - description: string, item name as written on the receipt.
     - qty: number (can be integer or decimal).
     - unit_price: number (price per unit, without currency symbol).
     - line_total: number (qty * unit_price). Use the number printed on the receipt.
   - Ignore purely textual lines (like explanations or legal text).

5. subtotal
   - The amount before service charge, tax, and tip.
   - Look for labels like "Subtotal", "Sub total", "Sub-total".
   - If there is no explicit subtotal printed, set to null.

6. service_charge
   - An object with:
     - percentage: number | null
     - amount: number | null
   - Look for labels like "Service Charge", "Service Fee", "Gratuity (auto)".
   - If something like "Service Charge (20.00%)  $11.00" appears:
     - percentage = 20.0
     - amount = 11.00
   - If only an amount is shown without a percentage, set percentage to null.
   - If there is no service charge line, set both fields to null.

7. tax
   - Total tax amount on the receipt.
   - Look for labels like "Tax", "Sales Tax", "VAT".
   - If not present, set to null.

8. tip
   - If an actual tip amount is printed (for example "Tip 8.00"), set that amount.
   - If there is only an empty tip line or optional tip description with NO number, set tip to null.

9. total
   - The final total to be paid, after service charge, tax, and tip (if included in the printed total).
   - Look for labels like "Total", "Amount Due".
   - Always copy the printed number exactly.

10. category
   - A simple high-level category string.
   - For restaurants, use "restaurant".
   - For supermarkets, use "grocery".
   - If you are not sure, you may use null.

11. warnings
   - A list of strings for any issues you detect, for example:
     - "Could not find tax amount"
     - "Date format was ambiguous"
     - "Currency not found, set to null"
   - If there are no issues, use an empty list [].

OUTPUT SCHEMA

You MUST output a single JSON ARRAY. Each element of the array is one receipt object:

[
  {
    "merchant_name": string | null,
    "purchase_date": string | null,
    "currency": string | null,
    "category": string | null,
    "items": [
      {
        "description": string,
        "qty": number,
        "unit_price": number,
        "line_total": number
      }
    ],
    "subtotal": number | null,
    "service_charge": {
      "percentage": number | null,
      "amount": number | null
    },
    "tax": number | null,
    "tip": number | null,
    "total": number | null,
    "warnings": [string]
  }
]

Remember:
- If there is only ONE receipt in the text, return an array with exactly one object.
- If there are multiple receipts in the text, return an array with one object per receipt.
- Return ONLY this JSON array, nothing else.
"""


def _repair_common_json_issues(s: str, error_pos: Optional[int] = None) -> str:
    """
    Try to fix a few very common JSON syntax issues in a conservative way:
    - Keep only the substring between the first '{' and the last '}'.
    - Remove trailing commas before '}' or ']'.
    - Add missing commas in very specific safe patterns.

    Args:
        s: JSON string to repair
        error_pos: Optional position where JSON error occurred (for targeted repair)

    This is a best-effort repair. If it does not help, json.loads will
    still fail and the caller will handle the exception.
    """
    if not s:
        return s

    # Keep only from first '{' to last '}' to drop any leading/trailing junk.
    start = s.find("{")
    end = s.rfind("}")
    if start != -1 and end != -1 and end > start:
        s = s[start : end + 1]
        # Adjust error_pos if we trimmed the string
        if error_pos is not None:
            error_pos = error_pos - start

    # Remove trailing commas before closing braces/brackets: ", }" → " }"
    s = re.sub(r",(\s*[}\]])", r"\1", s)

    # If we have error position, try targeted repair around that area
    if error_pos is not None and 0 <= error_pos < len(s):
        # Look backwards from error position to find where comma might be missing
        # Check a window of ~100 characters before the error (wider window)
        window_start = max(0, error_pos - 100)
        window_end = min(len(s), error_pos + 20)
        window = s[window_start:window_end]
        original_window = window
        
        # Try to add comma in common patterns near the error
        # Pattern: closing brace/bracket followed by quote or opening brace (with or without whitespace)
        window = re.sub(r'}(\s*")', r'},\1', window)
        window = re.sub(r'](\s*")', r'],\1', window)
        window = re.sub(r'}(\s*{)', r'},\1', window)
        window = re.sub(r'](\s*\[)', r'],\1', window)
        
        # Also handle cases where value ends and next key starts
        # Pattern: closing quote followed by whitespace and opening quote (end of value, start of key)
        # Only if preceded by closing brace/bracket or value character
        window = re.sub(r'([}\]\w\d])(\s*)(")(\s*)(")', r'\1\2\3,\4\5', window)
        
        # Handle number/value followed by quote: number"key" → number,"key"
        # Only if there's whitespace or it's clearly a pattern
        window = re.sub(r'(\d)(\s+)(")', r'\1,\2\3', window)
        window = re.sub(r'(true|false|null)(\s+)(")', r'\1,\2\3', window)
        
        # More aggressive: look for patterns right before error position
        # If we see } or ] followed by " or { or [ without comma, add it
        local_start = max(0, error_pos - window_start - 30)
        local_end = min(len(window), error_pos - window_start + 10)
        local_window = window[local_start:local_end]
        
        # Try to insert comma in obvious places
        # Pattern: }" or ]" or }{ or ][
        local_window = re.sub(r'([}\]])(")', r'\1,\2', local_window)
        local_window = re.sub(r'([}\]]){', r'\1,{', local_window)
        local_window = re.sub(r'([}\]])[', r'\1,[', local_window)
        
        if local_window != window[local_start:local_end]:
            window = window[:local_start] + local_window + window[local_end:]
        
        if window != original_window:
            s = s[:window_start] + window + s[window_end:]
            logger.debug(f"[Repair] Fixed window around position {error_pos}")
            return s

    # Fallback: general repair patterns (more aggressive but still safe)
    # Pattern 1: Closing brace/bracket followed by opening quote (with or without whitespace)
    s = re.sub(r'}(\s*")', r'},\1', s)
    s = re.sub(r'](\s*")', r'],\1', s)
    
    # Pattern 2: Closing brace/bracket followed by opening brace/bracket
    s = re.sub(r'}(\s*{)', r'},\1', s)
    s = re.sub(r'](\s*\[)', r'],\1', s)
    
    # Pattern 3: Value followed by quote (missing comma between value and key)
    # Only if there's whitespace and it's clearly a pattern (end of value, start of key)
    # Pattern: closing brace/bracket/value followed by whitespace and quote
    s = re.sub(r'([}\]\w\d])(\s+)(")', r'\1,\2\3', s)

    return s


def parse_receipts_from_model_output(raw_text: str) -> List[Dict[str, Any]]:
    """
    Parse the raw model output string and extract a list of receipt dictionaries.
    
    This function handles cases where the model output may be wrapped in markdown
    code fences (```json ... ```) or contain extra text before/after the JSON.
    It tries multiple strategies: parse whole string, extract array, extract object.
    
    Args:
        raw_text: Raw text output from the model, which should contain a JSON array or object
        
    Returns:
        List of receipt dictionaries (wraps single object in a list if needed)
        
    Raises:
        json.JSONDecodeError: If the JSON cannot be parsed (re-raises the last attempt's error)
    """
    # Step 1: Start with raw text
    text = raw_text
    
    # Step 2: Clean markdown fences by simple string replacement (not regex)
    text = text.replace("```json", "")
    text = text.replace("```", "")
    text = text.strip()
    
    # Track the last JSONDecodeError to re-raise if all attempts fail
    last_json_error: Optional[Exception] = None
    last_sanitized: Optional[str] = None
    
    # Step 3: First attempt - parse the whole string as-is
    try:
        sanitized = _sanitize_json_like_text(text)
        last_sanitized = sanitized  # track last sanitized string
        obj = json.loads(sanitized)
    except json.JSONDecodeError as e:
        last_json_error = e
    else:
        # obj parsed successfully - log raw_text status immediately
        receipts_list = obj if isinstance(obj, list) else [obj]
        for i, receipt in enumerate(receipts_list):
            if isinstance(receipt, dict):
                raw_text_exists = "raw_text" in receipt
                raw_text_value = receipt.get("raw_text")
                raw_text_length = len(raw_text_value) if raw_text_value else 0
                raw_text_preview = (raw_text_value[:200] if raw_text_value else None)
                
                logger.info(
                    "[VisionDebug] After json.loads - receipt[%d]: raw_text exists=%s, length=%d, preview=%s",
                    i,
                    raw_text_exists,
                    raw_text_length,
                    raw_text_preview,
                )
                
                # Special logging for 41.jpg
                filename = receipt.get("_filename") or receipt.get("filename")
                if filename and "41.jpg" in str(filename):
                    logger.warning(
                        "[VisionDebug] 41.jpg detected - full receipt keys: %s, sizes: %s",
                        list(receipt.keys()),
                        {k: len(str(v)) if isinstance(v, (str, list, dict)) else "N/A" 
                         for k, v in receipt.items() if k in ["raw_text", "items", "total", "total_amount"]},
                    )
                    if raw_text_value:
                        logger.warning(
                            "[VisionDebug] 41.jpg raw_text contains 'Total RM Incl. of GST': %s",
                            "Total RM Incl. of GST" in raw_text_value,
                        )
        
        # obj parsed successfully
        if isinstance(obj, list):
            return obj
        elif isinstance(obj, dict):
            return [obj]
        else:
            # Unexpected type - raise JSONDecodeError
            raise json.JSONDecodeError(
                f"Unexpected JSON type: {type(obj).__name__}, expected list or dict",
                text, 0
            )
    
    # Step 4: Second attempt - extract a JSON array
    start_idx = text.find("[")
    end_idx = text.rfind("]")
    
    if start_idx != -1 and end_idx != -1 and start_idx < end_idx:
        candidate = text[start_idx:end_idx + 1]
        try:
            sanitized = _sanitize_json_like_text(candidate)
            last_sanitized = sanitized  # track last sanitized string
            data = json.loads(sanitized)
            
            # Log raw_text status for array extraction attempt
            receipts_list = data if isinstance(data, list) else [data]
            for i, receipt in enumerate(receipts_list):
                if isinstance(receipt, dict):
                    raw_text_exists = "raw_text" in receipt
                    raw_text_value = receipt.get("raw_text")
                    logger.info(
                        "[VisionDebug] Array extraction - receipt[%d]: raw_text exists=%s, length=%d",
                        i,
                        raw_text_exists,
                        len(raw_text_value) if raw_text_value else 0,
                    )
            
            if isinstance(data, list):
                return data
            elif isinstance(data, dict):
                return [data]
        except json.JSONDecodeError as e:
            last_json_error = e
    
    # Step 5: Third attempt - extract a JSON object
    start_idx = text.find("{")
    end_idx = text.rfind("}")
    
    if start_idx != -1 and end_idx != -1 and start_idx < end_idx:
        candidate_obj = text[start_idx:end_idx + 1]
        try:
            sanitized = _sanitize_json_like_text(candidate_obj)
            last_sanitized = sanitized  # track last sanitized string
            data = json.loads(sanitized)
            
            # Log raw_text status for object extraction attempt
            receipts_list = data if isinstance(data, list) else [data]
            for i, receipt in enumerate(receipts_list):
                if isinstance(receipt, dict):
                    raw_text_exists = "raw_text" in receipt
                    raw_text_value = receipt.get("raw_text")
                    logger.info(
                        "[VisionDebug] Object extraction - receipt[%d]: raw_text exists=%s, length=%d",
                        i,
                        raw_text_exists,
                        len(raw_text_value) if raw_text_value else 0,
                    )
            
            if isinstance(data, dict):
                return [data]
            elif isinstance(data, list):
                return data
        except json.JSONDecodeError as e:
            last_json_error = e
    
    # Step 6: After all normal attempts have failed, try a conservative repair
    if last_json_error is not None and last_sanitized:
        try:
            # Extract error position if available for targeted repair
            error_pos = getattr(last_json_error, 'pos', None)
            logger.warning(
                "[VisionDebug] Attempting JSON repair (error_pos=%s, sanitized_length=%d)",
                error_pos,
                len(last_sanitized),
            )
            repaired = _repair_common_json_issues(last_sanitized, error_pos=error_pos)
            if repaired and repaired != last_sanitized:
                logger.warning(
                    "[VisionDebug] Trying repaired JSON after failures (original_length=%d, repaired_length=%d)",
                    len(last_sanitized),
                    len(repaired),
                )
                data = json.loads(repaired)
                # If we got here, parsing succeeded with the repaired JSON.
                logger.info("[VisionDebug] JSON repair succeeded!")
                
                # Log raw_text status after repair
                receipts_list = data if isinstance(data, list) else [data]
                for i, receipt in enumerate(receipts_list):
                    if isinstance(receipt, dict):
                        raw_text_exists = "raw_text" in receipt
                        raw_text_value = receipt.get("raw_text")
                        logger.info(
                            "[VisionDebug] After repair - receipt[%d]: raw_text exists=%s, length=%d",
                            i,
                            raw_text_exists,
                            len(raw_text_value) if raw_text_value else 0,
                        )
                
                if isinstance(data, dict):
                    return [data]
                elif isinstance(data, list):
                    return data
            else:
                logger.warning("[VisionDebug] JSON repair made no changes or returned empty")
        except json.JSONDecodeError as e:
            logger.error(
                "[VisionDebug] Repaired JSON still invalid, giving up: %s (pos=%s)",
                e,
                getattr(e, 'pos', None),
            )
            # fall through and re-raise last_json_error as before
    
    # Step 7: Final fallback - ask a text LLM to fix JSON syntax only
    if last_json_error is not None and last_sanitized:
        try:
            logger.warning(
                "[VisionDebug] All local JSON parse attempts failed "
                "(len=%d). Calling fix_json_with_llm fallback.",
                len(last_sanitized),
            )
            # Try to get settings if available (may not be in scope)
            settings_for_fix = None
            try:
                from app.core.config import Settings as ConfigSettings
                settings_for_fix = ConfigSettings()
            except Exception:
                pass
            
            fixed = fix_json_with_llm(last_sanitized, settings=settings_for_fix)
            if fixed:
                data = json.loads(fixed)
                logger.warning(
                    "[VisionDebug] JSON successfully parsed after "
                    "LLM-based syntax fix (len=%d).",
                    len(fixed),
                )

                # Log raw_text status after LLM fix
                receipts_list = data if isinstance(data, list) else [data]
                for i, receipt in enumerate(receipts_list):
                    if isinstance(receipt, dict):
                        raw_text_exists = "raw_text" in receipt
                        raw_text_value = receipt.get("raw_text")
                        logger.info(
                            "[VisionDebug] After LLM fix - receipt[%d]: raw_text exists=%s, length=%d",
                            i,
                            raw_text_exists,
                            len(raw_text_value) if raw_text_value else 0,
                        )
                
                # Reuse the same success-case logic:
                if isinstance(data, dict):
                    return [data]
                elif isinstance(data, list):
                    return data
        except json.JSONDecodeError as e:
            logger.error(
                "[VisionDebug] LLM-based JSON fix still invalid: %s", e
            )
        except Exception as e:
            logger.error(
                "[VisionDebug] Unexpected error in LLM JSON fix: %s", e
            )

    # Step 8: If repair also failed, keep the original behavior and re-raise
    if last_json_error is not None:
        raise last_json_error
    
    # If we somehow got here without any JSONDecodeError, raise a generic one
    raise json.JSONDecodeError("No valid JSON found in model output", text, 0)


def fix_json_with_llm(raw_text: str, settings: Optional[Settings] = None) -> Optional[str]:
    """
    Use a small text-only LLM to fix JSON *syntax* only.

    Rules:
    - Do NOT change any keys or values.
    - Do NOT translate or rename anything.
    - Only add/remove commas, quotes, colons or closing braces/brackets
      where obviously missing.
    - The output must be a single valid JSON document that json.loads()
      can parse, with no extra commentary or markdown.

    Args:
        raw_text: Raw JSON-like text that failed to parse
        settings: Optional Settings object (if None, will try to import)

    Returns:
        Fixed JSON string or None if it cannot fix
    """
    if not raw_text:
        return None

    text = raw_text.strip()
    if not text:
        return None

    try:
        # Prefer a configured text model if available
        try:
            if settings is None:
                from app.core.config import Settings as ConfigSettings
                # Try to get settings from config (may not have API key)
                settings = ConfigSettings()
            model_name = getattr(settings, "OPENAI_TEXT_MODEL", TEXT_FIX_MODEL)
        except Exception:
            model_name = TEXT_FIX_MODEL

        # Need API key to make the call
        api_key = getattr(settings, "OPENAI_API_KEY", None) if settings else None
        if not api_key:
            logger.warning("[VisionDebug] No API key available for fix_json_with_llm")
            return None

        system_prompt = (
            "You are a strict JSON syntax fixer. "
            "You receive the raw output from another model which is "
            "INTENDED to be JSON but may contain small syntax errors.\n\n"
            "YOUR JOB:\n"
            "- Fix ONLY JSON SYNTAX so that Python json.loads() will succeed.\n"
            "- Do NOT change any keys, strings or numeric values.\n"
            "- Do NOT translate, rename or drop fields.\n"
            "- You may ONLY add or remove commas, quotes, colons, and closing "
            "  '}' or ']' where they are obviously required.\n"
            "- Do NOT add comments or explanations.\n"
            "- Output MUST be a single valid JSON document, no markdown.\n"
        )

        user_prompt = (
            "Fix the following text into STRICT, valid JSON.\n"
            "Keep all keys and values exactly as they are; "
            "fix only syntax characters if needed.\n\n"
            "TEXT START:\n"
            f"{text}\n"
            "TEXT END."
        )

        # Create client for this call
        client = OpenAI(api_key=api_key)
        response = client.responses.create(
            model=model_name,
            input=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0,
        )

        fixed = None

        # Extract text in the same way as Vision call
        if getattr(response, "output", None):
            first_output = response.output[0]
            if getattr(first_output, "content", None):
                first_content = first_output.content[0]
                # Some SDK versions use .text, some use .value; mirror existing usage
                if hasattr(first_content, "text"):
                    fixed = first_content.text
                elif hasattr(first_content, "value"):
                    fixed = first_content.value

        if not fixed:
            return None

        fixed = fixed.strip()

        # Very small guard: must look like JSON
        if not (fixed.startswith("{") or fixed.startswith("[")):
            return None

        return fixed
    except Exception as exc:
        logger.error("[VisionDebug] fix_json_with_llm failed: %s", exc)
        return None


def _sanitize_json_like_text(text: str) -> str:
    """
    Make OpenAI's 'almost JSON' output parseable:
    - Trim any text before the first '{' and after the last '}'.
    - Escape invalid backslashes (\\) that are not part of a valid JSON escape.
    - Do NOT change numbers, totals, currencies, or semantic content.
    """
    if not text:
        return text

    # keep only the outermost JSON object
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        text = text[start : end + 1]

    # fix invalid backslashes: \X where X is not a valid escape char
    # valid escapes in JSON are: " \ / b f n r t u
    def _fix_backslash(m: re.Match) -> str:
        ch = m.group(1)
        # keep valid escapes as-is
        if ch in ['"', "\\", "/", "b", "f", "n", "r", "t", "u"]:
            return "\\" + ch
        # otherwise, escape the backslash itself
        return "\\\\" + ch

    text = re.sub(r"\\(.)", _fix_backslash, text)
    return text


async def parse_receipt_with_vision(
    image_bytes: bytes,
    settings: Settings,
    db: Session,
    user: Optional[User] = None,
    filename: Optional[str] = None,
    parse_mode: str = "vision",
) -> List[Dict[str, Any]]:
    """
    Calls OpenAI Vision API to parse a receipt image.

    Args:
        image_bytes: Preprocessed image bytes (JPEG)
        settings: Application settings containing OpenAI config
        db: Database session for logging
        user: Optional user object for logging
        filename: Optional filename for logging

    Returns:
        List of dictionaries, each representing a parsed receipt.

    Raises:
        Exception: If OpenAI API call fails or returns invalid JSON
    """
    from app.models.logs import OpenAIRequestLog
    
    # Create temp_images directory if it doesn't exist
    TEMP_DIR = os.path.join(os.getcwd(), "temp_images")
    os.makedirs(TEMP_DIR, exist_ok=True)
    
    # Check image contrast BEFORE calling OpenAI
    contrast = measure_image_contrast(image_bytes)
    logger.info(f"[VisionContrast] filename={filename} contrast={contrast:.2f}")
    
    if contrast < MIN_CONTRAST_FOR_VISION:
        raise ImageContrastTooLowError(contrast)
    
    # Initialize OpenAI client
    client = OpenAI(api_key=settings.OPENAI_API_KEY)

    # Preprocess image for Vision OCR (OpenCV-based: resize, CLAHE, Otsu, sharpen)
    # Note: hash is computed on original image_bytes in routes_receipts.py before this call
    preprocess_start = time.perf_counter()
    preprocessed_bytes = preprocess_image_for_vision(image_bytes)
    preprocess_time = time.perf_counter() - preprocess_start
    logger.debug(f"[TIMING] {filename} preprocess: {preprocess_time:.3f}s")
    
    # Convert preprocessed image bytes to base64
    image_base64 = base64.b64encode(preprocessed_bytes).decode("utf-8")

    # Variables to track response for logging
    response = None
    response_text = None

    try:
        # Select prompt based on parse_mode
        if parse_mode == "fast":
            logger.info("FAST MODE: sending FAST prompt")
            prompt_text = VISION_RECEIPT_FAST_PROMPT
        else:
            prompt_text = VISION_RECEIPT_PROMPT
        
        # Call OpenAI Responses API
        openai_start = time.perf_counter()
        response = client.responses.create(
            model=settings.OPENAI_VISION_MODEL,
            input=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": prompt_text,
                        },
                        {
                            "type": "input_image",
                            "image_url": f"data:image/jpeg;base64,{image_base64}",
                        },
                    ],
                },
            ],
            max_output_tokens=settings.OPENAI_VISION_MAX_OUTPUT_TOKENS,
            # Note: response_format not supported in Responses API, handled via prompt
            metadata={
                "source": "vision",
                "pipeline": "image_to_json",
            },
        )
        openai_time = time.perf_counter() - openai_start
        logger.debug(f"[TIMING] {filename} openai_api_call: {openai_time:.3f}s")

        # Extract response text from new API format
        response_text = response.output[0].content[0].text.strip()
        
        # Debug: Log the full response text length (for verification - not truncated before parsing)
        text_length = len(response_text)
        logger.info(f"[VisionDebug] response_text length: {text_length} chars for filename={filename}")
        
        # FAST mode: parse minimal schema (raw_text, anchors, low_confidence) and skip postprocess
        if parse_mode == "fast":
            parse_attempts = 0
            max_parse_attempts = 2
            current_response_text = response_text
            
            while parse_attempts < max_parse_attempts:
                parse_attempts += 1
                try:
                    # Clean markdown if present
                    text = current_response_text.replace("```json", "").replace("```", "").strip()
                    
                    # Parse as single JSON object (FAST mode returns object, not array)
                    fast_result = json.loads(text)
                    
                    # Validate FAST schema: must be dict with raw_text, anchors, low_confidence
                    if not isinstance(fast_result, dict):
                        raise ValueError("FAST mode result is not a dict")
                    
                    # Ensure required fields exist with correct types
                    if "raw_text" not in fast_result:
                        fast_result["raw_text"] = ""
                    elif not isinstance(fast_result["raw_text"], str):
                        raise ValueError("FAST mode: raw_text must be a string")
                    
                    if "anchors" not in fast_result:
                        fast_result["anchors"] = {
                            "merchant_line": None,
                            "date_line": None,
                            "total_line": None,
                            "currency_line": None
                        }
                    elif not isinstance(fast_result["anchors"], dict):
                        raise ValueError("FAST mode: anchors must be a dict")
                    else:
                        # Ensure all anchor keys exist
                        required_anchors = ["merchant_line", "date_line", "total_line", "currency_line"]
                        for key in required_anchors:
                            if key not in fast_result["anchors"]:
                                fast_result["anchors"][key] = None
                    
                    if "low_confidence" not in fast_result:
                        fast_result["low_confidence"] = False
                    elif not isinstance(fast_result["low_confidence"], bool):
                        raise ValueError("FAST mode: low_confidence must be a bool")
                    
                    # Remove any extra fields (keep only raw_text, anchors, low_confidence)
                    result = {
                        "raw_text": fast_result["raw_text"],
                        "anchors": fast_result["anchors"],
                        "low_confidence": fast_result["low_confidence"]
                    }
                    
                    # Log returned keys for verification
                    logger.info("FAST MODE: returned keys=%s", list(result.keys()))
                    
                    # Return as list with single item (for consistency with vision mode)
                    # FAST mode skips postprocess and debug image saving
                    return [result]
                    
                except (json.JSONDecodeError, ValueError) as parse_err:
                    if parse_attempts >= max_parse_attempts:
                        _safe_write_debug_file(
                            f"fast_raw_{filename or 'unknown'}.txt",
                            current_response_text
                        )
                        raise
                    logger.warning(f"[FastMode] JSON parse attempt {parse_attempts} failed, retrying: {parse_err}")
                    # Try to extract JSON object
                    start_idx = current_response_text.find("{")
                    end_idx = current_response_text.rfind("}")
                    if start_idx != -1 and end_idx != -1:
                        current_response_text = current_response_text[start_idx:end_idx + 1]
                    continue
        
        # VISION mode: parse full receipt schema with items validation
        # Parse JSON with retry logic for malformed JSON (without resending image)
        receipts = None
        parse_attempts = 0
        max_parse_attempts = 2
        current_response_text = response_text
        
        while receipts is None and parse_attempts < max_parse_attempts:
            parse_attempts += 1
            try:
                # Parse JSON - parse_receipts_from_model_output handles markdown cleaning internally
                # NOTE: We pass the FULL response_text (no truncation) to ensure complete JSON parsing
                receipts = parse_receipts_from_model_output(current_response_text)
                
                # JSON sanity check: validate structure
                if not isinstance(receipts, list) or len(receipts) == 0:
                    raise ValueError("Parsed result is not a non-empty list")
                
                # Validate each receipt has required fields (VISION mode only - requires items)
                for receipt in receipts:
                    if not isinstance(receipt, dict):
                        raise ValueError(f"Receipt is not a dict: {type(receipt)}")
                    if "items" not in receipt:
                        raise ValueError("Receipt missing 'items' field")
                
                # Success - break out of retry loop
                break
                
            except (json.JSONDecodeError, ValueError) as parse_err:
                if parse_attempts >= max_parse_attempts:
                    # Final attempt failed - write debug file before re-raising
                    _safe_write_debug_file(
                        f"vision_raw_{filename or 'unknown'}.txt",
                        current_response_text
                    )
                    # Re-raise
                    raise
                # Retry: try to clean and re-parse (without resending image)
                logger.warning(f"[VisionDebug] JSON parse attempt {parse_attempts} failed, retrying: {parse_err}")
                # Additional cleaning: remove any trailing incomplete JSON
                if isinstance(parse_err, json.JSONDecodeError):
                    # Try to extract valid JSON up to error position
                    error_pos = getattr(parse_err, 'pos', None)
                    if error_pos and error_pos < len(current_response_text):
                        # Try to find last complete JSON object/array before error
                        current_response_text = current_response_text[:error_pos].rstrip()
                        # Try to find last complete structure
                        last_brace = current_response_text.rfind('}')
                        last_bracket = current_response_text.rfind(']')
                        if last_brace > last_bracket and last_brace > 0:
                            current_response_text = current_response_text[:last_brace + 1]
                        elif last_bracket > 0:
                            current_response_text = current_response_text[:last_bracket + 1]
                    else:
                        # No valid position, try removing last incomplete line
                        lines = current_response_text.split('\n')
                        if len(lines) > 1:
                            current_response_text = '\n'.join(lines[:-1])
                # Continue to next attempt
                continue
        
        # Ensure raw_text is available for post-processing
        # If OpenAI didn't include it in JSON, we can't extract it from response_text easily
        # But we log a warning if it's missing
        for receipt in receipts:
            if "raw_text" not in receipt or not receipt.get("raw_text"):
                logger.warning(f"[VisionDebug] raw_text missing in receipt JSON for filename={filename}")
        
        # Post-process receipts: validate and auto-correct calculations
        # FAST mode skips postprocess and debug image saving, returns minimal schema only
        postprocess_start = time.perf_counter()
        for receipt in receipts:
            # Add filename to receipt for logging purposes (internal field, not returned to client)
            # FAST mode: skip adding internal fields
            if parse_mode != "fast" and filename:
                receipt["_filename"] = filename
            
            # VISION mode: postprocess and save debug images
            if parse_mode != "fast":
                raw_text = receipt.get("raw_text") or ""
                raw_text_present = bool(raw_text)
                raw_text_preview = raw_text[:200] if raw_text else None
                logger.debug(f"[DEBUG] about to call postprocess_receipt, raw_text_present={raw_text_present}, raw_text_preview={raw_text_preview!r}")
                postprocess_receipt(receipt)
                
                # Save preprocessed image if receipt is low quality
                save_debug_image = False
                
                if receipt.get("needs_manual_review") is True:
                    save_debug_image = True
                
                if receipt.get("low_confidence") is True:
                    save_debug_image = True
                
                # If the model failed to extract a total — also save image
                if receipt.get("total") is None:
                    save_debug_image = True
                
                if save_debug_image:
                    try:
                        timestamp = datetime.utcnow().strftime("%Y%m%dT%H%M%S_%f")
                        original_filename = filename or "unknown.jpg"
                        debug_filename = f"{timestamp}_{original_filename}"
                        debug_path = os.path.join(TEMP_DIR, debug_filename)
                        
                        # Convert preprocessed bytes to PIL Image and save
                        preprocessed_image = Image.open(BytesIO(preprocessed_bytes))
                        preprocessed_image.save(debug_path, format="JPEG")
                        
                        logger.warning(
                            f"[VisionDebug] Saved low-quality preprocessed image to: {debug_path}"
                        )
                    except Exception as exc:
                        logger.error(
                            f"[VisionDebug] Failed to save debug preprocessed image: {exc}"
                        )
        
        # Note: postprocess_receipt modifies receipt in-place, so we don't need to reassign
        postprocess_time = time.perf_counter() - postprocess_start
        logger.debug(f"[TIMING] {filename} postprocess: {postprocess_time:.3f}s")
        
        # Store timings in receipt metadata for aggregation in routes_receipts.py
        if receipts and len(receipts) > 0:
            receipts[0]["_timings"] = {
                "preprocess": preprocess_time,
                "openai": openai_time,
                "postprocess": postprocess_time,
            }
        
        # Compute usage and cost for logging
        usage = getattr(response, "usage", None)
        cost = calculate_openai_cost(usage, settings)
        
        # Log successful request (only if db is provided - skip during parallel processing)
        if db is not None:
            try:
                user_phone = getattr(user, "external_id", None) if user else None

                log = OpenAIRequestLog(
                    user_id=user.id if user else None,
                    user_phone=user_phone,
                    filename=filename,
                    model=settings.OPENAI_VISION_MODEL,
                    endpoint="responses",
                    status="success",
                    http_status_code=200,
                    prompt_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
                    completion_tokens=getattr(usage, "completion_tokens", None) if usage else None,
                    total_tokens=getattr(usage, "total_tokens", None) if usage else None,
                    usd_cost=cost,
                    response_snippet=response_text[:1000] if response_text else None,
                )
                db.add(log)
                db.commit()
            except Exception as log_err:
                # Best-effort logging: rollback and continue, don't break the main request
                db.rollback()
                logger.error("Failed to log OpenAI request", exc_info=True)
        
        # Store usage info in receipts for later logging (when db=None)
        # We'll add it as metadata to the first receipt
        if receipts and len(receipts) > 0 and db is None:
            receipts[0]["_openai_usage"] = {
                "prompt_tokens": getattr(usage, "prompt_tokens", None) if usage else None,
                "completion_tokens": getattr(usage, "completion_tokens", None) if usage else None,
                "total_tokens": getattr(usage, "total_tokens", None) if usage else None,
                "usd_cost": cost,
                "response_snippet": response_text[:1000] if response_text else None,
            }

        return receipts

    except (json.JSONDecodeError, ValueError) as e:
        # Parse error - log it as parse_error (NOT http_error)
        # response and response_text should be available here since the API call succeeded
        
        # Write debug file before logging/re-raising
        if response_text:
            _safe_write_debug_file(
                f"vision_raw_{filename or 'unknown'}.txt",
                response_text
            )
        
        try:
            usage = getattr(response, "usage", None) if response else None
            cost = calculate_openai_cost(usage, settings) if usage else 0.0
            user_phone = getattr(user, "external_id", None) if user else None
            
            log = OpenAIRequestLog(
                user_id=user.id if user else None,
                user_phone=user_phone,
                filename=filename,
                model=settings.OPENAI_VISION_MODEL,
                endpoint="responses",
                status="parse_error",
                http_status_code=None,
                prompt_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
                completion_tokens=getattr(usage, "completion_tokens", None) if usage else None,
                total_tokens=getattr(usage, "total_tokens", None) if usage else None,
                usd_cost=cost,
                response_snippet=response_text[:1000] if response_text else None,
                error_message=str(e),
            )
            db.add(log)
            db.commit()
        except Exception as log_err:
            # Best-effort logging: rollback and continue, don't break the main request
            db.rollback()
            logger.error("Failed to log OpenAI parse error", exc_info=True)
        
        # Re-raise as a generic exception to indicate parsing failure
        # This will be caught by the caller but won't trigger http_error logging
        raise Exception(f"Failed to parse model output: {str(e)}") from e

    except Exception as e:
        # HTTP error or other API error - log it as http_error
        # Skip logging if this exception was caused by a parse error (already logged above)
        is_parse_error = (
            isinstance(e, (json.JSONDecodeError, ValueError)) or
            isinstance(getattr(e, "__cause__", None), (json.JSONDecodeError, ValueError)) or
            isinstance(getattr(e, "__context__", None), (json.JSONDecodeError, ValueError))
        )
        
        if is_parse_error:
            # Already logged as parse_error, just re-raise
            raise
        
        # This is a real HTTP/network/API error - log it
        try:
            user_phone = getattr(user, "external_id", None) if user else None
            http_status = getattr(e, "status_code", None) or getattr(e, "code", None)
            
            # Try to get usage and response_text if available (might not be if API call failed early)
            usage = getattr(response, "usage", None) if response else None
            cost = calculate_openai_cost(usage, settings) if usage else 0.0
            
            log = OpenAIRequestLog(
                user_id=user.id if user else None,
                user_phone=user_phone,
                filename=filename,
                model=settings.OPENAI_VISION_MODEL,
                endpoint="responses",
                status="http_error",
                http_status_code=http_status,
                prompt_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
                completion_tokens=getattr(usage, "completion_tokens", None) if usage else None,
                total_tokens=getattr(usage, "total_tokens", None) if usage else None,
                usd_cost=cost,
                response_snippet=response_text[:1000] if response_text else None,
                error_message=str(e),
            )
            db.add(log)
            db.commit()
        except Exception as log_err:
            # Best-effort logging: rollback and continue, don't break the main request
            db.rollback()
            logger.error("Failed to log OpenAI HTTP error", exc_info=True)
        
        raise Exception(f"OpenAI Vision API error: {str(e)}") from e


async def parse_receipt_with_text(
    ocr_text: str,
    settings: Settings,
) -> List[Dict[str, Any]]:
    """
    Calls OpenAI text API to parse receipt text extracted from OCR.

    Args:
        ocr_text: Raw OCR text extracted from receipt image
        settings: Application settings containing OpenAI config

    Returns:
        List of dictionaries, each representing a parsed receipt.

    Raises:
        Exception: If OpenAI API call fails or returns invalid JSON
    """
    # Initialize OpenAI client
    client = OpenAI(api_key=settings.OPENAI_API_KEY)

    try:
        # Call OpenAI Responses API (using a text model, not vision)
        # Use gpt-4o-mini or gpt-3.5-turbo for text processing
        text_model = "gpt-4o-mini" if "gpt-4o" in settings.OPENAI_VISION_MODEL else "gpt-3.5-turbo"
        
        logger.info(f"[OpenAI Text API] Calling API with model: {text_model}, OCR text length: {len(ocr_text)}")
        
        response = client.responses.create(
            model=text_model,
            input=[
                {
                    "role": "system",
                    "content": [
                        { "type": "input_text", "text": RECEIPT_EXTRACTION_FROM_TEXT_PROMPT }
                    ]
                },
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "input_text",
                            "text": f"Parse this OCR text and return a JSON array:\n\n{ocr_text}"
                        }
                    ]
                },
            ],
            max_output_tokens=settings.OPENAI_VISION_MAX_OUTPUT_TOKENS,
            metadata={
                "source": "ocr_text",
                "pipeline": "ocr_to_json",
            },
        )
        
        logger.debug(f"[OpenAI Text API] API call completed, response type: {type(response)}")

        # Extract response text from new API format
        if not response.output or len(response.output) == 0:
            logger.error("[OpenAI Text API] API returned empty output")
            return []
        
        if not response.output[0].content or len(response.output[0].content) == 0:
            logger.error("[OpenAI Text API] API returned empty content")
            return []
        
        response_text = response.output[0].content[0].text.strip()
        logger.info(f"[OpenAI Text API] Received response: {len(response_text)} characters")
        
        if not response_text:
            logger.warning("[OpenAI Text API] API returned empty text")
            return []
        
        # Remove markdown code blocks if present
        if response_text.startswith("```"):
            # Remove ```json or ``` markers
            lines = response_text.split("\n")
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines[-1].strip() == "```":
                lines = lines[:-1]
            response_text = "\n".join(lines).strip()
            logger.debug(f"[OpenAI Text API] Removed markdown, remaining: {len(response_text)} characters")

        # Parse JSON directly (prompt already instructs to output only JSON)
        try:
            receipts = parse_receipts_from_model_output(response_text)
            logger.info(f"[OpenAI Text API] Successfully parsed {len(receipts)} receipt(s)")
            return receipts
        except json.JSONDecodeError as e:
            logger.error(f"[OpenAI Text API] Failed to parse JSON: {e}")
            logger.error(f"[OpenAI Text API] Response text (first 500 chars): {response_text[:500]}")
            raise

    except Exception as e:
        logger.exception(f"[OpenAI Text API] Exception occurred: {type(e).__name__}: {str(e)}")
        if isinstance(e, ValueError):
            raise
        raise Exception(f"OpenAI Text API error: {str(e)}") from e


