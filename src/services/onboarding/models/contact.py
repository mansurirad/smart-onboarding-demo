"""
Epic 19: Contact Information Model

Data class for contact information extracted from website.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass
class ContactInfo:
    """
    Contact information extracted from a website.

    This is the output of ContactExtractor (STORY-19-002).
    """

    # Company identification
    company_name: Optional[str] = None
    company_name_persian: Optional[str] = None  # For RTL clients
    company_name_arabic: Optional[str] = None   # For Arabic clients

    # Email addresses
    emails: List[str] = field(default_factory=list)
    primary_email: Optional[str] = None

    # Phone numbers
    phones: List[str] = field(default_factory=list)
    primary_phone: Optional[str] = None

    # Physical address
    address: Optional[str] = None
    city: Optional[str] = None
    country: Optional[str] = None

    # Social media
    social_links: Dict[str, str] = field(default_factory=dict)

    # Website
    website: Optional[str] = None
    domain: Optional[str] = None

    # Confidence scores (0.0 - 1.0)
    confidence: float = 0.0
    extraction_notes: List[str] = field(default_factory=list)

    def has_minimum_info(self) -> bool:
        """Check if we have at least the minimum required contact info."""
        return bool(self.company_name or self.primary_email or self.website)

    def get_display_name(self) -> str:
        """Get the best available display name."""
        return (
            self.company_name_persian or
            self.company_name_arabic or
            self.company_name or
            self.domain or
            "Unknown"
        )

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "company_name": self.company_name,
            "company_name_persian": self.company_name_persian,
            "company_name_arabic": self.company_name_arabic,
            "emails": self.emails,
            "primary_email": self.primary_email,
            "phones": self.phones,
            "primary_phone": self.primary_phone,
            "address": self.address,
            "city": self.city,
            "country": self.country,
            "social_links": self.social_links,
            "website": self.website,
            "domain": self.domain,
            "confidence": self.confidence,
            "extraction_notes": self.extraction_notes,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "ContactInfo":
        """Reconstruct from dictionary."""
        return cls(
            company_name=data.get("company_name"),
            company_name_persian=data.get("company_name_persian"),
            company_name_arabic=data.get("company_name_arabic"),
            emails=data.get("emails", []),
            primary_email=data.get("primary_email"),
            phones=data.get("phones", []),
            primary_phone=data.get("primary_phone"),
            address=data.get("address"),
            city=data.get("city"),
            country=data.get("country"),
            social_links=data.get("social_links", {}),
            website=data.get("website"),
            domain=data.get("domain"),
            confidence=data.get("confidence", 0.0),
            extraction_notes=data.get("extraction_notes", []),
        )
