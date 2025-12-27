"""
Usage tracking service for enforcing receipt limits.
"""
from sqlalchemy.orm import Session

from app.models.user import User
from app.core.config import Settings


def can_process_new_receipt(user: User, settings: Settings) -> bool:
    """
    Check if user can process a new receipt.
    
    Args:
        user: User object
        settings: Application settings
        
    Returns:
        True if user can process, False if limit reached
    """
    # TEMPORARILY DISABLED: Limit check removed - return True to allow unlimited receipts
    # To re-enable: uncomment the code below and remove the return True line
    return True
    
    # if user.plan != "free":
    #     return True  # Paid plans have no limit (for now)
    # 
    # return user.free_receipts_used < settings.FREE_RECEIPT_LIFETIME_LIMIT


def increment_usage_for_user(
    db: Session,
    user: User,
    processed_count: int = 1,
) -> None:
    """
    Increment the receipt usage counter for a user.
    
    Args:
        db: Database session
        user: User object (will be modified)
        processed_count: Number of receipts processed (default 1)
    """
    user.free_receipts_used += processed_count
    db.add(user)
    db.commit()
    db.refresh(user)

