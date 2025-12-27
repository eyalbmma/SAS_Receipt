"""
FastAPI main application entry point.
Refactored to use OpenAI Vision + SQLite for POC backend.
"""
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, FileResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.base import BaseHTTPMiddleware
from pathlib import Path
import os
import logging
from time import perf_counter

# POC backend imports
from app.core.config import get_settings
from app.db.session import Base, engine
from app.api.routes_receipts import router as receipts_router

# Import models to ensure they're registered with Base
from app.models import User, Receipt, ErrorLog, OpenAIRequestLog  # noqa: F401

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Get settings
try:
    settings = get_settings()
except (ValueError, Exception) as e:
    logger.error(f"Failed to load settings: {e}")
    raise

# Initialize FastAPI app
app = FastAPI(
    title=settings.API_TITLE,
    version=settings.API_VERSION,
    description=settings.API_DESCRIPTION
)


# Request logging middleware
class RequestLoggingMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        start_time = perf_counter()
        response = await call_next(request)
        duration = perf_counter() - start_time
        print(f"[REQ] {request.method} {request.url.path} -> {response.status_code} in {duration:.2f}s")
        return response


# Add request logging middleware (before CORS so it logs all requests)
app.add_middleware(RequestLoggingMiddleware)

# Configure CORS for frontend development
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Initialize database tables on startup
@app.on_event("startup")
async def startup_event():
    """Initialize database tables on application startup."""
    try:
        Base.metadata.create_all(bind=engine)
        logger.info("Database tables initialized successfully")
    except Exception as e:
        logger.error(f"Failed to initialize database: {e}")

# Setup templates and static files
templates_dir = os.path.join(os.path.dirname(__file__), "..", "templates")
static_dir = os.path.join(os.path.dirname(__file__), "static")  # app/static

# Create directories if they don't exist
os.makedirs(templates_dir, exist_ok=True)
os.makedirs(static_dir, exist_ok=True)

templates = Jinja2Templates(directory=templates_dir)

# Mount static files from app/static
if os.path.exists(static_dir):
    app.mount("/static", StaticFiles(directory=static_dir), name="static")


@app.get("/upload", response_class=FileResponse)
async def upload_page():
    """Serve the HTML upload page from static files."""
    html_path = Path(__file__).parent / "static" / "upload_multiple.html"
    return html_path


@app.get("/", response_class=HTMLResponse)
async def root_page(request: Request):
    """Serve the HTML upload page (legacy route using templates)."""
    return templates.TemplateResponse("upload_multiple.html", {"request": request})


# Include receipts router
app.include_router(receipts_router, prefix="")


@app.get("/health")
async def health_check():
    """Health check endpoint."""
    try:
        current_settings = get_settings()
        return {
            "status": "ok",
            "version": current_settings.API_VERSION,
            "free_limit": current_settings.FREE_RECEIPT_LIFETIME_LIMIT,
            "llm_provider": "openai_vision",
            "model": current_settings.OPENAI_VISION_MODEL
        }
    except Exception as e:
        logger.error(f"Health check failed: {e}")
        return {
            "status": "error",
            "error": str(e)
        }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)

