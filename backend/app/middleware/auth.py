"""Authentication dependency helpers for protected routes."""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.database.connection import get_db
from app.models import User
from app.services.auth_service import AuthService

security = HTTPBearer(auto_error=False)


def get_current_user(
    token: str = None,
    bearer: HTTPAuthorizationCredentials = Depends(security),
    db: Session = Depends(get_db),
) -> User:
    """Resolve the currently authenticated user from a bearer token."""
    actual_token = token or (bearer.credentials if bearer else None)
    if not actual_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    user = AuthService.verify_session(db, actual_token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    return user
