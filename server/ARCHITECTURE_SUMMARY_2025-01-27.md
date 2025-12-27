# סיכום ארכיטקטורה - מערכת Parsing קבלות
**תאריך:** 27 בינואר 2025  
**גרסה:** 2.0.0

---

## סקירה כללית

מערכת Parsing קבלות מבוססת FastAPI המשתמשת ב-OpenAI Vision API לזיהוי וניתוח קבלות. המערכת מקבלת תמונות קבלות, מעבדת אותן, ומחזירה מידע מובנה (JSON) עם פרטי הקנייה.

---

## ארכיטקטורה כללית

```
Client (Frontend/API Client)
    ↓ HTTP POST /api/receipts/parse
FastAPI Application (app/main.py)
    ↓
API Router (app/api/routes_receipts.py)
    ↓
Processing Pipeline:
    1. File Upload & Validation
    2. Image Preprocessing
    3. OpenAI Vision API Call
    4. Response Parsing
    5. Post-processing
    6. Database Storage
    ↓
Response to Client
```

---

## זרימת בקשה מלאה - שלב אחר שלב

### 1. קבלת הבקשה מהלקוח

**קובץ:** `app/main.py`

- **FastAPI Application** מתחיל עם `app = FastAPI(...)`
- **Middleware:**
  - `RequestLoggingMiddleware` - רישום כל הבקשות
  - `CORSMiddleware` - תמיכה ב-CORS עבור frontend
- **Router Registration:** כולל את `receipts_router` מ-`app/api/routes_receipts.py`

**Endpoint:** `POST /api/receipts/parse`

---

### 2. אימות משתמש

**קובץ:** `app/core/security.py`

**פונקציה:** `get_or_create_user_by_phone()`

**תהליך:**
1. קורא את ה-header `X-User-Phone` מהבקשה
2. מאמת את מספר הטלפון (`validate_phone()`)
3. מחפש משתמש קיים ב-DB לפי `external_id` (מספר טלפון)
4. אם לא קיים - יוצר משתמש חדש עם `plan="free"`
5. מחזיר אובייקט `User`

**תלויות:**
- `app/db/session.py` - `get_db()` לניהול session
- `app/models/user.py` - מודל `User`

---

### 3. עיבוד קבצים מקבילים

**קובץ:** `app/api/routes_receipts.py`

**פונקציה:** `parse_receipts()`

**תהליך:**

#### 3.1 אתחול
- יוצר `asyncio.Semaphore(PARALLEL_CONCURRENCY_LIMIT=2)` להגבלת עיבוד מקבילי
- יוצר רשימת משימות (`tasks`) לכל קובץ

#### 3.2 עיבוד מקבילי
- `asyncio.gather(*tasks)` - מעבד עד 2 קבצים במקביל
- כל משימה קוראת ל-`_process_single_file()`

---

### 4. עיבוד קובץ בודד

**קובץ:** `app/api/routes_receipts.py`

**פונקציה:** `_process_single_file()`

#### שלב 1: קריאת הקובץ
```python
image_bytes = await file.read()
```
- קורא את כל ה-bytes של התמונה
- מודד זמן: `timings["read"]`

#### שלב 2: חישוב Hash
```python
image_hash = hashlib.sha256(image_bytes).hexdigest()
```
- מחשב SHA256 hash של התמונה המקורית
- משמש לזיהוי כפילויות
- מודד זמן: `timings["hash"]`

#### שלב 3: בדיקת כפילויות
```python
existing_receipt = db.query(Receipt).filter(
    Receipt.user_id == user.id,
    Receipt.image_hash == image_hash,
    Receipt.duplicate_of_id.is_(None),
).first()
```
- מחפש קבלה קיימת עם אותו hash עבור אותו משתמש
- אם נמצאה - מחזיר מידע מהמטמון (cache hit)
- מודד זמן: `timings["dup_query"]`

#### שלב 4: בדיקת מגבלות
**קובץ:** `app/services/usage_service.py`
**פונקציה:** `can_process_new_receipt()`
- בודק אם המשתמש יכול לעבד קבלה נוספת
- כרגע מושבת (תמיד מחזיר `True`)

#### שלב 5: קריאה ל-OpenAI Vision
**קובץ:** `app/services/openai_client.py`
**פונקציה:** `parse_receipt_with_vision()`

---

### 5. עיבוד תמונה לפני OpenAI

**קובץ:** `app/services/image_preprocessor.py`

**פונקציה:** `preprocess_image_for_vision()`

**תהליך:**

1. **טעינת תמונה:**
   - `cv2.imdecode()` - ממיר bytes ל-numpy array

2. **שינוי גודל (Resize):**
   - אם רוחב < 600px → הגדלה פי 2 (`cv2.INTER_CUBIC`)
   - אם רוחב > 1600px → הקטנה ל-1600px (`cv2.INTER_AREA`)

3. **חיתוך אוטומטי:**
   - `auto_crop_receipt()` - מסיר שוליים לבנים גדולים
   - משתמש ב-Otsu thresholding לזיהוי קווי מתאר

4. **קידוד מחדש:**
   - `cv2.imencode(".jpg", ...)` עם `quality=90`
   - מחזיר JPEG bytes

**תוצאה:** תמונה מעובדת מוכנה לשליחה ל-OpenAI

---

### 6. בדיקת ניגודיות

**קובץ:** `app/services/openai_client.py`

**פונקציה:** `measure_image_contrast()`

- ממיר ל-grayscale
- מחשב סטיית תקן של ערכי פיקסלים
- אם ניגודיות < 15.0 → זורק `ImageContrastTooLowError`

---

### 7. קריאה ל-OpenAI Vision API

**קובץ:** `app/services/openai_client.py`

**פונקציה:** `parse_receipt_with_vision()`

#### 7.1 בחירת Prompt
- **FAST mode:** `VISION_RECEIPT_FAST_PROMPT` (מ-`app/services/prompt_templates.py`)
- **VISION mode:** `VISION_RECEIPT_PROMPT` (מ-`app/services/prompt_templates.py`)

#### 7.2 הכנת הבקשה
```python
response = client.responses.create(
    model=settings.OPENAI_VISION_MODEL,  # default: "gpt-4o-mini"
    input=[{
        "role": "user",
        "content": [
            {"type": "input_text", "text": prompt_text},
            {"type": "input_image", "image_url": f"data:image/jpeg;base64,{image_base64}"}
        ]
    }],
    max_output_tokens=settings.OPENAI_VISION_MAX_OUTPUT_TOKENS
)
```

#### 7.3 עיבוד תגובה

**FAST Mode:**
- מנתח JSON object (לא array)
- מאמת: `raw_text` (string), `anchors` (dict), `low_confidence` (bool)
- מחזיר מיד ללא post-processing

**VISION Mode:**
- מנתח JSON array עם receipt objects
- מאמת נוכחות `items` field
- ממשיך ל-post-processing

---

### 8. Post-Processing (VISION Mode בלבד)

**קובץ:** `app/services/receipt_postprocessor.py`

**פונקציה:** `postprocess_receipt()`

**תהליכים:**
1. **תיקון מטבעות** - זיהוי וניקוי סמלי מטבע
2. **תיקון תאריכים** - פרסור תאריכים ל-ISO format
3. **תיקון חישובים** - אימות עקביות מספרית
4. **קידום שורות סיכום** - העברת subtotal/tax/total מ-items ל-top-level
5. **זיהוי סגנונות GST** - טיפול בקבלות עם עמודות מחיר מרובות
6. **הגדרת flags** - `low_confidence`, `needs_manual_review`

---

### 9. שמירה ב-Database

**קובץ:** `app/api/routes_receipts.py`

**תהליך:**
1. יוצר אובייקט `Receipt` חדש
2. ממלא שדות:
   - `user_id`, `image_hash`, `merchant_name`, `purchase_date`
   - `total_amount`, `currency`, `category`
   - `raw_json` (JSON string מלא)
   - `raw_text` (טקסט מלא מהקבלה)
3. `db.add(new_receipt)` + `db.commit()`
4. מעדכן מונה שימוש: `increment_usage_for_user()`

---

### 10. בניית תגובה

**קובץ:** `app/api/routes_receipts.py`

#### 10.1 FAST Mode
- יוצר `ReceiptFastOut` objects עם:
  - `raw_text`, `anchors`, `low_confidence`, `mode="fast"`
- **לא** שומר ב-DB
- **לא** עושה post-processing

#### 10.2 VISION Mode
- יוצר `ReceiptOut` objects עם כל השדות
- כולל: `items`, `merchant_name`, `total_amount`, `warnings`, וכו'

#### 10.3 Serialization
```python
receipt_dicts = [receipt.model_dump() for receipt in receipts]
payload = {
    "receipts": receipt_dicts,
    "errors": [error.model_dump() for error in errors],
    "total_files": total_files,
    "processed_files": processed_files,
    ...
}
return JSONResponse(content=jsonable_encoder(payload))
```

---

## קבצים מרכזיים ותפקידיהם

### Entry Point
- **`app/main.py`**
  - אתחול FastAPI application
  - הגדרת middleware (CORS, logging)
  - הרשמת routers
  - אתחול DB tables

### API Routes
- **`app/api/routes_receipts.py`**
  - `POST /api/receipts/parse` - נקודת כניסה עיקרית
  - `GET /api/receipts` - קבלת רשימת קבלות
  - `GET /api/usage` - מידע שימוש
  - ניהול עיבוד מקבילי
  - בניית תגובות

### Configuration
- **`app/core/config.py`**
  - הגדרות אפליקציה (Settings class)
  - OpenAI API key, model, pricing
  - Database URL
  - Usage limits
  - נטען מ-environment variables

### Security & User Management
- **`app/core/security.py`**
  - `get_or_create_user_by_phone()` - אימות/יצירת משתמש
  - `validate_phone()` - אימות מספר טלפון

### Database
- **`app/db/session.py`**
  - יצירת SQLAlchemy engine
  - `SessionLocal` class
  - `get_db()` dependency ל-FastAPI

### Models (SQLAlchemy)
- **`app/models/user.py`**
  - מודל `User` - משתמשים
  - שדות: `id`, `external_id` (טלפון), `plan`, `free_receipts_used`

- **`app/models/receipt.py`**
  - מודל `Receipt` - קבלות
  - שדות: `id`, `user_id`, `image_hash`, `merchant_name`, `total_amount`, `raw_json`, `raw_text`

- **`app/models/logs.py`**
  - `ErrorLog` - לוג שגיאות
  - `OpenAIRequestLog` - לוג קריאות OpenAI

### Schemas (Pydantic)
- **`app/schemas/receipt.py`**
  - `ReceiptItem` - פריט בודד בקבלה
  - `ReceiptAnchors` - anchors ל-FAST mode
  - `ReceiptFastOut` - תגובה FAST mode (מינימלית)
  - `ReceiptOut` - תגובה VISION mode (מלאה)
  - `ParseError` - שגיאות
  - `ParseReceiptsResponse` - תגובה ראשית

### Services

#### OpenAI Client
- **`app/services/openai_client.py`**
  - `parse_receipt_with_vision()` - קריאה ל-OpenAI Vision API
  - ניהול FAST/VISION modes
  - פרסור JSON responses
  - טיפול בשגיאות
  - חישוב עלויות

#### Image Processing
- **`app/services/image_preprocessor.py`**
  - `preprocess_image_for_vision()` - עיבוד תמונה
  - `measure_image_contrast()` - מדידת ניגודיות
  - `auto_crop_receipt()` - חיתוך אוטומטי
  - `_resize_for_vision()` - שינוי גודל

- **`app/services/image_optimizer.py`**
  - `optimize_image_for_vision()` - אופטימיזציה (לא בשימוש כרגע)

#### Post-Processing
- **`app/services/receipt_postprocessor.py`**
  - `postprocess_receipt()` - עיבוד אחרי OpenAI
  - תיקון מטבעות, תאריכים, חישובים
  - זיהוי סגנונות קבלות מיוחדים (GST)
  - הגדרת flags

#### Prompt Templates
- **`app/services/prompt_templates.py`**
  - `VISION_RECEIPT_FAST_PROMPT` - prompt ל-FAST mode
  - `VISION_RECEIPT_PROMPT` - prompt ל-VISION mode

#### Utilities
- **`app/services/usage_service.py`**
  - `can_process_new_receipt()` - בדיקת מגבלות
  - `increment_usage_for_user()` - עדכון מונה

- **`app/services/logging_service.py`**
  - `log_error()` - רישום שגיאות ל-DB

- **`app/services/raw_text_item_parser.py`**
  - פרסור items מ-raw_text (לא בשימוש עיקרי)

---

## זרימת נתונים מפורטת

### 1. Client Request
```http
POST /api/receipts/parse?parse_mode=vision
Headers:
  X-User-Phone: +1234567890
Body:
  multipart/form-data:
    files: [image1.jpg, image2.jpg]
```

### 2. FastAPI Processing
```
main.py → routes_receipts.py → _process_single_file()
```

### 3. Image Processing Pipeline
```
image_bytes (original)
  ↓
preprocess_image_for_vision()
  ↓
resize (if needed)
  ↓
auto_crop_receipt()
  ↓
JPEG encode (quality=90)
  ↓
base64 encode
  ↓
preprocessed_bytes
```

### 4. OpenAI Call
```
OpenAI Vision API
  ↓
Response JSON
  ↓
Parse & Validate
  ↓
Receipt Dict
```

### 5. Post-Processing (VISION only)
```
receipt dict
  ↓
postprocess_receipt()
  ↓
  - Fix currency
  - Fix dates
  - Validate calculations
  - Promote summary lines
  ↓
processed receipt dict
```

### 6. Database Storage
```
Receipt Model
  ↓
db.add() + db.commit()
  ↓
SQLite Database
```

### 7. Response Building
```
ReceiptOut/ReceiptFastOut objects
  ↓
model_dump()
  ↓
JSON Response
  ↓
Client
```

---

## מצבי עיבוד (Parse Modes)

### FAST Mode (`parse_mode="fast"`)
- **Prompt:** `VISION_RECEIPT_FAST_PROMPT`
- **תגובה:** `ReceiptFastOut` - רק `raw_text`, `anchors`, `low_confidence`, `mode`
- **ללא:** post-processing, DB writes, validation
- **מטרה:** מהיר, מינימלי

### VISION Mode (`parse_mode="vision"` - default)
- **Prompt:** `VISION_RECEIPT_PROMPT`
- **תגובה:** `ReceiptOut` - כל השדות (items, totals, warnings, וכו')
- **עם:** post-processing, DB writes, validation
- **מטרה:** מלא, מדויק

---

## Database Schema

### Table: `users`
- `id` (PK)
- `external_id` (unique, index) - מספר טלפון
- `plan` - "free" / "paid"
- `free_receipts_used` - מונה שימוש
- `created_at`

### Table: `receipts`
- `id` (PK)
- `user_id` (FK → users.id)
- `image_hash` (index) - SHA256 hash
- `uploaded_filename`, `original_filename`
- `merchant_name`, `purchase_date`, `total_amount`, `currency`, `category`
- `raw_json` (Text) - JSON מלא מ-OpenAI
- `raw_text` (Text) - טקסט מלא מהקבלה
- `created_at`

### Table: `error_logs`
- `id` (PK)
- `user_id` (FK → users.id, nullable)
- `user_phone`, `filename`
- `error_type`, `error_message`, `stack_trace`
- `extra_context` - parse_mode, וכו'
- `created_at`

### Table: `openai_request_logs`
- `id` (PK)
- `user_id`, `user_phone`, `filename`
- `model`, `endpoint`, `status`
- `prompt_tokens`, `completion_tokens`, `total_tokens`
- `usd_cost`, `response_snippet`
- `error_message` (nullable)
- `created_at`

---

## תכונות ביטחון ואיכות

### 1. Duplicate Detection
- חישוב SHA256 hash של תמונה מקורית
- בדיקה ב-DB לפני עיבוד
- מחזיר מידע מהמטמון אם קיים

### 2. Image Quality Checks
- בדיקת ניגודיות (contrast) לפני OpenAI
- דחיית תמונות עם ניגודיות < 15.0

### 3. Error Handling
- כל שגיאה נרשמת ב-`error_logs`
- כולל: exception type, message, stack trace
- API מחזיר הודעת שגיאה כללית (לא חושף פרטים)

### 4. Rate Limiting
- עיבוד מקבילי מוגבל ל-2 קבצים בו-זמנית
- מונע עומס יתר על OpenAI API

### 5. Cost Tracking
- כל קריאת OpenAI נרשמת ב-`openai_request_logs`
- חישוב עלות לפי tokens
- כולל snippet של תגובה

---

## תלויות חיצוניות

### Python Packages
- `fastapi` - Web framework
- `uvicorn` - ASGI server
- `openai` - OpenAI API client
- `sqlalchemy` - ORM
- `pydantic` - Data validation
- `pillow` - Image processing
- `opencv-python-headless` - Computer vision
- `numpy` - Numerical operations

### External Services
- **OpenAI Vision API** - זיהוי וניתוח קבלות
- **SQLite Database** - אחסון מקומי

---

## לוגים וניטור

### Request Logging
- כל בקשה נרשמת ב-console: `[REQ] METHOD PATH -> STATUS in TIME`

### Timing Metrics
- מדידת זמן לכל שלב:
  - `read` - קריאת קובץ
  - `hash` - חישוב hash
  - `dup_query` - בדיקת כפילויות
  - `preprocess` - עיבוד תמונה
  - `openai` - קריאת OpenAI
  - `postprocess` - עיבוד אחרי
  - `db` - פעולות DB

### Error Logging
- כל שגיאה נרשמת ב-`error_logs` table
- כולל stack trace מלא
- נשמר לצמיתות ב-DB

---

## סיכום

המערכת בנויה בצורה מודולרית עם הפרדה ברורה בין:
- **API Layer** - קבלת בקשות ותגובות
- **Business Logic** - עיבוד קבלות
- **Data Layer** - אחסון ב-DB
- **External Services** - OpenAI Vision API

הזרימה היא:
1. Client → FastAPI
2. User Authentication
3. Parallel File Processing
4. Image Preprocessing
5. OpenAI Vision API
6. Response Parsing
7. Post-Processing (VISION only)
8. Database Storage
9. Response Building
10. Client ← JSON Response

כל שלב מתועד, נמדד, ונרשם ל-DB לצורך ניטור ודיבוג.

