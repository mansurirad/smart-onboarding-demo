"""
Epic 19: Smart Client Intelligence - Onboarding Services

This module provides the onboarding pipeline for new clients.
It crawls websites, extracts information, and generates configuration files.

Components:
- WebsiteCrawler: Fetches HTML from target websites
- ContactExtractor: Extracts contact info using regex
- BrandAnalyzer: Analyzes brand voice via LLM
- CompetitorDiscovery: Discovers competitors via LLM
- KeywordGenerator: Generates content keywords
- HubSpokeGenerator: Populates Google Sheet with Hub/Spoke strategy (Epic 19)
- DialectDetector: Detects Arabic dialect from text
- ConfigGenerator: Generates YAML config files

Usage:
    from src.services.onboarding import (
        WebsiteCrawler, ContactExtractor, BrandAnalyzer,
        CompetitorDiscovery, KeywordGenerator, ConfigGenerator
    )

    # Crawl website
    crawler = WebsiteCrawler()
    crawl_data = await crawler.crawl("https://example.com")

    # Extract contacts
    extractor = ContactExtractor()
    contacts = extractor.extract(crawl_data)

    # Analyze brand
    analyzer = BrandAnalyzer()
    brand_analysis = await analyzer.analyze(crawl_data)

    # Discover competitors
    discovery = CompetitorDiscovery()
    competitors = await discovery.discover(brand_analysis)

    # Generate keywords
    keyword_gen = KeywordGenerator()
    keywords = await keyword_gen.generate(brand_analysis, language_code="fa")

    # Generate config files
    generator = ConfigGenerator()
    result = generator.generate(
        client_id="my_client",
        contact_info=contacts,
        brand_analysis=brand_analysis,
        language_code="fa"
    )
"""

from .website_crawler import WebsiteCrawler, crawl_website
from .contact_extractor import ContactExtractor, extract_contacts
from .brand_analyzer import BrandAnalyzer, analyze_brand
from .competitor_discovery import (
    CompetitorDiscovery,
    discover_competitors,
    Competitor,
    CompetitorAnalysis,
    # SERP-based competitor discovery (Epic 19 v2)
    SERPCompetitorAnalyzer,
    discover_serp_competitors,
)
from .keyword_generator import KeywordGenerator, generate_keywords, Keyword, KeywordPlan, KeywordCluster
from .hubspoke_generator import HubSpokeGenerator, populate_hubspoke_sheet, SheetRow
from .gap_analyzer import GapAnalyzer, analyze_gaps, GapAnalysisResult, GapOpportunity
# Epic 19 Phase 2: Cluster Optimizer (STORY-2.1 + STORY-2.2)
from .cluster_optimizer import optimize_clusters, detect_cannibalization
from .config_generator import ConfigGenerator, generate_client_config
from .dialect_detector import DialectDetector, ArabicDialect
# Epic 19: Three-Legged Stool Architecture (API Wiring)
from .content_strategy_generator import (
    ContentStrategyGenerator,
    ContentStrategyRow,  # Legacy - use CCSCRow instead
    generate_content_strategy,  # Legacy - use generate_preview_strategy instead
    # CCSC v2.2.0 (New)
    CCSCRow,
    generate_preview_strategy,
    finalize_strategy,
)
from .sheets_strategy_writer import (
    SheetsStrategyWriter,
    write_content_strategy,
)
# CCSC v2.2.0 Schema (Single Source of Truth)
from .models.ccsc import (
    CCSC_COLUMNS,
    CCSC_COLUMN_COUNT,
    ContentType,
    SearchIntent,
    Priority,
    Status,
    get_target_wordcount,
    generate_blog_title,
    validate_row,
    get_header_row,
)
# Epic 19: MetadataEnricher - LLM #2 for batch metadata enrichment
from .metadata_enricher import (
    MetadataEnricher,
    enrich_content_strategy,
    BATCH_SIZE as METADATA_BATCH_SIZE,
)

from .models import (
    # Crawl Data
    RawCrawlData,
    PageContent,
    CrawlMetadata,
    CrawlError,
    CrawlBlockedError,
    CrawlFailedError,
    # Session
    OnboardingSession,
    OnboardingStatus,
    # Contact
    ContactInfo,
    # Brand Analysis
    BrandAnalysis,
    BrandVoice,
    TerminologyGlossary,
)

__all__ = [
    # Services
    "WebsiteCrawler",
    "crawl_website",
    "ContactExtractor",
    "extract_contacts",
    "BrandAnalyzer",
    "analyze_brand",
    "CompetitorDiscovery",
    "discover_competitors",
    "Competitor",
    "CompetitorAnalysis",
    "SERPCompetitorAnalyzer",
    "discover_serp_competitors",
    "KeywordGenerator",
    "generate_keywords",
    "Keyword",
    "KeywordPlan",
    "KeywordCluster",
    "GapAnalyzer",
    "analyze_gaps",
    "GapAnalysisResult",
    "GapOpportunity",
    # Cluster Optimizer (Epic 19 Phase 2)
    "optimize_clusters",
    "detect_cannibalization",
    # Hub & Spoke Generator (Epic 19)
    "HubSpokeGenerator",
    "populate_hubspoke_sheet",
    "SheetRow",
    "ConfigGenerator",
    "generate_client_config",
    "DialectDetector",
    "ArabicDialect",
    # Epic 19: Three-Legged Stool (Content Strategy)
    "ContentStrategyGenerator",
    "ContentStrategyRow",  # Legacy
    "generate_content_strategy",  # Legacy
    "SheetsStrategyWriter",
    "write_content_strategy",
    # CCSC v2.2.0 (New)
    "CCSCRow",
    "generate_preview_strategy",
    "finalize_strategy",
    "CCSC_COLUMNS",
    "CCSC_COLUMN_COUNT",
    "ContentType",
    "SearchIntent",
    "Priority",
    "Status",
    "get_target_wordcount",
    "generate_blog_title",
    "validate_row",
    "get_header_row",
    # MetadataEnricher (LLM #2)
    "MetadataEnricher",
    "enrich_content_strategy",
    "METADATA_BATCH_SIZE",
    # Models
    "RawCrawlData",
    "PageContent",
    "CrawlMetadata",
    "CrawlError",
    "CrawlBlockedError",
    "CrawlFailedError",
    "OnboardingSession",
    "OnboardingStatus",
    "ContactInfo",
    "BrandAnalysis",
    "BrandVoice",
    "TerminologyGlossary",
]
