"""
Pydantic schemas for receipt API responses.
"""
from typing import List, Optional, Literal
from datetime import datetime
from pydantic import BaseModel, ConfigDict


class ReceiptItem(BaseModel):
    """Represents a single item on a receipt."""
    description: str
    qty: Optional[float] = None
    unit_price: Optional[float] = None
    line_total: Optional[float] = None
    original_line: Optional[str] = None  # Exact text line from receipt that this item was taken from
    low_confidence: Optional[bool] = None  # True if model is not sure about numeric accuracy


class ReceiptAnchors(BaseModel):
    """Anchors for FAST mode - candidate lines extracted from receipt."""
    merchant_line: Optional[str] = None
    date_line: Optional[str] = None
    total_line: Optional[str] = None
    currency_line: Optional[str] = None


class ReceiptFastOut(BaseModel):
    """Minimal schema for FAST mode responses."""
    raw_text: str
    anchors: Optional[ReceiptAnchors] = None
    low_confidence: bool = False
    mode: Literal["fast"] = "fast"


class ReceiptOut(BaseModel):
    """Receipt output schema for API responses."""
    id: Optional[int] = None
    merchant_name: Optional[str] = None
    purchase_date: Optional[str] = None
    date_raw: Optional[str] = None  # Original date string from receipt
    parsed_date: Optional[str] = None  # Parsed ISO date
    total_amount: Optional[float] = None
    currency: Optional[str] = None
    category: Optional[str] = None
    items: List[ReceiptItem] = []
    raw_text: Optional[str] = None  # Full OCR-like text extracted from receipt
    anchors: Optional[ReceiptAnchors] = None  # FAST mode anchors (merchant_line, date_line, total_line, currency_line)
    mode: Optional[str] = None  # Parse mode: "fast" or "vision"
    warnings: List[str] = []  # Warnings about inconsistencies or missing data
    confidence: Optional[str] = None  # "high" | "medium" | "low"
    created_at: Optional[str] = None
    # Raw text fields for numeric correction
    raw_subtotal_text: Optional[str] = None  # Exact text line containing subtotal
    raw_total_text: Optional[str] = None  # Exact text line containing total
    raw_tax_text: Optional[str] = None  # Exact text line containing tax/GST
    low_confidence: Optional[bool] = None  # True if model is not sure about numeric accuracy (internal debug field)
    source: Optional[str] = None  # "cache" or "openai"
    # User-friendly review flags
    needs_manual_review: bool = False  # True if receipt needs manual review
    review_reason: Optional[str] = None  # Human-readable reason for review
    # Duplicate / cache metadata
    status: Optional[str] = None  # "ok" | "duplicate" (for upload endpoint convenience)
    original_filename: Optional[str] = None  # Original filename uploaded by user (first successful upload)
    is_duplicate: bool = False  # True if this receipt has the same image_hash as an existing one
    # duplicate_of: ID of the original receipt this one is a duplicate of (for client convenience)
    duplicate_of: Optional[int] = None
    # Back-compat fields (still populated for now)
    existing_receipt_id: Optional[int] = None  # ID of existing receipt if is_duplicate is True
    existing_filename: Optional[str] = None  # Original filename of existing receipt if is_duplicate is True
    
    model_config = ConfigDict(from_attributes=True)  # For SQLAlchemy ORM


class UsageOut(BaseModel):
    """Usage information output schema."""
    plan: str
    free_receipts_used: int
    free_limit: int
    remaining_free: int


class ParseError(BaseModel):
    """Error information for a failed receipt parse."""
    filename: str
    error_message: str
    code: Optional[str] = None  # Error code (e.g., "image_contrast_too_low")
    details: Optional[dict] = None  # Additional error details (e.g., {"measured_contrast": 8.5})


class ParseReceiptsResponse(BaseModel):
    """Response schema for receipt parsing endpoint."""
    receipts: List[ReceiptOut]
    errors: List[ParseError]
    total_files: Optional[int] = None  # מספר הקבצים שביקשנו לנתח בבקשה
    processed_files: Optional[int] = None  # כמה קבצים עובדו בפועל (גם cache וגם חדשים)
    error_count: Optional[int] = None  # כמה שגיאות היו
    started_at: Optional[datetime] = None  # זמן תחילת העיבוד (UTC, ISO)
    finished_at: Optional[datetime] = None  # זמן סיום העיבוד (UTC, ISO)
    processing_time_seconds: Optional[float] = None  # זמן עיבוד בשניות
