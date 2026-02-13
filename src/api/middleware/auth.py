"""
API Key Authentication Middleware
EPIC-19 API Contract v1.1.0 - Phase 1 (Simple .env-based auth)

For internal use, no database needed - just check against .env:
    API_SECRET_KEY=your_api_key_here

Usage:
    from src.api.middleware import verify_api_key

    @router.get("/protected")
    async def protected_endpoint(api_key: str = Depends(verify_api_key)):
        return {"message": "Authenticated!"}
"""

import os
import re
import logging
from typing import Optional

from fastapi import Request, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from src.api.models.response import wrap_error, ErrorCodes

logger = logging.getLogger(__name__)

# Security scheme for OpenAPI documentation
security = HTTPBearer(auto_error=False)

# API Key pattern: sk_live_xxx or sk_test_xxx (32 alphanumeric chars after prefix)
API_KEY_PATTERN = re.compile(r"^sk_(live|test)_[a-zA-Z0-9]{32}$")


async def verify_api_key(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)
) -> str:
    """
    Verify API key from Authorization header.

    Phase 1 Implementation:
    - Simple .env-based authentication
    - No database required
    - Supports sk_live_xxx and sk_test_xxx formats

    Args:
        request: FastAPI Request object
        credentials: Extracted Bearer token from Authorization header

    Returns:
        str: The validated API key

    Raises:
        HTTPException: 401 if authentication fails

    Usage:
        @router.get("/sessions")
        async def list_sessions(api_key: str = Depends(verify_api_key)):
            # api_key is guaranteed to be valid here
            ...
    """
    # Skip auth for health endpoints (they should be public)
    if request.url.path.startswith("/api/v1/health"):
        return "health_check"

    # Check if credentials were provided
    if not credentials:
        logger.warning(f"Missing API key for {request.method} {request.url.path}")
        raise HTTPException(
            status_code=401,
            detail=wrap_error(
                ErrorCodes.AUTHENTICATION_REQUIRED,
                "API key required. Use header: Authorization: Bearer sk_live_xxx",
                request
            )
        )

    token = credentials.credentials

    # Validate key format
    if not API_KEY_PATTERN.match(token):
        logger.warning(f"Invalid API key format attempted: {token[:10]}...")
        raise HTTPException(
            status_code=401,
            detail=wrap_error(
                ErrorCodes.INVALID_API_KEY_FORMAT,
                "API key must match format: sk_live_xxx or sk_test_xxx (32 alphanumeric chars)",
                request
            )
        )

    # Get expected key from environment
    expected_key = os.getenv("API_SECRET_KEY", "")

    if not expected_key:
        # No key configured - allow in development, block in production
        env = os.getenv("ENV", "development")
        if env == "production":
            logger.error("API_SECRET_KEY not configured in production!")
            raise HTTPException(
                status_code=500,
                detail=wrap_error(
                    ErrorCodes.INTERNAL_ERROR,
                    "Server configuration error",
                    request
                )
            )
        else:
            # Development mode - warn but allow
            logger.warning("API_SECRET_KEY not set - allowing request in development mode")
            return token

    # Validate the key
    if token != expected_key:
        logger.warning(f"Invalid API key attempted from {request.client.host if request.client else 'unknown'}")
        raise HTTPException(
            status_code=401,
            detail=wrap_error(
                ErrorCodes.INVALID_API_KEY,
                "Invalid API key",
                request
            )
        )

    # Log successful auth (without exposing the key)
    key_type = "live" if "_live_" in token else "test"
    logger.debug(f"Authenticated with {key_type} key for {request.method} {request.url.path}")

    return token


async def get_optional_api_key(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)
) -> Optional[str]:
    """
    Optional API key validation - returns None if no key provided.

    Use this for endpoints that support both authenticated and anonymous access.

    Args:
        request: FastAPI Request object
        credentials: Optional Bearer token

    Returns:
        Optional[str]: The API key if valid, None if not provided

    Raises:
        HTTPException: 401 only if key is provided but invalid
    """
    if not credentials:
        return None

    # If credentials are provided, they must be valid
    return await verify_api_key(request, credentials)


def generate_api_key(environment: str = "test") -> str:
    """
    Generate a new API key (for administrative use).

    Args:
        environment: "live" or "test"

    Returns:
        str: New API key in format sk_{env}_{32_chars}

    Note:
        This is a utility function. In production, keys should be
        generated and stored securely (e.g., in a secrets manager).
    """
    import secrets

    if environment not in ("live", "test"):
        raise ValueError("Environment must be 'live' or 'test'")

    random_part = secrets.token_hex(16)  # 32 hex chars
    return f"sk_{environment}_{random_part}"


# =============================================================================
# Request ID Middleware Helper
# =============================================================================

import uuid
import time
from starlette.middleware.base import BaseHTTPMiddleware


class RequestContextMiddleware(BaseHTTPMiddleware):
    """
    Middleware to add request context (request_id, timing).

    This middleware:
    1. Generates or extracts request_id from X-Request-ID header
    2. Tracks request processing time
    3. Adds standard headers to response

    Usage:
        app.add_middleware(RequestContextMiddleware)
    """

    async def dispatch(self, request: Request, call_next):
        # Generate or use provided request ID
        request_id = request.headers.get(
            "X-Request-ID",
            f"req_{uuid.uuid4().hex[:12]}"
        )
        request.state.request_id = request_id

        # Track timing
        start_time = time.time()

        # Process request
        response = await call_next(request)

        # Calculate processing time
        processing_time_ms = int((time.time() - start_time) * 1000)

        # Add standard headers
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Processing-Time-Ms"] = str(processing_time_ms)

        return response
