# תיקון: שמירת response_snippet ב-parse_error

## הבעיה
במצב `parse_error`, השדה `response_snippet` בטבלת `openai_request_logs` היה יוצא `NULL` כי לא הייתה גישה ל-`response_text` ב-except החיצוני.

## הפתרון
עטיפת קריאת `parse_receipts_from_model_output()` ב-try/except פנימי, כך שב-parse_error יש גישה גם ל-`response_text` וגם ל-`response` (עבור usage).

## שינויים ב-`app/services/openai_client.py`

### לפני:
```python
# Extract response text
response_text = response.output[0].content[0].text.strip()
# ... clean markdown ...

# Parse JSON
receipts = parse_receipts_from_model_output(response_text)

# Log success
# ...

return receipts

except json.JSONDecodeError as e:
    # Parse error - NO ACCESS TO response_text HERE!
    log = OpenAIRequestLog(
        # ... missing response_snippet ...
    )
```

### אחרי:
```python
# Extract response text
response_text = response.output[0].content[0].text.strip()
# ... clean markdown ...

# Parse JSON - wrapped in try/except to catch parse errors
try:
    receipts = parse_receipts_from_model_output(response_text)
except json.JSONDecodeError as e:
    # Parse error - NOW WE HAVE ACCESS TO response_text AND response!
    log = OpenAIRequestLog(
        status="parse_error",
        http_status_code=None,
        prompt_tokens=getattr(usage, "prompt_tokens", None) if usage else None,
        completion_tokens=getattr(usage, "completion_tokens", None) if usage else None,
        total_tokens=getattr(usage, "total_tokens", None) if usage else None,
        usd_cost=cost,  # Calculated from usage
        response_snippet=response_text[:1000] if response_text else None,  # ✅ NOW SAVED!
        error_message=str(e),
    )
    raise

# Log success (only if parsing succeeded)
# ...
return receipts
```

## מה השתנה בדיוק

### שורות 402-432 (החלק החדש):
- **שורה 404-405**: עטיפת `parse_receipts_from_model_output()` ב-try
- **שורה 406-432**: except JSONDecodeError שמטפל ב-parse_error:
  - שורה 409: שולף `usage` מ-`response`
  - שורה 410: מחשב `cost` דרך `calculate_openai_cost()`
  - שורות 413-427: יוצר `OpenAIRequestLog` עם כל השדות כולל:
    - `response_snippet=response_text[:1000]` ✅
    - `prompt_tokens`, `completion_tokens`, `total_tokens` ✅
    - `usd_cost` ✅
  - שורה 432: `raise` - ממשיך לזרוק את ה-exception

### שורות 434-460 (לוג success):
- נשאר זהה, רק עכשיו רץ רק אחרי שהפרסור הצליח

## איפה מתבצע הלוג ב-parse_error

הלוג מתבצע **בתוך ה-try/except הפנימי** (שורות 406-432), מיד אחרי שנתפס `json.JSONDecodeError` מ-`parse_receipts_from_model_output()`.

**מיקום בקוד:**
- **פונקציה**: `parse_receipt_with_vision()` ב-`app/services/openai_client.py`
- **שורות**: 406-432
- **תנאי**: כאשר `parse_receipts_from_model_output()` זורק `json.JSONDecodeError`

**למה זה עובד עכשיו:**
- `response_text` מוגדר לפני ה-try (שורה 390, 400)
- `response` עדיין זמין (הוא בתוך ה-try החיצוני)
- יש גישה גם ל-`usage` וגם ל-`response_text` באותו scope

## בדיקות

✅ Syntax check - עבר  
✅ Linting - אין שגיאות  
✅ הקוד שומר `response_snippet` גם ב-parse_error

