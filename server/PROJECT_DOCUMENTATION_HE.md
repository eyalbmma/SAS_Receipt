# תיעוד הפרויקט - Receipt Parser Engine

## מטרת הפרויקט

הפרויקט הוא **מנוע פענוח קבלות (Receipt Parser)** המוכן לייצור כשירות SaaS. המטרה היא לחלץ נתונים מובנים מתמונות של קבלות ללא צורך בעיבוד OCR ידני מראש.

### תכונות עיקריות:
- **חילוץ נתונים אוטומטי**: שימוש ב-GPT-4o Vision לחילוץ מידע ישירות מתמונות קבלות
- **ולידציה קפדנית**: בדיקות אריתמטיות ואימות עקביות (סכומים, סכומי ביניים, מסים)
- **מוכן ל-Multi-tenant**: מערכת מבוססת API keys לזיהוי לקוחות והגבלת קצב
- **RESTful API**: API נקי עם תיעוד OpenAPI אוטומטי
- **ממשק ווב**: ממשק HTML פשוט לבדיקות והדגמות

---

## טכנולוגיות

### Backend Framework
- **FastAPI** (>=0.104.0) - Framework מודרני ל-Python לבניית APIs מהירים
- **Uvicorn** (>=0.24.0) - שרת ASGI להרצת FastAPI

### AI/ML
- **OpenAI API** (>=1.12.0) - שימוש ב-GPT-4o Vision לחילוץ נתונים מתמונות

### Validation & Data Models
- **Pydantic** (>=2.5.0) - ולידציה ומודלים של נתונים

### Web & Templates
- **Jinja2** (>=3.1.2) - מנוע תבניות ל-HTML
- **python-multipart** (>=0.0.6) - עיבוד קבצים מועלים

### Testing
- **pytest** (>=7.4.0) - מסגרת בדיקות
- **pytest-asyncio** (>=0.21.0) - תמיכה בבדיקות אסינכרוניות
- **httpx** (>=0.25.0) - לקוח HTTP לבדיקות

### Configuration
- **python-dotenv** (>=1.0.0) - ניהול משתני סביבה

### Python Version
- Python 3.10+ (נראה מהסביבה הוירטואלית `venv310`)

---

## מבנה הספריות והקבצים

```
receipt-parser-engine/
│
├── app/                          # התיקייה הראשית של האפליקציה
│   ├── __init__.py              # קובץ אתחול של המודול
│   ├── main.py                  # נקודת הכניסה הראשית - FastAPI app
│   ├── config.py                # הגדרות האפליקציה (משתני סביבה)
│   ├── models.py                # מודלי Pydantic לנתונים (Request/Response)
│   ├── schemas.py               # הגדרות JSON Schema ל-LLM
│   ├── deps.py                  # תלויות FastAPI (אימות, rate limiting)
│   │
│   └── services/                # שירותי הליבה
│       ├── __init__.py
│       ├── llm_client.py        # לקוח GPT-4o Vision לחילוץ נתונים
│       └── validation.py        # לוגיקת ולידציה עסקית
│
├── templates/                    # תבניות HTML
│   └── upload_multiple.html     # ממשק ווב להעלאת קבצים
│
├── static/                       # קבצים סטטיים (CSS, JS)
│
├── tests/                        # בדיקות
│   ├── __init__.py
│   └── test_receipt_api.py      # בדיקות API
│
├── pictures/                     # תמונות לדוגמה/בדיקות
│
├── venv310/                      # סביבה וירטואלית Python 3.10
│
├── requirements.txt              # רשימת התלויות
├── run_server.py                 # סקריפט להרצת השרת
└── README.md                     # תיעוד באנגלית
```

---

## איך הפרויקט כתוב

### 1. **נקודת הכניסה** (`app/main.py`)
- יוצר את אפליקציית FastAPI
- מגדיר endpoints:
  - `GET /` - ממשק HTML להעלאת קבצים
  - `POST /api/parse` - endpoint ראשי לחילוץ נתונים מתמונות
  - `GET /health` - בדיקת תקינות השרת
- מטפל בהעלאת קבצים מרובים
- משלב את כל השירותים: LLM, ולידציה, rate limiting

### 2. **תצורה** (`app/config.py`)
- טוען משתני סביבה מ-`.env`
- מגדיר הגדרות:
  - OpenAI API key, model, temperature, max_tokens
  - Rate limiting (בדקה ובשעה)
  - Billing mode
  - Validation tolerance
- מבצע ולידציה שהמפתחות הנדרשים קיימים

### 3. **מודלים** (`app/models.py`)
- **ReceiptItem**: פריט בודד בקבלה (תיאור, כמות, מחיר יחידה, סה"כ שורה)
- **ReceiptPayment**: שיטת תשלום (שיטה, סכום, 4 ספרות אחרונות, סוג כרטיס)
- **Receipt**: מבנה מלא של קבלה עם מטא-דאטה (ולידציה, אזהרות, confidence)

### 4. **שירות LLM** (`app/services/llm_client.py`)
- מתחבר ל-OpenAI API
- מקבל תמונת קבלה כ-bytes
- ממיר ל-base64 ושולח ל-GPT-4o Vision
- משתמש ב-SYSTEM_PROMPT מתוחכם שמנחה את המודל:
  - לא להמציא ערכים שלא קיימים
  - להחזיר JSON קפדני בלבד
  - לטפל בנתונים חסרים (null)
- מחזיר dictionary עם הנתונים המחולצים

### 5. **ולידציה** (`app/services/validation.py`)
- מקבל את ה-dictionary הגולמי מה-LLM
- מבצע בדיקות:
  - **אריתמטיקה**: `subtotal + tax + service_charge ≈ total`
  - **סכום פריטים**: סכום כל הפריטים = subtotal
  - **חישוב שורות**: `qty × unit_price = line_total` לכל פריט
  - **זיהוי מטבע**: חילוץ אוטומטי מסמלי מטבע בטקסט הגולמי
- יוצר אובייקט Receipt עם:
  - `valid`: true/false
  - `confidence`: 1.0 אם תקין, 0.6 אם יש אזהרות
  - `warnings`: רשימת אזהרות ספציפיות

### 6. **תלויות** (`app/deps.py`)
- **get_current_tenant**: מזהה tenant מה-header `X-Api-Key`
  - כרגע placeholder - מקבל כל API key
  - TODO: צריך לחבר למסד נתונים לולידציה אמיתית
- **enforce_rate_limit**: מגביל קצב בקשות לכל tenant
  - ברירת מחדל: 60 בקשות לדקה, 1000 לשעה
  - כרגע בזיכרון (TODO: Redis למצב production)
- **get_tenant_with_rate_limit**: משלב את שתי הפונקציות

### 7. **Schema** (`app/schemas.py`)
- מגדיר את מבנה ה-JSON שהמודל צריך להחזיר
- משמש כהפניה ל-SYSTEM_PROMPT

### 8. **הרצה** (`run_server.py`)
- סקריפט פשוט להרצת השרת עם Uvicorn
- מופעל עם `python run_server.py`

---

## זרימת העבודה (Workflow)

1. **לקוח שולח בקשה** → `POST /api/parse` עם תמונות
2. **Rate Limiting** → בדיקה שהלקוח לא חרג מהמגבלות
3. **עיבוד תמונה** → כל תמונה נשלחת ל-GPT-4o Vision
4. **חילוץ נתונים** → המודל מחזיר JSON עם הנתונים
5. **ולידציה** → בדיקות אריתמטיות ועקביות
6. **תגובה** → מחזיר רשימת Receipt objects עם מטא-דאטה

---

## נקודות חשובות לאימות ב-Production

1. **API Key Validation**: כרגע כל API key מתקבל - צריך חיבור למסד נתונים
2. **Rate Limiting**: כרגע בזיכרון - צריך Redis למצב distributed
3. **Billing Integration**: המבנה מוכן אבל לא מיושם
4. **Error Handling**: יש טיפול בסיסי - יכול להיות משופר
5. **Logging**: לא נראה logging מפורט - מומלץ להוסיף

---

## דוגמת שימוש

```bash
# הרצת השרת
python run_server.py

# שליחת בקשה
curl -X POST "http://localhost:8000/api/parse" \
  -H "X-Api-Key: your-api-key" \
  -F "files=@receipt1.png" \
  -F "files=@receipt2.jpg"
```

התגובה תהיה JSON עם רשימת קבלות, כל אחת עם:
- נתוני הקבלה (חנות, תאריך, סכומים, פריטים, תשלומים)
- `valid`: האם עברה ולידציה
- `confidence`: רמת ביטחון (0.0-1.0)
- `warnings`: רשימת אזהרות אם יש

