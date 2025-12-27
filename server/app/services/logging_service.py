"""
Service for logging application errors to the database.
"""
from typing import Optional
from sqlalchemy.orm import Session
from app.models.logs import ErrorLog
from app.models.user import User
import traceback


def log_error(
    db: Session,
    user: Optional[User],
    filename: Optional[str],
    error: Exception,
    parse_mode: Optional[str] = None,
) -> None:
    """
    Log an error to the database.
    
    Args:
        db: Database session
        user: Optional user object
        filename: Optional filename where error occurred
        error: Exception object to log
    """
    try:
        user_phone = getattr(user, "external_id", None) if user else None
        
        error_log = ErrorLog(
            user_id=user.id if user else None,
            user_phone=user_phone,
            filename=filename,
            error_type=error.__class__.__name__,
            error_message=str(error),
            stack_trace="".join(
                traceback.format_exception(type(error), error, error.__traceback__)
            ),
            extra_context=f"parse_mode={parse_mode}" if parse_mode is not None else None,
        )
        db.add(error_log)
        db.commit()
    except Exception as log_err:
        # Best-effort logging: rollback and continue, don't break the main request
        db.rollback()
        # Don't crash the system if logging fails
        print(f"Failed to persist ErrorLog: {log_err}")

