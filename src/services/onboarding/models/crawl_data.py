"""
Epic 19: Crawl Data Models

Data classes for Phase 1 (Extract) of the onboarding pipeline.
These represent the output of WebsiteCrawler.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional
from datetime import datetime


class CrawlError(Exception):
    """Base exception for crawl-related errors."""
    pass


class CrawlBlockedError(CrawlError):
    """Raised when crawling is blocked (403, robots.txt, etc.)."""
    pass


class CrawlFailedError(CrawlError):
    """Raised when crawling completely fails (no pages fetched)."""
    pass


@dataclass
class PageContent:
    """
    Content extracted from a single page.

    Attributes:
        path: URL path (e.g., "/about")
        url: Full URL of the page
        html: Raw HTML content
        text: Extracted text content (stripped of HTML)
        title: Page title from <title> tag
        meta_description: Content of meta description tag
        language_hint: Language from <html lang="..."> attribute
        status_code: HTTP status code received
        fetch_time_ms: Time taken to fetch the page in milliseconds
    """
    path: str
    url: str
    html: str
    text: str
    title: str = ""
    meta_description: Optional[str] = None
    language_hint: Optional[str] = None
    status_code: int = 200
    fetch_time_ms: float = 0.0

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "path": self.path,
            "url": self.url,
            "html_length": len(self.html),
            "text_length": len(self.text),
            "title": self.title,
            "meta_description": self.meta_description,
            "language_hint": self.language_hint,
            "status_code": self.status_code,
            "fetch_time_ms": self.fetch_time_ms,
        }


@dataclass
class CrawlMetadata:
    """
    Metadata about the crawl operation.

    Attributes:
        base_url: The base URL that was crawled
        total_pages_attempted: Number of pages we tried to fetch
        successful_pages: Number of pages successfully fetched
        failed_pages: List of paths that failed with reasons
        crawl_duration_seconds: Total time taken for crawl
        blocked_by_robots: Whether robots.txt blocked the crawl
        manual_paste: Whether content was manually pasted (fallback)
        user_agent: User agent string used
        crawl_timestamp: When the crawl started
    """
    base_url: str
    total_pages_attempted: int = 0
    successful_pages: int = 0
    failed_pages: List[str] = field(default_factory=list)
    crawl_duration_seconds: float = 0.0
    blocked_by_robots: bool = False
    manual_paste: bool = False
    user_agent: str = "Mozilla/5.0 (compatible; SmartOnboardingBot/1.0)"
    crawl_timestamp: datetime = field(default_factory=datetime.now)

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "base_url": self.base_url,
            "total_pages_attempted": self.total_pages_attempted,
            "successful_pages": self.successful_pages,
            "failed_pages": self.failed_pages,
            "crawl_duration_seconds": self.crawl_duration_seconds,
            "blocked_by_robots": self.blocked_by_robots,
            "manual_paste": self.manual_paste,
            "user_agent": self.user_agent,
            "crawl_timestamp": self.crawl_timestamp.isoformat(),
        }


@dataclass
class RawCrawlData:
    """
    Complete output from Phase 1 (WebsiteCrawler).

    This is the primary data structure passed from Extract → Transform phases.

    Attributes:
        url: Original URL provided for crawling
        pages: Dictionary of path → PageContent
        metadata: Crawl operation metadata
    """
    url: str
    pages: Dict[str, PageContent] = field(default_factory=dict)
    metadata: CrawlMetadata = None

    def __post_init__(self):
        if self.metadata is None:
            self.metadata = CrawlMetadata(base_url=self.url)

    def get_all_text(self) -> str:
        """Concatenate all extracted text from all pages."""
        return "\n\n".join(
            f"--- {path} ---\n{page.text}"
            for path, page in self.pages.items()
        )

    def get_homepage_text(self) -> str:
        """Get text from homepage only."""
        homepage = self.pages.get("/") or self.pages.get("")
        return homepage.text if homepage else ""

    def get_language_hints(self) -> List[str]:
        """Get all detected language hints from pages."""
        hints = []
        for page in self.pages.values():
            if page.language_hint:
                hints.append(page.language_hint)
        return list(set(hints))

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "url": self.url,
            "pages": {path: page.to_dict() for path, page in self.pages.items()},
            "metadata": self.metadata.to_dict() if self.metadata else None,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "RawCrawlData":
        """Reconstruct from dictionary (for checkpoint loading)."""
        pages = {}
        for path, page_data in data.get("pages", {}).items():
            pages[path] = PageContent(
                path=page_data.get("path", path),
                url=page_data.get("url", ""),
                html="",  # HTML not stored in checkpoint to save space
                text=page_data.get("text", ""),
                title=page_data.get("title", ""),
                meta_description=page_data.get("meta_description"),
                language_hint=page_data.get("language_hint"),
            )

        metadata_data = data.get("metadata", {})
        metadata = CrawlMetadata(
            base_url=metadata_data.get("base_url", data.get("url", "")),
            total_pages_attempted=metadata_data.get("total_pages_attempted", 0),
            successful_pages=metadata_data.get("successful_pages", 0),
            failed_pages=metadata_data.get("failed_pages", []),
            crawl_duration_seconds=metadata_data.get("crawl_duration_seconds", 0.0),
            blocked_by_robots=metadata_data.get("blocked_by_robots", False),
            manual_paste=metadata_data.get("manual_paste", False),
        )

        return cls(url=data.get("url", ""), pages=pages, metadata=metadata)
