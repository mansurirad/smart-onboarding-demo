"""
API Models - Standard Response Envelope, Request Models, and Swagger Schemas
EPIC-19 API Contract v1.1.0
"""

from src.api.models.response import (
    ResponseMeta,
    APIResponse,
    APIErrorResponse,
    ErrorDetail,
    PaginationMeta,
    ErrorCodes,
    wrap_response,
    wrap_error,
    wrap_paginated_response,
)

from src.api.models.requests import (
    CreateSessionRequest,
    GenerateConfigRequest,
    PreviewConfigRequest,
    RegenerateStrategyRequest,
)

from src.api.models.responses import (
    HealthResponse,
    CreateSessionResponse,
    GetSessionResponse,
    ListSessionsResponse,
    ContactResponse,
    BrandResponse,
    ErrorResponse,
    AuthErrorResponse,
)

__all__ = [
    # Response envelope helpers
    "ResponseMeta",
    "APIResponse",
    "APIErrorResponse",
    "ErrorDetail",
    "PaginationMeta",
    "ErrorCodes",
    "wrap_response",
    "wrap_error",
    "wrap_paginated_response",
    # Request models
    "CreateSessionRequest",
    "GenerateConfigRequest",
    "PreviewConfigRequest",
    "RegenerateStrategyRequest",
    # Swagger response models
    "HealthResponse",
    "CreateSessionResponse",
    "GetSessionResponse",
    "ListSessionsResponse",
    "ContactResponse",
    "BrandResponse",
    "ErrorResponse",
    "AuthErrorResponse",
]
