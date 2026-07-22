"""
User profile API routes: /api/users/profile (protected)
"""

from fastapi import APIRouter, Depends
from app.schemas import UserResponse
from app.models import User
from app.middleware.auth import get_current_user
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/users", tags=["Users"])


@router.get(
    "/profile",
    response_model=dict,
    summary="Get current user profile (protected)",
    description="Returns the authenticated user's profile. Requires a valid Bearer token."
)
def get_user_profile(
    current_user: User = Depends(get_current_user),
):
    """
    Get current authenticated user's profile.

    **Headers:**
    - Authorization: Bearer <token>

    **Returns:**
    - User profile details

    **Errors:**
    - 401: Missing or invalid token
    """
    return {
        "success": True,
        "data": {"user": UserResponse.model_validate(current_user)}
    }
