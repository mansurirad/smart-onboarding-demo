"""
Epic 19: ContactExtractor - STORY-19-002

Extracts contact information from crawled website pages using regex patterns.
Part of Phase 2 (Transform) of the onboarding pipeline.

Usage:
    extractor = ContactExtractor()
    contact_info = extractor.extract(crawl_data)
"""

import logging
import re
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

from .models import RawCrawlData, ContactInfo

logger = logging.getLogger(__name__)


class ContactExtractor:
    """
    Extracts contact information from website content.

    Design Principles:
    - Single Responsibility: Only extracts contact info (no analysis)
    - Regex-based: Fast, no LLM costs
    - Multi-language: Supports English, Persian, Arabic patterns

    Extracts:
    - Email addresses
    - Phone numbers (international formats)
    - Social media links
    - Company name (from title/content)
    - Physical address (basic extraction)
    """

    # Email pattern - standard RFC 5322 compliant
    EMAIL_PATTERN = re.compile(
        r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
        re.IGNORECASE
    )

    # Phone patterns for various formats
    # NOTE: Order matters - more specific patterns first, then general
    PHONE_PATTERNS = [
        # International with 00 prefix: 0098 912 345 6789 (Iran), 00971 50 123 4567 (UAE)
        # Must be first to avoid partial matches
        re.compile(r"00\d{10,15}"),
        # International format with +: +98 912 345 6789, +1 234 567 8901
        re.compile(r"\+\d{1,4}[\s.-]?\d{1,4}[\s.-]?\d{1,4}[\s.-]?\d{1,6}"),
        # Iran mobile: 0912 123 4567 or 09121234567 (11 digits)
        re.compile(r"09\d{9}"),
        # Iran mobile with spaces/dashes: 0912 123 4567, 0912-123-4567
        re.compile(r"09\d{2}[\s.-]\d{3}[\s.-]\d{4}"),
        # Iran landline: 021-12345678 or 02112345678 (10-11 digits)
        re.compile(r"0\d{2}[-.\s]?\d{7,8}"),
        # US/Canada: (123) 456-7890
        re.compile(r"\(\d{3}\)\s*\d{3}[-.]?\d{4}"),
        # General: 123-456-7890, 123.456.7890
        re.compile(r"\d{3}[-.\s]\d{3}[-.\s]\d{4}"),
        # Persian numerals: ۰۹۱۲۱۲۳۴۵۶۷ (10-14 digits)
        re.compile(r"[۰-۹]{10,14}"),
        # Arabic numerals: ٠٩١٢١٢٣٤٥٦٧ (10-14 digits)
        re.compile(r"[٠-٩]{10,14}"),
    ]

    # Social media patterns
    SOCIAL_PATTERNS = {
        "instagram": re.compile(
            r"(?:https?://)?(?:www\.)?instagram\.com/([a-zA-Z0-9_.]+)",
            re.IGNORECASE
        ),
        "twitter": re.compile(
            r"(?:https?://)?(?:www\.)?(?:twitter\.com|x\.com)/([a-zA-Z0-9_]+)",
            re.IGNORECASE
        ),
        "linkedin": re.compile(
            r"(?:https?://)?(?:www\.)?linkedin\.com/(?:company|in)/([a-zA-Z0-9_-]+)",
            re.IGNORECASE
        ),
        "facebook": re.compile(
            r"(?:https?://)?(?:www\.)?facebook\.com/([a-zA-Z0-9_.]+)",
            re.IGNORECASE
        ),
        "telegram": re.compile(
            r"(?:https?://)?(?:t\.me|telegram\.me)/([a-zA-Z0-9_]+)",
            re.IGNORECASE
        ),
        "whatsapp": re.compile(
            r"(?:https?://)?(?:wa\.me|api\.whatsapp\.com/send\?phone=)(\+?\d+)",
            re.IGNORECASE
        ),
        "youtube": re.compile(
            r"(?:https?://)?(?:www\.)?youtube\.com/(?:c/|channel/|@)?([a-zA-Z0-9_-]+)",
            re.IGNORECASE
        ),
        # New platforms (Epic 19 enhancement)
        "tiktok": re.compile(
            r"(?:https?://)?(?:www\.)?tiktok\.com/@([a-zA-Z0-9_.]+)",
            re.IGNORECASE
        ),
        "threads": re.compile(
            r"(?:https?://)?(?:www\.)?threads\.net/@([a-zA-Z0-9_.]+)",
            re.IGNORECASE
        ),
        "pinterest": re.compile(
            r"(?:https?://)?(?:www\.)?pinterest\.com/([a-zA-Z0-9_]+)",
            re.IGNORECASE
        ),
    }

    # Address indicators (multi-language)
    ADDRESS_INDICATORS = [
        # English
        "address", "location", "headquarters", "office",
        # Persian
        "آدرس", "نشانی", "دفتر مرکزی", "محل",
        # Arabic
        "العنوان", "الموقع", "المقر", "المكتب",
    ]

    # Common file extensions to filter out from emails
    INVALID_EMAIL_DOMAINS = {
        "png", "jpg", "jpeg", "gif", "svg", "webp",
        "css", "js", "woff", "woff2", "ttf",
    }

    # False positive social media handles to ignore
    SOCIAL_BLACKLIST = {
        # WordPress/CMS endpoints
        "xmlrpc", "wp-json", "wp-admin", "wp-content", "wp-includes",
        "wp", "wordpress", "blog", "page", "post", "category", "tag",
        "feed", "rss", "api", "admin", "login", "register", "signup",
        # Twitter/X specific false positives
        "intent", "share", "home", "search", "explore", "settings",
        "i", "hashtag", "compose", "messages", "notifications",
        # Generic web paths
        "static", "assets", "images", "img", "css", "js", "fonts",
        "privacy", "terms", "about", "contact", "help", "support",
        "en", "fa", "ar", "de", "fr", "es",  # Language codes
    }

    def extract(self, crawl_data: RawCrawlData) -> ContactInfo:
        """
        Extract contact information from crawled pages.

        Args:
            crawl_data: RawCrawlData from WebsiteCrawler

        Returns:
            ContactInfo with extracted data
        """
        logger.info(f"Extracting contact info from {len(crawl_data.pages)} pages")

        # Collect all text and HTML
        all_text = crawl_data.get_all_text()
        all_html = "\n".join(page.html for page in crawl_data.pages.values())

        # Initialize result
        contact = ContactInfo(
            website=crawl_data.url,
            domain=urlparse(crawl_data.url).netloc,
        )

        # Extract each type of info
        contact.emails = self._extract_emails(all_text, all_html)
        contact.phones = self._extract_phones(all_text)
        contact.social_links = self._extract_social_links(all_html)
        contact.company_name, contact.company_name_persian = self._extract_company_name(crawl_data)
        contact.address = self._extract_address(all_text)

        # Set primary values
        if contact.emails:
            contact.primary_email = self._select_primary_email(contact.emails)
        if contact.phones:
            contact.primary_phone = contact.phones[0]

        # Calculate confidence
        contact.confidence = self._calculate_confidence(contact)

        logger.info(
            f"Extracted: {len(contact.emails)} emails, {len(contact.phones)} phones, "
            f"{len(contact.social_links)} social links (confidence: {contact.confidence:.2f})"
        )

        return contact

    def _extract_emails(self, text: str, html: str) -> List[str]:
        """Extract unique email addresses."""
        emails: Set[str] = set()

        # From text content
        for match in self.EMAIL_PATTERN.finditer(text):
            email = match.group().lower()
            if self._is_valid_email(email):
                emails.add(email)

        # From HTML (href="mailto:...")
        mailto_pattern = re.compile(r'href=["\']mailto:([^"\'?]+)', re.IGNORECASE)
        for match in mailto_pattern.finditer(html):
            email = match.group(1).lower()
            if self._is_valid_email(email):
                emails.add(email)

        return sorted(list(emails))

    def _is_valid_email(self, email: str) -> bool:
        """Check if email is valid (not a file extension, etc.)."""
        # Check domain extension
        domain = email.split("@")[-1] if "@" in email else ""
        extension = domain.split(".")[-1] if "." in domain else ""

        if extension in self.INVALID_EMAIL_DOMAINS:
            return False

        # Basic structure validation
        if "@" not in email or "." not in email:
            return False

        # No spaces or invalid chars
        if " " in email or "\n" in email:
            return False

        return True

    def _select_primary_email(self, emails: List[str]) -> str:
        """Select the most likely primary contact email."""
        # Priority order for email prefixes
        priority_prefixes = [
            "info", "contact", "hello", "hi", "support",
            "sales", "enquiry", "inquiry", "admin",
        ]

        # First, check for priority prefixes
        for prefix in priority_prefixes:
            for email in emails:
                if email.startswith(f"{prefix}@"):
                    return email

        # Otherwise, return the first one
        return emails[0]

    def _extract_phones(self, text: str) -> List[str]:
        """Extract unique phone numbers."""
        phones: Set[str] = set()

        for pattern in self.PHONE_PATTERNS:
            for match in pattern.finditer(text):
                phone = self._normalize_phone(match.group())
                if phone and len(phone) >= 10:
                    phones.add(phone)

        return sorted(phones)

    def _normalize_phone(self, phone: str) -> str:
        """Normalize phone number format."""
        # Convert Persian/Arabic numerals to Western
        persian_digits = "۰۱۲۳۴۵۶۷۸۹"
        arabic_digits = "٠١٢٣٤٥٦٧٨٩"
        western_digits = "0123456789"

        for i, (p, a, w) in enumerate(zip(persian_digits, arabic_digits, western_digits)):
            phone = phone.replace(p, w)
            phone = phone.replace(a, w)

        # Remove common separators for storage
        phone = re.sub(r"[\s.-]", "", phone)

        return phone

    def _extract_social_links(self, html: str) -> Dict[str, str]:
        """Extract social media links."""
        social: Dict[str, str] = {}

        for platform, pattern in self.SOCIAL_PATTERNS.items():
            matches = pattern.findall(html)
            if matches:
                # Filter out blacklisted handles (false positives)
                valid_matches = [
                    m for m in matches
                    if m.lower() not in self.SOCIAL_BLACKLIST
                ]

                if not valid_matches:
                    continue

                # Take the first valid match, construct full URL
                username = valid_matches[0]
                if platform == "whatsapp":
                    social[platform] = f"https://wa.me/{username}"
                elif platform == "telegram":
                    social[platform] = f"https://t.me/{username}"
                elif platform == "twitter":
                    social[platform] = f"https://x.com/{username}"
                elif platform == "linkedin":
                    social[platform] = f"https://linkedin.com/company/{username}"
                elif platform == "tiktok":
                    social[platform] = f"https://tiktok.com/@{username}"
                elif platform == "threads":
                    social[platform] = f"https://threads.net/@{username}"
                elif platform == "pinterest":
                    social[platform] = f"https://pinterest.com/{username}"
                else:
                    social[platform] = f"https://{platform}.com/{username}"

        return social

    def _extract_company_name(
        self, crawl_data: RawCrawlData
    ) -> Tuple[Optional[str], Optional[str]]:
        """
        Extract company name from page titles and content.

        Returns:
            Tuple of (english_name, persian_name)
        """
        english_name = None
        persian_name = None

        # Get homepage
        homepage = crawl_data.pages.get("/") or crawl_data.pages.get("")
        if not homepage:
            # Try any page
            homepage = next(iter(crawl_data.pages.values()), None)

        if not homepage:
            return None, None

        # Extract from title
        title = homepage.title
        if title:
            # Clean common suffixes
            suffixes_to_remove = [
                " - Home", " | Home", " - Official", " | Official",
                " - خانه", " | خانه", " - صفحه اصلی",
            ]
            for suffix in suffixes_to_remove:
                title = title.replace(suffix, "")

            # Detect if Persian/Arabic
            if self._contains_rtl(title):
                persian_name = title.strip()
            else:
                english_name = title.strip()

        # Also check meta og:site_name if available
        homepage_html = homepage.html
        og_site_name = re.search(
            r'<meta[^>]*property=["\']og:site_name["\'][^>]*content=["\']([^"\']+)["\']',
            homepage_html,
            re.IGNORECASE
        )
        if og_site_name:
            site_name = og_site_name.group(1)
            if self._contains_rtl(site_name):
                persian_name = persian_name or site_name
            else:
                english_name = english_name or site_name

        return english_name, persian_name

    def _contains_rtl(self, text: str) -> bool:
        """Check if text contains RTL characters (Persian/Arabic/Hebrew)."""
        # Unicode ranges for RTL scripts
        rtl_pattern = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]")
        return bool(rtl_pattern.search(text))

    def _extract_address(self, text: str) -> Optional[str]:
        """
        Extract physical address (basic extraction).

        This is a simple heuristic - for better results, use LLM.
        """
        # Look for lines near address indicators
        lines = text.split("\n")

        for i, line in enumerate(lines):
            line_lower = line.lower()

            for indicator in self.ADDRESS_INDICATORS:
                if indicator in line_lower:
                    # Get this line and possibly the next 2 lines
                    address_lines = []
                    for j in range(i, min(i + 3, len(lines))):
                        clean_line = lines[j].strip()
                        if clean_line and len(clean_line) > 5:
                            address_lines.append(clean_line)

                    if address_lines:
                        return " ".join(address_lines)

        return None

    def _calculate_confidence(self, contact: ContactInfo) -> float:
        """
        Calculate confidence score based on extracted data.

        Returns:
            Float between 0.0 and 1.0
        """
        score = 0.0
        max_score = 5.0

        # Company name: +1.0
        if contact.company_name or contact.company_name_persian:
            score += 1.0

        # Email: +1.5 (more important)
        if contact.primary_email:
            score += 1.5

        # Phone: +1.0
        if contact.primary_phone:
            score += 1.0

        # Social media: +0.5
        if contact.social_links:
            score += 0.5

        # Address: +1.0
        if contact.address:
            score += 1.0

        return min(score / max_score, 1.0)


# Convenience function
def extract_contacts(crawl_data: RawCrawlData) -> ContactInfo:
    """
    Convenience function to extract contacts.

    Args:
        crawl_data: RawCrawlData from WebsiteCrawler

    Returns:
        ContactInfo
    """
    extractor = ContactExtractor()
    return extractor.extract(crawl_data)
