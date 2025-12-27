# ניתוח מפורט של פרויקט Receipt Parser Engine

## 1. סטאק וטכנולוגיות בצד שרת

### Web Framework
- **FastAPI** - Framework הראשי (מוגדר ב-`app/main.py`)
- **Uvicorn** - ASGI server להרצת FastAPI

### בסיס נתונים
- **SQLite** - בסיס הנתונים בפועל
- **Connection String**: מוגדר ב-`app/core/config.py` בשורה 17:
  ```python
  DATABASE_URL: str = "sqlite:///./receipts_poc.db"
  ```
- הקובץ `receipts_poc.db` נמצא בשורש הפרויקט

### ORM
- **SQLAlchemy** (גרסה >=2.0.0) - ORM הראשי
- מוגדר ב-`app/db/session.py`:
  - `Base = declarative_base()` - בסיס למודלים
  - `SessionLocal` - session factory
  - `get_db()` - FastAPI dependency לניהול sessions

### OpenAI
- **openai** (גרסה >=1.12.0) - הספרייה הרשמית החדשה
- בשימוש ב-`app/services/openai_client.py`
- משתמש ב-API החדש: `client.responses.create()` (לא `chat.completions.create()`)
- מודל: `gpt-4o-mini` (מוגדר ב-`app/core/config.py`)

### OCR מקומי
- **אין OCR מקומי בשימוש פעיל**
- בקוד יש הערות על PaddleOCR (ב-`app/main.py` שורות 115, 123, 144) אבל:
  - כל ה-imports של OCR מקומי מוערים (commented out)
  - אין קובץ `app/services/ocr_local.py` בפרויקט
  - המערכת משתמשת ישירות ב-OpenAI Vision API ללא OCR מקומי

---

## 2. Flow מרכזי של המערכת

### Endpoint ראשי
**`POST /api/receipts/parse`** - מוגדר ב-`app/api/routes_receipts.py` (שורה 26)

### Flow צעד-אחר-צעד

1. **לקוח מעלה תמונה(ות)**
   - Endpoint: `POST /api/receipts/parse`
   - מקבל `List[UploadFile]` (קבצי תמונה)

2. **זיהוי משתמש**
   - Dependency: `get_or_create_user_by_phone()` (מ-`app/core/security.py`)
   - קורא header `X-User-Phone`
   - יוצר/מחזיר User מ-SQLite

3. **בדיקת duplicates**
   - מחשב SHA256 hash של התמונה
   - בודק אם יש Receipt קיים עם אותו hash למשתמש
   - אם כן → מחזיר מהמטמון (cache) ללא קריאה ל-OpenAI

4. **בדיקת מגבלות שימוש**
   - `can_process_new_receipt()` (מ-`app/services/usage_service.py`)
   - **הערה**: הפונקציה כרגע מחזירה `True` תמיד (המגבלה מוערת)

5. **שליחה ל-OpenAI Vision API**
   - `parse_receipt_with_vision()` (מ-`app/services/openai_client.py`)
   - שורה 302-378: שולח תמונה ישירות ל-OpenAI Vision
   - משתמש ב-`client.responses.create()` עם מודל `gpt-4o-mini`
   - מקבל JSON array של receipts

6. **שמירה ב-DB**
   - יוצר `Receipt` object (SQLAlchemy model)
   - שומר ב-SQLite דרך `db.add()` ו-`db.commit()`
   - מעדכן counter של `user.free_receipts_used`

7. **החזרת תשובה**
   - מחזיר `ParseReceiptsResponse` עם:
     - `receipts`: רשימת `ReceiptOut` objects
     - `errors`: רשימת שגיאות (אם יש)

### Endpoints נוספים

- **`GET /api/receipts`** - מחזיר רשימת קבלות אחרונות למשתמש
- **`GET /api/usage`** - מחזיר מידע על שימוש (כמה קבלות נותרו)
- **`GET /health`** - health check
- **`GET /upload`** - דף HTML להעלאת קבצים

### Pipelines

**רק pipeline אחד פעיל:**
- **OpenAI Vision Pipeline**: תמונה → OpenAI Vision API → JSON → DB → Response

**Legacy pipelines (לא פעילים):**
- PaddleOCR + Local LLM (Ollama) - כל הקוד מוער ב-`app/main.py`
- OpenAI GPT-4o Vision (ישן) - קיים ב-`app/services/llm_client.py` אבל לא בשימוש

---

## 3. מיפוי מפורט של קבצי Python

| Path | תפקיד | נקרא/מיובא? | Router Registration | קשור ל-OCR/OpenAI/Shared |
|------|-------|--------------|---------------------|--------------------------|
| `app/main.py` | נקודת כניסה FastAPI, הגדרת app | כן (entry point) | - | Shared |
| `app/api/routes_receipts.py` | Router של FastAPI - endpoints לקבלות | כן | נרשם ב-`main.py` שורה 112 | OpenAI |
| `app/core/config.py` | הגדרות Pydantic (חדש) | כן | - | Shared |
| `app/core/security.py` | Dependency לזיהוי משתמש לפי טלפון | כן | - | Shared |
| `app/db/session.py` | ניהול SQLAlchemy sessions | כן | - | Shared |
| `app/models/receipt.py` | SQLAlchemy Receipt model | כן | - | Shared |
| `app/models/user.py` | SQLAlchemy User model | כן | - | Shared |
| `app/models/__init__.py` | Export של models | כן | - | Shared |
| `app/schemas/receipt.py` | Pydantic schemas ל-API responses | כן | - | Shared |
| `app/schemas/__init__.py` | ריק | לא | - | - |
| `app/services/openai_client.py` | לקוח OpenAI Vision API | כן | - | OpenAI |
| `app/services/usage_service.py` | שירות לניהול מגבלות שימוש | כן | - | Shared |
| `app/config.py` | הגדרות legacy (ישן) | כן (רק ב-`main.py` ו-`deps.py`) | - | Legacy |
| `app/deps.py` | Dependencies ישנים (rate limiting) | לא (מוער) | - | Legacy |
| `app/models.py` | Pydantic models ישנים | כן (רק ב-`validation.py`) | - | Legacy |
| `app/schemas.py` | JSON schema definitions | כן (רק ב-`local_llm_client.py`) | - | Legacy |
| `app/services/local_llm_client.py` | לקוח Local LLM (Ollama) | לא | - | Legacy |
| `app/services/llm_client.py` | לקוח OpenAI ישן | לא | - | Legacy |
| `app/services/validation.py` | ולידציה של receipts | לא | - | Legacy |

---

## 4. קבצים בשימוש פעיל

### קבצים בשימוש פעיל (Active)

1. **`app/main.py`** - נקודת כניסה, מגדיר FastAPI app
2. **`app/api/routes_receipts.py`** - Router הראשי, נקרא מ-`main.py`
3. **`app/core/config.py`** - הגדרות חדשות, נקרא מ-`main.py`, `routes_receipts.py`, `session.py`
4. **`app/core/security.py`** - Dependency לזיהוי משתמש, נקרא מ-`routes_receipts.py`
5. **`app/db/session.py`** - DB sessions, נקרא מ-`main.py`, `routes_receipts.py`, `security.py`
6. **`app/models/receipt.py`** - Receipt model, נקרא מ-`routes_receipts.py`
7. **`app/models/user.py`** - User model, נקרא מ-`routes_receipts.py`, `security.py`, `usage_service.py`
8. **`app/models/__init__.py`** - Export של models
9. **`app/schemas/receipt.py`** - API schemas, נקרא מ-`routes_receipts.py`
10. **`app/services/openai_client.py`** - OpenAI client, נקרא מ-`routes_receipts.py`
11. **`app/services/usage_service.py`** - Usage tracking, נקרא מ-`routes_receipts.py`

### קבצים בשימוש חלקי (Legacy, אבל עדיין מיובאים)

12. **`app/config.py`** - הגדרות ישנות, נקרא מ-`main.py` (health endpoint fallback) ו-`deps.py`
13. **`app/models.py`** - Pydantic models ישנים, נקרא מ-`validation.py` בלבד
14. **`app/schemas.py`** - JSON schema, נקרא מ-`local_llm_client.py` בלבד

---

## 5. קבצים כנראה לא בשימוש / Legacy

### קבצים שניתן למחוק בבטחה

1. **`app/deps.py`**
   - **למה לא בשימוש**: כל ה-imports שלו מוערים ב-`main.py` (שורה 28)
   - **תפקיד**: Rate limiting ו-tenant resolution (לא בשימוש ב-POC החדש)
   - **המלצה**: ניתן למחוק אם לא מתכננים להשתמש ב-rate limiting

2. **`app/services/local_llm_client.py`**
   - **למה לא בשימוש**: כל ה-imports מוערים ב-`main.py` (שורה 26)
   - **תפקיד**: לקוח Ollama/Local LLM (legacy pipeline)
   - **המלצה**: ניתן למחוק אם לא מתכננים לחזור ל-pipeline מקומי

3. **`app/services/llm_client.py`**
   - **למה לא בשימוש**: לא מיובא משום מקום
   - **תפקיד**: לקוח OpenAI ישן (לא בשימוש, הוחלף ב-`openai_client.py`)
   - **הערה**: הקובץ עצמו מציין שהוא disabled (שורה 5)
   - **המלצה**: ניתן למחוק

4. **`app/services/validation.py`**
   - **למה לא בשימוש**: כל ה-imports מוערים ב-`main.py` (שורה 27)
   - **תפקיד**: ולידציה של receipts (legacy)
   - **הערה**: משתמש ב-`app/models.py` (legacy) ו-`app/config.py` (legacy)
   - **המלצה**: ניתן למחוק אם לא צריך ולידציה מתקדמת

5. **`app/schemas/__init__.py`**
   - **למה לא בשימוש**: קובץ ריק לחלוטין
   - **המלצה**: ניתן למחוק או למלא עם exports

### קבצים שצריך לשקול (Legacy אבל עדיין בשימוש חלקי)

6. **`app/config.py`**
   - **למה בשימוש חלקי**: נקרא ב-`main.py` (health endpoint fallback) ו-`deps.py` (לא פעיל)
   - **המלצה**: לשמור זמנית, אבל להסיר את התלות ב-`main.py` ולהשתמש רק ב-`app/core/config.py`

7. **`app/models.py`**
   - **למה בשימוש חלקי**: נקרא רק מ-`validation.py` (לא פעיל)
   - **המלצה**: ניתן למחוק אחרי מחיקת `validation.py`

8. **`app/schemas.py`**
   - **למה בשימוש חלקי**: נקרא רק מ-`local_llm_client.py` (לא פעיל)
   - **המלצה**: ניתן למחוק אחרי מחיקת `local_llm_client.py`

---

## סיכום והמלצות

### קבצים למחיקה מיידית (בטוחים)
1. `app/deps.py`
2. `app/services/local_llm_client.py`
3. `app/services/llm_client.py`
4. `app/services/validation.py`
5. `app/schemas/__init__.py` (או למלא אותו)

### קבצים למחיקה אחרי ניקוי תלויות
6. `app/models.py` (אחרי מחיקת `validation.py`)
7. `app/schemas.py` (אחרי מחיקת `local_llm_client.py`)

### קבצים לשמירה זמנית (עד ניקוי)
8. `app/config.py` - עד הסרת התלות ב-`main.py` health endpoint

### Pipeline פעיל
- **OpenAI Vision**: תמונה → OpenAI API → DB → Response
- **אין OCR מקומי** - הכל דרך OpenAI Vision

### טכנולוגיות פעילות
- FastAPI
- SQLite + SQLAlchemy
- OpenAI (openai>=1.12.0)
- Pydantic (schemas)
- Python-dotenv (config)

