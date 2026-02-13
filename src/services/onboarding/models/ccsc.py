"""
Epic 19: CCSC (Client Content Strategy Contract) v2.2.0 Schema

This is the SINGLE SOURCE OF TRUTH for the Keywords Sheet schema.
Both the Writer (SheetsStrategyWriter) and Reader (Task 01) MUST import from here.

CRITICAL: Never modify column order without updating both Writer and all consuming Tasks.

Schema Reference: docs/Architecture/CLIENT-CONTENT-STRATEGY-CONTRACT.md
Version: 2.2.0 (SSOT Hardened)
"""

from dataclasses import dataclass, asdict, field
from typing import List, Dict, Any, Optional, Tuple
from datetime import datetime
from enum import Enum


# ═══════════════════════════════════════════════════════════════════════════════
# CCSC v2.2.0 COLUMN SCHEMA (18 COLUMNS)
# This is the authoritative column order for Keywords Sheet
# ═══════════════════════════════════════════════════════════════════════════════

CCSC_COLUMNS: List[str] = [
    'keyword_id',        # A: Auto-generated (KW-001, KW-002, ...)
    'primary_keyword',   # B: Main target keyword
    'blog_title',        # C: Generated title with keyword included
    'lsi_keywords',      # D: Related keywords (comma-separated)
    'topic_cluster',     # E: Hub name this row belongs to
    'content_type',      # F: Hub, Spoke, or Standalone
    'pillar_page_id',    # G: Hub row number for spokes (empty for hubs)
    'search_intent',     # H: informational, commercial, transactional, navigational
    'target_wordcount',  # I: Word count target
    'style',             # J: Writing style notes
    'customer_offer',    # K: CTA text
    'language',          # L: ISO 639-1 code (en, fa, ar, ku)
    'priority',          # M: P1, P2, P3
    'status',            # N: pending, in_progress, completed, failed
    'assigned_date',     # O: YYYY-MM-DD
    'completed_date',    # P: YYYY-MM-DD (empty initially)
    'post_url',          # Q: WordPress URL (empty initially)
    'notes',             # R: Hub/Spoke info, metadata
]

# Column count for validation
CCSC_COLUMN_COUNT = len(CCSC_COLUMNS)  # 18


# ═══════════════════════════════════════════════════════════════════════════════
# ENUMS AND ALLOWED VALUES
# ═══════════════════════════════════════════════════════════════════════════════

class ContentType(str, Enum):
    """Allowed values for content_type column (F)."""
    HUB = "Hub"
    SPOKE = "Spoke"
    STANDALONE = "Standalone"


class SearchIntent(str, Enum):
    """Allowed values for search_intent column (H)."""
    INFORMATIONAL = "informational"
    COMMERCIAL = "commercial"
    TRANSACTIONAL = "transactional"
    NAVIGATIONAL = "navigational"


class Priority(str, Enum):
    """Allowed values for priority column (M)."""
    P1 = "P1"  # Highest (Hubs)
    P2 = "P2"  # High (Spokes)
    P3 = "P3"  # Normal (Gaps, Keywords)


class Status(str, Enum):
    """Allowed values for status column (N)."""
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    FAILED = "failed"


# ═══════════════════════════════════════════════════════════════════════════════
# INTENT-BASED WORD COUNT MAP
# Informational = longer content, Commercial/Transactional = shorter
# ═══════════════════════════════════════════════════════════════════════════════

WORD_COUNT_MAP: Dict[Tuple[str, str], int] = {
    # Informational content (guides, how-to, educational)
    (ContentType.HUB.value, SearchIntent.INFORMATIONAL.value): 3000,
    (ContentType.SPOKE.value, SearchIntent.INFORMATIONAL.value): 1500,
    (ContentType.STANDALONE.value, SearchIntent.INFORMATIONAL.value): 2000,

    # Commercial content (comparisons, reviews, services)
    (ContentType.HUB.value, SearchIntent.COMMERCIAL.value): 1500,
    (ContentType.SPOKE.value, SearchIntent.COMMERCIAL.value): 800,
    (ContentType.STANDALONE.value, SearchIntent.COMMERCIAL.value): 1000,

    # Transactional content (product pages, pricing, booking)
    (ContentType.HUB.value, SearchIntent.TRANSACTIONAL.value): 1500,
    (ContentType.SPOKE.value, SearchIntent.TRANSACTIONAL.value): 800,
    (ContentType.STANDALONE.value, SearchIntent.TRANSACTIONAL.value): 1000,

    # Navigational content (brand pages, about, contact)
    (ContentType.HUB.value, SearchIntent.NAVIGATIONAL.value): 1000,
    (ContentType.SPOKE.value, SearchIntent.NAVIGATIONAL.value): 600,
    (ContentType.STANDALONE.value, SearchIntent.NAVIGATIONAL.value): 800,
}

# Default word count fallback
DEFAULT_WORD_COUNT = 1500


def get_target_wordcount(content_type: str, intent: str) -> int:
    """
    Get target word count based on content type and search intent.

    Args:
        content_type: Hub, Spoke, or Standalone
        intent: informational, commercial, transactional, navigational

    Returns:
        Target word count (integer)

    Example:
        >>> get_target_wordcount('Hub', 'informational')
        3000
        >>> get_target_wordcount('Spoke', 'commercial')
        800
    """
    return WORD_COUNT_MAP.get(
        (content_type, intent.lower() if intent else 'informational'),
        DEFAULT_WORD_COUNT
    )


# ═══════════════════════════════════════════════════════════════════════════════
# BLOG TITLE TEMPLATES (MULTI-LANGUAGE)
# Used for fast title generation (no LLM call)
# ═══════════════════════════════════════════════════════════════════════════════

# English templates (default)
BLOG_TITLE_TEMPLATES_EN: Dict[str, List[str]] = {
    SearchIntent.INFORMATIONAL.value: [
        "Complete Guide to {keyword}",
        "Everything You Need to Know About {keyword}",
        "{keyword}: A Comprehensive Guide",
        "Understanding {keyword}: Expert Guide",
    ],
    SearchIntent.COMMERCIAL.value: [
        "Best {keyword} Services in 2026",
        "{keyword}: Compare Top Options",
        "How to Choose the Right {keyword}",
        "{keyword} Solutions for Your Business",
    ],
    SearchIntent.TRANSACTIONAL.value: [
        "Get {keyword} Today - Quick & Easy",
        "{keyword}: Pricing and Booking Guide",
        "Order {keyword} - Fast Delivery",
        "{keyword} - Request a Quote",
    ],
    SearchIntent.NAVIGATIONAL.value: [
        "{keyword} - Official Page",
        "About {keyword}",
        "{keyword} - Contact Us",
        "{keyword} - Our Services",
    ],
}

# Farsi (Persian) templates - native patterns
BLOG_TITLE_TEMPLATES_FA: Dict[str, List[str]] = {
    SearchIntent.INFORMATIONAL.value: [
        "راهنمای جامع {keyword}",
        "همه چیز درباره {keyword}",
        "{keyword}: راهنمای کامل",
        "آشنایی با {keyword}",
    ],
    SearchIntent.COMMERCIAL.value: [
        "بهترین خدمات {keyword} در سال ۲۰۲۶",
        "مقایسه {keyword}",
        "چگونه {keyword} مناسب انتخاب کنیم",
        "راه‌حل‌های {keyword} برای کسب‌وکار",
    ],
    SearchIntent.TRANSACTIONAL.value: [
        "{keyword} - سفارش آنلاین",
        "قیمت و رزرو {keyword}",
        "{keyword} با تحویل سریع",
        "درخواست استعلام {keyword}",
    ],
    SearchIntent.NAVIGATIONAL.value: [
        "{keyword} - صفحه رسمی",
        "درباره {keyword}",
        "{keyword} - تماس با ما",
        "{keyword} - خدمات ما",
    ],
}

# Arabic templates - native patterns
BLOG_TITLE_TEMPLATES_AR: Dict[str, List[str]] = {
    SearchIntent.INFORMATIONAL.value: [
        "دليل شامل لـ{keyword}",
        "كل ما تحتاج معرفته عن {keyword}",
        "{keyword}: دليل كامل",
        "فهم {keyword}: دليل الخبراء",
    ],
    SearchIntent.COMMERCIAL.value: [
        "أفضل خدمات {keyword} في 2026",
        "مقارنة {keyword}",
        "كيفية اختيار {keyword} المناسب",
        "حلول {keyword} لعملك",
    ],
    SearchIntent.TRANSACTIONAL.value: [
        "احصل على {keyword} اليوم",
        "{keyword}: الأسعار والحجز",
        "اطلب {keyword} - توصيل سريع",
        "{keyword} - اطلب عرض سعر",
    ],
    SearchIntent.NAVIGATIONAL.value: [
        "{keyword} - الصفحة الرسمية",
        "عن {keyword}",
        "{keyword} - اتصل بنا",
        "{keyword} - خدماتنا",
    ],
}

# Kurdish (Sorani) templates - native patterns
BLOG_TITLE_TEMPLATES_KU: Dict[str, List[str]] = {
    SearchIntent.INFORMATIONAL.value: [
        "ڕێنمایی تەواو بۆ {keyword}",
        "هەموو شتێک دەربارەی {keyword}",
        "{keyword}: ڕێنمایی گشتگیر",
        "ناسینی {keyword}",
    ],
    SearchIntent.COMMERCIAL.value: [
        "باشترین خزمەتگوزاری {keyword} لە ٢٠٢٦",
        "بەراوردکردنی {keyword}",
        "چۆن {keyword}ـی گونجاو هەڵبژێرین",
        "چارەسەرەکانی {keyword} بۆ بازرگانی",
    ],
    SearchIntent.TRANSACTIONAL.value: [
        "{keyword} - داواکاری ئۆنلاین",
        "نرخ و حجز بۆ {keyword}",
        "{keyword} بە گەیاندنی خێرا",
        "داواکردنی نرخ بۆ {keyword}",
    ],
    SearchIntent.NAVIGATIONAL.value: [
        "{keyword} - لاپەڕەی فەرمی",
        "دەربارەی {keyword}",
        "{keyword} - پەیوەندیمان پێوە بکە",
        "{keyword} - خزمەتگوزارییەکانمان",
    ],
}

# Map language codes to template dictionaries
BLOG_TITLE_TEMPLATES_BY_LANG: Dict[str, Dict[str, List[str]]] = {
    "en": BLOG_TITLE_TEMPLATES_EN,
    "fa": BLOG_TITLE_TEMPLATES_FA,
    "ar": BLOG_TITLE_TEMPLATES_AR,
    "ku": BLOG_TITLE_TEMPLATES_KU,
}

# Backward compatibility alias
BLOG_TITLE_TEMPLATES = BLOG_TITLE_TEMPLATES_EN


def generate_blog_title(keyword: str, intent: str = 'informational', language: str = 'en') -> str:
    """
    Generate a blog title using language-specific templates (no LLM call - instant).

    Uses the first template for the given intent and language.
    User can edit in preview modal.

    Args:
        keyword: The primary keyword
        intent: Search intent (informational, commercial, transactional, navigational)
        language: ISO 639-1 language code (en, fa, ar, ku)

    Returns:
        Generated blog title with keyword inserted in the target language

    Example:
        >>> generate_blog_title("freight forwarding iraq", "informational", "en")
        "Complete Guide to Freight Forwarding Iraq"

        >>> generate_blog_title("حمل بار به عراق", "informational", "fa")
        "راهنمای جامع حمل بار به عراق"
    """
    # Get language-specific templates, fallback to English
    lang_templates = BLOG_TITLE_TEMPLATES_BY_LANG.get(
        language.lower() if language else 'en',
        BLOG_TITLE_TEMPLATES_EN
    )

    templates = lang_templates.get(
        intent.lower() if intent else 'informational',
        lang_templates[SearchIntent.INFORMATIONAL.value]
    )

    # Use first template
    template = templates[0]

    # For English, capitalize keyword; for RTL languages, use as-is
    if language.lower() in ('fa', 'ar', 'ku'):
        formatted_keyword = keyword if keyword else 'موضوع'
    else:
        formatted_keyword = keyword.title() if keyword else 'Topic'

    return template.format(keyword=formatted_keyword)


# ═══════════════════════════════════════════════════════════════════════════════
# CCSC ROW DATA CLASS
# The canonical data structure for content strategy rows
# ═══════════════════════════════════════════════════════════════════════════════

@dataclass
class CCSCRow:
    """
    CCSC v2.2.0 Keywords Sheet Row (18 columns).

    This is the canonical data structure for content strategy rows.
    Use this for both preview generation and sheet writing.

    Symbolic Fields (Preview Phase):
        - temp_id: Symbolic identifier (e.g., "hub_freight_001")
        - parent_ref: Symbolic reference to parent hub (e.g., "hub_freight_001")

    Physical Fields (Finalize Phase):
        - keyword_id: Physical row ID (e.g., "KW-001")
        - pillar_page_id: Physical row number of parent hub (e.g., "2")
    """
    # === Core Identity ===
    keyword_id: str = ""                    # A: Auto-generated (KW-001)
    primary_keyword: str = ""               # B: Main target keyword
    blog_title: str = ""                    # C: Generated title

    # === SEO & Structure ===
    lsi_keywords: str = ""                  # D: Related keywords (comma-separated)
    topic_cluster: str = ""                 # E: Hub name
    content_type: str = "Spoke"             # F: Hub, Spoke, Standalone
    pillar_page_id: str = ""                # G: Hub row number (empty for hubs)
    search_intent: str = "informational"    # H: Intent type
    target_wordcount: int = 1500            # I: Word count target

    # === Brand & Style ===
    style: str = ""                         # J: Writing style
    customer_offer: str = ""                # K: CTA text
    language: str = "en"                    # L: ISO 639-1 code

    # === Workflow ===
    priority: str = "P2"                    # M: P1, P2, P3
    status: str = "pending"                 # N: pending, in_progress, completed, failed
    assigned_date: str = ""                 # O: YYYY-MM-DD
    completed_date: str = ""                # P: YYYY-MM-DD (empty initially)
    post_url: str = ""                      # Q: WordPress URL (empty initially)
    notes: str = ""                         # R: Metadata

    # === Symbolic Linking (Preview Only - NOT written to sheet) ===
    temp_id: str = field(default="", repr=False)       # Symbolic ID
    parent_ref: str = field(default="", repr=False)    # Symbolic parent reference

    def to_sheet_row(self) -> List[str]:
        """
        Convert to list for Google Sheets API (18 columns).

        Excludes symbolic fields (temp_id, parent_ref) which are internal only.

        Returns:
            List of 18 string values in CCSC column order
        """
        return [
            self.keyword_id,
            self.primary_keyword,
            self.blog_title,
            self.lsi_keywords,
            self.topic_cluster,
            self.content_type,
            str(self.pillar_page_id) if self.pillar_page_id else "",
            self.search_intent,
            str(self.target_wordcount),
            self.style,
            self.customer_offer,
            self.language,
            self.priority,
            self.status,
            self.assigned_date,
            self.completed_date,
            self.post_url,
            self.notes,
        ]

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary (includes symbolic fields for preview)."""
        return asdict(self)

    def to_preview_dict(self) -> Dict[str, Any]:
        """
        Convert to dictionary for UI preview.

        Includes symbolic fields for frontend display.
        """
        return {
            'temp_id': self.temp_id,
            'parent_ref': self.parent_ref,
            'keyword_id': self.keyword_id,
            'primary_keyword': self.primary_keyword,
            'blog_title': self.blog_title,
            'lsi_keywords': self.lsi_keywords,
            'topic_cluster': self.topic_cluster,
            'content_type': self.content_type,
            'pillar_page_id': self.pillar_page_id,
            'search_intent': self.search_intent,
            'target_wordcount': self.target_wordcount,
            'style': self.style,
            'customer_offer': self.customer_offer,
            'language': self.language,
            'priority': self.priority,
            'status': self.status,
            'assigned_date': self.assigned_date,
            'completed_date': self.completed_date,
            'post_url': self.post_url,
            'notes': self.notes,
        }


# ═══════════════════════════════════════════════════════════════════════════════
# VALIDATION UTILITIES
# ═══════════════════════════════════════════════════════════════════════════════

def validate_row(row: CCSCRow) -> List[str]:
    """
    Validate a CCSC row against schema requirements.

    Args:
        row: CCSCRow instance to validate

    Returns:
        List of validation error messages (empty if valid)
    """
    errors = []

    # Required fields
    if not row.primary_keyword:
        errors.append("primary_keyword is required")
    if not row.blog_title:
        errors.append("blog_title is required")
    if not row.topic_cluster:
        errors.append("topic_cluster is required")

    # Enum validation
    if row.content_type not in [e.value for e in ContentType]:
        errors.append(f"content_type must be one of: {[e.value for e in ContentType]}")
    if row.search_intent not in [e.value for e in SearchIntent]:
        errors.append(f"search_intent must be one of: {[e.value for e in SearchIntent]}")
    if row.priority not in [e.value for e in Priority]:
        errors.append(f"priority must be one of: {[e.value for e in Priority]}")
    if row.status not in [e.value for e in Status]:
        errors.append(f"status must be one of: {[e.value for e in Status]}")

    # Spoke must have pillar_page_id or parent_ref
    if row.content_type == ContentType.SPOKE.value:
        if not row.pillar_page_id and not row.parent_ref:
            errors.append("Spoke must have pillar_page_id or parent_ref")

    # Word count validation
    if row.target_wordcount < 300:
        errors.append("target_wordcount should be at least 300")
    if row.target_wordcount > 10000:
        errors.append("target_wordcount should not exceed 10000")

    return errors


def get_header_row() -> List[str]:
    """
    Get the header row for Keywords Sheet.

    Returns:
        List of 18 column headers matching CCSC_COLUMNS
    """
    return CCSC_COLUMNS.copy()


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORTS
# ═══════════════════════════════════════════════════════════════════════════════

__all__ = [
    # Constants
    'CCSC_COLUMNS',
    'CCSC_COLUMN_COUNT',
    'WORD_COUNT_MAP',
    'DEFAULT_WORD_COUNT',
    'BLOG_TITLE_TEMPLATES',

    # Enums
    'ContentType',
    'SearchIntent',
    'Priority',
    'Status',

    # Functions
    'get_target_wordcount',
    'generate_blog_title',
    'validate_row',
    'get_header_row',

    # Data Class
    'CCSCRow',
]
