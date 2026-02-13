"""
API Request Models
EPIC-19 API Contract v1.1.0

Pydantic models for validating API request bodies.
All models include OpenAPI documentation with examples.
"""

from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, field_validator, ConfigDict
import re


class CreateSessionRequest(BaseModel):
    """
    Request body for starting a new onboarding session.

    The URL will be crawled and analyzed to extract:
    - Contact information (emails, phones, social links)
    - Brand voice and tone analysis
    - Competitor discovery
    - Keyword strategy generation
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "url": "https://acme-corp.com",
                "force": True,
                "options": None
            }
        }
    )

    url: str = Field(
        ...,
        description="Website URL to analyze. Protocol (https://) is added automatically if missing.",
        examples=["https://example.com", "acme-corp.com"],
        json_schema_extra={"example": "https://acme-corp.com"}
    )
    force: bool = Field(
        default=True,
        description="If True, bypass robots.txt restrictions during crawling. Recommended for most use cases."
    )
    options: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Optional crawl configuration (max_pages, timeout, etc.)"
    )

    @field_validator("url")
    @classmethod
    def validate_url(cls, v: str) -> str:
        """Validate and normalize URL."""
        v = v.strip()
        if not v:
            raise ValueError("URL cannot be empty")

        # Add https:// if no protocol specified
        if not v.startswith(("http://", "https://")):
            v = f"https://{v}"

        # Basic URL validation
        url_pattern = re.compile(
            r"^https?://"  # http:// or https://
            r"(?:(?:[A-Z0-9](?:[A-Z0-9-]{0,61}[A-Z0-9])?\.)+[A-Z]{2,6}\.?|"  # domain
            r"localhost|"  # localhost
            r"\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})"  # or ip
            r"(?::\d+)?"  # optional port
            r"(?:/?|[/?]\S+)$",
            re.IGNORECASE
        )

        if not url_pattern.match(v):
            raise ValueError(f"Invalid URL format: {v}")

        return v


class GenerateConfigRequest(BaseModel):
    """
    Request body for generating client configuration files.

    This creates the YAML config files needed to run the content pipeline
    for a new client. The session must be in 'complete' status.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "client_id": "acme_corp",
                "google_sheet_id": "1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms",
                "wordpress_url": "https://blog.acme-corp.com"
            }
        }
    )

    client_id: str = Field(
        ...,
        min_length=2,
        max_length=50,
        pattern=r"^[a-z][a-z0-9_]*$",
        description="Unique client identifier. Must be lowercase, start with a letter, and may contain underscores.",
        examples=["acme_corp", "my_client", "company_xyz"],
        json_schema_extra={"example": "acme_corp"}
    )
    google_sheet_id: Optional[str] = Field(
        default=None,
        description="Google Sheet ID for content tracking. Found in the sheet URL after /d/",
        examples=["1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms"]
    )
    wordpress_url: Optional[str] = Field(
        default=None,
        description="WordPress site URL for automatic publishing",
        examples=["https://blog.acme-corp.com"]
    )

    @field_validator("wordpress_url")
    @classmethod
    def validate_wordpress_url(cls, v: Optional[str]) -> Optional[str]:
        """Validate WordPress URL if provided."""
        if v is None:
            return v

        v = v.strip()
        if not v.startswith(("http://", "https://")):
            v = f"https://{v}"

        return v


class PreviewConfigRequest(BaseModel):
    """
    Request body for previewing configuration files before generation.

    Returns the YAML content that would be written, without actually
    creating the files. Use this to review before committing.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "client_id": "acme_corp",
                "google_sheet_id": None,
                "wordpress_url": None
            }
        }
    )

    client_id: str = Field(
        ...,
        min_length=2,
        max_length=50,
        pattern=r"^[a-z][a-z0-9_]*$",
        description="Desired client identifier for the config files",
        json_schema_extra={"example": "acme_corp"}
    )
    google_sheet_id: Optional[str] = Field(
        default=None,
        description="Google Sheet ID for content tracking"
    )
    wordpress_url: Optional[str] = Field(
        default=None,
        description="WordPress site URL for publishing"
    )


class StrategyPreviewRequest(BaseModel):
    """
    Request body for previewing CCSC v2.2.0 content strategy rows.

    Generates 18-column preview with symbolic IDs, intent-based word counts,
    and deduplication. Returns rows for user review before writing to GSheet.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "publishing_schedule": {"frequency": "weekly", "preferred_days": ["monday", "wednesday", "friday"]},
                "custom_topics": [],
                "enrich": True,
                "style": "",
                "customer_offer": ""
            }
        }
    )

    publishing_schedule: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Publishing frequency and preferred days"
    )
    custom_topics: List[str] = Field(
        default_factory=list,
        description="Additional topics to include in strategy"
    )
    enrich: bool = Field(
        default=True,
        description="Run LLM metadata enrichment on preview rows"
    )
    style: Optional[str] = Field(
        default=None,
        description="Brand writing style override"
    )
    customer_offer: Optional[str] = Field(
        default=None,
        description="Customer offer/CTA override"
    )
    force_refresh: bool = Field(
        default=False,
        description="Force regeneration even if cached preview exists"
    )


class StrategyFinalizeRequest(BaseModel):
    """
    Request body for finalizing content strategy and writing to Google Sheets.

    Accepts user-filtered rows from preview, resolves symbolic IDs to physical
    row numbers, heals orphaned spokes, and writes to the Keywords tab.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "client_id": "acme_corp",
                "rows": []
            }
        }
    )

    client_id: str = Field(
        ...,
        min_length=2,
        max_length=50,
        pattern=r"^[a-z][a-z0-9_]*$",
        description="Client identifier for GSheet lookup"
    )
    rows: List[Dict[str, Any]] = Field(
        ...,
        min_length=1,
        description="User-selected rows from strategy preview"
    )


class RegenerateStrategyRequest(BaseModel):
    """
    Request body for regenerating content strategy for a specific language.

    Each language gets independent competitor discovery and keyword generation
    based on localized SERP results.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "force_refresh": False,
                "max_competitors": 5,
                "num_clusters": 0
            }
        }
    )

    force_refresh: bool = Field(
        default=False,
        description="If True, regenerate even if cached results exist for this language"
    )
    max_competitors: int = Field(
        default=5,
        ge=1,
        le=10,
        description="Maximum number of competitors to discover (1-10)"
    )
    num_clusters: int = Field(
        default=0,
        ge=0,
        le=12,
        description="Number of keyword clusters (0=auto-detect via LLM, 1-12=manual override)"
    )
