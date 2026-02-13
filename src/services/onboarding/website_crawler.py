"""
Epic 19: WebsiteCrawler - STORY-19-001

Fetches raw HTML from target website pages for onboarding analysis.
Part of Phase 1 (Extract) of the onboarding pipeline.

Usage:
    crawler = WebsiteCrawler()
    crawl_data = await crawler.crawl("https://example.com")
"""

import asyncio
import logging
import re
import time
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from .models import (
    RawCrawlData,
    PageContent,
    CrawlMetadata,
    CrawlError,
    CrawlBlockedError,
    CrawlFailedError,
)

logger = logging.getLogger(__name__)


class WebsiteCrawler:
    """
    Fetches website pages for onboarding analysis.

    Design Principles:
    - Single Responsibility: Only fetches HTML (no analysis)
    - Fail Fast: Raises exceptions for blocking errors
    - Graceful Degradation: Continues with partial success

    Attributes:
        max_retries: Number of retries per page
        timeout_seconds: HTTP timeout per request
        rate_limit_delay: Delay between requests (be polite)
        user_agent: User agent string for requests
    """

    MAX_RETRIES = 2
    TIMEOUT_SECONDS = 30
    RATE_LIMIT_DELAY = 1.0  # seconds between requests

    # User agent that identifies our bot
    USER_AGENT = "Mozilla/5.0 (compatible; SmartOnboardingBot/1.0; +https://github.com/content-creator)"

    # Target pages to crawl (in priority order)
    # Includes common English and Persian/Arabic paths
    TARGET_PATHS = [
        # Homepage
        "/",
        # About pages
        "/about", "/about-us", "/about_us",
        "/درباره-ما", "/عن-الشركة", "/من-نحن",
        # Services pages
        "/services", "/our-services",
        "/خدمات", "/خدماتنا",
        # Contact pages
        "/contact", "/contact-us", "/contact_us",
        "/تماس", "/تماس-با-ما", "/اتصل-بنا",
        # Blog (for content style analysis)
        "/blog", "/وبلاگ", "/مدونة",
    ]

    # RTL language codes for hint detection
    RTL_LANGUAGES = {"ar", "fa", "ku", "he", "ur"}

    def __init__(
        self,
        max_retries: int = None,
        timeout_seconds: int = None,
        rate_limit_delay: float = None,
        user_agent: str = None,
    ):
        self.max_retries = max_retries or self.MAX_RETRIES
        self.timeout_seconds = timeout_seconds or self.TIMEOUT_SECONDS
        self.rate_limit_delay = rate_limit_delay or self.RATE_LIMIT_DELAY
        self.user_agent = user_agent or self.USER_AGENT

    async def crawl(
        self,
        url: str,
        target_paths: List[str] = None,
        check_robots: bool = True,
        force: bool = False,
    ) -> RawCrawlData:
        """
        Crawl website and extract content from key pages.

        Args:
            url: Base URL to crawl (e.g., "https://example.com")
            target_paths: Custom list of paths to crawl (optional)
            check_robots: Whether to check robots.txt first
            force: Force crawl even if robots.txt blocks

        Returns:
            RawCrawlData containing all fetched pages

        Raises:
            CrawlBlockedError: If crawling is blocked by robots.txt (and not forced)
            CrawlFailedError: If no pages could be fetched
        """
        start_time = time.time()
        base_url = self._normalize_url(url)
        paths_to_crawl = target_paths or self.TARGET_PATHS

        logger.info(f"Starting crawl of {base_url}")

        # Initialize metadata
        metadata = CrawlMetadata(
            base_url=base_url,
            total_pages_attempted=0,
            user_agent=self.user_agent,
        )

        # Check robots.txt
        if check_robots and not force:
            blocked = await self._check_robots_txt(base_url)
            if blocked:
                metadata.blocked_by_robots = True
                logger.warning(f"robots.txt blocks crawling of {base_url}")
                raise CrawlBlockedError(
                    f"robots.txt blocks crawling of {base_url}. "
                    f"Use --force to override or provide content manually."
                )

        # Crawl pages
        pages: Dict[str, PageContent] = {}
        failed_pages: List[str] = []

        for path in paths_to_crawl:
            metadata.total_pages_attempted += 1

            try:
                page = await self._fetch_page(base_url, path)
                if page:
                    pages[path] = page
                    logger.info(f"✓ Fetched {path} ({len(page.text)} chars)")

                # Rate limiting - be polite
                await asyncio.sleep(self.rate_limit_delay)

            except CrawlBlockedError as e:
                logger.warning(f"✗ Blocked: {path} - {e}")
                failed_pages.append(f"{path}: Blocked (403)")
            except CrawlError as e:
                logger.warning(f"✗ Failed: {path} - {e}")
                failed_pages.append(f"{path}: {str(e)}")
            except Exception as e:
                logger.error(f"✗ Unexpected error for {path}: {e}")
                failed_pages.append(f"{path}: {str(e)}")

        # Update metadata
        metadata.successful_pages = len(pages)
        metadata.failed_pages = failed_pages
        metadata.crawl_duration_seconds = time.time() - start_time

        logger.info(
            f"Crawl complete: {metadata.successful_pages}/{metadata.total_pages_attempted} pages "
            f"in {metadata.crawl_duration_seconds:.1f}s"
        )

        # Check if we got anything
        if not pages:
            raise CrawlFailedError(
                f"No pages could be fetched from {base_url}. "
                f"Errors: {'; '.join(failed_pages)}"
            )

        return RawCrawlData(url=base_url, pages=pages, metadata=metadata)

    async def _fetch_page(self, base_url: str, path: str) -> Optional[PageContent]:
        """
        Fetch a single page with retries.

        Args:
            base_url: Base URL
            path: Path to fetch

        Returns:
            PageContent if successful, None if 404

        Raises:
            CrawlBlockedError: If 403 Forbidden
            CrawlError: If fetch fails after retries
        """
        full_url = urljoin(base_url, path)

        for attempt in range(self.max_retries):
            try:
                async with httpx.AsyncClient(
                    timeout=httpx.Timeout(self.timeout_seconds),
                    follow_redirects=True,
                    headers={"User-Agent": self.user_agent},
                ) as client:
                    start_time = time.time()
                    response = await client.get(full_url)
                    fetch_time_ms = (time.time() - start_time) * 1000

                    # Handle status codes
                    if response.status_code == 404:
                        # 404 is expected for some paths, not an error
                        return None

                    if response.status_code == 403:
                        raise CrawlBlockedError(f"403 Forbidden for {full_url}")

                    if response.status_code == 429:
                        # Rate limited - exponential backoff
                        wait_time = (2 ** attempt) * 2
                        logger.warning(f"Rate limited, waiting {wait_time}s...")
                        await asyncio.sleep(wait_time)
                        continue

                    response.raise_for_status()

                    # Parse and return content
                    return self._parse_page(
                        html=response.text,
                        path=path,
                        url=full_url,
                        status_code=response.status_code,
                        fetch_time_ms=fetch_time_ms,
                    )

            except httpx.TimeoutException:
                if attempt == self.max_retries - 1:
                    raise CrawlError(f"Timeout after {self.timeout_seconds}s")
                logger.warning(f"Timeout for {path}, retrying...")

            except httpx.HTTPStatusError as e:
                raise CrawlError(f"HTTP error: {e.response.status_code}")

            except httpx.RequestError as e:
                if attempt == self.max_retries - 1:
                    raise CrawlError(f"Request error: {str(e)}")
                logger.warning(f"Request error for {path}, retrying...")

            # Wait before retry
            await asyncio.sleep(1)

        return None

    def _parse_page(
        self,
        html: str,
        path: str,
        url: str,
        status_code: int,
        fetch_time_ms: float,
    ) -> PageContent:
        """
        Parse HTML and extract structured content.

        Args:
            html: Raw HTML content
            path: URL path
            url: Full URL
            status_code: HTTP status code
            fetch_time_ms: Time taken to fetch

        Returns:
            PageContent with extracted data
        """
        soup = BeautifulSoup(html, "html.parser")

        # Remove script and style elements
        for element in soup(["script", "style", "nav", "footer", "header"]):
            element.decompose()

        # Extract title
        title = ""
        title_tag = soup.find("title")
        if title_tag:
            title = title_tag.get_text(strip=True)

        # Extract meta description
        meta_description = None
        meta_tag = soup.find("meta", attrs={"name": "description"})
        if meta_tag:
            meta_description = meta_tag.get("content", "")

        # Extract language hint from <html lang="...">
        language_hint = None
        html_tag = soup.find("html")
        if html_tag:
            lang = html_tag.get("lang", "") or html_tag.get("xml:lang", "")
            if lang:
                # Normalize language code (e.g., "fa-IR" → "fa")
                language_hint = lang.split("-")[0].lower()

        # Extract main text content
        text = soup.get_text(separator="\n", strip=True)
        # Clean up excessive whitespace
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r" {2,}", " ", text)

        return PageContent(
            path=path,
            url=url,
            html=html,
            text=text,
            title=title,
            meta_description=meta_description,
            language_hint=language_hint,
            status_code=status_code,
            fetch_time_ms=fetch_time_ms,
        )

    async def _check_robots_txt(self, base_url: str) -> bool:
        """
        Check if robots.txt allows crawling.

        Args:
            base_url: Base URL to check

        Returns:
            True if crawling is blocked, False if allowed
        """
        robots_url = urljoin(base_url, "/robots.txt")

        try:
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(10),
                headers={"User-Agent": self.user_agent},
            ) as client:
                response = await client.get(robots_url)

                if response.status_code != 200:
                    # No robots.txt or error - assume allowed
                    return False

                robots_content = response.text.lower()

                # Check for disallow all
                if "disallow: /" in robots_content or "disallow: /*" in robots_content:
                    # Check if there's a user-agent match
                    if "user-agent: *" in robots_content:
                        return True

                return False

        except Exception as e:
            logger.warning(f"Could not check robots.txt: {e}")
            return False  # Assume allowed if we can't check

    def _normalize_url(self, url: str) -> str:
        """
        Normalize URL for consistent handling.

        Args:
            url: Input URL

        Returns:
            Normalized URL with scheme and without trailing slash
        """
        # Add scheme if missing
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"

        # Parse and rebuild
        parsed = urlparse(url)
        base = f"{parsed.scheme}://{parsed.netloc}"

        # Remove trailing slash
        return base.rstrip("/")

    @classmethod
    def create_from_manual_paste(cls, url: str, content: str) -> RawCrawlData:
        """
        Create RawCrawlData from manually pasted content.

        This is a fallback when automatic crawling fails.

        Args:
            url: Original URL (for reference)
            content: Manually pasted text content

        Returns:
            RawCrawlData with synthetic page
        """
        page = PageContent(
            path="/",
            url=url,
            html="",
            text=content,
            title="Manual Input",
            meta_description=None,
            language_hint=None,
            status_code=0,
            fetch_time_ms=0.0,
        )

        metadata = CrawlMetadata(
            base_url=url,
            total_pages_attempted=1,
            successful_pages=1,
            failed_pages=[],
            crawl_duration_seconds=0.0,
            manual_paste=True,
        )

        return RawCrawlData(url=url, pages={"/": page}, metadata=metadata)


# Convenience function for simple usage
async def crawl_website(url: str, **kwargs) -> RawCrawlData:
    """
    Convenience function to crawl a website.

    Args:
        url: Website URL to crawl
        **kwargs: Additional arguments for WebsiteCrawler.crawl()

    Returns:
        RawCrawlData
    """
    crawler = WebsiteCrawler()
    return await crawler.crawl(url, **kwargs)
