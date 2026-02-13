"""
Epic 19: Brand Analysis Model - STORY-19-003

Data class for brand analysis extracted via LLM from website content.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional
from enum import Enum


class BrandTone(str, Enum):
    """Brand voice tone classification."""
    PROFESSIONAL = "professional"
    CASUAL = "casual"
    AUTHORITATIVE = "authoritative"
    FRIENDLY = "friendly"
    TECHNICAL = "technical"
    INSPIRATIONAL = "inspirational"
    CORPORATE = "corporate"
    CONVERSATIONAL = "conversational"


class ArabicDialect(str, Enum):
    """Arabic dialect classification for regional targeting."""
    MSA = "msa"  # Modern Standard Arabic
    IRAQI = "iraqi"
    GULF = "gulf"  # Khaleeji
    LEVANTINE = "levantine"
    EGYPTIAN = "egyptian"
    MAGHREBI = "maghrebi"
    UNKNOWN = "unknown"


@dataclass
class BrandVoice:
    """
    Brand voice characteristics extracted from website content.
    """
    # Primary tone (e.g., professional, casual, technical)
    primary_tone: str = "professional"

    # Secondary tones that complement the primary
    secondary_tones: List[str] = field(default_factory=list)

    # Formality level (1-5, where 1=very casual, 5=very formal)
    formality_level: int = 3

    # Writing style characteristics
    uses_first_person: bool = True  # "We" vs "The company"
    uses_technical_jargon: bool = False
    uses_emotional_language: bool = False
    sentence_complexity: str = "medium"  # simple, medium, complex

    # Sample phrases that exemplify the brand voice
    sample_phrases: List[str] = field(default_factory=list)


@dataclass
class TerminologyGlossary:
    """
    Industry-specific terminology and preferred terms.
    """
    # Core industry terms (e.g., "freight forwarding", "customs clearance")
    industry_terms: List[str] = field(default_factory=list)

    # Preferred terms mapping (e.g., {"shipment": "cargo", "client": "partner"})
    preferred_terms: Dict[str, str] = field(default_factory=dict)

    # Terms to avoid (competitor names, negative terms)
    avoid_terms: List[str] = field(default_factory=list)

    # Branded terms specific to this company
    branded_terms: List[str] = field(default_factory=list)


@dataclass
class BrandAnalysis:
    """
    Complete brand analysis output from LLM analysis.

    This is the output of BrandAnalyzer (STORY-19-003).
    """
    # Company identification
    company_name: Optional[str] = None
    tagline: Optional[str] = None

    # Brand voice
    brand_voice: BrandVoice = field(default_factory=BrandVoice)

    # For Arabic/Persian content: detected dialect
    detected_dialect: str = "unknown"
    dialect_confidence: float = 0.0

    # Terminology
    terminology: TerminologyGlossary = field(default_factory=TerminologyGlossary)

    # Unique Selling Propositions (USPs)
    usps: List[str] = field(default_factory=list)

    # Target audience
    target_audience: List[str] = field(default_factory=list)

    # Industry/niche
    industry: Optional[str] = None
    niche: Optional[str] = None

    # Geographic focus
    geographic_focus: List[str] = field(default_factory=list)

    # Content themes found
    content_themes: List[str] = field(default_factory=list)

    # Analysis metadata
    source_pages_analyzed: int = 0
    total_text_analyzed: int = 0  # character count
    confidence: float = 0.0
    analysis_notes: List[str] = field(default_factory=list)

    def has_sufficient_data(self) -> bool:
        """Check if analysis has enough data to be useful."""
        return (
            bool(self.company_name) or
            bool(self.usps) or
            bool(self.terminology.industry_terms) or
            self.confidence >= 0.5
        )

    def get_voice_summary(self) -> str:
        """Get a one-line summary of brand voice."""
        voice = self.brand_voice
        formality_map = {1: "very casual", 2: "casual", 3: "balanced", 4: "formal", 5: "very formal"}
        formality = formality_map.get(voice.formality_level, "balanced")

        return f"{voice.primary_tone}, {formality}, {voice.sentence_complexity} complexity"

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "company_name": self.company_name,
            "tagline": self.tagline,
            "brand_voice": {
                "primary_tone": self.brand_voice.primary_tone,
                "secondary_tones": self.brand_voice.secondary_tones,
                "formality_level": self.brand_voice.formality_level,
                "uses_first_person": self.brand_voice.uses_first_person,
                "uses_technical_jargon": self.brand_voice.uses_technical_jargon,
                "uses_emotional_language": self.brand_voice.uses_emotional_language,
                "sentence_complexity": self.brand_voice.sentence_complexity,
                "sample_phrases": self.brand_voice.sample_phrases,
            },
            "detected_dialect": self.detected_dialect,
            "dialect_confidence": self.dialect_confidence,
            "terminology": {
                "industry_terms": self.terminology.industry_terms,
                "preferred_terms": self.terminology.preferred_terms,
                "avoid_terms": self.terminology.avoid_terms,
                "branded_terms": self.terminology.branded_terms,
            },
            "usps": self.usps,
            "target_audience": self.target_audience,
            "industry": self.industry,
            "niche": self.niche,
            "geographic_focus": self.geographic_focus,
            "content_themes": self.content_themes,
            "source_pages_analyzed": self.source_pages_analyzed,
            "total_text_analyzed": self.total_text_analyzed,
            "confidence": self.confidence,
            "analysis_notes": self.analysis_notes,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "BrandAnalysis":
        """Reconstruct from dictionary."""
        voice_data = data.get("brand_voice", {})
        term_data = data.get("terminology", {})

        brand_voice = BrandVoice(
            primary_tone=voice_data.get("primary_tone", "professional"),
            secondary_tones=voice_data.get("secondary_tones", []),
            formality_level=voice_data.get("formality_level", 3),
            uses_first_person=voice_data.get("uses_first_person", True),
            uses_technical_jargon=voice_data.get("uses_technical_jargon", False),
            uses_emotional_language=voice_data.get("uses_emotional_language", False),
            sentence_complexity=voice_data.get("sentence_complexity", "medium"),
            sample_phrases=voice_data.get("sample_phrases", []),
        )

        terminology = TerminologyGlossary(
            industry_terms=term_data.get("industry_terms", []),
            preferred_terms=term_data.get("preferred_terms", {}),
            avoid_terms=term_data.get("avoid_terms", []),
            branded_terms=term_data.get("branded_terms", []),
        )

        return cls(
            company_name=data.get("company_name"),
            tagline=data.get("tagline"),
            brand_voice=brand_voice,
            detected_dialect=data.get("detected_dialect", "unknown"),
            dialect_confidence=data.get("dialect_confidence", 0.0),
            terminology=terminology,
            usps=data.get("usps", []),
            target_audience=data.get("target_audience", []),
            industry=data.get("industry"),
            niche=data.get("niche"),
            geographic_focus=data.get("geographic_focus", []),
            content_themes=data.get("content_themes", []),
            source_pages_analyzed=data.get("source_pages_analyzed", 0),
            total_text_analyzed=data.get("total_text_analyzed", 0),
            confidence=data.get("confidence", 0.0),
            analysis_notes=data.get("analysis_notes", []),
        )
