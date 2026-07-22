"""
Authentication API routes: /auth/register, /auth/login, /auth/verify, /auth/me
"""

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.orm import Session
import logging
from typing import Optional, Dict, Any

from app.database.connection import get_db
from app.schemas import (
    UserCreate,
    UserLogin,
    UserResponse,
    ForgotPasswordRequest,
    RefreshTokenRequest,
    LogoutRequest,
)
from app.services.auth_service import AuthService
from app.middleware.auth import get_current_user
from app.models import User

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth", tags=["Authentication"])

def _extract_request_info(request: Request) -> Dict[str, Any]:
    """Extract client info for audit logging."""
    return {
        "ip": request.client.host if request.client else "unknown",
        "user_agent": request.headers.get("user-agent", "unknown"),
    }

# ============================================================================
# ENDPOINTS
# ============================================================================


@router.post(
    "/register",
    response_model=dict,
    status_code=status.HTTP_201_CREATED,
    summary="Register a new user",
    description="Create a new PKOS user account"
)
def register(
    user_create: UserCreate,
    request: Request,
    db: Session = Depends(get_db)
):
    """
    Register a new user account.

    **Request Body:**
    - email: valid email address
    - username: 3-150 characters
    - password: minimum 8 characters
    - full_name: optional

    **Returns:**
    - User details and verification token
    """
    request_info = _extract_request_info(request)
    try:
        user_response, token = AuthService.register_user(db, user_create, request_info)
        return {
            "success": True,
            "data": {
                "user": user_response,
                "token": token,
            },
            "message": "User registered successfully"
        }
    except ValueError:
        # Generic error message to prevent user enumeration
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Registration failed"
        )
    except Exception as e:
        logger.error(f"Registration error: {e}", extra={"email": user_create.email, "ip": request_info["ip"]})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Registration failed"
        )


@router.post(
    "/login",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    summary="Login to PKOS",
    description="Authenticate with email and password"
)
def login(
    credentials: UserLogin,
    request: Request,
    db: Session = Depends(get_db)
):
    """
    Login with email and password.

    **Request Body:**
    - email: registered email
    - password: account password

    **Returns:**
    - token: JWT access token
    - refreshToken: JWT for token refresh
    - user: logged-in user details
    """
    request_info = _extract_request_info(request)
    try:
        user, token_response = AuthService.login(db, credentials.email, credentials.password, request_info)
        return {
            "success": True,
            "data": {
                "user": UserResponse.model_validate(user),
                "token": token_response.access_token,
                "refreshToken": token_response.refresh_token,
            },
            "message": "Login successful"
        }
    except ValueError:
        # Generic error message to prevent user enumeration
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password"
        )
    except Exception as e:
        logger.error(f"Login error: {e}", extra={"email": credentials.email, "ip": request_info["ip"]})
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Incorrect email or password"
        )


@router.post(
    "/refresh",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    summary="Refresh access token",
    description="Get a new access token using refresh token"
)
def refresh_token(
    body: RefreshTokenRequest,
    db: Session = Depends(get_db)
):
    """
    Refresh an expired access token.

    **Request Body:**
    - refreshToken: valid refresh token

    **Returns:**
    - New access and refresh tokens
    """
    try:
        token_response = AuthService.refresh_access_token(db, body.refreshToken)
        return {
            "success": True,
            "data": {
                "token": token_response.access_token,
                "refreshToken": token_response.refresh_token,
            },
            "message": "Token refreshed successfully",
        }
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed"
        )
    except Exception as e:
        logger.error(f"Token refresh error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Token refresh failed"
        )


@router.get(
    "/verify",
    response_model=dict,
    summary="Verify current session",
    description="Get current user info from token (query param)"
)
def verify_session(
    token: str,
    db: Session = Depends(get_db)
):
    """
    Verify that the provided token is valid and get user info.

    **Query Parameters:**
    - token: JWT access token

    **Returns:**
    - Current user details
    """
    user = AuthService.verify_session(db, token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    return {
        "success": True,
        "data": {"user": UserResponse.model_validate(user)},
        "message": "Token verified",
    }


@router.get(
    "/me",
    response_model=dict,
    summary="Get current user profile (via Bearer token)",
    description="Get current authenticated user info from Authorization header"
)
def get_me(
    current_user: User = Depends(get_current_user),
):
    """
    Get current user profile using Bearer token in Authorization header.

    **Headers:**
    - Authorization: Bearer <token>

    **Returns:**
    - Current user details
    """
    return {
        "success": True,
        "data": {"user": UserResponse.model_validate(current_user)},
        "message": "Authenticated user fetched",
    }


@router.post(
    "/logout",
    status_code=status.HTTP_200_OK,
    summary="Logout user",
    description="Invalidate current session"
)
def logout(
    body: LogoutRequest,
    db: Session = Depends(get_db)
):
    """
    Logout the current user by invalidating their session.

    **Request Body:**
    - refreshToken: optional refresh token to blacklist

    **Returns:**
    - Logout confirmation
    """
    if not body.refreshToken:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token is required"
        )

    try:
        success = AuthService.logout(db, body.refreshToken)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed",
        )
    if success:
        return {"success": True, "message": "Logout successful"}


@router.post(
    "/forgot-password",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    summary="Request password recovery",
    description="Initiate password recovery flow. Returns a generic message to prevent user enumeration."
)
def forgot_password(
    body: ForgotPasswordRequest,
    db: Session = Depends(get_db)
):
    """
    Request a password reset link.
    Always returns a generic message to prevent email enumeration.
    """
    email = body.email.strip().lower()
    user = db.query(User).filter(User.email == email).first()
    if user:
        logger.info(f"PASSWORD_RESET_REQUESTED: Send reset link to {email} (User ID: {user.id})")
    else:
        logger.warning(f"PASSWORD_RESET_REQUESTED: Non-existent email reset attempted: {email}")

    return {
        "success": True,
        "message": "If that email is registered, you'll receive a reset link"
    }
