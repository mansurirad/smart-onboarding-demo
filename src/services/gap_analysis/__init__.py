"""
Free Gap Analysis Service
Provides gap analysis using FREE data sources (no paid APIs required).
"""

from .data_sources.google_suggest import GoogleSuggestScraper
from .data_sources.paa_extractor import PAAExtractor

__all__ = [
    'GoogleSuggestScraper',
    'PAAExtractor',
]
