# Receipt Parser Engine

A SaaS-ready receipt parsing API built with FastAPI, PaddleOCR, and Local LLM (Ollama). This service extracts structured data from receipt images using a free, local pipeline: OCR for text extraction and a local LLM for structured parsing.

## Features

- **PaddleOCR Integration**: Free, local OCR for text extraction from receipt images
- **Local LLM Support**: Uses Ollama or other GPT4FREE-style HTTP-based LLM services (default: llama3.1)
- **Strict Validation**: Arithmetic checks and consistency validation
- **Multi-tenant Ready**: API key-based tenant resolution and rate limiting hooks
- **RESTful API**: Clean JSON API with OpenAPI documentation
- **Web Interface**: Simple HTML frontend for testing and demos
- **OpenAI Support (Optional)**: OpenAI GPT-4o Vision client is available but disabled by default (can be re-enabled via configuration)

## Project Structure

```
receipt-parser-engine/
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI application entry point
│   ├── models.py            # Pydantic models for Request/Response
│   ├── schemas.py           # JSON schema definitions
│   ├── config.py            # Application settings
│   ├── deps.py              # FastAPI dependencies (auth, rate limiting)
│   └── services/
│       ├── __init__.py
│       ├── ocr_local.py         # PaddleOCR service for text extraction
│       ├── local_llm_client.py   # Local LLM client (Ollama/GPT4FREE-style)
│       ├── llm_client.py        # OpenAI GPT-4o Vision client (disabled by default)
│       └── validation.py        # Business logic validation
├── templates/
│   └── upload_multiple.html # Web interface
├── static/                  # Static files (CSS, JS)
├── tests/
│   └── test_receipt_api.py  # API tests
├── requirements.txt
└── README.md
```

## Setup

### 1. Install Dependencies

```bash
pip install -r requirements.txt
```

### 2. Set Up Local LLM (Ollama)

Install and run Ollama with a suitable model:

```bash
# Install Ollama (if not already installed)
# Visit https://ollama.ai for installation instructions

# Pull a model (e.g., llama3.1)
ollama pull llama3.1

# Start Ollama server (usually runs automatically)
# Default URL: http://localhost:11434
```

### 3. Set Environment Variables

```bash
# Local LLM Configuration (default)
export LLM_PROVIDER="local"  # Options: "local", "openai"
export OLLAMA_BASE_URL="http://localhost:11434"  # Default: http://localhost:11434
export OLLAMA_MODEL="llama3.1"  # Default: llama3.1

# Optional - Rate Limiting
export RATE_LIMIT_REQUESTS_PER_MINUTE="60"  # Default: 60
export RATE_LIMIT_REQUESTS_PER_HOUR="1000"  # Default: 1000

# Optional - OpenAI (only needed if LLM_PROVIDER="openai")
export OPENAI_API_KEY="your-openai-api-key-here"
export OPENAI_MODEL="gpt-4o"  # Default: gpt-4o
export OPENAI_MAX_TOKENS="4096"  # Default: 4096
export OPENAI_TEMPERATURE="0.1"  # Default: 0.1
```

### 4. Run the Server

```bash
# Development
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

# Or using Python
python -m app.main
```

The API will be available at:
- Web Interface: http://localhost:8000/
- API Docs: http://localhost:8000/docs
- Health Check: http://localhost:8000/health

## API Usage

### Parse Receipts

**Endpoint:** `POST /api/parse`

**Request:**
```bash
curl -X POST "http://localhost:8000/api/parse" \
  -H "X-Api-Key: your-api-key" \
  -F "files=@receipt1.png" \
  -F "files=@receipt2.jpg"
```

**Response:**
```json
[
  {
    "merchant_name": "Example Store",
    "merchant_address": "123 Main St",
    "date": "2024-01-15",
    "time": "14:30",
    "currency": "USD",
    "subtotal": 100.00,
    "tax": 10.00,
    "service_charge": 0.00,
    "total": 110.00,
    "items": [
      {
        "description": "Product Name",
        "qty": 2.0,
        "unit_price": 50.00,
        "line_total": 100.00
      }
    ],
    "payments": [
      {
        "method": "Credit Card",
        "amount": 110.00,
        "last4": "1234",
        "card_type": "Visa"
      }
    ],
    "raw_text": "Example Store\n123 Main St\n...",
    "warnings": [],
    "valid": true,
    "confidence": 1.0
  }
]
```

### Health Check

**Endpoint:** `GET /health`

```bash
curl http://localhost:8000/health
```

## Receipt Schema

The API returns receipts in the following structure:

- **merchant_name**: Store/business name
- **merchant_address**: Store address
- **date**: Receipt date (string)
- **time**: Receipt time (string)
- **currency**: Currency code (USD, EUR, ILS, etc.)
- **subtotal**: Subtotal amount
- **tax**: Tax amount
- **service_charge**: Service charge amount
- **total**: Total amount
- **items**: Array of receipt items
  - **description**: Item name/description
  - **qty**: Quantity
  - **unit_price**: Price per unit
  - **line_total**: Total for this line
- **payments**: Array of payment methods
  - **method**: Payment method (e.g., "Credit Card", "Cash")
  - **amount**: Payment amount
  - **last4**: Last 4 digits of card (if applicable)
  - **card_type**: Card type (if applicable)
- **raw_text**: Raw text extracted from receipt
- **warnings**: Array of validation warnings
- **valid**: Boolean indicating if receipt passed validation
- **confidence**: Confidence score (0.0 to 1.0)

## Validation

The service performs automatic validation:

1. **Arithmetic Checks**: Verifies that `subtotal + tax + service_charge ≈ total`
2. **Item Totals**: Checks that sum of items matches subtotal
3. **Line Item Math**: Validates `qty × unit_price = line_total` for each item
4. **Currency Inference**: Automatically detects currency from symbols in raw text

Receipts with validation issues will have:
- `valid: false`
- `confidence: 0.6` (instead of 1.0)
- Warnings array populated with specific issues

## Rate Limiting

Rate limiting is enforced per tenant (identified by `X-Api-Key` header):

- Default: 60 requests per minute
- Default: 1000 requests per hour

When rate limit is exceeded, the API returns `429 Too Many Requests`.

**Note:** Current implementation uses in-memory storage. For production, replace with Redis or a database-backed solution.

## Multi-tenant Architecture

The service is designed for multi-tenant SaaS:

1. **Tenant Resolution**: `X-Api-Key` header identifies the tenant
2. **Rate Limiting**: Per-tenant rate limits
3. **Billing Hooks**: Structure ready for per-call or subscription billing
4. **Isolation**: Each tenant's requests are tracked separately

**TODO for Production:**
- Implement API key validation against database
- Add Redis for distributed rate limiting
- Integrate billing system
- Add tenant-specific configuration

## Testing

Run tests with pytest:

```bash
pytest tests/
```

Tests include:
- Health check endpoint
- Receipt parsing with valid data
- Receipt parsing with arithmetic errors
- Multiple receipt processing
- Currency inference
- Validation logic

## Development

### Adding New Features

1. **New Endpoints**: Add to `app/main.py`
2. **New Models**: Add to `app/models.py`
3. **New Services**: Add to `app/services/`
4. **Configuration**: Update `app/config.py`

### LLM Prompt Configuration

The prompt in `app/services/local_llm_client.py` is carefully designed to:
- Prevent hallucination (only extract visible data from OCR text)
- Return strict JSON (no markdown, no explanations)
- Handle missing data gracefully (use null)
- Preserve decimal formatting

Modify `build_receipt_prompt_from_ocr()` in `local_llm_client.py` to adjust parsing behavior.

### Switching Between LLM Providers

To switch back to OpenAI GPT-4o Vision:
1. Set `LLM_PROVIDER="openai"` in environment variables
2. Set `OPENAI_API_KEY` to your API key
3. Update `app/main.py` to use `analyze_receipt_image()` from `llm_client.py` instead of the OCR+Local LLM pipeline

The OpenAI client code is preserved in `app/services/llm_client.py` for future use.

## License

MIT

## Support

For issues and questions, please open an issue on the repository.

