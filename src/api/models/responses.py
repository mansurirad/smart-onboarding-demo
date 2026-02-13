"""
API Response Models for OpenAPI/Swagger Documentation
EPIC-19 API Contract v1.1.0

These typed response models enable Swagger to display proper response schemas
with examples. Use these as response_model parameters in FastAPI endpoints.
"""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict


# =============================================================================
# Meta Models
# =============================================================================

class ResponseMeta(BaseModel):
    """Metadata included in every API response."""
    request_id: str = Field(..., description="Unique request identifier for tracing", examples=["req_a1b2c3d4e5f6"])
    timestamp: str = Field(..., description="ISO 8601 timestamp", examples=["2024-01-15T10:30:00.000Z"])
    version: str = Field(default="v1", description="API version")
    processing_time_ms: Optional[int] = Field(None, description="Request processing time in milliseconds", examples=[42])


class PaginationInfo(BaseModel):
    """Pagination metadata for list endpoints."""
    total: int = Field(..., description="Total items across all pages", examples=[100])
    page: int = Field(..., description="Current page (1-indexed)", examples=[1])
    per_page: int = Field(..., description="Items per page", examples=[20])
    total_pages: int = Field(..., description="Total number of pages", examples=[5])
    has_next: bool = Field(..., description="More pages available", examples=[True])
    has_prev: bool = Field(..., description="Previous pages available", examples=[False])


class ErrorInfo(BaseModel):
    """Error details in error responses."""
    code: str = Field(..., description="Machine-readable error code", examples=["SESSION_NOT_FOUND"])
    message: str = Field(..., description="Human-readable error message", examples=["Session ses_abc123 not found"])
    details: Optional[List[Dict[str, Any]]] = Field(None, description="Additional error details")
    documentation_url: Optional[str] = Field(None, description="Link to error documentation", examples=["https://docs.contentengine.io/errors/SESSION_NOT_FOUND"])


# =============================================================================
# Health Response Models
# =============================================================================

class HealthData(BaseModel):
    """Health check response data."""
    status: str = Field(..., description="Service status", examples=["healthy"])
    version: str = Field(..., description="API version", examples=["1.0.0"])
    timestamp: str = Field(..., description="Current server time", examples=["2024-01-15T10:30:00.000Z"])
    environment: str = Field(..., description="Deployment environment", examples=["development"])


class HealthResponse(BaseModel):
    """Health check endpoint response."""
    model_config = ConfigDict(json_schema_extra={
        "example": {
            "success": True,
            "data": {
                "status": "healthy",
                "version": "1.0.0",
                "timestamp": "2024-01-15T10:30:00.000Z",
                "environment": "development"
            },
            "meta": {
                "request_id": "req_a1b2c3d4e5f6",
                "timestamp": "2024-01-15T10:30:00.000Z",
                "version": "v1"
            }
        }
    })
    success: bool = Field(default=True)
    data: HealthData
    meta: ResponseMeta


# =============================================================================
# Session Response Models
# =============================================================================

class SessionData(BaseModel):
    """Complete onboarding session data."""
    model_config = ConfigDict(extra="allow")

    session_id: str = Field(..., description="Unique session identifier", examples=["ses_a1b2c3d4"])
    url: str = Field(..., description="Website URL being analyzed", examples=["https://acme-corp.com"])
    status: str = Field(..., description="Session status: initiated, crawling, analyzing, complete, error", examples=["analyzing"])
    progress: int = Field(..., ge=0, le=100, description="Analysis progress percentage", examples=[65])
    current_step: str = Field(..., description="Current processing step", examples=["Analyzing brand voice..."])
    created_at: str = Field(..., description="Session creation timestamp", examples=["2024-01-15T10:00:00.000Z"])
    updated_at: Optional[str] = Field(None, description="Last update timestamp")
    error: Optional[str] = Field(None, description="Error message if status is 'error'")


class CreateSessionData(BaseModel):
    """Response data for session creation."""
    session_id: str = Field(..., description="Unique session identifier", examples=["ses_a1b2c3d4"])
    status: str = Field(..., description="Initial status (always 'crawling')", examples=["crawling"])
    url: str = Field(..., description="Normalized URL being analyzed", examples=["https://acme-corp.com"])
    created_at: str = Field(..., description="Creation timestamp", examples=["2024-01-15T10:00:00.000Z"])


class CreateSessionResponse(BaseModel):
    """Response for POST /api/v1/onboarding/sessions."""
    model_config = ConfigDict(json_schema_extra={
        "example": {
            "success": True,
            "data": {
                "session_id": "ses_a1b2c3d4",
                "status": "crawling",
                "url": "https://acme-corp.com",
                "created_at": "2024-01-15T10:00:00.000Z"
            },
            "meta": {
                "request_id": "req_f7984164e240",
                "timestamp": "2024-01-15T10:00:00.000Z",
                "version": "v1"
            }
        }
    })
    success: bool = Field(default=True)
    data: CreateSessionData
    meta: ResponseMeta


class GetSessionResponse(BaseModel):
    """Response for GET /api/v1/onboarding/sessions/{id}."""
    model_config = ConfigDict(json_schema_extra={
        "example": {
            "success": True,
            "data": {
                "session_id": "ses_a1b2c3d4",
                "url": "https://acme-corp.com",
                "status": "complete",
                "progress": 100,
                "current_step": "Analysis complete",
                "created_at": "2024-01-15T10:00:00.000Z",
                "contact_info": {
                    "company_name": "Acme Corporation",
                    "emails": ["hello@acme-corp.com"],
                    "phones": ["+1-555-123-4567"]
                },
                "brand_analysis": {
                    "industry": "Technology",
                    "niche": "SaaS",
                    "confidence": 0.85
                },
                "detected_language": "en"
            },
            "meta": {
                "request_id": "req_a1b2c3d4e5f6",
                "timestamp": "2024-01-15T10:30:00.000Z",
                "version": "v1"
            }
        }
    })
    success: bool = Field(default=True)
    data: SessionData
    meta: ResponseMeta


class SessionListItem(BaseModel):
    """Session summary for list view."""
    session_id: str = Field(..., examples=["ses_a1b2c3d4"])
    url: str = Field(..., examples=["https://acme-corp.com"])
    status: str = Field(..., examples=["complete"])
    progress: int = Field(..., examples=[100])
    created_at: str = Field(..., examples=["2024-01-15T10:00:00.000Z"])


class SessionListData(BaseModel):
    """Paginated session list data."""
    items: List[SessionListItem]
    pagination: PaginationInfo


class ListSessionsResponse(BaseModel):
    """Response for GET /api/v1/onboarding/sessions."""
    model_config = ConfigDict(json_schema_extra={
        "example": {
            "success": True,
            "data": {
                "items": [
                    {
                        "session_id": "ses_a1b2c3d4",
                        "url": "https://acme-corp.com",
                        "status": "complete",
                        "progress": 100,
                        "created_at": "2024-01-15T10:00:00.000Z"
                    },
                    {
                        "session_id": "ses_e5f6g7h8",
                        "url": "https://example.com",
                        "status": "analyzing",
                        "progress": 45,
                        "created_at": "2024-01-15T11:00:00.000Z"
                    }
                ],
                "pagination": {
                    "total": 2,
                    "page": 1,
                    "per_page": 20,
                    "total_pages": 1,
                    "has_next": False,
                    "has_prev": False
                }
            },
            "meta": {
                "request_id": "req_667a1c5f2de1",
                "timestamp": "2024-01-15T12:00:00.000Z",
                "version": "v1"
            }
        }
    })
    success: bool = Field(default=True)
    data: SessionListData
    meta: ResponseMeta


# =============================================================================
# Contact/Brand Response Models
# =============================================================================

class ContactInfo(BaseModel):
    """Extracted contact information."""
    company_name: Optional[str] = Field(None, examples=["Acme Corporation"])
    emails: List[str] = Field(default_factory=list, examples=[["hello@acme.com", "support@acme.com"]])
    phones: List[str] = Field(default_factory=list, examples=[["+1-555-123-4567"]])
    addresses: List[str] = Field(default_factory=list)
    social_links: Dict[str, str] = Field(default_factory=dict, examples=[{"linkedin": "https://linkedin.com/company/acme"}])


class ContactData(BaseModel):
    """Contact endpoint response data."""
    contact_info: Optional[ContactInfo] = None
    detected_language: Optional[str] = Field(None, examples=["en"])
    detected_dialect: Optional[Dict[str, Any]] = None


class ContactResponse(BaseModel):
    """Response for GET /api/v1/onboarding/sessions/{id}/contact."""
    model_config = ConfigDict(json_schema_extra={
        "example": {
            "success": True,
            "data": {
                "contact_info": {
                    "company_name": "Acme Corporation",
                    "emails": ["hello@acme.com", "support@acme.com"],
                    "phones": ["+1-555-123-4567"],
                    "addresses": ["123 Main St, San Francisco, CA"],
                    "social_links": {
                        "linkedin": "https://linkedin.com/company/acme",
                        "twitter": "https://twitter.com/acme"
                    }
                },
                "detected_language": "en",
                "detected_dialect": None
            },
            "meta": {
                "request_id": "req_a1b2c3d4e5f6",
                "timestamp": "2024-01-15T10:30:00.000Z",
                "version": "v1"
            }
        }
    })
    success: bool = Field(default=True)
    data: ContactData
    meta: ResponseMeta


class BrandVoice(BaseModel):
    """Brand voice characteristics."""
    primary_tone: str = Field(..., examples=["professional"])
    formality_level: int = Field(..., ge=1, le=5, examples=[4])
    sentence_complexity: str = Field(..., examples=["medium"])


class BrandAnalysis(BaseModel):
    """Brand analysis results."""
    company_name: Optional[str] = Field(None, examples=["Acme Corporation"])
    industry: Optional[str] = Field(None, examples=["Technology"])
    niche: Optional[str] = Field(None, examples=["SaaS / Cloud Computing"])
    target_audience: List[str] = Field(default_factory=list, examples=[["SMB owners", "IT managers"]])
    geographic_focus: List[str] = Field(default_factory=list, examples=[["North America", "Europe"]])
    usps: List[str] = Field(default_factory=list, description="Unique Selling Propositions")
    tagline: Optional[str] = Field(None, examples=["Innovation at Scale"])
    brand_voice: Optional[BrandVoice] = None
    confidence: float = Field(..., ge=0, le=1, examples=[0.85])


class BrandData(BaseModel):
    """Brand endpoint response data."""
    brand_analysis: Optional[BrandAnalysis] = None
    detected_language: Optional[str] = Field(None, examples=["en"])


class BrandResponse(BaseModel):
    """Response for GET /api/v1/onboarding/sessions/{id}/brand."""
    model_config = ConfigDict(json_schema_extra={
        "example": {
            "success": True,
            "data": {
                "brand_analysis": {
                    "company_name": "Acme Corporation",
                    "industry": "Technology",
                    "niche": "SaaS / Cloud Computing",
                    "target_audience": ["SMB owners", "IT managers"],
                    "geographic_focus": ["North America", "Europe"],
                    "usps": ["99.9% uptime guarantee", "24/7 support"],
                    "tagline": "Innovation at Scale",
                    "brand_voice": {
                        "primary_tone": "professional",
                        "formality_level": 4,
                        "sentence_complexity": "medium"
                    },
                    "confidence": 0.85
                },
                "detected_language": "en"
            },
            "meta": {
                "request_id": "req_a1b2c3d4e5f6",
                "timestamp": "2024-01-15T10:30:00.000Z",
                "version": "v1"
            }
        }
    })
    success: bool = Field(default=True)
    data: BrandData
    meta: ResponseMeta


# =============================================================================
# Error Response Models
# =============================================================================

class ErrorResponse(BaseModel):
    """Standard error response."""
    model_config = ConfigDict(json_schema_extra={
        "example": {
            "success": False,
            "error": {
                "code": "SESSION_NOT_FOUND",
                "message": "Session ses_abc123 not found",
                "details": None,
                "documentation_url": "https://docs.contentengine.io/errors/SESSION_NOT_FOUND"
            },
            "meta": {
                "request_id": "req_a1b2c3d4e5f6",
                "timestamp": "2024-01-15T10:30:00.000Z",
                "version": "v1"
            }
        }
    })
    success: bool = Field(default=False)
    error: ErrorInfo
    meta: ResponseMeta


class AuthErrorResponse(BaseModel):
    """Authentication error response (401)."""
    model_config = ConfigDict(json_schema_extra={
        "example": {
            "success": False,
            "error": {
                "code": "AUTHENTICATION_REQUIRED",
                "message": "API key required. Use header: Authorization: Bearer sk_live_xxx",
                "details": None,
                "documentation_url": "https://docs.contentengine.io/errors/AUTHENTICATION_REQUIRED"
            },
            "meta": {
                "request_id": "req_a1b2c3d4e5f6",
                "timestamp": "2024-01-15T10:30:00.000Z",
                "version": "v1"
            }
        }
    })
    success: bool = Field(default=False)
    error: ErrorInfo
    meta: ResponseMeta
