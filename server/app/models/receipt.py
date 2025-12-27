"""
SQLAlchemy Receipt model.
"""
from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, Text
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship

from app.db.session import Base


class Receipt(Base):
    """Receipt model storing parsed receipt data."""
    
    __tablename__ = "receipts"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    image_hash = Column(String(64), index=True, nullable=False)  # SHA256 hash of processed image (64 hex chars)
    # Filename fields
    # uploaded_filename: the filename from this specific upload (for now identical to original_filename
    #                    because we no longer create duplicate rows)
    # original_filename: the filename from the FIRST successful upload of this image_hash
    uploaded_filename = Column(Text, nullable=True)
    original_filename = Column(Text, nullable=True)

    # Duplicate tracking (for forward compatibility)
    # If duplicate_of_id is not null, this row is a duplicate of another receipt.
    # Current logic never creates such rows, but the column is available for legacy/future use.
    duplicate_of_id = Column(Integer, ForeignKey("receipts.id"), nullable=True)
    merchant_name = Column(String, nullable=True)
    purchase_date = Column(String, nullable=True)  # ISO date string
    total_amount = Column(Float, nullable=True)
    currency = Column(String, nullable=True)
    category = Column(String, nullable=True)
    raw_json = Column(Text, nullable=True)  # Full JSON response from OpenAI
    raw_text = Column(Text, nullable=True)  # Full OCR-like text extracted from receipt
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationship to user
    user = relationship("User", back_populates="receipts")

