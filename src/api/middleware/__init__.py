"""
API Middleware - Authentication and Request Processing
EPIC-19 API Contract v1.1.0
"""

from src.api.middleware.auth import verify_api_key, get_optional_api_key

__all__ = ["verify_api_key", "get_optional_api_key"]
