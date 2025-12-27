# דוח מצב פרויקט - Receipt Parser Engine

**תאריך:** 2025  
**גרסה:** 2.0.0  
**סטטוס:** פעיל - POC Production Ready

---

## 📋 סיכום כללי

**Receipt Parser Engine** הוא שירות FastAPI שמנתח תמונות קבלות באמצעות OpenAI Vision API, ממיר אותן ל-JSON מובנה, ושומר אותן ב-SQLite. המערכת כוללת מערכת לוגים מפורטת, ניהול משתמשים, ומעקב עלויות.

---

## 🛠️ טכנולוגיות בשימוש

### Backend Framework
- **FastAPI** (>=0.104.0) - Web framework מודרני ו-ASGI
- **Uvicorn** (>=0.24.0) - ASGI server להרצת FastAPI

### בסיס נתונים
- **SQLite** - בסיס נתונים קובץ מקומי
- **SQLAlchemy** (>=2.0.0) - ORM לניהול מודלים ו-queries
- **Connection String:** `sqlite:///./receipts_poc.db`

### AI/ML Services
- **OpenAI API** (>=1.12.0) - הספרייה הרשמית החדשה
- **מודל:** `gpt-4o-mini` (Vision API)
- **API Endpoint:** `client.responses.create()` (Responses API החדש)
- **Max Output Tokens:** 1500 (ניתן להגדרה)

### Validation & Configuration
- **Pydantic** (>=2.5.0) - Validation של schemas ו-API responses
- **Pydantic Settings** (>=2.0.0) - ניהול הגדרות מ-environment variables
- **python-dotenv** (>=1.0.0) - טעינת `.env` files

### תכונות נוספות
- **Pillow** (>=10.0.0) - עיבוד תמונות (כרגע לא בשימוש פעיל)
- **Jinja2** (>=3.1.2) - Templates ל-HTML pages
- **CORS Middleware** - תמיכה ב-frontend development

---

## 🏗️ מבנה הפרויקט

```
app/
├── main.py                 # נקודת כניסה FastAPI
├── api/
│   └── routes_receipts.py  # API endpoints לקבלות
├── core/
│   ├── config.py          # הגדרות Pydantic
│   └── security.py        # זיהוי משתמש לפי טלפון
├── db/
│   └── session.py         # SQLAlchemy session management
├── models/
│   ├── receipt.py         # מודל Receipt (SQLAlchemy)
│   ├── user.py            # מודל User (SQLAlchemy)
│   └── logs.py            # מודלי לוגים (ErrorLog, OpenAIRequestLog)
├── schemas/
│   └── receipt.py         # Pydantic schemas ל-API responses
└── services/
    ├── openai_client.py   # לקוח OpenAI Vision API
    ├── usage_service.py   # מעקב שימוש ומגבלות
    └── logging_service.py # שירות לוג שגיאות
```

---

## 🔄 Workflow מרכזי - עיבוד קבלה

### Endpoint ראשי
**`POST /api/receipts/parse`** - מנתח תמונות קבלות

### Flow צעד-אחר-צעד

```
1. לקוח מעלה תמונה(ות)
   ↓
2. זיהוי משתמש
   - Dependency: get_or_create_user_by_phone()
   - קורא header: X-User-Phone
   - יוצר/מחזיר User מ-SQLite
   ↓
3. בדיקת duplicates (Cache)
   - מחשב SHA256 hash של התמונה
   - בודק אם יש Receipt קיים עם אותו hash למשתמש
   - אם כן → מחזיר מהמטמון (ללא קריאה ל-OpenAI)
   ↓
4. בדיקת מגבלות שימוש
   - can_process_new_receipt() - בודק מגבלת 10 קבלות חינם
   - כרגע המגבלה מוערת (תמיד מחזיר True)
   ↓
5. שליחה ל-OpenAI Vision API
   - parse_receipt_with_vision()
   - שולח תמונה ישירות ל-OpenAI Vision
   - מקבל JSON array של receipts
   ↓
6. פרסור JSON
   - parse_receipts_from_model_output()
   - מנקה markdown fences (```json ... ```)
   - מנסה לפרסר: whole string → array → object
   - מטפל ב-extra text לפני/אחרי JSON
   ↓
7. שמירה ב-DB
   - יוצר Receipt object (SQLAlchemy)
   - שומר ב-SQLite
   - מעדכן user.free_receipts_used
   ↓
8. לוגים
   - OpenAIRequestLog: כל קריאה ל-OpenAI (success/parse_error/http_error)
   - ErrorLog: כל שגיאה משמעותית
   - כולל: usage, cost, response_snippet, error_message
   ↓
9. החזרת תשובה
   - ParseReceiptsResponse עם:
     - receipts: רשימת ReceiptOut objects
     - errors: רשימת שגיאות (אם יש)
```

---

## 📊 מודלי בסיס נתונים

### 1. `users` - משתמשים
- `id` (PK)
- `external_id` - מספר טלפון (unique)
- `plan` - תוכנית (default: "free")
- `free_receipts_used` - מספר קבלות שנוצלו
- `created_at` - תאריך יצירה

### 2. `receipts` - קבלות
- `id` (PK)
- `user_id` (FK → users)
- `image_hash` - SHA256 hash של התמונה (לבדיקת duplicates)
- `merchant_name` - שם העסק
- `purchase_date` - תאריך רכישה (ISO string)
- `total_amount` - סכום כולל
- `currency` - מטבע
- `category` - קטגוריה (restaurant/grocery וכו')
- `raw_json` - JSON המלא מ-OpenAI
- `created_at` - תאריך יצירה

### 3. `error_logs` - לוג שגיאות
- `id` (PK)
- `user_id`, `user_phone`, `filename`
- `error_type` - סוג השגיאה
- `error_message` - הודעת שגיאה
- `stack_trace` - stack trace מלא
- `created_at` - תאריך

### 4. `openai_request_logs` - לוג קריאות OpenAI
- `id` (PK)
- `user_id`, `user_phone`, `filename`
- `model` - מודל OpenAI
- `endpoint` - endpoint (responses)
- `status` - success / parse_error / http_error
- `http_status_code` - קוד סטטוס HTTP
- `prompt_tokens`, `completion_tokens`, `total_tokens`
- `usd_cost` - עלות משוערת בדולרים
- `response_snippet` - 1000 תווים ראשונים מהתגובה
- `error_message` - הודעת שגיאה (אם יש)
- `created_at` - תאריך

---

## 🎯 תכונות עיקריות

### 1. ניתוח קבלות
- ✅ תמיכה בתמונות מרובות קבלות באותה תמונה
- ✅ ניקוי אוטומטי של markdown wrappers
- ✅ פרסור JSON גמיש (array או object)
- ✅ טיפול ב-extra text לפני/אחרי JSON

### 2. ניהול משתמשים
- ✅ זיהוי לפי מספר טלפון (header `X-User-Phone`)
- ✅ יצירה אוטומטית של משתמשים חדשים
- ✅ מעקב שימוש (free_receipts_used)

### 3. Cache & Duplicates
- ✅ בדיקת duplicates לפי SHA256 hash
- ✅ החזרת קבלות קיימות מהמטמון (ללא קריאה ל-OpenAI)
- ✅ חיסכון בעלויות

### 4. מערכת לוגים מפורטת
- ✅ לוג כל קריאה ל-OpenAI (success/error)
- ✅ מעקב עלויות (USD cost)
- ✅ מעקב usage (tokens)
- ✅ לוג שגיאות עם stack trace
- ✅ response snippets לדיבוג

### 5. Error Handling
- ✅ הפרדה בין parse_error ו-http_error
- ✅ אין duplicate logs (כל קריאה נרשמת פעם אחת)
- ✅ לוגים לא מפילים את המערכת

---

## 🔧 הגדרות (Config)

### OpenAI
- `OPENAI_API_KEY` - מפתח API (חובה)
- `OPENAI_VISION_MODEL` - מודל (default: "gpt-4o-mini")
- `OPENAI_VISION_MAX_OUTPUT_TOKENS` - מקסימום tokens (default: 1500)
- `OPENAI_VISION_INPUT_PRICE_PER_1K` - מחיר input (default: 0.00015)
- `OPENAI_VISION_OUTPUT_PRICE_PER_1K` - מחיר output (default: 0.0006)

### Database
- `DATABASE_URL` - connection string (default: "sqlite:///./receipts_poc.db")

### Usage Limits
- `FREE_RECEIPT_LIFETIME_LIMIT` - מגבלת קבלות חינם (default: 10)

---

## 📡 API Endpoints

### 1. `POST /api/receipts/parse`
**תפקיד:** ניתוח תמונות קבלות

**Input:**
- `files: List[UploadFile]` - רשימת תמונות
- Header: `X-User-Phone` - מספר טלפון

**Output:**
```json
{
  "receipts": [
    {
      "id": 1,
      "merchant_name": "Restaurant Name",
      "purchase_date": "2025-01-15T12:30:00",
      "total_amount": 45.50,
      "currency": "USD",
      "category": "restaurant",
      "items": [...],
      "created_at": "2025-01-15T12:30:00",
      "source": "openai" | "cache"
    }
  ],
  "errors": [
    {
      "filename": "receipt.jpg",
      "error_message": "Error message"
    }
  ]
}
```

### 2. `GET /api/receipts`
**תפקיד:** קבלת רשימת קבלות אחרונות

**Query Params:**
- `limit` (default: 50) - מספר קבלות להחזיר

**Output:** רשימת `ReceiptOut` objects

### 3. `GET /api/usage`
**תפקיד:** מידע על שימוש

**Output:**
```json
{
  "plan": "free",
  "free_receipts_used": 5,
  "free_limit": 10,
  "remaining_free": 5
}
```

### 4. `GET /health`
**תפקיד:** Health check

**Output:**
```json
{
  "status": "ok",
  "version": "2.0.0",
  "free_limit": 10,
  "llm_provider": "openai_vision",
  "model": "gpt-4o-mini"
}
```

---

## 🔍 מה הקוד מטפל

### 1. עיבוד תמונות קבלות
- קבלת תמונות מ-multipart form data
- המרה ל-base64 לשליחה ל-OpenAI
- ניתוח ישיר דרך Vision API (ללא OCR מקומי)

### 2. פרסור JSON
- ניקוי markdown fences (```json ... ```)
- חילוץ JSON מתוך טקסט מעורב
- תמיכה ב-arrays ו-objects
- טיפול ב-JSONDecodeError

### 3. ניהול נתונים
- שמירת קבלות ב-SQLite
- שמירת לוגים (errors + OpenAI requests)
- מעקב שימוש משתמשים
- בדיקת duplicates

### 4. ניהול שגיאות
- לוג כל שגיאה ל-`error_logs`
- לוג כל קריאת OpenAI ל-`openai_request_logs`
- הפרדה בין parse errors ו-HTTP errors
- המשך עיבוד גם אם יש שגיאות

### 5. חישוב עלויות
- מעקב tokens (prompt + completion)
- חישוב עלות ב-USD לפי הגדרות
- שמירה ב-`openai_request_logs`

---

## 🚀 Pipeline פעיל

**רק pipeline אחד פעיל:**

```
תמונה → OpenAI Vision API → JSON → DB → Response
```

**אין:**
- ❌ OCR מקומי (PaddleOCR, Tesseract)
- ❌ Local LLM (Ollama)
- ❌ Preprocessing תמונות (כרגע לא בשימוש)

---

## 📈 סטטיסטיקות ומעקב

### מה נשמר ב-DB:
1. **קבלות** - כל קבלה מנותחת עם כל הפרטים
2. **לוגי OpenAI** - כל קריאה עם usage, cost, status
3. **לוגי שגיאות** - כל שגיאה עם stack trace
4. **משתמשים** - מעקב שימוש ומגבלות

### מה ניתן לנתח:
- כמה קבלות עובדו
- כמה עלויות OpenAI
- כמה שגיאות parse vs HTTP
- איזה משתמשים פעילים
- איזה קבלות נשמרו מהמטמון

---

## ⚙️ הגדרות סביבה (`.env`)

```env
# OpenAI
OPENAI_API_KEY=sk-...
OPENAI_VISION_MODEL=gpt-4o-mini
OPENAI_VISION_MAX_OUTPUT_TOKENS=1500
OPENAI_VISION_INPUT_PRICE_PER_1K=0.00015
OPENAI_VISION_OUTPUT_PRICE_PER_1K=0.0006

# Database
DATABASE_URL=sqlite:///./receipts_poc.db

# Usage
FREE_RECEIPT_LIFETIME_LIMIT=10
```

---

## 🎯 סיכום

**המערכת היא:**
- ✅ SaaS-ready עם ניהול משתמשים
- ✅ Production-ready עם לוגים מפורטים
- ✅ Cost-aware עם מעקב עלויות
- ✅ Robust עם error handling מתקדם
- ✅ Efficient עם cache ו-duplicate detection

**המערכת מטפלת ב:**
- ניתוח תמונות קבלות
- המרה ל-JSON מובנה
- שמירה ב-DB
- מעקב שימוש ועלויות
- לוגים מפורטים לדיבוג וניטור

**הטכנולוגיות:**
- FastAPI + Uvicorn
- SQLite + SQLAlchemy
- OpenAI Vision API
- Pydantic validation
- מערכת לוגים מפורטת

---

**המערכת מוכנה לשימוש ב-production!** 🚀

