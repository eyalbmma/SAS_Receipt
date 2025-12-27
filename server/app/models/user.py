"""
SQLAlchemy User model.
"""
from sqlalchemy import Column, Integer, String, DateTime
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship

from app.db.session import Base


class User(Base):
    """User model representing a user identified by phone number."""
    
    __tablename__ = "users"
    
    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    external_id = Column(String, unique=True, index=True, nullable=False)  # Phone number
    plan = Column(String, default="free", nullable=False)
    free_receipts_used = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    
    # Relationship to receipts
    receipts = relationship("Receipt", back_populates="user", cascade="all, delete-orphan")

