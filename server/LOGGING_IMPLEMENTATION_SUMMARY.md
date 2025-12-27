# סיכום יישום מערכת הלוגים - Receipt Parser Engine

## ✅ מה בוצע

### שלב 1 - מודלים חדשים ✅
1. **נוצר `app/models/logs.py`** עם שני מודלים:
   - `ErrorLog` - לוג שגיאות עם: user_id, user_phone, filename, error_type, error_message, stack_trace, extra_context
   - `OpenAIRequestLog` - לוג קריאות OpenAI עם: user_id, user_phone, filename, model, endpoint, status, tokens, cost, response_snippet, error_message

2. **עודכן `app/models/__init__.py`** - כולל את המודלים החדשים

3. **עודכן `app/main.py`** - ייבוא המודלים כדי ש-Base.metadata יכלול אותם

### שלב 2 - הגדרות מחיר ✅
1. **עודכן `app/core/config.py`** - הוספו:
   - `OPENAI_VISION_INPUT_PRICE_PER_1K: float = 0.0`
   - `OPENAI_VISION_OUTPUT_PRICE_PER_1K: float = 0.0`

2. **נוצרה פונקציה `calculate_openai_cost()`** ב-`app/services/openai_client.py`:
   - מחשבת עלות לפי prompt_tokens/completion_tokens או input_tokens/output_tokens
   - מחזירה עלות ב-USD

### שלב 3 - לוג לכל קריאה ל-OpenAI ✅
1. **עודכן `parse_receipt_with_vision()`** ב-`app/services/openai_client.py`:
   - חתימה חדשה: `(image_bytes, settings, db, user=None, filename=None)`
   - עטוף ב-try/except עם לוגים לכל מקרה:
     - **success**: שומר OpenAIRequestLog עם usage, cost, response_snippet
     - **parse_error** (JSONDecodeError): שומר OpenAIRequestLog עם status="parse_error"
     - **http_error** (Exception אחר): שומר OpenAIRequestLog עם status="http_error"
   - כל לוג כולל: user_id, user_phone, filename, model, endpoint, status, tokens, cost

2. **עודכן `app/api/routes_receipts.py`**:
   - עדכון הקריאה ל-`parse_receipt_with_vision()` עם פרמטרים: `db=db, user=user, filename=filename`

### שלב 4 - שירות לוג שגיאות ✅
1. **נוצר `app/services/logging_service.py`**:
   - פונקציה `log_error(db, user, filename, error)`:
     - שומרת ErrorLog עם כל הפרטים
     - לא מפילה את המערכת אם הלוג נכשל

2. **עודכן `app/api/routes_receipts.py`**:
   - ייבוא `logging_service`
   - קריאה ל-`logging_service.log_error()` בתוך ה-except של כל קובץ
   - הודעת שגיאה ללקוח: "Failed to process this receipt. The error was logged."

## 📋 מבנה הטבלאות

### error_logs
- `id` (PK)
- `created_at` (indexed)
- `user_id` (FK to users, nullable)
- `user_phone` (String(50), nullable)
- `filename` (String(255), nullable)
- `error_type` (String(100), NOT NULL)
- `error_message` (Text, NOT NULL)
- `stack_trace` (Text, nullable)
- `extra_context` (Text, nullable)

### openai_request_logs
- `id` (PK)
- `created_at` (indexed)
- `user_id` (FK to users, nullable)
- `user_phone` (String(50), nullable)
- `filename` (String(255), nullable)
- `model` (String(100), nullable)
- `endpoint` (String(50), nullable)
- `status` (String(50), nullable) - "success" / "http_error" / "parse_error"
- `http_status_code` (Integer, nullable)
- `prompt_tokens` (Integer, nullable)
- `completion_tokens` (Integer, nullable)
- `total_tokens` (Integer, nullable)
- `usd_cost` (Numeric(10, 6), nullable)
- `response_snippet` (Text, nullable) - 1000 תווים ראשונים
- `error_message` (Text, nullable)

## 🔍 מה נרשם

### ErrorLog נרשם כאשר:
- יש שגיאה בעיבוד קובץ ב-`parse_receipts()` endpoint
- כל exception שנתפס ב-try/except של כל קובץ

### OpenAIRequestLog נרשם כאשר:
- **success**: קריאה מוצלחת ל-OpenAI - כולל usage, cost, response snippet
- **parse_error**: שגיאת JSON parsing אחרי קריאה מוצלחת ל-API
- **http_error**: שגיאת HTTP או API error אחרת

## ⚙️ הגדרות סביבה (אופציונלי)

אם רוצים לחשב עלויות בפועל, יש להוסיף ל-`.env`:
```
OPENAI_VISION_INPUT_PRICE_PER_1K=0.15
OPENAI_VISION_OUTPUT_PRICE_PER_1K=0.60
```

(ערכים לדוגמה ל-gpt-4o-mini - יש לבדוק את המחירים העדכניים ב-OpenAI)

## ✅ בדיקות שבוצעו

1. ✅ Syntax check - כל הקבצים עברו
2. ✅ Linting - אין שגיאות
3. ✅ Imports - כל ה-imports תקינים
4. ✅ Models registration - המודלים נרשמו ב-Base.metadata

## 🚀 הפעלה

השרת יוצר את הטבלאות אוטומטית ב-startup דרך `Base.metadata.create_all()`.

לבדיקה:
1. הרץ את השרת: `python run_server.py`
2. העלה קבלה דרך `/api/receipts/parse`
3. בדוק ב-SQLite:
   - `error_logs` - אם יש שגיאות
   - `openai_request_logs` - כל קריאה ל-OpenAI

## 📝 הערות

- כל הלוגים לא מפילים את המערכת - אם שמירת לוג נכשלת, זה רק מדפיס warning
- `user_phone` נלקח מ-`user.external_id` (שזה הטלפון ב-User model)
- `response_snippet` מוגבל ל-1000 תווים ראשונים
- עלויות מחושבות רק אם יש usage object מהתגובה

