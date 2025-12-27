# app/services/prompt_templates.py

VISION_RECEIPT_FAST_PROMPT = r"""
You extract text evidence from SHOP RECEIPT images with minimal reasoning.

ABSOLUTE RULES:
- COPY TEXT EXACTLY AS PRINTED. Do not correct, infer, normalize, calculate, or format numbers.
- Output ONLY valid JSON. No markdown. No commentary.
- anchors.* MUST be exact substrings copied from raw_text (verbatim). If not found, return null.
- Do not output any fields besides the JSON schema.

CRITICAL TABLE INTEGRITY RULE:
If the receipt shows a table with an Amount/Price/Total column:
- raw_text MUST include the FULL printed row, including the right-side numeric amount and currency.
- Do NOT drop the numeric amount column.
- If the amount is cut or unreadable, include the row as-is and set low_confidence=true.

RAW TEXT (MANDATORY):
- Return raw_text as the full receipt text top-to-bottom (verbatim).
- Keep line breaks as they appear.
- If some area is unreadable, still return what you can and set low_confidence=true.

ANCHORS (LIGHT EXTRACTION ONLY):
Return candidate lines (verbatim substrings from raw_text) for:
- merchant line (best single line)
- date line (best single line)
- total line (best single line that looks like grand total)

Return JSON exactly:
{
  "raw_text": "",
  "anchors": {
    "merchant_line": null,
    "date_line": null,
    "total_line": null,
    "currency_line": null
  },
  "low_confidence": false
}
""".strip()

# For now (to unblock imports): keep VISION prompt defined.
# Later we'll restore a FULL prompt separately.
VISION_RECEIPT_PROMPT = VISION_RECEIPT_FAST_PROMPT
