"""
Standard Response Envelope Models
EPIC-19 API Contract v1.1.0

Critical Rule: Every endpoint MUST return the standard envelope.
Never return raw lists or bare objects.

Usage:
    from src.api.models import wrap_response, wrap_error

    @router.get("/sessions/{id}")
    async def get_session(id: str, request: Request):
        session = await get_session_by_id(id)
        return wrap_response(session.to_dict(), request)
"""

import uuid
from datetime import datetime
from typing import Any, Generic, List, Optional, TypeVar

from fastapi import Request
from pydantic import BaseModel, Field

# Generic type for response data
T = TypeVar("T")


class ResponseMeta(BaseModel):
    """
    Metadata included in every API response.

    Attributes:
        request_id: Unique identifier for this request (for debugging/tracing)
        timestamp: ISO 8601 timestamp of when the response was generated
        version: API version (e.g., "v1")
        processing_time_ms: Time taken to process the request in milliseconds
    """
    request_id: str = Field(..., description="Unique request identifier")
    timestamp: str = Field(..., description="ISO 8601 timestamp")
    version: str = Field(default="v1", description="API version")
    processing_time_ms: Optional[int] = Field(None, description="Processing time in ms")


class PaginationMeta(BaseModel):
    """
    Pagination metadata for list endpoints.

    Attributes:
        total: Total number of items across all pages
        page: Current page number (1-indexed)
        per_page: Number of items per page
        total_pages: Total number of pages
        has_next: Whether there is a next page
        has_prev: Whether there is a previous page
    """
    total: int = Field(..., description="Total number of items")
    page: int = Field(..., ge=1, description="Current page number")
    per_page: int = Field(..., ge=1, le=100, description="Items per page")
    total_pages: int = Field(..., ge=0, description="Total number of pages")
    has_next: bool = Field(..., description="Has next page")
    has_prev: bool = Field(..., description="Has previous page")


class ErrorDetail(BaseModel):
    """
    Detailed error information.

    Attributes:
        code: Machine-readable error code (e.g., "VALIDATION_ERROR")
        message: Human-readable error message
        details: Optional list of field-specific errors
        documentation_url: Optional link to error documentation
    """
    code: str = Field(..., description="Error code")
    message: str = Field(..., description="Human-readable error message")
    details: Optional[List[dict]] = Field(None, description="Field-specific errors")
    documentation_url: Optional[str] = Field(None, description="Documentation link")


class APIResponse(BaseModel, Generic[T]):
    """
    Standard success response envelope.

    All successful API responses MUST use this format:
    {
        "success": true,
        "data": { ... },
        "meta": { "request_id": "...", "timestamp": "...", "version": "v1" }
    }
    """
    success: bool = Field(default=True, description="Always true for success responses")
    data: Any = Field(..., description="Response payload")
    meta: ResponseMeta = Field(..., description="Response metadata")


class APIErrorResponse(BaseModel):
    """
    Standard error response envelope.

    All error API responses MUST use this format:
    {
        "success": false,
        "error": { "code": "...", "message": "...", "details": [...] },
        "meta": { "request_id": "...", "timestamp": "...", "version": "v1" }
    }
    """
    success: bool = Field(default=False, description="Always false for error responses")
    error: ErrorDetail = Field(..., description="Error details")
    meta: ResponseMeta = Field(..., description="Response metadata")


class PaginatedResponse(BaseModel, Generic[T]):
    """
    Standard paginated response envelope.

    {
        "success": true,
        "data": {
            "items": [...],
            "pagination": { "total": 100, "page": 1, ... }
        },
        "meta": { ... }
    }
    """
    success: bool = Field(default=True)
    data: dict = Field(..., description="Contains 'items' and 'pagination'")
    meta: ResponseMeta = Field(...)


# =============================================================================
# Helper Functions
# =============================================================================

def _get_request_id(request: Optional[Request] = None) -> str:
    """Get or generate request ID."""
    if request and hasattr(request, "state") and hasattr(request.state, "request_id"):
        return request.state.request_id
    return f"req_{uuid.uuid4().hex[:12]}"


def _get_timestamp() -> str:
    """Get current timestamp in ISO 8601 format."""
    return datetime.utcnow().isoformat() + "Z"


def wrap_response(
    data: Any,
    request: Optional[Request] = None,
    processing_time_ms: Optional[int] = None
) -> dict:
    """
    Wrap any data in the standard success envelope.

    Args:
        data: The response payload (dict, list, or any serializable object)
        request: FastAPI Request object (for request_id extraction)
        processing_time_ms: Optional processing time

    Returns:
        dict: Standard envelope with success=True

    Example:
        return wrap_response({"session_id": "ses_123", "status": "active"}, request)
    """
    return {
        "success": True,
        "data": data,
        "meta": {
            "request_id": _get_request_id(request),
            "timestamp": _get_timestamp(),
            "version": "v1",
            "processing_time_ms": processing_time_ms
        }
    }


def wrap_error(
    code: str,
    message: str,
    request: Optional[Request] = None,
    details: Optional[List[dict]] = None,
    documentation_url: Optional[str] = None
) -> dict:
    """
    Wrap error information in the standard error envelope.

    Args:
        code: Machine-readable error code (e.g., "VALIDATION_ERROR")
        message: Human-readable error message
        request: FastAPI Request object (for request_id extraction)
        details: Optional list of field-specific error details
        documentation_url: Optional link to error documentation

    Returns:
        dict: Standard envelope with success=False

    Example:
        return wrap_error(
            "VALIDATION_ERROR",
            "URL is required",
            request,
            details=[{"field": "url", "issue": "Field is required"}]
        )
    """
    # Auto-generate documentation URL if not provided
    if documentation_url is None:
        documentation_url = f"https://docs.contentengine.io/errors/{code}"

    return {
        "success": False,
        "error": {
            "code": code,
            "message": message,
            "details": details,
            "documentation_url": documentation_url
        },
        "meta": {
            "request_id": _get_request_id(request),
            "timestamp": _get_timestamp(),
            "version": "v1"
        }
    }


def wrap_paginated_response(
    items: List[Any],
    total: int,
    page: int,
    per_page: int,
    request: Optional[Request] = None,
    processing_time_ms: Optional[int] = None
) -> dict:
    """
    Wrap a list of items in the standard paginated response envelope.

    Args:
        items: List of items for the current page
        total: Total number of items across all pages
        page: Current page number (1-indexed)
        per_page: Number of items per page
        request: FastAPI Request object
        processing_time_ms: Optional processing time

    Returns:
        dict: Standard envelope with pagination metadata

    Example:
        sessions = get_sessions(page=1, limit=20)
        return wrap_paginated_response(
            items=[s.to_dict() for s in sessions],
            total=100,
            page=1,
            per_page=20,
            request=request
        )
    """
    total_pages = (total + per_page - 1) // per_page if per_page > 0 else 0

    return {
        "success": True,
        "data": {
            "items": items,
            "pagination": {
                "total": total,
                "page": page,
                "per_page": per_page,
                "total_pages": total_pages,
                "has_next": page < total_pages,
                "has_prev": page > 1
            }
        },
        "meta": {
            "request_id": _get_request_id(request),
            "timestamp": _get_timestamp(),
            "version": "v1",
            "processing_time_ms": processing_time_ms
        }
    }


# =============================================================================
# Error Code Constants
# =============================================================================

class ErrorCodes:
    """
    Standard error codes for the API.
    Use these constants instead of string literals.
    """
    # 400 Bad Request
    VALIDATION_ERROR = "VALIDATION_ERROR"
    INVALID_REQUEST = "INVALID_REQUEST"

    # 401 Unauthorized
    AUTHENTICATION_REQUIRED = "AUTHENTICATION_REQUIRED"
    INVALID_API_KEY = "INVALID_API_KEY"
    INVALID_API_KEY_FORMAT = "INVALID_API_KEY_FORMAT"

    # 403 Forbidden
    PERMISSION_DENIED = "PERMISSION_DENIED"

    # 404 Not Found
    RESOURCE_NOT_FOUND = "RESOURCE_NOT_FOUND"
    SESSION_NOT_FOUND = "SESSION_NOT_FOUND"
    CLIENT_NOT_FOUND = "CLIENT_NOT_FOUND"

    # 422 Unprocessable Entity
    CRAWL_BLOCKED = "CRAWL_BLOCKED"
    EXTRACTION_FAILED = "EXTRACTION_FAILED"
    CONFIG_INVALID = "CONFIG_INVALID"

    # 429 Too Many Requests
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"

    # 500 Internal Server Error
    INTERNAL_ERROR = "INTERNAL_ERROR"

    # 503 Service Unavailable
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"

    # 504 Gateway Timeout
    ANALYSIS_TIMEOUT = "ANALYSIS_TIMEOUT"
