"""
API Module - EPIC-19 Headless Architecture
Version: 1.0.0 (Phase 1 Foundation)

This module provides the versioned API layer for the Smart Client Onboarding system.
"""

from src.api.v1.router import v1_router

__all__ = ["v1_router"]
