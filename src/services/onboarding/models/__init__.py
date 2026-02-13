"""
Epic 19: Smart Client Intelligence - Data Models

This module contains all data classes used throughout the onboarding pipeline.
"""

from .crawl_data import (
    RawCrawlData,
    PageContent,
    CrawlMetadata,
    CrawlError,
    CrawlBlockedError,
    CrawlFailedError,
)
from .session import OnboardingSession, OnboardingStatus
from .contact import ContactInfo
from .brand_analysis import (
    BrandAnalysis,
    BrandVoice,
    TerminologyGlossary,
    BrandTone,
    ArabicDialect,
)

__all__ = [
    # Crawl Data
    "RawCrawlData",
    "PageContent",
    "CrawlMetadata",
    "CrawlError",
    "CrawlBlockedError",
    "CrawlFailedError",
    # Session
    "OnboardingSession",
    "OnboardingStatus",
    # Contact
    "ContactInfo",
    # Brand Analysis
    "BrandAnalysis",
    "BrandVoice",
    "TerminologyGlossary",
    "BrandTone",
    "ArabicDialect",
]
