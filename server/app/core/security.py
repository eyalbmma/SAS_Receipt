"""
User identity and security dependencies.
Uses phone number header for POC user identification.
"""
from typing import Optional
from fastapi import Header, HTTPException, Depends
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.user import User


def validate_phone(phone: str) -> bool:
    """
    Simple phone validation for POC.
    Checks that phone is non-empty and has minimum length.
    """
    if not phone or len(phone.strip()) < 5:
        return False
    # Optional: check for + and digits pattern
    phone_clean = phone.strip()
    if phone_clean.startswith("+") and phone_clean[1:].isdigit():
        return True
    # Also allow digits only (for simplicity in POC)
    if phone_clean.isdigit() and len(phone_clean) >= 5:
        return True
    return False


async def get_or_create_user_by_phone(
    x_user_phone: Optional[str] = Header(None, alias="X-User-Phone"),
    db: Session = Depends(get_db)
) -> User:
    """
    FastAPI dependency that:
    1. Reads phone number from X-User-Phone header
    2. Validates the phone number
    3. Gets or creates a User record
    4. Returns the User object
    
    This is a POC implementation - no OTP verification.
    """
    if not x_user_phone:
        raise HTTPException(
            status_code=400,
            detail="Missing X-User-Phone header"
        )
    
    if not validate_phone(x_user_phone):
        raise HTTPException(
            status_code=400,
            detail="Invalid X-User-Phone header. Must be a valid phone number (e.g., +15551234567 or at least 5 digits)"
        )
    
    # Normalize phone number (strip whitespace)
    phone = x_user_phone.strip()
    
    # Query for existing user
    user = db.query(User).filter(User.external_id == phone).first()
    
    if user:
        return user
    
    # Create new user
    new_user = User(
        external_id=phone,
        plan="free",
        free_receipts_used=0
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    
    return new_user

