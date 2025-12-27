"""
Backend-only post-processing for FAST mode receipts.
Converts raw_text + anchors into structured ReceiptOut without LLM calls.

IMPORTANT:
- FAST raw_text may miss right-side Amount column despite prompt rules.
- Therefore: if line_total is missing -> compute from qty * unit_price.
- OCR junk like "[T", "A]" or single-letter lines must be cleaned.
"""

import re
import time
import logging
from typing import Optional, List, Dict, Any, Tuple
from datetime import datetime

from app.schemas.receipt import ReceiptOut, ReceiptItem, ReceiptAnchors

logger = logging.getLogger(__name__)


# =========================
# Public entry point
# =========================

def build_receipt_from_fast(raw_text: str, anchors: Dict[str, Optional[str]]) -> ReceiptOut:
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A START: Entry, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A START: Entry, timestamp={time.time()}")
    
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _normalize_lines, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _normalize_lines, timestamp={time.time()}")
    lines = _normalize_lines(raw_text)
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _normalize_lines returned (len={len(lines)}), timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _normalize_lines returned (len={len(lines)}), timestamp={time.time()}")

    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _extract_merchant_name, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _extract_merchant_name, timestamp={time.time()}")
    merchant_name = _extract_merchant_name(anchors or {}, lines)
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _extract_merchant_name returned, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _extract_merchant_name returned, timestamp={time.time()}")
    
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _extract_purchase_date, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _extract_purchase_date, timestamp={time.time()}")
    purchase_date, date_raw, parsed_date = _extract_purchase_date(anchors or {}, lines)
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _extract_purchase_date returned, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _extract_purchase_date returned, timestamp={time.time()}")
    
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _extract_currency, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _extract_currency, timestamp={time.time()}")
    currency = _extract_currency(raw_text or "", anchors or {}, lines)
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _extract_currency returned, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _extract_currency returned, timestamp={time.time()}")

    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _parse_items, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _parse_items, timestamp={time.time()}")
    items = _parse_items(lines)
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _parse_items returned (len={len(items)}), timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _parse_items returned (len={len(items)}), timestamp={time.time()}")
    
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _parse_totals, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _parse_totals, timestamp={time.time()}")
    totals = _parse_totals(lines)
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _parse_totals returned, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _parse_totals returned, timestamp={time.time()}")

    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _extract_grand_total, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: About to call _extract_grand_total, timestamp={time.time()}")
    total_amount = _extract_grand_total(anchors or {}, lines)
    if total_amount is None:
        total_amount = totals.get("grand_total")
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _extract_grand_total done, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP A MID: _extract_grand_total done, timestamp={time.time()}")

    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP B START: About to create ReceiptAnchors, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP B START: About to create ReceiptAnchors, timestamp={time.time()}")
    anchors_obj = ReceiptAnchors(**anchors) if anchors else None
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP B MID: ReceiptAnchors created, about to create ReceiptOut, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP B MID: ReceiptAnchors created, about to create ReceiptOut, timestamp={time.time()}")

    receipt = ReceiptOut(
        merchant_name=merchant_name,
        purchase_date=purchase_date,
        date_raw=date_raw,
        parsed_date=parsed_date,
        total_amount=total_amount,
        currency=currency,
        items=items,
        raw_text=raw_text,
        anchors=anchors_obj,
        mode="fast",
        warnings=[],
        low_confidence=False,
    )
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP B END: ReceiptOut created, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP B END: ReceiptOut created, timestamp={time.time()}")

    # Preserve raw total lines if schema supports it
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP C START: About to set raw_subtotal_text, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP C START: About to set raw_subtotal_text, timestamp={time.time()}")
    if totals.get("subtotal_text") and hasattr(receipt, "raw_subtotal_text"):
        receipt.raw_subtotal_text = totals["subtotal_text"]
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP C MID: raw_subtotal_text set, about to set raw_tax_text, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP C MID: raw_subtotal_text set, about to set raw_tax_text, timestamp={time.time()}")
    if totals.get("tax_text") and hasattr(receipt, "raw_tax_text"):
        receipt.raw_tax_text = totals["tax_text"]
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP C END: raw_tax_text set, about to return, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP C END: raw_tax_text set, about to return, timestamp={time.time()}")

    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP D START: About to return receipt, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] STEP D START: About to return receipt, timestamp={time.time()}")
    return receipt


# =========================
# Normalization
# =========================

def _normalize_lines(raw_text: str) -> List[str]:
    out: List[str] = []
    for ln in (raw_text or "").splitlines():
        ln = ln.replace("\t", " ")
        ln = re.sub(r"\s+", " ", ln).strip()
        if not ln:
            continue
        # drop OCR junk like single "M"
        if len(ln) == 1 and ln.isalpha():
            continue
        out.append(ln)
    return out


# =========================
# Merchant
# =========================

def _extract_merchant_name(anchors: Dict[str, Optional[str]], lines: List[str]) -> Optional[str]:
    ml = anchors.get("merchant_line")
    if ml:
        ml = ml.strip()
        if ml:
            return ml

    for ln in lines:
        if len(ln) > 2:
            return ln
    return None


# =========================
# Date
# =========================

def _extract_purchase_date(
    anchors: Dict[str, Optional[str]],
    lines: List[str]
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    date_line = anchors.get("date_line")

    if not date_line:
        for ln in lines:
            if re.search(r"\b\d{1,2}/\d{1,2}/\d{4}\b", ln):
                date_line = ln
                break

    if not date_line:
        return None, None, None

    date_raw = date_line.strip()
    parsed_date = _parse_date_string(date_raw)
    purchase_date = parsed_date if parsed_date else date_raw

    return purchase_date, date_raw, parsed_date


def _parse_date_string(date_str: str) -> Optional[str]:
    if not date_str:
        return None

    p1 = r'(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2}):(\d{2})\s*(AM|PM)?'
    m = re.search(p1, date_str, re.IGNORECASE)
    if m:
        d, mo, y = int(m[1]), int(m[2]), int(m[3])
        h, mi, s = int(m[4]), int(m[5]), int(m[6])
        ap = m[7]
        if ap and ap.upper() == "PM" and h != 12:
            h += 12
        if ap and ap.upper() == "AM" and h == 12:
            h = 0
        try:
            return datetime(y, mo, d, h, mi, s).isoformat()
        except ValueError:
            pass

    p2 = r'(\d{1,2})/(\d{1,2})/(\d{4})\s+(\d{1,2}):(\d{2})'
    m = re.search(p2, date_str)
    if m:
        try:
            return datetime(int(m[3]), int(m[2]), int(m[1]), int(m[4]), int(m[5])).isoformat()
        except ValueError:
            pass

    p3 = r'(\d{1,2})/(\d{1,2})/(\d{4})'
    m = re.search(p3, date_str)
    if m:
        try:
            return datetime(int(m[3]), int(m[2]), int(m[1])).isoformat()
        except ValueError:
            pass

    return None


# =========================
# Currency
# =========================

def _extract_currency(raw_text: str, anchors: Dict[str, Optional[str]], lines: List[str]) -> Optional[str]:
    for key in ("currency_line", "total_line"):
        if anchors.get(key):
            c = _detect_currency_in_line(anchors[key])
            if c:
                return c

    for ln in lines:
        c = _detect_currency_in_line(ln)
        if c:
            return c

    patterns = [
        (r'\bSR\b', 'SR'),
        (r'\bRM\b', 'RM'),
        (r'\bMYR\b', 'MYR'),
        (r'\bSGD\b', 'SGD'),
        (r'\$\s*\d', 'USD'),
        (r'€\s*\d', 'EUR'),
        (r'£\s*\d', 'GBP'),
    ]
    for pat, cur in patterns:
        if re.search(pat, raw_text, re.IGNORECASE):
            return cur

    return None


def _detect_currency_in_line(line: str) -> Optional[str]:
    u = line.upper()
    if " SR" in u or u.endswith(" SR"):
        return "SR"
    if " RM" in u or u.endswith(" RM"):
        return "RM"
    if "$" in line:
        return "USD"
    if "€" in line:
        return "EUR"
    if "£" in line:
        return "GBP"
    return None


# =========================
# Items
# =========================

def _parse_items(lines: List[str]) -> List[ReceiptItem]:
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I START: Entry, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I START: Entry, timestamp={time.time()}")
    items: List[ReceiptItem] = []

    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I MID: About to call _find_items_header, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I MID: About to call _find_items_header, timestamp={time.time()}")
    start = _find_items_header(lines)
    if start is None:
        print(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I END: No header found, returning empty, timestamp={time.time()}", flush=True)
        logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I END: No header found, returning empty, timestamp={time.time()}")
        return items

    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I MID: Header found at {start}, about to call _find_items_end, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I MID: Header found at {start}, about to call _find_items_end, timestamp={time.time()}")
    end = _find_items_end(lines, start)
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I MID: End found at {end}, about to enter loop, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I MID: End found at {end}, about to enter loop, timestamp={time.time()}")

    i = start + 1
    loop_count = 0
    while i < end:
        loop_count += 1
        if loop_count % 10 == 0:
            print(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I LOOP: Iteration {loop_count}, i={i}, end={end}, timestamp={time.time()}", flush=True)
            logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I LOOP: Iteration {loop_count}, i={i}, end={end}, timestamp={time.time()}")
        ln = lines[i]

        if _is_totals_line(ln):
            i += 1
            continue

        if re.match(r"^\d+\s+", ln):
            item, next_i = _parse_item_line(ln, i)
            if item:
                items.append(item)
            i = next_i
            continue

        # wrapped continuation
        if items:
            items[-1].description = _clean_description(items[-1].description + " " + ln)

        i += 1

    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I END: Loop finished, items count={len(items)}, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_items] STEP I END: Loop finished, items count={len(items)}, timestamp={time.time()}")
    return items


def _parse_item_line(line: str, current_index: int) -> Tuple[Optional[ReceiptItem], int]:
    original = line

    m = re.match(r"^(\d+)\s+(.*)$", line)
    if not m:
        return None, current_index + 1

    qty = int(m[1])
    rest = m[2]

    unit_price = None
    m_up = re.search(r"@\s*(\d+\.?\d*)", rest)
    if m_up:
        try:
            unit_price = float(m_up[1])
        except ValueError:
            pass

    nums = re.findall(r"\d+\.?\d*", rest)
    line_total = None
    if nums:
        try:
            line_total = float(nums[-1])
        except ValueError:
            pass

    # 🔴 CRITICAL FAST FALLBACK
    if unit_price is None and nums:
        try:
            unit_price = float(nums[-1])
        except ValueError:
            pass

    if line_total is None and unit_price is not None:
        line_total = round(qty * unit_price, 2)

    desc = rest
    desc = re.sub(r"@\s*\d+\.?\d*", "", desc)
    desc = re.sub(r"\d+\.?\d*\s*(SR|RM|USD|EUR|GBP)?$", "", desc, flags=re.IGNORECASE)
    desc = _clean_description(desc)

    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_item_line] STEP J START: About to create ReceiptItem, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_item_line] STEP J START: About to create ReceiptItem, timestamp={time.time()}")
    item = ReceiptItem(
        description=desc,
        qty=qty,
        unit_price=unit_price,
        line_total=line_total,
        original_line=original,
        low_confidence=None,
    )
    print(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_item_line] STEP J END: ReceiptItem created, timestamp={time.time()}", flush=True)
    logger.info(f"[TEMP DEBUG] [FAST_POSTPROCESS] [_parse_item_line] STEP J END: ReceiptItem created, timestamp={time.time()}")

    return item, current_index + 1


def _clean_description(s: str) -> str:
    s = s.replace("[T", "").replace("[", "").replace("]", "")
    return re.sub(r"\s+", " ", s).strip()


def _find_items_header(lines: List[str]) -> Optional[int]:
    for i, ln in enumerate(lines):
        low = ln.lower()
        if "qty" in low and "description" in low:
            return i
    return None


def _find_items_end(lines: List[str], start: int) -> int:
    for i in range(start + 1, len(lines)):
        if _is_totals_line(lines[i]):
            return i
    return len(lines)


def _is_totals_line(line: str) -> bool:
    low = line.lower()
    keys = ["total", "discount", "service", "gst", "tax", "net total", "grand total", "summary"]
    return any(k in low for k in keys)


# =========================
# Totals
# =========================

def _parse_totals(lines: List[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}

    patterns = {
        "subtotal": r"^(total\s*:|subtotal)",
        "service_charge": r"^(service\s+chg|svc\s+chg|service\s+charge)",
        "tax": r"^(gst|tax|vat)",
        "grand_total": r"^(grand\s+total|net\s+total)",
    }

    for ln in lines:
        l = ln.lower()
        for key, pat in patterns.items():
            if re.search(pat, l):
                nums = re.findall(r"\d+\.?\d*", ln)
                if nums:
                    out[key] = float(nums[-1])
                    out[f"{key}_text"] = ln
                break

    return out


def _extract_grand_total(anchors: Dict[str, Optional[str]], lines: List[str]) -> Optional[float]:
    tl = anchors.get("total_line")
    if tl:
        nums = re.findall(r"\d+\.?\d*", tl)
        if nums:
            try:
                return float(nums[-1])
            except ValueError:
                pass

    for ln in lines:
        if "grand total" in ln.lower() or "net total" in ln.lower():
            nums = re.findall(r"\d+\.?\d*", ln)
            if nums:
                return float(nums[-1])
    return None
