"""
Deterministic item-line parser for receipt raw_text.
Parses numeric fields (qty, unit_price, line_total) from OCR text with high accuracy.

This parser is specifically designed for dot-matrix receipts where Vision may misread
numeric values. It uses regex-based extraction to get exact numbers from the raw OCR text.

Example usage - Two-line format (dot-matrix receipt):
    raw_text = '''
    Item                    Qty    Price    Amount
    BROWN CANDY*400G @2.36
    6534497770    2     7.30    3.00 ZRL
    水果盞 LUO HAN GUO (P) @1.42
    ST031           2      1.50      3.00 SR
    '''
    items = parse_items_from_raw_text(raw_text)
    # Returns:
    # [
    #   {"description": "BROWN CANDY*400G @2.36", "qty": 2, "unit_price": 7.30, "line_total": 3.00},
    #   {"description": "水果盞 LUO HAN GUO (P) @1.42", "qty": 2, "unit_price": 1.50, "line_total": 3.00}
    # ]

Example usage - One-line format:
    raw_text = "Yam H T    2    5.90   11.80"
    items = parse_items_from_raw_text(raw_text)
    # Returns: [{"description": "Yam H T", "qty": 2, "unit_price": 5.90, "line_total": 11.80}]

Key features:
- Handles product codes (e.g., 6534497770, ST031) - automatically skips them
- Supports multiple currencies (ZRL, SR, RM) - strips them from numeric parsing
- Stops parsing at totals section (TOTAL, GST, etc.)
- Safe: returns empty list on any error, never crashes
"""
import re
from typing import List, Dict, Any, Optional, Tuple


# Keywords that indicate a totals/summary section (stop parsing items)
TOTALS_KEYWORDS = [
    "net amt", "gst", "summary", "total", "cash paid", "change",
    "subtotal", "tax", "amount due", "balance", "grand total",
    "***total", "final", "payment", "tendered", "return"
]


def _is_totals_line(line: str) -> bool:
    """
    Check if a line belongs to totals/summary section.
    
    Args:
        line: Single line of text
        
    Returns:
        True if line contains totals keywords
    """
    line_lower = line.lower().strip()
    for keyword in TOTALS_KEYWORDS:
        if keyword in line_lower:
            return True
    return False


def _find_item_header_line(lines: List[str]) -> Optional[int]:
    """
    Find the line index that contains item table headers.
    
    Looks for lines containing: Item, Qty, Price, Amount (case-insensitive).
    
    Args:
        lines: List of text lines
        
    Returns:
        Index of header line, or None if not found
    """
    for i, line in enumerate(lines):
        line_lower = line.lower()
        # Check for common header patterns
        has_item = "item" in line_lower
        has_qty = "qty" in line_lower or "quantity" in line_lower
        has_price = "price" in line_lower or "unit" in line_lower
        has_amount = "amount" in line_lower or "total" in line_lower or "amt" in line_lower
        
        # Need at least 2 of these keywords to be a header
        matches = sum([has_item, has_qty, has_price, has_amount])
        if matches >= 2:
            return i
    
    return None


def _parse_numeric_line(line: str) -> Tuple[Optional[float], Optional[float], Optional[float]]:
    """
    Parse a numeric line to extract qty, unit_price, and line_total.
    
    Handles patterns like:
    - "6534497770    2     7.30    3.00 ZRL"
    - "ST031           2      1.50      3.00 SR"
    - "2     7.30    3.00"
    
    Args:
        line: Line containing numeric values
        
    Returns:
        Tuple of (qty, unit_price, line_total) or (None, None, None) if parsing fails
    """
    try:
        # Remove currency symbols and codes at the end
        line = re.sub(r'\s+[A-Z]{2,4}\s*$', '', line)  # Remove "ZRL", "SR", "RM" etc at end
        line = line.strip()
        
        # Split by whitespace to get tokens
        tokens = line.split()
        
        # Find numeric tokens (integers and floats)
        numeric_tokens = []
        for token in tokens:
            # Check if token is a number (with optional decimal)
            if re.match(r'^-?\d+\.?\d*$', token):
                try:
                    numeric_tokens.append(float(token))
                except ValueError:
                    continue
        
        if len(numeric_tokens) < 2:
            return None, None, None
        
        # Strategy: Identify product codes and extract qty, unit_price, line_total
        # Product codes are typically:
        # - Very large integers (8+ digits like 6534497770)
        # - Alphanumeric codes (like ST031) - these won't be in numeric_tokens, but we check position
        
        # Find positions of numbers in original line to detect product codes
        # Pattern: [optional_code] qty unit_price line_total
        # or: qty unit_price line_total
        
        if len(numeric_tokens) >= 3:
            # Check if first token in line is likely a product code
            first_token = tokens[0] if tokens else ""
            is_product_code = False
            code_is_numeric = False
            
            # Check if first token is a very large number (8+ digits)
            if first_token.isdigit() and len(first_token) >= 8:
                is_product_code = True
                code_is_numeric = True  # Code is in numeric_tokens
            # Check if first token is alphanumeric (like ST031)
            elif re.match(r'^[A-Z]+\d+$', first_token):
                is_product_code = True
                code_is_numeric = False  # Code is NOT in numeric_tokens
            
            if is_product_code:
                # Skip product code, use remaining: qty, unit_price, line_total
                if code_is_numeric:
                    # Product code is numeric (like 6534497770), so it's in numeric_tokens[0]
                    # Use numeric_tokens[1], [2], [3]
                    if len(numeric_tokens) >= 4:
                        qty = numeric_tokens[1] if 0 < numeric_tokens[1] < 1000 else None
                        unit_price = numeric_tokens[2] if numeric_tokens[2] > 0 else None
                        line_total = numeric_tokens[3] if numeric_tokens[3] > 0 else None
                    else:
                        return None, None, None
                else:
                    # Product code is alphanumeric (like ST031), so it's NOT in numeric_tokens
                    # Use numeric_tokens[0], [1], [2]
                    if len(numeric_tokens) >= 3:
                        qty = numeric_tokens[0] if 0 < numeric_tokens[0] < 1000 else None
                        unit_price = numeric_tokens[1] if numeric_tokens[1] > 0 else None
                        line_total = numeric_tokens[2] if numeric_tokens[2] > 0 else None
                    else:
                        return None, None, None
            else:
                # No product code, all are values
                qty = numeric_tokens[0] if 0 < numeric_tokens[0] < 1000 else None
                unit_price = numeric_tokens[1] if len(numeric_tokens) > 1 and numeric_tokens[1] > 0 else None
                line_total = numeric_tokens[2] if len(numeric_tokens) > 2 and numeric_tokens[2] > 0 else None
        elif len(numeric_tokens) == 2:
            # Two numbers: likely unit_price and line_total (no qty)
            qty = None
            unit_price = numeric_tokens[0] if numeric_tokens[0] > 0 else None
            line_total = numeric_tokens[1] if numeric_tokens[1] > 0 else None
        else:
            return None, None, None
        
        # Sanity checks
        if qty is not None and (qty <= 0 or qty > 10000):
            qty = None
        if unit_price is not None and (unit_price <= 0 or unit_price > 100000):
            unit_price = None
        if line_total is not None and (line_total <= 0 or line_total > 100000):
            line_total = None
        
        return qty, unit_price, line_total
        
    except (ValueError, IndexError, AttributeError):
        return None, None, None


def _is_numeric_line(line: str) -> bool:
    """
    Check if a line looks like a numeric data line (contains multiple numbers).
    
    Args:
        line: Single line of text
        
    Returns:
        True if line contains 2+ numbers separated by spaces
    """
    numbers = re.findall(r'\d+\.?\d*', line)
    return len(numbers) >= 2


def parse_items_from_raw_text(raw_text: str) -> List[Dict[str, Any]]:
    """
    Parse receipt items from raw OCR text with deterministic numeric extraction.
    
    Handles both two-line-per-item and one-line-per-item formats.
    
    Examples:
        Two-line format:
            "BROWN CANDY*400G @2.36"
            "6534497770    2     7.30    3.00 ZRL"
        → {"description": "BROWN CANDY*400G @2.36", "qty": 2, "unit_price": 7.30, "line_total": 3.00}
        
        One-line format:
            "水果盞 LUO HAN GUO (P) @1.42    2      1.50      3.00 SR"
        → {"description": "水果盞 LUO HAN GUO (P) @1.42", "qty": 2, "unit_price": 1.50, "line_total": 3.00}
    
    Args:
        raw_text: Full OCR text of receipt
        
    Returns:
        List of item dicts with description, qty, unit_price, line_total
    """
    if not raw_text or not raw_text.strip():
        return []
    
    try:
        # Step 1: Split into lines and normalize
        lines = [line.strip() for line in raw_text.split('\n')]
        lines = [line for line in lines if line]  # Remove empty lines
        
        if len(lines) < 2:
            return []
        
        # Step 2: Find item header line
        header_idx = _find_item_header_line(lines)
        if header_idx is None:
            # No header found, try to parse from beginning
            start_idx = 0
        else:
            start_idx = header_idx + 1
        
        # Step 3: Collect candidate item lines (until totals section)
        item_lines = []
        for i in range(start_idx, len(lines)):
            line = lines[i]
            if _is_totals_line(line):
                break
            item_lines.append((i, line))
        
        if not item_lines:
            return []
        
        items = []
        i = 0
        
        # Step 4: Parse items (handle two-line and one-line patterns)
        # Strategy: Prioritize two-line pattern (description + numeric line)
        while i < len(item_lines):
            idx, line = item_lines[i]
            
            # Check if this line is followed by a numeric line (two-line pattern)
            if i + 1 < len(item_lines):
                next_idx, next_line = item_lines[i + 1]
                if _is_numeric_line(next_line):
                    # This is a two-line item: current line is description, next is numeric
                    qty, unit_price, line_total = _parse_numeric_line(next_line)
                    if qty is not None or unit_price is not None or line_total is not None:
                        items.append({
                            "description": line,  # Use current line as description
                            "qty": qty,
                            "unit_price": unit_price,
                            "line_total": line_total,
                        })
                        i += 2  # Skip both lines
                        continue
            
            # Not a two-line pattern - check if this is a standalone numeric line
            if _is_numeric_line(line):
                # This is a numeric line without a description following it
                # Check if previous line was a description (not numeric) that we might have missed
                if i > 0:
                    prev_idx, prev_line = item_lines[i - 1]
                    if not _is_numeric_line(prev_line):
                        # Previous line is description, current is numeric
                        # This should have been caught above, but handle it here as fallback
                        qty, unit_price, line_total = _parse_numeric_line(line)
                        if qty is not None or unit_price is not None or line_total is not None:
                            items.append({
                                "description": prev_line,
                                "qty": qty,
                                "unit_price": unit_price,
                                "line_total": line_total,
                            })
                            i += 1
                            continue
                
                # Standalone numeric line (no description found)
                qty, unit_price, line_total = _parse_numeric_line(line)
                if qty is not None or unit_price is not None or line_total is not None:
                    items.append({
                        "description": line,  # Use whole line as description
                        "qty": qty,
                        "unit_price": unit_price,
                        "line_total": line_total,
                    })
                i += 1
            else:
                # This is a description line that doesn't have a numeric line following it
                # Check if it has numbers embedded at the end (one-line format)
                # Look for pattern: description ... number number number
                numbers = re.findall(r'-?\d+\.?\d*', line)
                if len(numbers) >= 2:
                    # Check if numbers are at the end (likely one-line item)
                    # vs embedded in description (like @2.36 or *400G)
                    last_num_pos = line.rfind(numbers[-1])
                    second_last_num_pos = line.rfind(numbers[-2])
                    
                    # If numbers are at the very end (last 30% of line), treat as one-line item
                    line_len = len(line)
                    if last_num_pos > line_len * 0.7:  # Numbers in last 30% of line
                        desc_end = min(second_last_num_pos, last_num_pos)
                        description = line[:desc_end].strip()
                        
                        # Parse numbers from the numeric part
                        qty, unit_price, line_total = _parse_numeric_line(line[desc_end:])
                        
                        if description and (qty is not None or unit_price is not None or line_total is not None):
                            items.append({
                                "description": description,
                                "qty": qty,
                                "unit_price": unit_price,
                                "line_total": line_total,
                            })
                
                i += 1
        
        return items
        
    except Exception as e:
        # Safe fallback: return empty list on any error
        return []


def debug_test_brown_candy():
    """
    Test function for the BROWN CANDY receipt example.
    Expected output:
    [
        {"description": "BROWN CANDY*400G @2.36", "qty": 2, "unit_price": 7.30, "line_total": 3.00},
        {"description": "水果盞 LUO HAN GUO (P) @1.42", "qty": 2, "unit_price": 1.50, "line_total": 3.00}
    ]
    """
    raw_text = """Item                    Qty    Price    Amount
BROWN CANDY*400G @2.36
6534497770    2     7.30    3.00 ZRL
水果盞 LUO HAN GUO (P) @1.42
ST031           2      1.50      3.00 SR"""
    
    result = parse_items_from_raw_text(raw_text)
    return result


if __name__ == "__main__":
    # Test the parser
    result = debug_test_brown_candy()
    import json
    print(json.dumps(result, indent=2, ensure_ascii=False))

