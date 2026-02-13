"""
API v1 - Versioned Router
EPIC-19 API Contract v1.1.0

This module provides the /api/v1/ router with:
- Authentication via API key
- Standard response envelope
- Health endpoints
- Onboarding endpoints (EPIC-19)
"""

from src.api.v1.router import v1_router

__all__ = ["v1_router"]
