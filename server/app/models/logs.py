"""
SQLAlchemy models for logging errors and OpenAI API requests.
"""
from sqlalchemy import Column, Integer, String, Text, DateTime, ForeignKey, Numeric
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship

from app.db.session import Base


class ErrorLog(Base):
    """Log model for storing application errors."""
    
    __tablename__ = "error_logs"
    
    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    user_phone = Column(String(50), nullable=True)
    filename = Column(String(255), nullable=True)
    error_type = Column(String(100), nullable=False)
    error_message = Column(Text, nullable=False)
    stack_trace = Column(Text, nullable=True)
    extra_context = Column(Text, nullable=True)


class OpenAIRequestLog(Base):
    """Log model for storing OpenAI API request details."""
    
    __tablename__ = "openai_request_logs"
    
    id = Column(Integer, primary_key=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    user_phone = Column(String(50), nullable=True)
    filename = Column(String(255), nullable=True)
    
    model = Column(String(100), nullable=True)
    endpoint = Column(String(50), nullable=True)
    status = Column(String(50), nullable=True)  # success, http_error, parse_error, cache_hit
    http_status_code = Column(Integer, nullable=True)
    
    prompt_tokens = Column(Integer, nullable=True)
    completion_tokens = Column(Integer, nullable=True)
    total_tokens = Column(Integer, nullable=True)
    usd_cost = Column(Numeric(10, 6), nullable=True)
    
    response_snippet = Column(Text, nullable=True)
    error_message = Column(Text, nullable=True)

