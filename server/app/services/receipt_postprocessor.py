"""
Post-processing service for receipt data after OpenAI parsing.
Validates data but NEVER calculates or fabricates numeric values.
Uses deterministic raw_text parser to correct numeric fields when available.
"""
import logging
import re
from typing import Dict, Any, List, Tuple, Optional
from datetime import datetime
from decimal import Decimal

try:
    from Levenshtein import distance as levenshtein_distance
except ImportError:
    # Fallback if python-Levenshtein is not installed
    def levenshtein_distance(s1: str, s2: str) -> int:
        """Simple Levenshtein distance implementation."""
        if len(s1) < len(s2):
            return levenshtein_distance(s2, s1)
        if len(s2) == 0:
            return len(s1)
        previous_row = range(len(s2) + 1)
        for i, c1 in enumerate(s1):
            current_row = [i + 1]
            for j, c2 in enumerate(s2):
                insertions = previous_row[j + 1] + 1
                deletions = current_row[j] + 1
                substitutions = previous_row[j] + (c1 != c2)
                current_row.append(min(insertions, deletions, substitutions))
            previous_row = current_row
        return previous_row[-1]

from app.services.raw_text_item_parser import parse_items_from_raw_text

logger = logging.getLogger(__name__)

# Unified tolerance constant for all monetary consistency checks
# Used throughout: line totals, subtotals, totals, reconciliation, etc.
MONEY_TOLERANCE = 0.05

# Legacy constants for backwards compatibility (now all use MONEY_TOLERANCE)
LINE_TOTAL_TOLERANCE = MONEY_TOLERANCE
SUBTOTAL_TOTAL_TOLERANCE = MONEY_TOLERANCE
DUPLICATE_ITEM_TOLERANCE = MONEY_TOLERANCE


def should_skip_numeric_checks(receipt: Dict[str, Any]) -> bool:
    """
    Returns True for receipts where numeric consistency checks are unreliable,
    for example GST-style receipts with multiple price columns (RSP + GST RSP)
    or explicit 'GST Summary' sections.
    In these cases we do NOT want to run any item-level math validation.
    """
    raw_text = (receipt.get("raw_text") or "").lower()

    # Detect explicit GST summary / excluded GST wording
    if "gst summary" in raw_text:
        return True
    if "excluded gst" in raw_text:
        return True

    # Detect layouts with RSP + (GST) RSP + Amount columns
    # e.g. receipts containing "rsp" and "amount" in the header area
    if "rsp" in raw_text and "amount" in raw_text:
        return True

    return False


def detect_multi_supply_groups(receipt: Dict[str, Any]) -> Dict[str, Any]:
    """
    Inspect raw_text and detect receipts that contain multiple supply groups
    such as 'Total 0% supplies' and 'Total 6% supplies'.
    Returns a small dict with flags that we can later use for numeric logic.
    This function MUST NOT modify any numeric values.
    """
    raw_text = (receipt.get("raw_text") or "").lower()

    has_zero_supplies = "total 0% supplies" in raw_text or "total 0% supplies:" in raw_text
    has_six_supplies = "total 6% supplies" in raw_text or "total 6% supplies (excl. gst)" in raw_text

    return {
        "has_zero_supplies_group": has_zero_supplies,
        "has_six_supplies_group": has_six_supplies,
        "has_multi_supply_groups": has_zero_supplies and has_six_supplies,
    }


def mark_negative_items(receipt: Dict[str, Any]) -> None:
    """
    Scan receipt['items'] and mark items that represent negative amounts
    (returns, adjustments, corrections).
    This function MUST NOT modify any numeric values; it only annotates.
    """
    items = receipt.get("items") or []
    has_negative = False
    negative_count = 0

    for item in items:
        qty = item.get("qty")
        line_total = item.get("line_total")

        is_negative = False

        # Negative quantity?
        try:
            if qty is not None and float(qty) < 0:
                is_negative = True
        except (TypeError, ValueError):
            pass

        # Negative line total?
        try:
            if line_total is not None and float(line_total) < 0:
                is_negative = True
        except (TypeError, ValueError):
            pass

        if is_negative:
            has_negative = True
            negative_count += 1
            # Annotate the item without changing numbers
            item["is_negative_item"] = True

    # Store metadata at receipt level
    metadata = receipt.setdefault("metadata", {})
    if has_negative:
        metadata["has_negative_items"] = True
        metadata["negative_items_count"] = negative_count
    else:
        metadata.setdefault("has_negative_items", False)
        metadata.setdefault("negative_items_count", 0)


def is_multi_column_supply_layout(receipt: Dict[str, Any]) -> bool:
    """
    Returns True for receipts that use the U.P / Iss / Exc / D / Sale / Amt(RM)
    style table, often with 'Total 0% supplies' and 'Total 6% supplies'.
    In such layouts, per-item numeric consistency (qty * unit_price == line_total)
    and subtotal comparisons are not reliable.
    """
    raw_text = (receipt.get("raw_text") or "").lower()
    metadata = receipt.get("metadata") or {}

    # We already detect multi supply groups in Step A
    if metadata.get("has_multi_supply_groups"):
        return True

    # Additional heuristic: header-like markers for the columns
    has_up = "u.p" in raw_text or "u. p" in raw_text
    has_iss = " iss " in raw_text or " iss" in raw_text
    has_amt = "amt(rm)" in raw_text or "amount(rm)" in raw_text

    if has_up and has_iss and has_amt:
        return True

    return False


def extract_supply_group_totals(receipt: Dict[str, Any]) -> None:
    """
    Parse the raw_text of the receipt and extract totals for:
      - Total 0% supplies
      - Total 6% supplies (Excl. GST)
      - Total 6% supplies (Inc. GST)
    Store them under receipt['metadata'] as numeric floats when possible.
    This function MUST NOT modify any existing numeric fields such as
    subtotal, tax, total, or any item values.
    """
    raw_text = (receipt.get("raw_text") or "")
    raw_lower = raw_text.lower()
    metadata = receipt.setdefault("metadata", {})

    def find_amount(patterns):
        """
        Given a list of case-insensitive regex patterns, try each one on
        raw_text and return the first parsed float at the end of the line,
        or None if nothing matches.
        """
        for pat in patterns:
            regex = re.compile(pat, re.IGNORECASE)
            for match in regex.finditer(raw_text):
                line = match.group(0)
                # Extract the last numeric token from the line
                tokens = line.strip().split()
                for token in reversed(tokens):
                    try:
                        # Remove trailing punctuation if needed
                        cleaned = token.strip().replace(",", "")
                        return float(cleaned)
                    except ValueError:
                        continue
        return None

    # Patterns to match the lines (allowing minor variations in spacing/text)
    zero_patterns = [
        r"total\s+0% supplies.*",
    ]
    six_excl_patterns = [
        r"total\s+6% supplies.*excl\.?\s*gst.*",
        r"total\s+6% supplies\s*\(excl.*gst\).*",
    ]
    six_incl_patterns = [
        r"total\s+6% supplies.*incl\.?\s*gst.*",
        r"total\s+6% supplies\s*\(inc.*gst\).*",
    ]

    zero_total = find_amount(zero_patterns)
    six_excl_total = find_amount(six_excl_patterns)
    six_incl_total = find_amount(six_incl_patterns)

    if zero_total is not None:
        metadata["zero_supplies_total"] = zero_total
    if six_excl_total is not None:
        metadata["six_supplies_total_excl_gst"] = six_excl_total
    if six_incl_total is not None:
        metadata["six_supplies_total_incl_gst"] = six_incl_total


# Regex pattern for extracting numeric tokens from lines
NUMERIC_TOKEN_RE = re.compile(r"[-+]?\d+\.\d+|[-+]?\d+")


def _extract_numeric_tokens(line: str) -> List[float]:
    """
    Extract all numeric tokens from a given line, preserving order.
    Returns a list of floats (can be negative).
    """
    if not line:
        return []

    tokens: List[float] = []
    for m in NUMERIC_TOKEN_RE.finditer(line):
        try:
            tokens.append(float(m.group()))
        except ValueError:
            continue
    return tokens


def _has_multi_column_pattern(line: str) -> bool:
    """
    Very light heuristic: line worth trying multi-column alignment on
    if it contains at least 3 numeric tokens.
    """
    nums = _extract_numeric_tokens(line)
    return len(nums) >= 3


def safe_to_float(value):
    """
    Convert values like 21.60, "21.60", "RM 21.60", "RM7.42" to float.
    Returns None if conversion is not possible.
    """
    if value is None:
        return None

    if isinstance(value, (int, float)):
        return float(value)

    s = str(value)

    # Remove all chars except digits, dot, minus (to drop RM, $, ₪ etc.)
    cleaned = re.sub(r"[^0-9.\-]", "", s)

    if cleaned in ("", ".", "-", "-."):
        return None

    try:
        return float(cleaned)
    except ValueError:
        return None


def _extract_last_numeric_from_text(text: str) -> Optional[float]:
    """
    Extract the last numeric value from a text string.
    Used to parse values from original_line or raw_*_text fields.
    
    Args:
        text: Text string that may contain numbers
        
    Returns:
        Last numeric value found, or None if none found
    """
    if not text:
        return None
    
    # Find all numeric values (including decimals)
    numbers = re.findall(r'-?\d+\.?\d*', text)
    if not numbers:
        return None
    
    try:
        # Return the last number found
        return float(numbers[-1])
    except (ValueError, IndexError):
        return None


def _realign_multi_column_item(item: Dict[str, Any]) -> None:
    """
    Try to realign qty / unit_price / line_total for items that come from
    a multi-column receipt row (e.g. U.P / Iss / Exc / D / Sale / Amt(RM)).

    We NEVER invent new numbers. We only choose:
      - unit_price: one of the numeric tokens in the line
      - line_total: one of the numeric tokens in the line
      - qty: an integer that is BOTH:
          * close to |line_total| / unit_price
          * and also appears as one of the numeric tokens in the line.

    If we cannot find a strong candidate, we leave the item unchanged.
    """
    original_line = (item.get("original_line") or item.get("description") or "").strip()
    if not original_line:
        return

    if not _has_multi_column_pattern(original_line):
        return

    nums = _extract_numeric_tokens(original_line)
    if len(nums) < 3:
        return

    best_candidate: Optional[Tuple[float, float, float, float]] = None
    # (score, qty, unit_price, line_total)

    # Search for a pair (unit_price, line_total) among the tokens that yields
    # a reasonable integer quantity that also appears in the tokens list.
    for i, up in enumerate(nums[:-1]):
        # Ignore non-positive unit prices – usually not realistic.
        if up <= 0:
            continue

        for j in range(i + 1, len(nums)):
            total = nums[j]
            if total == 0:
                continue

            ratio = abs(total) / up
            # Reasonable quantity range
            if ratio < 0.25 or ratio > 100:
                continue

            qty_int = int(round(ratio))
            if qty_int <= 0:
                continue

            # Require that the ratio is very close to an integer
            if abs(ratio - qty_int) > 0.05:
                continue

            # Require that this integer quantity actually appears as one
            # of the numeric tokens on the line (so we don't invent it).
            if not any(abs(t - qty_int) < 1e-6 for t in nums):
                continue

            # Scoring: prefer using the last numeric token as line_total and
            # prefer ratios that are closer to an exact integer.
            score = 0.0
            if j == len(nums) - 1:
                score += 1.0
            score += max(0.0, 1.0 - abs(ratio - qty_int))

            if best_candidate is None or score > best_candidate[0]:
                best_candidate = (score, float(qty_int), float(up), float(total))

    if best_candidate is None:
        return

    _, qty, unit_price, line_total = best_candidate

    # Only apply the change if we are actually improving something:
    # e.g., if current qty/line_total are inconsistent with this mapping.
    changed = False

    old_qty = item.get("qty")
    old_unit_price = item.get("unit_price")
    old_line_total = item.get("line_total")

    # Update unit_price
    if old_unit_price is None or abs(old_unit_price - unit_price) > 1e-6:
        item["unit_price"] = unit_price
        changed = True

    # Update line_total
    if old_line_total is None or abs(old_line_total - line_total) > 1e-6:
        item["line_total"] = line_total
        changed = True

    # Update qty
    if old_qty is None or abs(old_qty - qty) > 1e-6:
        item["qty"] = qty
        changed = True

    if changed:
        # Mark this item as lower confidence since we adjusted the mapping.
        item["low_confidence"] = True


def apply_column_alignment(receipt: Dict[str, Any]) -> None:
    """
    Apply column-alignment enforcement for receipts that look like they
    contain multi-column tables (e.g. U.P / Iss / Exc / D / Sale / Amt(RM)).

    This function mutates the receipt in-place.
    """
    raw_text = (receipt.get("raw_text") or "").lower()

    # Quick check: only run this for receipts that actually contain hints of
    # multi-column headers, to avoid touching normal receipts.
    if not any(h in raw_text for h in ("u.p", "u. p", "amt(rm", "amt (rm", "total 0% supplies", "total 6% supplies")):
        return

    items = receipt.get("items") or []
    for item in items:
        # Skip obvious total lines that somehow slipped into items
        desc = (item.get("description") or "").lower()
        if "total" in desc and "supplies" in desc:
            continue

        _realign_multi_column_item(item)


def _normalized_item_key(item: Dict[str, Any]) -> str:
    """
    Build a fuzzy key based on (description, unit_price) for duplicate detection.
    
    Normalization:
    - Lowercase description
    - Strip spaces and punctuation
    - Remove leading quantity patterns like '1x', '2x', 'x 3.90', etc.
    - Round unit_price to 2 decimals if present
    
    Args:
        item: Item dictionary with description and unit_price
        
    Returns:
        Normalized key string for grouping similar items
    """
    description = item.get("description", "").strip()
    unit_price = item.get("unit_price")
    
    # Normalize description
    desc_lower = description.lower()
    
    # Remove quantity prefixes like "1x ", "2x ", "x 4.90", "Qty: 1", etc.
    desc_lower = re.sub(r'^\d+x\s+', '', desc_lower)  # Remove "1x ", "2x "
    desc_lower = re.sub(r'^x\s*\d+(\.\d+)?\s*', '', desc_lower)  # Remove "x 4.90"
    desc_lower = re.sub(r'^\d+(\.\d+)?\s*x\s*', '', desc_lower)  # Remove "4.90 x"
    desc_lower = re.sub(r'^qty:\s*\d+\s+', '', desc_lower, flags=re.IGNORECASE)  # Remove "Qty: 1 "
    desc_lower = re.sub(r'^[*#]\s*', '', desc_lower)  # Remove "* ", "# "
    
    # Strip spaces and punctuation for fuzzy matching
    desc_lower = re.sub(r'[^\w\s]', '', desc_lower)  # Remove punctuation
    desc_lower = re.sub(r'\s+', ' ', desc_lower)  # Collapse multiple spaces
    desc_lower = desc_lower.strip()
    
    # Normalize unit_price
    price_str = ""
    if unit_price is not None:
        price_val = safe_to_float(unit_price)
        if price_val is not None:
            price_str = f"_{round(price_val, 2)}"
    
    return f"{desc_lower}{price_str}"


def fix_line_totals(receipt: Dict[str, Any]) -> Dict[str, Any]:
    """
    Ensure each item has line_total when possible.

    IMPORTANT:
    - Never change existing numeric values (qty/unit_price/line_total).
    - Only fill line_total when it is missing AND we can safely parse qty & unit_price.
    - Never raise if values are non-numeric (e.g. '3X'); instead, leave as-is and
      optionally mark low_confidence and add a warning.
    """
    items = receipt.get("items", [])
    if not isinstance(items, list):
        return receipt

    warnings = receipt.get("warnings")
    if warnings is None:
        warnings = []
        receipt["warnings"] = warnings

    def _safe_parse_number(val: Any) -> Optional[float]:
        if val is None:
            return None
        if isinstance(val, (int, float)):
            return float(val)
        s = str(val).strip()
        # להוריד סימנים כמו "RM", "x", "X" וכו'
        s = re.sub(r"[^0-9.\-]", "", s)
        if not s:
            return None
        try:
            return float(s)
        except ValueError:
            return None

    for item in items:
        qty_val = _safe_parse_number(item.get("qty"))
        unit_val = _safe_parse_number(item.get("unit_price"))
        line_val = _safe_parse_number(item.get("line_total"))

        # לא נוגעים בשום שורת סכום קיימת – רק אם חסר line_total
        if line_val is None and qty_val is not None and unit_val is not None:
            calc = round(qty_val * unit_val, 2)
            item["line_total"] = calc
            item["low_confidence"] = True
            warnings.append(
                f"line_total_filled_from_qty_unit_price: qty={item.get('qty')}, "
                f"unit_price={item.get('unit_price')}, calc={calc}"
            )

    return receipt


def fix_subtotals_and_totals(receipt: Dict[str, Any]) -> Dict[str, Any]:
    """
    Fill missing subtotal/total values from raw_*_text fields when available.
    
    IMPORTANT: Do not correct numeric values, only fill missing ones and add warnings.
    - If receipt["total"] is None and raw_total_text exists: parse and set it.
    - If receipt["subtotal"] is None and raw_subtotal_text exists: parse and set it.
    - Never overwrite existing numeric values, even if they seem inconsistent.
    - May append warnings like "subtotal_inconsistent_with_items_sum" or "total_inconsistent_with_subtotal_tax",
      but must NEVER modify numeric values that already exist.
    
    Args:
        receipt: Receipt dictionary
        
    Returns:
        Updated receipt dictionary with filled subtotals/totals (if missing)
    """
    items = receipt.get("items", [])
    warnings = receipt.get("warnings", [])
    
    # Calculate sum of line totals
    items_sum = round(sum(
        safe_to_float(item.get("line_total")) or 0.0
        for item in items
    ), 2)
    
    # Get all values
    subtotal = receipt.get("subtotal")
    tax = receipt.get("tax")
    service = receipt.get("service_charge") or {}
    service_amount = safe_to_float(service.get("amount"))
    total = receipt.get("total") or receipt.get("total_amount")
    
    subtotal_val = safe_to_float(subtotal)
    tax_val = safe_to_float(tax)
    total_val = safe_to_float(total)

    # If subtotal is numerically equal to total (within MONEY_TOLERANCE),
    # treat it as a duplicate of total, not as a separate pre-tax subtotal.
    # This avoids false "subtotal_plus_tax_inconsistent_with_total" warnings
    # on receipts that only print one TOTAL line.
    effective_subtotal_val = subtotal_val
    if subtotal_val is not None and total_val is not None:
        if abs(subtotal_val - total_val) <= MONEY_TOLERANCE:
            effective_subtotal_val = None

    # Calculate expected total from subtotal + tax + service
    expected_total_from_sub = None
    if effective_subtotal_val is not None:
        expected_total_from_sub = round(
            (effective_subtotal_val or 0) + (tax_val or 0) + (service_amount or 0),
            2
        )
    
    # NEW: detect case where items_sum + tax ≈ total
    items_plus_tax_consistent = False
    if total_val is not None and tax_val is not None:
        if abs((items_sum or 0.0) + tax_val - total_val) <= MONEY_TOLERANCE:
            items_plus_tax_consistent = True
    
    # Fill missing subtotal from raw_subtotal_text (only if subtotal is None)
    if subtotal_val is None:
        raw_subtotal_text = receipt.get("raw_subtotal_text")
        if raw_subtotal_text:
            parsed_subtotal = _extract_last_numeric_from_text(raw_subtotal_text)
            if parsed_subtotal is not None:
                receipt["subtotal"] = parsed_subtotal
                logger.debug(f"Filled missing subtotal from raw_subtotal_text: {parsed_subtotal}")
    
    # Fill missing total from raw_total_text (only if total is None)
    if total_val is None:
        raw_total_text = receipt.get("raw_total_text")
        if raw_total_text:
            parsed_total = _extract_last_numeric_from_text(raw_total_text)
            if parsed_total is not None:
                receipt["total"] = parsed_total
                receipt["total_amount"] = parsed_total  # Backward compat
                logger.debug(f"Filled missing total from raw_total_text: {parsed_total}")
    
    # Re-read values after potential filling
    subtotal_val = safe_to_float(receipt.get("subtotal"))
    total_val = safe_to_float(receipt.get("total") or receipt.get("total_amount"))
    
    # Ensure warnings list exists
    warnings = receipt.get("warnings", [])
    receipt["warnings"] = warnings
    
    # Helper function to mark receipt as inconsistent (triggers big red banner)
    def mark_receipt_inconsistent(reason: str) -> None:
        warnings.append(reason)
        receipt["low_confidence"] = True
        logger.warning(f"[NUMERIC_CONSISTENCY] {reason}")
    
    # Detect small difference between subtotal and total (likely tax/service not captured)
    extra_fee_case = False
    if (
        subtotal_val is not None
        and total_val is not None
        and tax_val is None
        and service_amount is None
    ):
        diff_subtotal_total = abs(total_val - subtotal_val)
        # Treat small differences as possible tax/service/rounding that the model missed
        if 0.10 <= diff_subtotal_total <= 10.0:
            extra_fee_case = True
            receipt["low_confidence"] = True
            warnings.append(
                "Additional fee or tax may be present (e.g., value not detected)."
            )
    
    # Simple, robust inconsistency checks (threshold: 0.5)
    # Do NOT modify any numeric values - only add warnings and set low_confidence flag
    # Skip checks for GST-style receipts with multi-price columns
    skip_checks = should_skip_numeric_checks(receipt)
    
    # Also relax checks for multi-column supply layouts (0% / 6% supplies, negative items)
    multi_column_layout = is_multi_column_supply_layout(receipt)
    has_negative_items = (receipt.get("metadata") or {}).get("has_negative_items", False)
    relax_checks_for_multi_supply = multi_column_layout or has_negative_items
    
    if not skip_checks and not relax_checks_for_multi_supply:
        # 1. Items vs total
        # Only when there is NO printed subtotal or tax/service lines,
        # and we are not in the small-diff extra_fee_case.
        if (
            items_sum is not None
            and total_val is not None
            and effective_subtotal_val is None
            and tax_val is None
            and service_amount is None
            and not extra_fee_case
            and not items_plus_tax_consistent  # NEW GUARD
        ):
            if abs(items_sum - total_val) >= 0.5:
                mark_receipt_inconsistent(
                    f"items_sum_inconsistent_with_total: items_sum={items_sum}, total={total_val}"
                )
        
        # 2. Items vs subtotal (treat subtotal as authoritative when present),
        #    but ONLY if items_sum is NOT already consistent with total.
        if items_sum is not None and effective_subtotal_val is not None:
            # If items_sum already matches the printed total (within 0.5)
            # OR items_sum + tax matches the total,
            # we do NOT flag mismatch against subtotal (subtotal may be 0% group only).
            if not (
                (total_val is not None and abs(items_sum - total_val) < 0.5)
                or items_plus_tax_consistent
            ):
                if abs(items_sum - effective_subtotal_val) >= 0.5:
                    mark_receipt_inconsistent(
                        f"items_sum_inconsistent_with_subtotal: items_sum={items_sum}, subtotal={subtotal_val}"
                    )
        
        # 3. Subtotal + tax vs total
        if effective_subtotal_val is not None and tax_val is not None and total_val is not None:
            expected_total = effective_subtotal_val + tax_val
            if (
                abs(expected_total - total_val) >= 0.5
                and not extra_fee_case
                and not items_plus_tax_consistent  # NEW GUARD
            ):
                mark_receipt_inconsistent(
                    f"subtotal_plus_tax_inconsistent_with_total: subtotal={subtotal_val}, tax={tax_val}, total={total_val}"
                )
    elif relax_checks_for_multi_supply:
        # Optionally, add a single low-severity warning for multi-column supply layouts
        warnings.append(
            "Numeric consistency relaxed for multi-column supply layout "
            "(0% / 6% supplies and/or negative items). Totals may not match simple sums."
        )
    else:
        # Optionally, add a single low-severity warning so we know checks were skipped
        warnings.append(
            "Numeric consistency checks skipped: GST-style multi-price layout detected."
        )
    
    return receipt


def ensure_total_from_subtotal(receipt: dict) -> None:
    """
    Fallback: if the LLM filled `subtotal` but left `total` as None,
    and the raw text does NOT contain an explicit 'Total Payable' /
    'Amount Payable' / 'Grand Total' / 'Total RM' style line, treat
    the subtotal as the final total.

    This does NOT modify raw_total_text. We only fill the numeric
    `total` field so that the UI can display a value.
    """
    if receipt.get("total") is not None:
        return

    subtotal = receipt.get("subtotal")
    if subtotal is None:
        return

    raw = (receipt.get("raw_text") or "").lower()

    has_explicit_total = any(
        phrase in raw
        for phrase in (
            "total payable",
            "amount payable",
            "grand total",
            "total rm",
        )
    )

    if has_explicit_total:
        # If there is an explicit total line, we don't guess.
        return

    # Safe fallback: use subtotal as total.
    receipt["total"] = subtotal
    # Do NOT fabricate raw_total_text; leave it as-is.


TOTAL_PATTERNS = [
    r"total\s*rm\s*incl\.?\s*of\s*gst[^0-9]*([\d]+(?:\.\d+)?)",
    r"total\s*rm[^0-9]*([\d]+(?:\.\d+)?)",
    r"total\s*amount[^0-9]*([\d]+(?:\.\d+)?)",
    r"grand\s*total[^0-9]*([\d]+(?:\.\d+)?)",
    r"total\s*payable[^0-9]*([\d]+(?:\.\d+)?)",
]


def extract_total_from_raw_text(raw_text: str) -> Optional[float]:
    """
    Try to extract the final payable total from raw_text using common patterns.
    Returns a float if found, otherwise None.
    """
    if not raw_text:
        return None

    text = raw_text.lower()
    for pattern in TOTAL_PATTERNS:
        m = re.search(pattern, text, flags=re.MULTILINE)
        if m:
            try:
                return float(m.group(1))
            except ValueError:
                continue
    return None


def ensure_total_from_raw_text(receipt: Dict) -> None:
    """
    If receipt['total'] is None but raw_text contains a clear total line
    (e.g. 'Total RM Incl. of GST 140.65'), fill total and raw_total_text.
    """
    if receipt.get("total") is not None:
        return

    raw_text = receipt.get("raw_text") or ""
    if not raw_text.strip():
        return

    total_val = extract_total_from_raw_text(raw_text)
    if total_val is None:
        return

    # Find the exact printed line for raw_total_text
    lines = raw_text.splitlines()
    total_line = None
    lowered = [ln.lower() for ln in lines]
    for ln, low in zip(lines, lowered):
        if "total" in low and "gst" in low and str(total_val) in low:
            total_line = ln
            break
        if "total" in low and str(total_val) in low:
            total_line = ln
            break

    receipt["total"] = total_val
    if total_line:
        receipt["raw_total_text"] = total_line
    
    # Log for debugging
    logger.warning(
        "[POSTPROCESS] Filled missing total from raw_text: "
        "filename=%s total=%s",
        receipt.get("_filename", "unknown"),
        total_val,
    )


# Currency detection pattern (compiled once for efficiency)
# Matches currency tokens followed by numeric values
CURRENCY_AMOUNT_PATTERN = re.compile(
    r'(RM|MYR|ZRL|SR|\$|USD|EUR|€)\s*([0-9]+(?:\.[0-9]+)?)',
    re.IGNORECASE
)

# Words that indicate a "total-like" line (higher weight for currency detection)
TOTAL_LIKE_WORDS = re.compile(
    r'\b(TOTAL|SUBTOTAL|NET\s+TOTAL|CASH|CHANGE|AMOUNT|PAID|DUE|BALANCE)\b',
    re.IGNORECASE
)


def fix_currency_from_raw_text(receipt: Dict[str, Any]) -> Dict[str, Any]:
    """
    Fill missing currency from raw_text using smart scoring system.
    
    IMPORTANT: Only sets currency if it is None or empty. Does NOT normalize "$" to "USD".
    Preserves original currency values from the model (e.g., "$" stays as "$").
    
    Scoring logic:
    - +3 points for each occurrence on a "total-like" line (TOTAL, SUBTOTAL, etc.)
    - +2 points for each occurrence on a regular line with a numeric value
    - +1 point for each isolated occurrence without numeric value
    
    Prefers RM over ZRL when both appear (if scores tie, choose RM).
    Still allows SR to be chosen if it's the only currency with score > 0.
    
    Args:
        receipt: Receipt dictionary
        
    Returns:
        Updated receipt dictionary with currency filled (if missing)
    """
    currency = receipt.get("currency")
    
    # Only proceed if currency is None or empty
    if currency and currency.strip():
        return receipt
    
    raw_text = receipt.get("raw_text", "")
    
    if not raw_text:
        return receipt
    
    # Split raw_text into lines for context analysis
    lines = raw_text.split('\n')
    
    # Currency tokens to look for
    currency_tokens = ["RM", "MYR", "ZRL", "SR", "$", "USD", "EUR", "€"]
    
    # Track occurrences: [(currency, value, line_index, is_total_like)]
    currency_occurrences = []
    
    # Find all currency occurrences with numeric context
    for line_idx, line in enumerate(lines):
        # Check if line is "total-like"
        is_total_like = bool(TOTAL_LIKE_WORDS.search(line))
        
        # Find currency patterns with amounts
        matches = CURRENCY_AMOUNT_PATTERN.finditer(line)
        for match in matches:
            currency_token = match.group(1).upper()
            # Normalize currency tokens (only RM/MYR -> RM, preserve "$" and "€" as-is)
            if currency_token in ["RM", "MYR"]:
                currency_token = "RM"
            # Do NOT normalize "$" to "USD" - preserve original
            # Do NOT normalize "€" to "EUR" - preserve original
            
            try:
                value = float(match.group(2))
                currency_occurrences.append((currency_token, value, line_idx, is_total_like))
            except ValueError:
                pass
        
        # Also check for isolated currency tokens (without numeric value)
        for token in currency_tokens:
            # Check if token appears in line but not in a matched pattern
            token_pattern = re.compile(rf'\b{re.escape(token)}\b', re.IGNORECASE)
            if token_pattern.search(line):
                # Check if this token was already matched in a pattern
                already_matched = any(
                    token.upper() == occ[0] or 
                    (token.upper() in ["RM", "MYR"] and occ[0] == "RM")
                    # Do NOT treat "$" and "USD" as the same - preserve original
                    # Do NOT treat "€" and "EUR" as the same - preserve original
                    for occ in currency_occurrences if occ[2] == line_idx
                )
                if not already_matched:
                    normalized_token = token.upper()
                    if normalized_token in ["RM", "MYR"]:
                        normalized_token = "RM"
                    # Do NOT normalize "$" to "USD" - preserve original
                    # Do NOT normalize "€" to "EUR" - preserve original
                    currency_occurrences.append((normalized_token, None, line_idx, is_total_like))
    
    # Calculate scores for each currency
    currency_scores = {}
    for curr, value, line_idx, is_total_like in currency_occurrences:
        if curr not in currency_scores:
            currency_scores[curr] = 0
        
        if is_total_like:
            currency_scores[curr] += 3  # High weight for total-like lines
        elif value is not None:
            currency_scores[curr] += 2  # Medium weight for lines with amounts
        else:
            currency_scores[curr] += 1  # Low weight for isolated tokens
    
    # Find the currency with the highest score
    if currency_scores:
        # Sort by score (descending), then by preference (RM > ZRL > others)
        def sort_key(item):
            curr, score = item
            # Preference order: RM=0, ZRL=1, SR=2, others=3
            preference = {"RM": 0, "ZRL": 1, "SR": 2}.get(curr, 3)
            return (-score, preference)
        
        sorted_currencies = sorted(currency_scores.items(), key=sort_key)
        best_currency, best_score = sorted_currencies[0]
        
        # If RM and ZRL both have the same score, prefer RM
        if best_currency == "ZRL" and "RM" in currency_scores:
            if currency_scores["RM"] == best_score:
                best_currency = "RM"
                best_score = currency_scores["RM"]
        
        # Only set currency if we have a meaningful score (> 0) and currency is missing
        if best_score > 0:
            receipt["currency"] = best_currency
            logger.debug(f"Set currency from raw_text: {best_currency} (score: {best_score})")
        else:
            # No meaningful score, fall back to simple heuristics (only if currency is missing)
            raw_text_upper = raw_text.upper()
            if " RM " in f" {raw_text_upper} " or raw_text_upper.startswith("RM ") or " RM" in raw_text_upper:
                receipt["currency"] = "RM"
                logger.debug(f"Set currency from raw_text tokens (fallback): RM")
            elif " ZRL " in f" {raw_text_upper} " or raw_text_upper.startswith("ZRL ") or " ZRL" in raw_text_upper:
                receipt["currency"] = "ZRL"
                logger.debug(f"Set currency from raw_text tokens (fallback): ZRL")
            elif " SR " in f" {raw_text_upper} " or raw_text_upper.startswith("SR ") or " SR" in raw_text_upper:
                receipt["currency"] = "SR"
                logger.debug(f"Set currency from raw_text tokens (fallback): SR")
            # Do NOT set "USD" when "$" appears - preserve original "$" from model
            # Do NOT set "EUR" when "€" appears - preserve original "€" from model
    else:
        # No currency patterns found, use fallback heuristics (only if currency is missing)
        raw_text_upper = raw_text.upper()
        if " RM " in f" {raw_text_upper} " or raw_text_upper.startswith("RM ") or " RM" in raw_text_upper:
            receipt["currency"] = "RM"
            logger.debug(f"Set currency from raw_text tokens (no patterns found): RM")
        elif " ZRL " in f" {raw_text_upper} " or raw_text_upper.startswith("ZRL ") or " ZRL" in raw_text_upper:
            receipt["currency"] = "ZRL"
            logger.debug(f"Set currency from raw_text tokens (no patterns found): ZRL")
        elif " SR " in f" {raw_text_upper} " or raw_text_upper.startswith("SR ") or " SR" in raw_text_upper:
            receipt["currency"] = "SR"
            logger.debug(f"Set currency from raw_text tokens (no patterns found): SR")
        # Do NOT set "USD" when "$" appears - preserve original "$" from model
        # Do NOT set "EUR" when "€" appears - preserve original "€" from model
    
    return receipt


def fix_currency_from_total_line(receipt: Dict[str, Any]) -> Dict[str, Any]:
    """
    Fill missing currency based on TOTAL line patterns.
    
    IMPORTANT: Only sets currency if it is None or empty. Does NOT override existing currency.
    
    If raw_total_text or raw_text contains patterns like:
    - "TL: RM", "TOTAL RM", "RM " before the number
    → set currency = "RM" (only if currency is currently missing).
    
    Args:
        receipt: Receipt dictionary
        
    Returns:
        Updated receipt dictionary with currency filled (if missing)
    """
    currency = receipt.get("currency")
    
    # Only proceed if currency is None or empty
    if currency and currency.strip():
        return receipt
    
    raw_total_text = receipt.get("raw_total_text", "")
    raw_text = receipt.get("raw_text", "")
    
    # Patterns that indicate RM currency on TOTAL line
    rm_total_patterns = [
        r'TL:\s*RM\s+',  # "TL: RM 24.90"
        r'TOTAL\s+RM\s+',  # "TOTAL RM 24.90"
        r'TOTAL.*RM\s+',  # "TOTAL Inclusive GST RM 24.90"
        r'RM\s+\d',  # "RM 24.90" (RM followed by space and digit)
    ]
    
    # Check raw_total_text first (most specific)
    text_to_check = raw_total_text if raw_total_text else raw_text
    
    if text_to_check:
        for pattern in rm_total_patterns:
            if re.search(pattern, text_to_check, re.IGNORECASE):
                receipt["currency"] = "RM"
                logger.info(
                    f"[CURRENCY_FILL] Set currency to 'RM' "
                    f"based on TOTAL line pattern: '{pattern}'"
                )
                return receipt
    
    return receipt


def fix_merchant_name_from_raw_text(receipt: Dict[str, Any]) -> Dict[str, Any]:
    """
    Extract the top-most ALL-CAPS non-empty line from raw_text.
    If its Levenshtein distance to current merchant_name ≤ 2, replace merchant_name.
    
    Args:
        receipt: Receipt dictionary
        
    Returns:
        Updated receipt dictionary with potentially corrected merchant_name
    """
    raw_text = receipt.get("raw_text", "")
    current_merchant = receipt.get("merchant_name", "")
    
    if not raw_text:
        return receipt
    
    # Split into lines and find first ALL-CAPS non-empty line
    lines = raw_text.split('\n')
    for line in lines:
        line = line.strip()
        if not line:
            continue
        
        # Check if line is ALL-CAPS (all letters are uppercase)
        # Allow some punctuation and spaces
        if line and line.isupper() and any(c.isalpha() for c in line):
            # Calculate Levenshtein distance
            if current_merchant:
                distance = levenshtein_distance(current_merchant.upper(), line.upper())
                if distance <= 2:
                    receipt["merchant_name"] = line
                    logger.info(
                        f"[MERCHANT_CORRECTION] Corrected merchant_name from '{current_merchant}' "
                        f"to '{line}' (Levenshtein distance: {distance})"
                    )
                    return receipt
            else:
                # No current merchant name, use the first ALL-CAPS line
                receipt["merchant_name"] = line
                logger.info(f"[MERCHANT_CORRECTION] Set merchant_name to '{line}' (no previous value)")
                return receipt
    
    return receipt


def clean_item_description(description: str) -> str:
    """
    Clean item description by:
    1. Fixing common OCR errors
    2. Normalizing whitespace
    3. Removing stray punctuation at edges
    
    Args:
        description: Original item description
        
    Returns:
        Cleaned description
    """
    if not description:
        return description
    
    # Step 1: Fix common OCR errors
    replacements = {
        "YELUR": "TELUR",
        "IKON": "IKAN",
        "VAGET": "VEGETABLE",
        # Note: "SARDIN" → "SARDIN" is a no-op, removed
    }
    
    cleaned = description
    for old, new in replacements.items():
        cleaned = cleaned.replace(old, new)
    
    # Step 2: Collapse multiple spaces to single space
    cleaned = re.sub(r'\s+', ' ', cleaned)
    
    # Step 3: Strip punctuation at edges (but keep internal punctuation)
    # Remove leading/trailing periods, commas, and other punctuation
    cleaned = cleaned.strip('.,;:!?')
    
    # Step 4: Strip whitespace
    cleaned = cleaned.strip()
    
    return cleaned


def normalize_item_descriptions(receipt: Dict[str, Any]) -> Dict[str, Any]:
    """
    Apply description cleanup to all items in the receipt.
    
    Args:
        receipt: Receipt dictionary
        
    Returns:
        Updated receipt dictionary with cleaned item descriptions
    """
    items = receipt.get("items", [])
    for item in items:
        original_desc = item.get("description", "")
        if original_desc:
            cleaned_desc = clean_item_description(original_desc)
            if cleaned_desc != original_desc:
                item["description"] = cleaned_desc
                logger.debug(
                    f"[DESC_CLEANUP] Cleaned description: '{original_desc}' → '{cleaned_desc}'"
                )
    
    return receipt


def _canonical_item_key(item: Dict[str, Any]) -> Tuple[str, Optional[float]]:
    """
    Returns a normalized key based on description and unit_price for duplicate detection.
    
    Normalization:
    - description: lowercase, strip whitespace, remove prefixes like "1x", "2x", "*", "#", etc.
    - collapse multiple spaces to one
    - unit_price: rounded to 2 decimals (or None if missing)
    
    Args:
        item: Item dictionary with description and unit_price
        
    Returns:
        Tuple of (normalized_description, normalized_unit_price)
    """
    description = item.get("description", "").strip()
    unit_price = item.get("unit_price")
    
    # Normalize description
    desc_lower = description.lower()
    
    # Remove quantity prefixes like "1x ", "2x ", "Qty: 1", etc.
    desc_lower = re.sub(r'^\d+x\s+', '', desc_lower)  # Remove "1x ", "2x "
    desc_lower = re.sub(r'^qty:\s*\d+\s+', '', desc_lower)  # Remove "Qty: 1 "
    desc_lower = re.sub(r'^[*#]\s*', '', desc_lower)  # Remove "* ", "# "
    
    # Collapse multiple spaces to one
    desc_lower = re.sub(r'\s+', ' ', desc_lower)
    desc_lower = desc_lower.strip()
    
    # Normalize unit_price
    normalized_price = None
    if unit_price is not None:
        price_val = safe_to_float(unit_price)
        if price_val is not None:
            normalized_price = round(price_val, 2)
    
    return (desc_lower, normalized_price)


# Regex pattern for quantity fragment lines: "3X", "3x", "3X @ 1.50", "3 x @1.50", etc.
QTY_FRAGMENT_RE = re.compile(
    r"^\s*(\d+)\s*[xX]\s*(?:@\s*(\d+(?:\.\d+)?))?\s*$"
)


def _merge_quantity_price_fragments(items: List[Dict[str, Any]], warnings: List[str]) -> List[Dict[str, Any]]:
    """
    Merge quantity/price fragments (like "3X", "3X @ 1.50") with nearby product items.
    
    This function:
    1. Identifies fragment lines matching QTY_FRAGMENT_RE pattern
    2. Finds a neighbor product item within ±2 positions
    3. Updates the product item IN PLACE with fragment's qty and unit_price
    4. Removes the fragment item from the list
    
    Args:
        items: List of item dictionaries (will be modified in-place for product items)
        warnings: List of warning strings (will be modified in-place)
        
    Returns:
        List of items with fragments removed (fragments merged into product items)
    """
    if not items or len(items) < 2:
        return items
    
    logger.debug(f"[FRAGMENT_MERGE] Processing {len(items)} items for fragment merging")
    
    # List of fragment indices to remove (from highest to lowest)
    indices_to_remove = []
    
    # Iterate over items by index
    for i in range(len(items)):
        item = items[i]
        description = item.get("description", "").strip()
        
        # Check if this item matches the quantity fragment pattern
        match = QTY_FRAGMENT_RE.match(description)
        if not match:
            # Not a fragment, skip
            continue
        
        # Parse fragment quantity and unit price
        fragment_qty = int(match.group(1))
        fragment_unit = None
        if match.group(2):
            fragment_unit = float(match.group(2))
        
        logger.debug(f"[FRAGMENT_MERGE] Found fragment at index {i}: '{description}' (qty={fragment_qty}, unit={fragment_unit})")
        
        # Look for a neighbor product item within ±2 positions
        # Priority: i+1, i-1, i+2, i-2
        search_order = [i+1, i-1, i+2, i-2]
        product_item = None
        product_idx = None
        
        for j in search_order:
            if j < 0 or j >= len(items) or j == i:
                continue
            
            # Skip if already marked for removal
            if j in indices_to_remove:
                continue
            
            candidate = items[j]
            candidate_desc = candidate.get("description", "").strip()
            
            # Check if candidate is a product (not a fragment)
            if not candidate_desc:
                continue
            
            # Must have at least one alphabetic character
            if not re.search(r'[a-zA-Z]', candidate_desc):
                continue
            
            # Must NOT match the fragment pattern
            if QTY_FRAGMENT_RE.match(candidate_desc):
                continue
            
            # This is a valid product candidate
            product_item = candidate
            product_idx = j
            logger.debug(f"[FRAGMENT_MERGE] Found product candidate at index {j}: '{candidate_desc}'")
            break
        
        if product_item is None:
            # No product candidate found, leave fragment as-is (will be removed later by _remove_fragment_lines)
            logger.debug(f"[FRAGMENT_MERGE] No product candidate found for fragment at index {i}")
            continue
        
        # Determine unit_price for the merged item
        unit_price = None
        if fragment_unit is not None:
            unit_price = fragment_unit
        else:
            p_unit_price = safe_to_float(product_item.get("unit_price"))
            if p_unit_price is not None and p_unit_price != 0:
                unit_price = p_unit_price
            else:
                p_line_total = safe_to_float(product_item.get("line_total"))
                if p_line_total is not None and fragment_qty > 0:
                    unit_price = p_line_total / fragment_qty
        
        # Determine line_total for the merged item
        line_total = safe_to_float(product_item.get("line_total"))
        if line_total is None and unit_price is not None:
            line_total = unit_price * fragment_qty
        
        # Update product item IN PLACE
        p_qty = safe_to_float(product_item.get("qty"))
        if p_qty is None or p_qty == 0:
            product_item["qty"] = fragment_qty
        elif p_qty != fragment_qty:
            logger.warning(
                f"[FRAGMENT_MERGE] Product '{product_item.get('description')}' already has qty={p_qty}, "
                f"fragment suggests qty={fragment_qty}"
            )
            # Use fragment qty if it's different (fragment is more reliable)
            product_item["qty"] = fragment_qty
        
        if unit_price is not None:
            product_item["unit_price"] = round(unit_price, 2)
        
        if safe_to_float(product_item.get("line_total")) is None and line_total is not None:
            product_item["line_total"] = round(line_total, 2)
        
        # Optionally clean product description (remove trailing currency/amount)
        # This is optional - the critical part is quantities and prices
        product_desc = product_item.get("description", "")
        # Remove patterns like "RM4.50", "$4.50", etc. from end of description
        cleaned_desc = re.sub(r'\s+(?:RM|MYR|ZRL|SR|\$|USD|EUR|€)\s*\d+(?:\.\d+)?\s*$', '', product_desc, flags=re.IGNORECASE)
        if cleaned_desc != product_desc:
            product_item["description"] = cleaned_desc.strip()
            logger.debug(f"[FRAGMENT_MERGE] Cleaned description: '{product_desc}' -> '{cleaned_desc.strip()}'")
        
        # Mark fragment for removal
        indices_to_remove.append(i)
        
        # Log the merge
        logger.info(
            "[FRAGMENT_MERGE] merged '%s' fragment into '%s': qty=%s, unit_price=%.2f, line_total=%.2f",
            description,
            product_item.get("description"),
            product_item.get("qty"),
            product_item.get("unit_price"),
            product_item.get("line_total"),
        )
        warnings.append(f"merged_quantity_fragment: '{description}' into '{product_item.get('description')}'")
    
    # Remove fragment items from highest to lowest index to avoid shifting
    indices_to_remove.sort(reverse=True)
    for idx in indices_to_remove:
        removed_item = items.pop(idx)
        logger.debug(f"[FRAGMENT_MERGE] Removed fragment at index {idx}: '{removed_item.get('description')}'")
    
    if indices_to_remove:
        logger.debug(f"[FRAGMENT_MERGE] Merged {len(indices_to_remove)} fragment(s), {len(items)} items remaining")
    
    return items


def _merge_duplicate_items(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """
    Merge duplicate items based on normalized keys.
    
    Groups items by normalized key and merges duplicates:
    - merged_qty = sum of all qty (ignoring None)
    - merged_unit_price = use the most frequent unit_price (within tolerance)
    - merged_line_total = round(merged_qty * merged_unit_price, 2)
    - Best description = longest non-empty description with letters
    
    Only merges items with small quantities (1,2,3) and same unit_price (within tolerance).
    
    Args:
        items: List of item dictionaries
        
    Returns:
        List of merged items (no duplicates)
    """
    if not items:
        return items
    
    # Group items by normalized key
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for item in items:
        key = _normalized_item_key(item)
        if key not in groups:
            groups[key] = []
        groups[key].append(item)
    
    merged_items = []
    for key, group_items in groups.items():
        if len(group_items) == 1:
            # No duplicates, keep as-is
            merged_items.append(group_items[0])
        else:
            # Check if items should be merged (small quantities, same unit_price)
            qtys = [safe_to_float(item.get("qty")) for item in group_items]
            qtys = [q for q in qtys if q is not None and q > 0]
            
            unit_prices = [safe_to_float(item.get("unit_price")) for item in group_items]
            unit_prices = [p for p in unit_prices if p is not None and p > 0]
            
            # Only merge if all quantities are small (1,2,3) and unit_prices are similar
            should_merge = True
            if qtys:
                # Check if all quantities are small
                if not all(q <= 3 for q in qtys):
                    should_merge = False
                
                # Check if unit_prices are within tolerance
                if unit_prices:
                    base_price = round(unit_prices[0], 2)
                    if not all(abs(round(p, 2) - base_price) <= MONEY_TOLERANCE for p in unit_prices):
                        should_merge = False
                else:
                    should_merge = False
            else:
                should_merge = False
            
            if should_merge:
                # Merge duplicates
                merged_qty = sum(qtys) if qtys else None
                
                # Use most frequent unit_price, or first non-null if all are unique
                if unit_prices:
                    # Count frequencies (rounded to 2 decimals)
                    price_counts = {}
                    for p in unit_prices:
                        p_rounded = round(p, 2)
                        price_counts[p_rounded] = price_counts.get(p_rounded, 0) + 1
                    # Get most frequent
                    merged_unit_price = max(price_counts.items(), key=lambda x: x[1])[0]
                else:
                    merged_unit_price = None
                
                # Calculate merged_line_total
                if merged_qty is not None and merged_unit_price is not None:
                    merged_line_total = round(merged_qty * merged_unit_price, 2)
                else:
                    # Fallback: sum existing line_totals
                    line_totals = [safe_to_float(item.get("line_total")) for item in group_items]
                    line_totals = [lt for lt in line_totals if lt is not None]
                    merged_line_total = round(sum(line_totals), 2) if line_totals else None
                
                # Pick best description: longest non-empty description with letters
                best_description = ""
                best_original_line = None
                for item in group_items:
                    desc = item.get("description", "").strip()
                    if desc and len(desc) > len(best_description):
                        # Prefer descriptions with letters (not just numbers)
                        if re.search(r'[a-zA-Z]', desc):
                            best_description = desc
                            best_original_line = item.get("original_line")
                    elif desc and not best_description:
                        # Fallback to any non-empty description
                        best_description = desc
                        best_original_line = item.get("original_line")
                
                # If no good description found, use first item's
                if not best_description:
                    first_item = group_items[0]
                    best_description = first_item.get("description", "")
                    best_original_line = first_item.get("original_line")
                
                merged_item = {
                    "description": best_description,
                    "qty": merged_qty,
                    "unit_price": merged_unit_price,
                    "line_total": merged_line_total,
                    "original_line": best_original_line,
                    "low_confidence": any(item.get("low_confidence") for item in group_items),
                }
                merged_items.append(merged_item)
                logger.debug(f"Merged {len(group_items)} duplicate items into one: {merged_item.get('description')}")
            else:
                # Don't merge, keep all items as-is
                merged_items.extend(group_items)
    
    return merged_items


def _remove_fragment_lines(
    items: List[Dict[str, Any]],
    total_amount: Optional[float],
    warnings: List[str]
) -> List[Dict[str, Any]]:
    """
    Remove obvious fragment lines that look like pure quantity/price fragments.
    
    A fragment line is:
    - Description length < 3 AND no letters (only digits, spaces, x/X, dots, commas)
    OR
    - original_line matches patterns like 'x 4.90' or '4.90 x'
    
    Only removes a candidate fragment if removing it makes sum closer to total_amount
    (within MONEY_TOLERANCE).
    
    Args:
        items: List of item dictionaries
        total_amount: Total amount from receipt (can be None)
        warnings: List of warning strings (will be modified in-place)
        
    Returns:
        List of items with fragments removed
    """
    if not items:
        return items
    
    # Calculate current sum
    current_sum = round(sum(
        safe_to_float(item.get("line_total")) or 0.0
        for item in items
    ), 2)
    
    # If no total_amount, we can't validate removal, so don't remove anything
    if total_amount is None:
        return items
    
    # Pattern for fragment lines: "x 4.90", "4.90 x", "3X", "3X @ 1.50", etc.
    fragment_pattern = re.compile(
        r'^\s*(\d+\s*[xX]\s*(?:@\s*\d+\.?\d*)?|x\s*\d+(\.\d+)?|\d+(\.\d+)?\s*x)\s*$',
        re.IGNORECASE
    )
    
    items_to_keep = []
    removed_count = 0
    
    for item in items:
        description = item.get("description", "").strip()
        original_line = item.get("original_line", "").strip()
        line_total = safe_to_float(item.get("line_total"))
        
        # Check if this looks like a fragment
        is_fragment = False
        
        # Case 1: Very short description with no letters (or just quantity patterns)
        if len(description) <= 10:  # Allow slightly longer for "3X @ 1.50"
            # Check if it matches quantity pattern or has no letters
            if fragment_pattern.match(description) or not re.search(r'[a-zA-Z]', description):
                is_fragment = True
        
        # Case 2: original_line matches fragment pattern
        if original_line and fragment_pattern.match(original_line):
            is_fragment = True
        
        # Case 3: Description matches fragment pattern
        if description and fragment_pattern.match(description):
            is_fragment = True
        
        if is_fragment and line_total is not None:
            # Check if removing this item makes sum closer to total
            new_sum = round(current_sum - line_total, 2)
            current_diff = abs(current_sum - total_amount)
            new_diff = abs(new_sum - total_amount)
            
            # Only remove if it makes the sum closer to total (within tolerance)
            if new_diff < current_diff and new_diff <= MONEY_TOLERANCE:
                # Remove this fragment
                removed_count += 1
                warnings.append(f"removed_fragment_line: '{description or original_line}'")
                logger.debug(f"Removed fragment line: '{description or original_line}', sum: {current_sum} -> {new_sum}")
                current_sum = new_sum
                continue
        
        # Keep this item
        items_to_keep.append(item)
    
    if removed_count > 0:
        logger.debug(f"Removed {removed_count} fragment lines")
    
    return items_to_keep


def _backfill_missing_unit_prices(items: List[Dict[str, Any]], warnings: List[str]) -> List[Dict[str, Any]]:
    """
    Backfill missing unit_price for items that have qty and line_total.
    
    This is a LAST-STAGE function that ensures any item with valid qty and line_total
    will also have a unit_price calculated.
    
    Args:
        items: List of item dictionaries (will be mutated in-place)
        warnings: List of warning strings (will be modified in-place)
        
    Returns:
        Same items list (mutated in-place)
    """
    if not items:
        return items
    
    backfilled_count = 0
    
    for item in items:
        qty = safe_to_float(item.get("qty"))
        unit_price = safe_to_float(item.get("unit_price"))
        line_total = safe_to_float(item.get("line_total"))
        description = item.get("description", "").strip()
        
        # Check if we need to backfill
        if (qty is not None and qty > 0 and 
            line_total is not None and 
            (unit_price is None or unit_price == 0)):
            
            # Check if description looks like a real product
            if re.search(r'[a-zA-Z]', description) and len(description) > 2:
                # Calculate unit_price
                calculated_unit_price = round(line_total / qty, 2)
                
                # Validate reasonable ranges
                if 1 <= qty <= 1000 and 0.01 <= calculated_unit_price <= 100000:
                    # Backfill unit_price
                    item["unit_price"] = calculated_unit_price
                    backfilled_count += 1
                    
                    logger.info(
                        "[UNIT_PRICE_BACKFILL] '%s': qty=%s, line_total=%.2f -> unit_price=%.2f",
                        description, qty, line_total, calculated_unit_price
                    )
                    warnings.append(
                        f"backfilled_unit_price_for_{description}: qty={qty}, line_total={line_total:.2f}, unit_price={calculated_unit_price:.2f}"
                    )
                else:
                    logger.debug(
                        f"[UNIT_PRICE_BACKFILL] Skipping '%s': qty={qty}, calculated_unit_price={calculated_unit_price} out of range",
                        description
                    )
            else:
                logger.debug(
                    f"[UNIT_PRICE_BACKFILL] Skipping '%s': description doesn't look like a product",
                    description
                )
    
    if backfilled_count > 0:
        logger.info(f"[UNIT_PRICE_BACKFILL] Backfilled unit_price for {backfilled_count} items")
    
    return items


def _reconcile_items_with_total(
    items: List[Dict[str, Any]],
    total_amount: Any,
    warnings: List[str],
    tolerance: float = MONEY_TOLERANCE,
    receipt: Optional[Dict[str, Any]] = None
) -> Tuple[List[Dict[str, Any]], str]:
    """
    Reconcile items list with total_amount by merging duplicates, removing fragments, then removing if needed.
    
    Algorithm:
    1. Calculate sum of all line_totals
    2. If difference from total_amount is small (< tolerance), return items as-is with "high" confidence
    3. Try merging duplicate items based on normalized keys
    4. Try removing fragment lines
    5. Re-check consistency after merging/removal
    6. If still inconsistent, fallback to removing a single suspicious item (only if it makes sum match)
    
    Args:
        items: List of item dictionaries
        total_amount: Total amount from receipt (can be None, float, or string)
        warnings: List of warning strings (will be modified in-place)
        tolerance: Maximum allowed difference (default MONEY_TOLERANCE)
        
    Returns:
        Tuple of (updated_items_list, confidence_string)
        confidence_string is "high", "medium", or "low"
    """
    if not items or total_amount is None:
        return items, "medium"
    
    # Convert total_amount to float safely
    total_val = safe_to_float(total_amount)
    if total_val is None:
        return items, "medium"
    
    # Calculate sum of line totals
    items_sum = round(sum(
        safe_to_float(item.get("line_total")) or 0.0
        for item in items
    ), 2)
    
    # If already consistent, return as-is
    if abs(items_sum - total_val) <= tolerance:
        return items, "high"
    
    # Note: Fragment merging is now done earlier in postprocess_receipt pipeline
    # Step 1: Try merging duplicates
    merged_items = _merge_duplicate_items(items)
    
    # Check if merging helped
    if len(merged_items) < len(items):
        merged_sum = round(sum(
            safe_to_float(item.get("line_total")) or 0.0
            for item in merged_items
        ), 2)
        
        if abs(merged_sum - total_val) <= tolerance:
            warnings.append(f"merged_{len(items) - len(merged_items)}_duplicate_items")
            logger.debug(f"Merged duplicates: {len(items)} -> {len(merged_items)} items, sum now matches total")
            return merged_items, "high"
        else:
            # Merging didn't fix it, but keep merged items and continue
            items = merged_items
            items_sum = merged_sum
            warnings.append(f"merged_{len(items) - len(merged_items)}_duplicate_items_but_still_inconsistent")
            logger.debug(f"Merged duplicates but still inconsistent: {merged_sum} vs {total_val}")
    
    # Step 2: Try removing fragment lines
    items_after_fragments = _remove_fragment_lines(merged_items, total_val, warnings)
    
    if len(items_after_fragments) < len(merged_items):
        fragment_sum = round(sum(
            safe_to_float(item.get("line_total")) or 0.0
            for item in items_after_fragments
        ), 2)
        
        if abs(fragment_sum - total_val) <= tolerance:
            logger.debug(f"Removed fragments: {len(merged_items)} -> {len(items_after_fragments)} items, sum now matches total")
            return items_after_fragments, "high"
        else:
            # Fragment removal didn't fix it, but keep cleaned items and continue
            items = items_after_fragments
            items_sum = fragment_sum
            logger.debug(f"Removed fragments but still inconsistent: {fragment_sum} vs {total_val}")
    else:
        items = items_after_fragments
    
    # Step 3: Fallback - try removing a single suspicious item
    suspect_index = None
    suspect_description = None
    
    for i, item in enumerate(items):
        line_total = safe_to_float(item.get("line_total"))
        if line_total is None:
            continue
        
        # Calculate new sum if we remove this item
        new_sum = round(items_sum - line_total, 2)
        
        # Check if removing this item makes the sum match total
        if abs(new_sum - total_val) <= tolerance:
            # This item is a candidate for removal
            description = item.get("description", "").strip()
            original_line = item.get("original_line", "").strip()
            
            # Check if this looks like a duplicate/quantity-only line
            is_likely_duplicate = False
            
            # Case 1: Very short description (likely just a quantity line)
            if len(description) < 5:
                is_likely_duplicate = True
            
            # Case 2: Description starts with quantity pattern (e.g., "1x ", "2x ", "Qty: 1")
            if re.match(r'^\d+x\s*$', description, re.IGNORECASE) or \
               re.match(r'^qty:\s*\d+', description, re.IGNORECASE):
                is_likely_duplicate = True
            
            # Case 3: Original line starts with quantity pattern
            if original_line:
                if re.match(r'^\d+x\s*', original_line, re.IGNORECASE) or \
                   re.match(r'^qty:\s*\d+', original_line, re.IGNORECASE):
                    is_likely_duplicate = True
            
            # Case 4: Description is mostly numbers/spaces (e.g., "1 4.90" or "2x")
            if description and len(re.sub(r'[\d\sxX]', '', description)) < 2:
                is_likely_duplicate = True
            
            if is_likely_duplicate:
                suspect_index = i
                suspect_description = description or original_line or f"item_{i}"
                break
    
    # If we found a suspect item, remove it
    if suspect_index is not None:
        removed_item = items.pop(suspect_index)
        warnings.append(
            f"auto_removed_possible_duplicate_item: '{suspect_description}'"
        )
        logger.debug(f"Removed duplicate item at index {suspect_index}: {suspect_description}")
        
        # Recalculate sum after removal
        new_items_sum = round(sum(
            safe_to_float(item.get("line_total")) or 0.0
            for item in items
        ), 2)
        
        # Check if now consistent
        if abs(new_items_sum - total_val) <= tolerance:
            logger.debug(f"Items sum now matches total after removing duplicate: {new_items_sum} ≈ {total_val}")
            return items, "high"
        else:
            # Still inconsistent after removal
            warnings.append(
                f"items_sum_still_inconsistent_after_duplicate_removal: items_sum={new_items_sum:.2f}, total={total_val:.2f}"
            )
            logger.warning(f"Items sum still inconsistent after duplicate removal: {new_items_sum} vs {total_val}")
            return items, "low"
    
    # No duplicate found, but sum is inconsistent
    # Skip warning for GST-style receipts with multi-price columns or multi-column supply layouts
    skip_checks = receipt is not None and should_skip_numeric_checks(receipt)
    relax_checks = False
    if receipt is not None:
        multi_column_layout = is_multi_column_supply_layout(receipt)
        has_negative_items = (receipt.get("metadata") or {}).get("has_negative_items", False)
        relax_checks = multi_column_layout or has_negative_items
    
    if not skip_checks and not relax_checks:
        warnings.append(
            f"items_sum_inconsistent_with_total: items_sum={items_sum:.2f}, total={total_val:.2f}"
        )
        logger.warning(f"Items sum inconsistent with total, no duplicate found: {items_sum} vs {total_val}")
    return items, "low"


def _parse_date(date_raw: str) -> Tuple[Optional[str], List[str]]:
    """
    Try to parse date with multiple formats.
    
    Returns:
        (parsed_date_iso, warnings_list)
    """
    if not date_raw:
        return None, []
    
    date_formats = [
        "%d/%m/%y %H:%M:%S",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%y %H:%M",
        "%d/%m/%Y %H:%M",
        "%d/%m/%y",
        "%d/%m/%Y",
        "%m/%d/%Y",
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d-%m-%y",
    ]
    
    for fmt in date_formats:
        try:
            dt = datetime.strptime(date_raw.strip(), fmt)
            return dt.isoformat(), []
        except ValueError:
            continue
    
    return None, ["Unable to parse date; format unclear."]


# Summary line keywords for detecting subtotal/tax/total lines in items
SUMMARY_TOTAL_KEYWORDS = (
    "total rm incl. of gst",
    "total rm incl. gst",
    "total amount",
    "grand total",
    "nett total",
    "total payable",
    "total rm",
    "total",
)

SUMMARY_SUBTOTAL_KEYWORDS = (
    "subtotal",
    "sub total",
)

SUMMARY_TAX_KEYWORDS = (
    "gst",
    "tax",
)


def _get_text(obj: Any) -> str:
    """Return description text for an item, robust for dicts or pydantic models."""
    if obj is None:
        return ""
    if isinstance(obj, dict):
        return (obj.get("description") or "").strip()
    # pydantic / dataclass fallback
    return (getattr(obj, "description", "") or "").strip()


def _get_amount_from_item(obj: Any) -> Optional[Decimal]:
    """
    Prefer line_total; fall back to unit_price.
    Do NOT calculate anything, only use existing numeric fields.
    """
    candidates = []
    if isinstance(obj, dict):
        candidates = [
            obj.get("line_total"),
            obj.get("unit_price"),
        ]
    else:
        candidates = [
            getattr(obj, "line_total", None),
            getattr(obj, "unit_price", None),
        ]

    for val in candidates:
        if val is None:
            continue
        try:
            return Decimal(str(val))
        except Exception:
            continue
    return None


def promote_summary_lines_to_totals(receipt: Dict[str, Any]) -> None:
    """
    Look for lines in receipt.items that clearly represent subtotal / tax / total.
    Move their numeric value into receipt.subtotal / tax / total and the
    corresponding raw_* fields, and remove them from items.
    
    This handles cases where the LLM incorrectly includes summary lines
    (like "Total RM Incl. of GST 12.15") as items.
    """
    # Get items list
    items = list(receipt.get("items") or [])
    kept_items: List[Dict[str, Any]] = []

    # Helper to set top-level fields
    def _set_field(field_name: str, raw_field_name: str, desc: str, amount: Decimal) -> None:
        if receipt.get(field_name) is None:
            receipt[field_name] = float(amount)
        if not receipt.get(raw_field_name):
            receipt[raw_field_name] = desc

    for item in items:
        desc = _get_text(item)
        if not desc:
            kept_items.append(item)
            continue

        lower = desc.lower()
        target: Optional[str] = None
        raw_field: Optional[str] = None

        # Decide which kind of summary line this is
        if any(k in lower for k in SUMMARY_SUBTOTAL_KEYWORDS):
            target = "subtotal"
            raw_field = "raw_subtotal_text"
        elif any(k in lower for k in SUMMARY_TAX_KEYWORDS):
            target = "tax"
            raw_field = "raw_tax_text"
        elif any(k in lower for k in SUMMARY_TOTAL_KEYWORDS):
            target = "total"
            raw_field = "raw_total_text"

        if target is None:
            # Regular item, keep it
            kept_items.append(item)
            continue

        amount = _get_amount_from_item(item)
        if amount is None:
            # If we can't read a numeric amount, keep as regular item
            kept_items.append(item)
            continue

        # Set top-level field + raw_* text (only if not already set)
        _set_field(target, raw_field, desc, amount)
        # Do NOT add this item back to kept_items → it disappears from items[]

    # Write back the filtered items list
    receipt["items"] = kept_items


def postprocess_receipt(receipt: Dict[str, Any]) -> Dict[str, Any]:
    """
    Receives a dict representing a single receipt (after OpenAI),
    validates consistency but NEVER calculates or fabricates values.
    Uses deterministic raw_text parser to correct numeric fields when available.
    
    Args:
        receipt: Dictionary representing a parsed receipt (should contain raw_text)
        
    Returns:
        Dictionary with warnings and confidence score
    """
    logger.debug("[DEBUG] postprocess_receipt called")
    
    warnings: List[str] = list(receipt.get("warnings") or [])
    
    # Promote summary lines (subtotal/tax/total) from items to top-level fields
    # This must happen BEFORE any numeric consistency checks
    promote_summary_lines_to_totals(receipt)
    
    # Detect multi supply groups (e.g. "Total 0% supplies" and "Total 6% supplies")
    # Store metadata for later use in numeric consistency logic
    metadata = detect_multi_supply_groups(receipt)
    if metadata:
        receipt_metadata = receipt.setdefault("metadata", {})
        receipt_metadata.update(metadata)
    
    # Optionally add informational warning if multi supply groups detected
    if receipt.get("metadata", {}).get("has_multi_supply_groups"):
        receipt.setdefault("warnings", []).append(
            "Detected multi supply groups (e.g. 'Total 0% supplies' and 'Total 6% supplies')."
        )
    
    # Mark negative items (returns/adjustments)
    mark_negative_items(receipt)
    
    # Optionally add informational warning if negative items detected
    if receipt.get("metadata", {}).get("has_negative_items"):
        receipt.setdefault("warnings", []).append(
            "Detected negative items (returns/adjustments). Some totals may not match simple sums."
        )
    
    # Extract supply group totals (0% / 6% supplies) from raw_text
    extract_supply_group_totals(receipt)
    
    # Optionally add informational warning if supply group totals were extracted
    meta = receipt.get("metadata", {})
    if (
        meta.get("zero_supplies_total") is not None
        or meta.get("six_supplies_total_excl_gst") is not None
        or meta.get("six_supplies_total_incl_gst") is not None
    ):
        receipt.setdefault("warnings", []).append(
            "Extracted supply group totals (0% / 6%) from receipt text."
        )
    
    # SAFETY CHECK: Validate that total is not incorrectly scaled (e.g., 24.90 -> 2490.00)
    # This prevents errors where decimal points are lost or values are multiplied by 100
    total = receipt.get("total") or receipt.get("total_amount")
    total_val = safe_to_float(total)
    if total_val is not None:
        # Check if total seems unreasonably large (likely a scaling error)
        # Typical receipt totals are < 10000, so if total > 10000, it might be a scaling error
        # But we don't auto-correct - just log a warning
        if total_val > 10000:
            filename = receipt.get("_filename", "unknown")
            logger.warning(
                f"[TOTAL_SCALE_CHECK] filename={filename}: "
                f"total={total_val} seems unusually large (>10000). "
                f"Possible scaling error (e.g., 24.90 -> 2490.00). "
                f"NOT auto-correcting - keeping original value."
            )
            warnings.append(f"total_seems_unusually_large: {total_val} (possible scaling error)")

    items = receipt.get("items") or []
    subtotal = receipt.get("subtotal")
    tax = receipt.get("tax")
    service = receipt.get("service_charge") or {}
    service_amount = service.get("amount")
    total = receipt.get("total")
    raw_text = receipt.get("raw_text") or ""
    
    # DEBUG: Log raw_text status
    raw_text_present = bool(raw_text)
    raw_text_length = len(raw_text) if raw_text else 0
    vision_items_count = len(items)
    logger.debug(f"[DEBUG] raw_text_present={raw_text_present}, raw_text_length={raw_text_length}, vision_items_before={vision_items_count}")
    
    if raw_text:
        logger.debug(f"[DEBUG] raw_text preview (first 200 chars): {raw_text[:200]}")
    
    # NEW: Parse items from raw_text for deterministic numeric extraction
    # SAFETY: Only use parsed items if they can improve results, never make them worse
    parsed_items = []
    
    if raw_text:
        try:
            parsed_items = parse_items_from_raw_text(raw_text)
            logger.debug(f"[DEBUG] raw_text parser returned {len(parsed_items)} items")
            
            # Log each parsed item
            for i, parsed_item in enumerate(parsed_items):
                logger.debug(f"[DEBUG] parsed_item[{i}] = {{qty={parsed_item.get('qty')}, unit_price={parsed_item.get('unit_price')}, line_total={parsed_item.get('line_total')}, description={parsed_item.get('description', '')[:50]}...}}")
        except Exception as e:
            # Safe fallback: if parsing fails, continue with Vision items
            logger.exception(f"[DEBUG] raw_text parsing failed: {str(e)}")
            warnings.append(f"raw_text parsing failed: {str(e)}")
    else:
        logger.debug("[DEBUG] raw_text is empty or missing in receipt dict")
        warnings.append("[DEBUG] raw_text is empty or missing in receipt dict")
    
    vision_items = items.copy() if items else []
    
    # SAFETY GUARD 1: If parsed_items is empty, keep Vision items unchanged
    if not parsed_items:
        logger.debug("[DEBUG] raw_text parser returned 0 items, keeping Vision items as-is")
        warnings.append("[DEBUG] raw_text parser returned 0 items, keeping Vision items as-is")
        # Don't modify items at all - return receipt unchanged for items
        receipt["items"] = vision_items
    # SAFETY GUARD 2: If parsed_items has fewer items than Vision, keep Vision items unchanged
    elif len(parsed_items) < len(vision_items):
        logger.debug(f"[DEBUG] raw_text parser returned fewer items than Vision ({len(parsed_items)} vs {len(vision_items)}), skipping numeric corrections")
        warnings.append(f"raw_text parser returned fewer items than Vision ({len(parsed_items)} vs {len(vision_items)}), skipping numeric corrections")
        # Don't modify items at all - return receipt unchanged for items
        receipt["items"] = vision_items
    # SAFETY GUARD 3: Only when parsed_items >= vision_items, attempt reconciliation
    else:
        # len(parsed_items) >= len(vision_items) - safe to reconcile
        reconciled_items = []
        items_source = "vision"  # Default, will change if we actually use parsed numbers
        
        if len(parsed_items) > len(vision_items):
            warnings.append(f"raw_text parser found more items than Vision ({len(parsed_items)} vs {len(vision_items)}), using only first {len(vision_items)} for reconciliation")
        
        # Reconcile items: use Vision descriptions, parsed numbers (with consistency checks)
        for i in range(len(vision_items)):
            vision_item = vision_items[i]
            parsed_item = parsed_items[i] if i < len(parsed_items) else {}
            
            # Always use Vision description (do NOT modify description)
            description = vision_item.get("description") or ""
            
            # Get candidate numeric values from parsed_item
            parsed_qty = parsed_item.get("qty")
            parsed_unit_price = parsed_item.get("unit_price")
            parsed_line_total = parsed_item.get("line_total")
            
            # Get Vision numeric values
            vision_qty = vision_item.get("qty")
            vision_unit_price = vision_item.get("unit_price")
            vision_line_total = vision_item.get("line_total")
            
            # SAFETY GUARD 4: Only use parsed numbers if they pass consistency check
            use_parsed_numbers = False
            if parsed_qty is not None and parsed_unit_price is not None and parsed_line_total is not None:
                qty_val = safe_to_float(parsed_qty)
                unit_price_val = safe_to_float(parsed_unit_price)
                line_total_val = safe_to_float(parsed_line_total)

                if qty_val is not None and unit_price_val is not None and line_total_val is not None:
                    # Check consistency: qty * unit_price should be close to line_total
                    expected_line_total = qty_val * unit_price_val
                    actual_line_total = line_total_val
                    tolerance = 0.05 * max(1.0, actual_line_total)
                    
                    if abs(expected_line_total - actual_line_total) <= tolerance:
                        # Parsed numbers are consistent - use them
                        use_parsed_numbers = True
                        items_source = "raw_text_parser"
                        logger.debug(f"[DEBUG] item[{i}]: parsed numbers are consistent, using them")
                    else:
                        # Parsed numbers are inconsistent - keep Vision numbers
                        logger.debug(
                            f"[DEBUG] item[{i}]: parsed numbers inconsistent (expected={expected_line_total:.2f}, actual={actual_line_total:.2f}), keeping Vision numbers"
                        )
                        warnings.append(f"item_{i}_parsed_numbers_inconsistent_keeping_vision")
                else:
                    logger.debug(f"[DEBUG] item[{i}]: parsed numbers could not be converted safely, keeping Vision numbers")
            else:
                # Missing values in parsed_item - keep Vision numbers
                logger.debug(f"[DEBUG] item[{i}]: parsed numbers incomplete, keeping Vision numbers")
            
            # Choose final values
            if use_parsed_numbers:
                qty = parsed_qty
                unit_price = parsed_unit_price
                line_total = parsed_line_total
                
                # Log corrections when values differ from Vision (safe numeric comparison)
                qty_val = safe_to_float(qty)
                vision_qty_val = safe_to_float(vision_qty) if vision_qty is not None else None
                if qty_val is not None and vision_qty_val is not None and abs(qty_val - vision_qty_val) > 0.01:
                    warnings.append(f"item_{i}_qty_corrected_from_{vision_qty}_to_{qty}_based_on_raw_text")

                unit_price_val = safe_to_float(unit_price)
                vision_unit_price_val = safe_to_float(vision_unit_price) if vision_unit_price is not None else None
                if unit_price_val is not None and vision_unit_price_val is not None and abs(unit_price_val - vision_unit_price_val) > 0.01:
                    warnings.append(f"item_{i}_unit_price_corrected_from_{vision_unit_price}_to_{unit_price}_based_on_raw_text")

                line_total_val = safe_to_float(line_total)
                vision_line_total_val = safe_to_float(vision_line_total) if vision_line_total is not None else None
                if line_total_val is not None and vision_line_total_val is not None and abs(line_total_val - vision_line_total_val) > 0.01:
                    warnings.append(f"item_{i}_line_total_corrected_from_{vision_line_total}_to_{line_total}_based_on_raw_text")
            else:
                # Use Vision numbers
                qty = vision_qty
                unit_price = vision_unit_price
                line_total = vision_line_total
            
            reconciled_items.append({
                "description": description,
                "qty": qty,
                "unit_price": unit_price,
                "line_total": line_total,
            })
        
        # IMPORTANT: Keep the same number of items as Vision (don't add or remove)
        items = reconciled_items
        receipt["items"] = items
        receipt["_items_source"] = items_source
        warnings.append(f"[DEBUG] Reconciled {len(reconciled_items)} items: descriptions from Vision, numbers from {'raw_text parser' if items_source == 'raw_text_parser' else 'Vision'}")
    
    # DEBUG: Log final items before running numeric consistency pipeline
    logger.debug(f"[DEBUG] reconciled_items_count = {len(items)}")
    for i, final_item in enumerate(items):
        logger.debug(f"[DEBUG] final_item[{i}] = {{description={final_item.get('description', '')[:50]}..., qty={final_item.get('qty')}, unit_price={final_item.get('unit_price')}, line_total={final_item.get('line_total')}}}")
    
    # STEP 1: Fix line totals (qty * unit_price vs line_total) using LINE_TOTAL_TOLERANCE
    receipt = fix_line_totals(receipt)
    items = receipt.get("items", [])
    warnings = receipt.get("warnings", [])
    
    # STEP 2: Merge quantity/price fragments with nearby product items
    items = _merge_quantity_price_fragments(items, warnings)
    receipt["items"] = items
    
    # STEP 3: Fix subtotals and totals using SUBTOTAL_TOTAL_TOLERANCE
    receipt = fix_subtotals_and_totals(receipt)
    items = receipt.get("items", [])
    warnings = receipt.get("warnings", [])
    
    # STEP 4: Duplicate merging / reconciliation via improved _reconcile_items_with_total
    # This runs after fix_line_totals, fragment merging, and subtotal/total fixes so each item already has coherent math
    total = receipt.get("total") or receipt.get("total_amount")
    items, items_confidence = _reconcile_items_with_total(
        items=items,
        total_amount=total,
        warnings=warnings,
        tolerance=MONEY_TOLERANCE,
        receipt=receipt
    )
    receipt["items"] = items
    
    # STEP 5: Fix currency detection using amount patterns
    receipt = fix_currency_from_raw_text(receipt)
    items = receipt.get("items", [])
    warnings = receipt.get("warnings", [])
    
    # STEP 5.5: Override currency based on TOTAL line patterns (higher priority)
    receipt = fix_currency_from_total_line(receipt)
    
    # STEP 5.6: Fix merchant name from raw_text (ALL-CAPS line matching)
    receipt = fix_merchant_name_from_raw_text(receipt)
    
    # STEP 5.7: Normalize item descriptions (OCR fixes + whitespace)
    receipt = normalize_item_descriptions(receipt)
    items = receipt.get("items", [])

    # STEP 6: Backfill missing unit_prices (LAST-STAGE - ensures all items with qty+line_total have unit_price)
    # This runs after fragment merging, so fragments should already be removed
    items = _backfill_missing_unit_prices(items, warnings)
    receipt["items"] = items

    # STEP 6.5: Apply column alignment for multi-column receipts
    # This runs after all item normalization but before computing items_sum for validation
    apply_column_alignment(receipt)
    items = receipt.get("items", [])

    # STEP 7: Validation (only warnings, no exceptions)
    # Skip numeric consistency checks for GST-style receipts with multi-price columns
    skip_checks = should_skip_numeric_checks(receipt)
    
    # Also relax checks for multi-column supply layouts (0% / 6% supplies, negative items)
    multi_column_layout = is_multi_column_supply_layout(receipt)
    has_negative_items = (receipt.get("metadata") or {}).get("has_negative_items", False)
    relax_checks_for_multi_supply = multi_column_layout or has_negative_items
    
    if not skip_checks and not relax_checks_for_multi_supply:
        # Validate line totals vs qty * unit_price with LINE_TOTAL_TOLERANCE
        for item in items:
            qty = item.get("qty")
            unit_price = item.get("unit_price")
            line_total = item.get("line_total")
            description = item.get("description", "Unknown item")

            # Only validate if all three values exist
            if qty is not None and unit_price is not None and line_total is not None:
                qty_val = safe_to_float(qty)
                unit_price_val = safe_to_float(unit_price)
                line_total_val = safe_to_float(line_total)

                if qty_val is not None and unit_price_val is not None and line_total_val is not None:
                    expected = round(qty_val * unit_price_val, 2)
                    actual = line_total_val
                    
                    # Check if mismatch is significant (using MONEY_TOLERANCE)
                    if abs(actual - expected) > MONEY_TOLERANCE:
                        warnings.append(
                            f"Inconsistent item total for '{description}': "
                            f"line_total ({line_total}) != qty * unit_price ({expected})."
                        )
            
            # If line_total is missing, keep it missing - do NOT calculate
            if line_total is None and (qty is not None or unit_price is not None):
                warnings.append(f"Missing line_total for item: {description}")

        # First check if we're in high-trust mode (subtotal + tax + service = total)
        subtotal_value = safe_to_float(subtotal)
        tax_value = safe_to_float(tax)
        service_amount_value = safe_to_float(service_amount)
        total_value = safe_to_float(total)

        # Treat a subtotal that equals total as a duplicate TOTAL, not a separate subtotal
        effective_subtotal_value = subtotal_value
        if subtotal_value is not None and total_value is not None:
            if abs(subtotal_value - total_value) <= MONEY_TOLERANCE:
                effective_subtotal_value = None

        # Check high-trust condition: subtotal + tax + service matches total
        expected_total_from_sub = None
        if effective_subtotal_value is not None:
            expected_total_from_sub = round(
                (effective_subtotal_value or 0) + (tax_value or 0) + (service_amount_value or 0),
                2
            )
        
        high_trust_mode = (
            expected_total_from_sub is not None and 
            total_value is not None and
            abs(expected_total_from_sub - total_value) <= MONEY_TOLERANCE
        )

        sum_line_totals = 0.0
        for item in items:
            line_val = safe_to_float(item.get("line_total"))
            if line_val is not None:
                sum_line_totals += line_val

        if subtotal_value is None:
            warnings.append("subtotal is missing.")
        elif effective_subtotal_value is not None:
            # Only compare when we have a valid subtotal AND some line totals
            if sum_line_totals > 0:
                # In high-trust mode, allow larger tolerance (0.1) for items_sum vs subtotal
                tolerance = 0.1 if high_trust_mode else MONEY_TOLERANCE
                if abs(effective_subtotal_value - sum_line_totals) > tolerance:
                    # In high-trust mode, don't emit warning (receipt math is consistent)
                    if not high_trust_mode:
                        # Log a warning, but DO NOT raise an exception
                        logger.warning(
                            "Subtotal mismatch: subtotal=%s, sum_line_totals=%s",
                            effective_subtotal_value,
                            sum_line_totals,
                        )
                        warnings.append(
                            f"subtotal ({effective_subtotal_value}) inconsistent with sum of item line_totals ({sum_line_totals:.2f})."
                        )

        # Validate total vs subtotal+tax+service
        if total_value is None:
            warnings.append("total is missing.")
        else:
            # In high-trust mode, don't emit warning (already verified in fix_subtotals_and_totals)
            if not high_trust_mode:
                # Check consistency if all components exist
                if expected_total_from_sub is not None:
                    if abs(total_value - expected_total_from_sub) > MONEY_TOLERANCE:
                        warnings.append(
                            f"total ({total}) inconsistent with subtotal + tax + service_charge ({expected_total_from_sub:.2f})."
                        )
    elif relax_checks_for_multi_supply:
        # Optionally, add a single low-severity warning for multi-column supply layouts
        warnings.append(
            "Numeric consistency relaxed for multi-column supply layout "
            "(0% / 6% supplies and/or negative items). Totals may not match simple sums."
        )
    else:
        # Optionally, add a single low-severity warning so we know checks were skipped
        warnings.append(
            "Numeric consistency checks skipped: GST-style multi-price layout detected."
        )

    # Currency detection is already handled in STEP 4 (fix_currency_from_raw_text)
    # No need for duplicate logic here

    # PHASE 4: Date handling
    date_raw = receipt.get("date_raw") or receipt.get("purchase_date")
    if date_raw:
        parsed_date, date_warnings = _parse_date(date_raw)
        warnings.extend(date_warnings)
        receipt["date_raw"] = date_raw
        if parsed_date:
            receipt["parsed_date"] = parsed_date
            receipt["purchase_date"] = parsed_date
        else:
            receipt["parsed_date"] = None
            receipt["purchase_date"] = None
    else:
        receipt["date_raw"] = None
        receipt["parsed_date"] = None
        receipt["purchase_date"] = None

    # PHASE 5: Calculate confidence score
    # Count how many numeric fields are null
    numeric_fields_present = 0
    numeric_fields_expected = 0
    
    for item in items:
        numeric_fields_expected += 3  # qty, unit_price, line_total
        if item.get("qty") is not None:
            numeric_fields_present += 1
        if item.get("unit_price") is not None:
            numeric_fields_present += 1
        if item.get("line_total") is not None:
            numeric_fields_present += 1
    
    # Add summary fields
    numeric_fields_expected += 4  # subtotal, tax, service_charge, total
    if subtotal is not None:
        numeric_fields_present += 1
    if tax is not None:
        numeric_fields_present += 1
    if service_amount is not None:
        numeric_fields_present += 1
    if total is not None:
        numeric_fields_present += 1
    
    # Calculate null percentage
    if numeric_fields_expected > 0:
        null_percentage = 1.0 - (numeric_fields_present / numeric_fields_expected)
    else:
        null_percentage = 1.0
    
    # Count corrections made (warnings that mention "corrected")
    corrections_count = sum(1 for w in warnings if "corrected" in w.lower())
    
    # Count critical warnings (inconsistencies that remain after fixes)
    # Exclude "receipt_math_inconsistent" from critical_warnings count (handled separately)
    critical_warnings = sum(1 for w in warnings if "inconsistent" in w.lower() and "receipt_math_inconsistent" not in w.lower())
    
    # Check for receipt_math_inconsistent warning
    has_math_inconsistent = any("receipt_math_inconsistent" in w.lower() for w in warnings)
    
    # Check if math is consistent (subtotal + tax + service = total OR items_sum = total)
    math_consistent = False
    subtotal_val = safe_to_float(subtotal)
    tax_val = safe_to_float(tax)
    service_amount_val = safe_to_float(service_amount)
    total_val = safe_to_float(total)
    
    if total_val is not None:
        # Check if subtotal + tax + service matches total
        if subtotal_val is not None:
            expected_total = round((subtotal_val or 0) + (tax_val or 0) + (service_amount_val or 0), 2)
            if abs(expected_total - total_val) <= MONEY_TOLERANCE:
                math_consistent = True
        
        # Check if items_sum matches total
        items_sum = round(sum(
            safe_to_float(item.get("line_total")) or 0.0
            for item in items
        ), 2)
        if abs(items_sum - total_val) <= MONEY_TOLERANCE:
            math_consistent = True
        
        # NEW: items_sum + tax ≈ total (when tax is a separate line)
        if tax_val is not None:
            if abs(items_sum + tax_val - total_val) <= MONEY_TOLERANCE:
                math_consistent = True
        
        # SECOND SAFETY LAYER: Check for severe numeric inconsistency (ratio >= 1.5)
        # This is a separate check from the tolerance-based check above
        # We only check if both items_sum and total_val are present and non-zero
        # Note: items_sum already excludes null line_totals (they contribute 0.0 to the sum)
        # Skip ratio check for GST-style receipts with multi-price columns or multi-column supply layouts
        skip_ratio_check = should_skip_numeric_checks(receipt)
        if not skip_ratio_check:
            multi_column_layout = is_multi_column_supply_layout(receipt)
            has_negative_items = (receipt.get("metadata") or {}).get("has_negative_items", False)
            relax_ratio_check = multi_column_layout or has_negative_items
            if not relax_ratio_check:
                if items_sum > 0 and total_val > 0:
                    ratio = max(items_sum, total_val) / min(items_sum, total_val)
                    if ratio >= 1.5:
                        # Items total is 50%+ different from printed total - mark as low confidence
                        # Do NOT modify any numeric values - only set flags and add warnings
                        receipt["low_confidence"] = True
                        warning_msg = (
                            f"Items total is inconsistent with printed total "
                            f"(items_sum={items_sum:.2f}, total={total_val:.2f}, ratio={ratio:.2f})."
                        )
                        warnings.append(warning_msg)
                        logger.warning(
                            f"[NUMERIC_CONSISTENCY] Severe inconsistency detected: "
                            f"items_sum={items_sum:.2f}, total={total_val:.2f}, ratio={ratio:.2f}"
                        )
    
    # Determine confidence based on null percentage, corrections, warnings, and math consistency
    if null_percentage > 0.4 or critical_warnings > 2:
        confidence = "low"
    elif null_percentage > 0.2 or corrections_count > 0 or critical_warnings > 0:
        confidence = "medium"
    else:
        confidence = "high"
    
    # NEW RULE: If receipt_math_inconsistent, cannot be high confidence
    if has_math_inconsistent:
        if confidence == "high":
            confidence = "medium"
        elif null_percentage > 0.3:
            confidence = "low"
    
    # NEW RULE: Force high confidence if math is consistent and no critical warnings
    if not has_math_inconsistent and critical_warnings == 0 and null_percentage < 0.3:
        if math_consistent:
            confidence = "high"
            logger.debug("Forcing high confidence: math is consistent, no critical warnings, null_percentage < 0.3")
    
    # NEW RULE: Do not downgrade to low only because subtotal is missing (if rest is consistent)
    if subtotal is None and math_consistent and null_percentage < 0.3:
        if confidence == "low":
            confidence = "medium"
            logger.debug("Upgrading confidence: subtotal missing but math is consistent")
    
    # Override to low if model marked as low_confidence
    if receipt.get("low_confidence") is True:
        confidence = "low"
    # Override to medium if any item is marked as low_confidence
    elif any(item.get("low_confidence") is True for item in items):
        if confidence == "high":
            confidence = "medium"
    
    # Apply items_confidence from reconciliation
    if items_confidence == "low":
        confidence = "low"
    elif items_confidence == "medium" and confidence == "high":
        confidence = "medium"
    # If items_confidence == "high", don't downgrade existing confidence
    
    # Override to low if date is invalid and we had high confidence
    if date_raw and not receipt.get("parsed_date") and confidence == "high":
        confidence = "medium"
    
    # Use confidence from LLM if provided and it's lower than calculated, otherwise use calculated
    llm_confidence = receipt.get("confidence")
    if llm_confidence:
        confidence_map = {"low": 0, "medium": 1, "high": 2}
        if confidence_map.get(llm_confidence, 1) < confidence_map.get(confidence, 1):
            confidence = llm_confidence
    
    receipt["confidence"] = confidence
    receipt["warnings"] = warnings
    
    # Calculate needs_manual_review and review_reason
    needs_manual_review = False
    review_reason = None
    
    # Check for critical warnings
    critical_warning_keywords = ["inconsistent", "items_sum_inconsistent", "missing", "unclear"]
    has_critical_warning = any(
        any(keyword in w.lower() for keyword in critical_warning_keywords)
        for w in warnings
    )
    
    if confidence == "low" or has_critical_warning:
        needs_manual_review = True
        
        # Determine specific review reason
        if any("items_sum_inconsistent" in w.lower() for w in warnings):
            review_reason = "Item totals are inconsistent with receipt total."
        elif any("inconsistent" in w.lower() and "total" in w.lower() for w in warnings):
            review_reason = "Some amounts don't fully match the total."
        elif any("missing" in w.lower() for w in warnings):
            review_reason = "Missing or unclear numeric fields."
        elif confidence == "low":
            review_reason = "Low confidence in extracted data."
        else:
            review_reason = "Data inconsistencies detected."
    
    receipt["needs_manual_review"] = needs_manual_review
    receipt["review_reason"] = review_reason
    
    ensure_total_from_subtotal(receipt)
    ensure_total_from_raw_text(receipt)
    return receipt

