# Receipt Processing Pipeline - Technical Analysis

## Files and Modules

### API Layer (Routes)
- **`app/api/routes_receipts.py`**
  - `parse_receipts()` - Main endpoint handler for `POST /api/receipts/parse`
  - `get_receipts()` - Endpoint for `GET /api/receipts` (retrieve user's receipts)
  - `get_usage()` - Endpoint for `GET /api/usage` (usage statistics)
  - `_parse_items_from_json()` - Helper to extract items from stored JSON
  - Handles file uploads, hash computation, cache checking, and response formatting

### Services Layer
- **`app/services/openai_client.py`**
  - `parse_receipt_with_vision()` - Main function that calls OpenAI Vision API
  - `parse_receipts_from_model_output()` - Parses JSON from OpenAI response (handles markdown, retries)
  - `calculate_openai_cost()` - Computes API cost based on token usage
  - Manages OpenAI client initialization, image encoding, error handling, and logging

- **`app/services/image_preprocessor.py`**
  - `preprocess_image_for_vision()` - Production-grade OpenCV preprocessing pipeline
  - `_load_image_from_bytes()` - Decodes image bytes to OpenCV array
  - `_resize_for_vision()` - Smart resize (upscale small, downscale large images)
  - Performs: resize → grayscale → CLAHE → Otsu binarization → sharpening → JPEG encode

- **`app/services/receipt_postprocessor.py`**
  - `postprocess_receipt()` - Validates and enriches receipt data after OpenAI parsing
  - `_parse_date()` - Multi-format date parsing utility
  - Validates numeric consistency, detects currency, calculates confidence scores, adds warnings

- **`app/services/prompt_templates.py`**
  - `VISION_RECEIPT_PROMPT` - OCR-focused prompt template for OpenAI Vision
  - Emphasizes character-level accuracy, no auto-correction, no calculation of totals

- **`app/services/image_optimizer.py`** (Legacy - not currently used)
  - `optimize_image_for_vision()` - PIL-based optimization (grayscale, resize, crop)
  - Currently replaced by OpenCV-based `image_preprocessor.py`

### Data Models
- **`app/models/receipt.py`**
  - `Receipt` - SQLAlchemy model for receipt storage
  - Fields: id, user_id, image_hash, merchant_name, purchase_date, total_amount, currency, category, raw_json, raw_text, created_at
  - Relationship to User model

- **`app/schemas/receipt.py`**
  - `ReceiptOut` - Pydantic schema for API responses
  - `ReceiptItem` - Schema for individual receipt items
  - `ParseReceiptsResponse` - Response wrapper with receipts, errors, and processing metrics
  - `ParseError` - Error information schema
  - `UsageOut` - Usage statistics schema

### Database
- **`app/db/session.py`**
  - `get_db()` - FastAPI dependency for database sessions
  - SQLAlchemy engine and session factory setup
  - Uses SQLite (configurable via `DATABASE_URL`)

### Configuration
- **`app/core/config.py`**
  - `Settings` - Pydantic Settings class for environment variables
  - OpenAI API configuration (model, tokens, pricing)
  - Database URL, usage limits, API metadata

---

## End-to-End Receipt Flow

### Step 1: API Endpoint Receives Upload
**File:** `app/api/routes_receipts.py`  
**Function:** `parse_receipts()`

```python
@router.post("/receipts/parse", response_model=ParseReceiptsResponse)
async def parse_receipts(
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: User = Depends(get_or_create_user_by_phone)
)
```

**Input:**
- `files`: List of uploaded image files (FastAPI `UploadFile`)
- `db`: SQLAlchemy session (dependency injection)
- `settings`: Application settings
- `user`: Authenticated user object

**Technologies:** FastAPI, Python `asyncio`, `hashlib` (SHA256)

---

### Step 2: Hash Computation & Cache Check
**File:** `app/api/routes_receipts.py` (lines 60-69)

```python
image_bytes = await file.read()
image_hash = hashlib.sha256(image_bytes).hexdigest()

existing_receipt = db.query(Receipt).filter(
    Receipt.user_id == user.id,
    Receipt.image_hash == image_hash
).first()
```

**Process:**
1. Read raw image bytes from upload
2. Compute SHA256 hash of **original** bytes (before any preprocessing)
3. Query database for existing receipt with same hash + user_id
4. If found → return cached receipt (skip OpenAI call)

**Technologies:** `hashlib.sha256`, SQLAlchemy ORM, SQLite

**Cache Hit Response:**
- Returns `ReceiptOut` with `source="cache"`
- Logs cache hit to `OpenAIRequestLog` (0 tokens, 0 cost)
- No OpenAI API call

---

### Step 3: Usage Limit Check
**File:** `app/api/routes_receipts.py` (lines 119-125)

```python
if not can_process_new_receipt(user, settings):
    errors.append(ParseError(...))
    continue
```

**Process:** Validates user hasn't exceeded free tier limit (default: 10 receipts)

---

### Step 4: Image Preprocessing (OpenCV)
**File:** `app/services/openai_client.py` (line 389)  
**Function:** `preprocess_image_for_vision()`

**Input:** `image_bytes: bytes` (original image)

**Processing Pipeline:**
1. **Decode:** `np.frombuffer()` → OpenCV array (`cv2.imdecode`)
2. **Resize:**
   - Upscale if width < 600px (factor 2x, INTER_CUBIC) - helps tiny dot-matrix text
   - Downscale if width > 1200px (INTER_AREA) - performance + token optimization
3. **Grayscale:** `cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)`
4. **CLAHE:** Local contrast enhancement (clipLimit=2.0, tileGridSize=8x8)
5. **Otsu Binarization:** Automatic threshold for text/background separation
6. **Sharpening:** 3x3 kernel filter for edge enhancement
7. **JPEG Encode:** Quality=80, in-memory buffer

**Output:** `bytes` (processed JPEG)

**Technologies:** OpenCV (`cv2`), NumPy (`np`)

**Key Points:**
- All operations in RAM (no disk I/O)
- Hash computed **before** preprocessing (ensures cache consistency)
- Preprocessing only applied to images sent to OpenAI (not for hashing)

---

### Step 5: Base64 Encoding
**File:** `app/services/openai_client.py` (line 392)

```python
image_base64 = base64.b64encode(preprocessed_bytes).decode("utf-8")
```

**Output:** Base64-encoded string for OpenAI API

**Technology:** Python `base64` standard library

---

### Step 6: OpenAI Vision API Call
**File:** `app/services/openai_client.py` (lines 400-423)  
**Function:** `parse_receipt_with_vision()`

```python
response = client.responses.create(
    model=settings.OPENAI_VISION_MODEL,  # Default: "gpt-4o-mini"
    input=[
        {
            "role": "user",
            "content": [
                {
                    "type": "input_text",
                    "text": VISION_RECEIPT_PROMPT,  # From prompt_templates.py
                },
                {
                    "type": "input_image",
                    "image_url": f"data:image/jpeg;base64,{image_base64}",
                },
            ],
        },
    ],
    max_output_tokens=settings.OPENAI_VISION_MAX_OUTPUT_TOKENS,  # Default: 1500
    metadata={"source": "vision", "pipeline": "image_to_json"},
)
```

**Client Library:** `openai>=1.12.0` (official OpenAI Python SDK)  
**API:** OpenAI Responses API (new format, not legacy Chat API)  
**Model:** `gpt-4o-mini` (configurable via `OPENAI_VISION_MODEL`)

**Prompt Source:** `app/services/prompt_templates.py` → `VISION_RECEIPT_PROMPT`

**Image Format:**
- Format: JPEG
- Encoding: Base64 data URI (`data:image/jpeg;base64,{base64_string}`)
- Preprocessed: Yes (OpenCV pipeline)

**Expected JSON Response:**
```json
{
  "merchant_name": "string | null",
  "purchase_date": "string | null",
  "currency": "string | null",
  "items": [
    {
      "description": "string",
      "qty": "number | null",
      "unit_price": "number | null",
      "line_total": "number | null"
    }
  ],
  "subtotal": "number | null",
  "tax": "number | null",
  "total": "number | null"
}
```

---

### Step 7: JSON Parsing & Validation
**File:** `app/services/openai_client.py` (lines 432-492)  
**Function:** `parse_receipts_from_model_output()`

**Process:**
1. Extract text from `response.output[0].content[0].text`
2. Clean markdown fences (```json ... ```)
3. Parse JSON with retry logic (up to 2 attempts)
4. Handle both single object and array responses
5. Validate structure (must be list, must have "items" field)

**Error Handling:**
- Retries with cleaned text if first parse fails
- Logs parse errors to `OpenAIRequestLog` with status="parse_error"
- Raises exception if all attempts fail

**Technologies:** Python `json`, custom retry logic

---

### Step 8: Post-Processing
**File:** `app/services/receipt_postprocessor.py`  
**Function:** `postprocess_receipt()`

**Input:** `Dict[str, Any]` (raw receipt from OpenAI)

**Processing:**
1. **Validation:** Checks numeric consistency (qty × unit_price ≈ line_total)
2. **Currency Detection:** Extracts from `raw_text` if missing (RM→MYR, ZRL, SR)
3. **Date Parsing:** Multi-format date parser (DD/MM/YY, MM/DD/YYYY, etc.)
4. **Confidence Scoring:** Calculates based on null field percentage
5. **Warnings:** Adds warnings for inconsistencies, missing fields

**Output:** `Dict[str, Any]` (enriched with warnings, confidence, parsed_date)

**Key Rule:** **NEVER calculates or fabricates values** - only validates and warns

**Technologies:** Python `datetime`, custom validation logic

---

### Step 9: Database Storage
**File:** `app/api/routes_receipts.py` (lines 166-179)

```python
new_receipt = Receipt(
    user_id=user.id,
    image_hash=image_hash,  # SHA256 of original bytes
    merchant_name=merchant_name,
    purchase_date=purchase_date,
    total_amount=total_amount,
    currency=currency,
    category=category,
    raw_json=raw_json_str,  # Full JSON from OpenAI + postprocessor
    raw_text=raw_text,
)
db.add(new_receipt)
db.commit()
```

**Storage:**
- Only **first receipt** per image is persisted (if multiple receipts in one image)
- All receipts are returned in API response, but only first has DB ID
- `raw_json` stores complete receipt dict (including warnings, confidence)

**Technologies:** SQLAlchemy ORM, SQLite

---

### Step 10: Response Formatting
**File:** `app/api/routes_receipts.py` (lines 259-268)

```python
return ParseReceiptsResponse(
    receipts=receipts,  # List[ReceiptOut]
    errors=errors,  # List[ParseError]
    total_files=total_files,
    processed_files=processed_files,
    error_count=error_count,
    started_at=started_at,
    finished_at=finished_at,
    processing_time_seconds=processing_time_seconds,
)
```

**Output:** JSON response with receipts, errors, and processing metrics

**Technologies:** Pydantic (response validation), FastAPI (automatic JSON serialization)

---

## Storage and Caching

### Database Technology
**SQLite** (via SQLAlchemy)  
**File:** `receipts_poc.db` (local file)  
**Connection:** `sqlite:///./receipts_poc.db` (configurable via `DATABASE_URL`)

### Database Tables/Models

#### `receipts` Table (Receipt Model)
```python
class Receipt(Base):
    id: Integer (PK, autoincrement)
    user_id: Integer (FK to users.id, indexed)
    image_hash: String(64) (SHA256 hex, indexed)
    merchant_name: String (nullable)
    purchase_date: String (nullable, ISO format)
    total_amount: Float (nullable)
    currency: String (nullable)
    category: String (nullable)
    raw_json: Text (nullable, full JSON from OpenAI)
    raw_text: Text (nullable, OCR text)
    created_at: DateTime (auto-set on insert)
```

#### Related Tables
- `users` - User accounts (relationship via `user_id`)
- `openai_request_logs` - API call logging (tokens, cost, status)
- `error_logs` - Error tracking

### Image Hash Calculation

**Location:** `app/api/routes_receipts.py` (line 63)

```python
image_hash = hashlib.sha256(image_bytes).hexdigest()
```

**Key Points:**
- Hash computed on **original** `image_bytes` (before preprocessing)
- Uses SHA256 algorithm (64 hex characters)
- Hash is **per-user** (same image for different users = different cache entries)

### Cache Lookup Logic

**Location:** `app/api/routes_receipts.py` (lines 66-69)

```python
existing_receipt = db.query(Receipt).filter(
    Receipt.user_id == user.id,
    Receipt.image_hash == image_hash
).first()
```

**Cache Decision:**
- **Per-user scope:** Each user has their own cache (same image, different users = separate entries)
- **Exact match:** Hash must match exactly (byte-per-byte identical)
- **Query:** Single SQL query with indexed columns (fast lookup)

**Cache Hit Scenario:**
- Returns existing `Receipt` from database
- Parses `raw_json` to extract warnings, confidence
- Creates `ReceiptOut` with `source="cache"`
- Logs cache hit to `OpenAIRequestLog` (0 tokens, 0 cost)
- **No OpenAI API call** (saves cost and latency)

**Cache Miss Scenario:**
- Proceeds with full pipeline (preprocessing → OpenAI → postprocessing → storage)
- Stores new receipt with computed hash
- Returns `ReceiptOut` with `source="openai"`

---

## OpenAI / OCR Integration

### Module & Function
**File:** `app/services/openai_client.py`  
**Function:** `parse_receipt_with_vision()`

### Client Library
**Official OpenAI Python SDK:** `openai>=1.12.0`  
**API Format:** Responses API (new format, not legacy ChatCompletion)

```python
from openai import OpenAI
client = OpenAI(api_key=settings.OPENAI_API_KEY)
response = client.responses.create(...)
```

### Vision Prompt

**Source File:** `app/services/prompt_templates.py`  
**Variable:** `VISION_RECEIPT_PROMPT`

**Key Characteristics:**
- OCR-focused (character-level accuracy)
- No auto-correction of spelling
- No calculation of totals (only extract printed values)
- Emphasizes exact transcription
- Returns single JSON object (not array)

**Import:** `from app.services.prompt_templates import VISION_RECEIPT_PROMPT`

### What is Sent to OpenAI

**Image Format:**
- Format: JPEG
- Encoding: Base64 data URI
- Preprocessing: Yes (OpenCV pipeline: resize, grayscale, CLAHE, Otsu, sharpen)

**Request Structure:**
```python
{
    "model": "gpt-4o-mini",  # From settings.OPENAI_VISION_MODEL
    "input": [
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": VISION_RECEIPT_PROMPT},
                {"type": "input_image", "image_url": "data:image/jpeg;base64,..."}
            ]
        }
    ],
    "max_output_tokens": 1500,  # From settings.OPENAI_VISION_MAX_OUTPUT_TOKENS
    "metadata": {"source": "vision", "pipeline": "image_to_json"}
}
```

**Model:** `gpt-4o-mini` (default, configurable)

### Expected JSON Response

**Structure:**
```json
{
  "merchant_name": "string | null",
  "purchase_date": "string | null",
  "currency": "string | null",
  "items": [
    {
      "description": "string",
      "qty": "number | null",
      "unit_price": "number | null",
      "line_total": "number | null"
    }
  ],
  "subtotal": "number | null",
  "tax": "number | null",
  "total": "number | null"
}
```

**Parsing:**
- Handles both single object and array responses
- Wraps single object in list for consistency
- Cleans markdown fences (```json ... ```)
- Retries on parse errors (up to 2 attempts)

**Mapping to Internal Models:**
- `merchant_name` → `Receipt.merchant_name`
- `purchase_date` → `Receipt.purchase_date`
- `total` / `total_amount` → `Receipt.total_amount`
- `currency` → `Receipt.currency`
- `items[]` → Parsed to `ReceiptItem[]` via `_parse_items_from_json()`
- Full dict → Stored in `Receipt.raw_json` (JSON string)

### Local OCR Libraries
**None** - The system uses **only OpenAI Vision** for OCR. No PaddleOCR, Tesseract, or other local OCR engines.

---

## Technology Stack Summary

### Web Framework
**FastAPI** (`fastapi>=0.104.0`)
- **Location:** `app/api/routes_receipts.py`, `app/main.py`
- **Role:** HTTP request handling, dependency injection, automatic OpenAPI docs
- **Key Features:** Async endpoints, automatic request/response validation

### ORM / Database Layer
**SQLAlchemy** (`sqlalchemy>=2.0.0`) + **SQLite**
- **Location:** `app/db/session.py`, `app/models/receipt.py`
- **Role:** Database abstraction, ORM models, session management
- **Database:** SQLite (file-based, `receipts_poc.db`)
- **Key Features:** Declarative models, relationship mapping, indexed queries

### OCR / Vision Stack
**OpenAI Vision API** (via `openai>=1.12.0`)
- **Location:** `app/services/openai_client.py`
- **Role:** Receipt text extraction and structured data parsing
- **Model:** `gpt-4o-mini` (configurable)
- **API:** Responses API (new format)
- **No Local OCR:** System relies entirely on OpenAI Vision (no Tesseract, PaddleOCR, etc.)

### Image Processing Stack

**OpenCV** (`opencv-python-headless>=4.10.0`)
- **Location:** `app/services/image_preprocessor.py`
- **Role:** Production-grade preprocessing for OCR accuracy
- **Operations:** Resize, grayscale, CLAHE, Otsu binarization, sharpening
- **Output:** Optimized JPEG (quality=80)

**NumPy** (`numpy>=1.24.0`)
- **Location:** `app/services/image_preprocessor.py`
- **Role:** Array operations for image processing
- **Usage:** Buffer conversion, array manipulation

**Pillow** (`pillow>=10.0.0`) - Legacy
- **Location:** `app/services/image_optimizer.py` (not currently used)
- **Role:** Previously used for image optimization (replaced by OpenCV)

### Caching / Hashing
**SHA256** (Python `hashlib`)
- **Location:** `app/api/routes_receipts.py` (line 63)
- **Role:** Image deduplication, cache key generation
- **Scope:** Per-user (same image, different users = separate cache entries)
- **Storage:** `Receipt.image_hash` (String(64), indexed)

### Data Validation
**Pydantic** (`pydantic>=2.5.0`)
- **Location:** `app/schemas/receipt.py`, `app/core/config.py`
- **Role:** Request/response validation, settings management
- **Key Features:** Type validation, automatic serialization, OpenAPI schema generation

### Logging
**Python `logging`** + **SQLAlchemy Models**
- **Location:** `app/models/logs.py` (OpenAIRequestLog, ErrorLog)
- **Role:** API call tracking, error logging, cost calculation
- **Storage:** Database tables (`openai_request_logs`, `error_logs`)

### Error Handling
**Custom Exception Handling** + **Logging Service**
- **Location:** `app/services/logging_service.py`, `app/api/routes_receipts.py`
- **Role:** Error capture, logging to database, user-friendly error messages
- **Strategy:** Continue processing other files on error, return errors in response

---

## Key Code Snippets

### Main Endpoint
```python
# app/api/routes_receipts.py:28-34
@router.post("/receipts/parse", response_model=ParseReceiptsResponse)
async def parse_receipts(
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
    user: User = Depends(get_or_create_user_by_phone)
)
```

### Cache Check
```python
# app/api/routes_receipts.py:63-69
image_hash = hashlib.sha256(image_bytes).hexdigest()
existing_receipt = db.query(Receipt).filter(
    Receipt.user_id == user.id,
    Receipt.image_hash == image_hash
).first()
```

### OpenAI Vision Call
```python
# app/services/openai_client.py:400-423
response = client.responses.create(
    model=settings.OPENAI_VISION_MODEL,
    input=[{
        "role": "user",
        "content": [
            {"type": "input_text", "text": VISION_RECEIPT_PROMPT},
            {"type": "input_image", "image_url": f"data:image/jpeg;base64,{image_base64}"}
        ]
    }],
    max_output_tokens=settings.OPENAI_VISION_MAX_OUTPUT_TOKENS
)
```

### Image Preprocessing
```python
# app/services/image_preprocessor.py:43-91
def preprocess_image_for_vision(image_bytes: bytes) -> bytes:
    img = _load_image_from_bytes(image_bytes)
    img = _resize_for_vision(img)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    cl = clahe.apply(gray)
    _, th = cv2.threshold(cl, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    sharp = cv2.filter2D(th, -1, kernel)
    ok, buf = cv2.imencode(".jpg", sharp, encode_params)
    return buf.tobytes()
```

---

## Summary

The receipt processing pipeline is a **synchronous, server-side flow** that:
1. Receives image uploads via FastAPI
2. Computes SHA256 hash for caching (per-user)
3. Preprocesses images with OpenCV for OCR accuracy
4. Calls OpenAI Vision API with OCR-focused prompt
5. Parses and validates JSON response
6. Post-processes data (validation, currency detection, date parsing)
7. Stores results in SQLite database
8. Returns structured response with receipts and processing metrics

**No streaming, no background tasks, no local OCR** - everything happens synchronously within the HTTP request lifecycle.

