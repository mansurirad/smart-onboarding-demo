"""
Dialect Detection Service - Proof of Concept
Epic 19: Smart Client Intelligence
STORY-19-003: Brand Voice Analyzer (Dialect Detection)

This module detects Arabic dialect variants from website content using
vocabulary markers specific to each regional dialect.

Supported Dialects:
- Gulf Arabic (Saudi, UAE, Kuwait, Qatar, Bahrain, Oman)
- Egyptian Arabic
- Levantine Arabic (Lebanon, Syria, Jordan, Palestine)
- Maghrebi Arabic (Morocco, Algeria, Tunisia)
- Modern Standard Arabic (MSA - formal/media)

Usage:
    from src.services.onboarding.dialect_detector import DialectDetector

    detector = DialectDetector()
    result = detector.detect("أبغى أحجز تذكرة طيران")  # Gulf marker
    print(result)  # DialectResult(dialect="gulf", confidence=0.85, markers_found=["أبغى"])
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Set, Tuple
from enum import Enum
import re
import logging

logger = logging.getLogger(__name__)


class ArabicDialect(Enum):
    """Supported Arabic dialect classifications."""
    GULF = "gulf"              # Saudi, UAE, Kuwait, Qatar, Bahrain, Oman
    EGYPTIAN = "egyptian"      # Egypt
    LEVANTINE = "levantine"    # Lebanon, Syria, Jordan, Palestine
    MAGHREBI = "maghrebi"      # Morocco, Algeria, Tunisia
    MSA = "msa"                # Modern Standard Arabic (formal)
    IRAQI = "iraqi"            # Iraq (distinct from Gulf)
    UNKNOWN = "unknown"


@dataclass
class DialectResult:
    """Result of dialect detection."""
    dialect: ArabicDialect
    confidence: float              # 0.0 - 1.0
    markers_found: List[str]       # Vocabulary markers that triggered detection
    dialect_scores: Dict[str, float]  # Score for each dialect
    sample_text: str = ""          # Sample of analyzed text

    def to_dict(self) -> Dict:
        return {
            "dialect": self.dialect.value,
            "confidence": round(self.confidence, 2),
            "markers_found": self.markers_found,
            "dialect_scores": {k: round(v, 2) for k, v in self.dialect_scores.items()},
        }


class DialectDetector:
    """
    Arabic dialect detector using vocabulary marker analysis.

    The detector uses a curated list of vocabulary markers that are
    characteristic of specific Arabic dialects. This approach is more
    reliable than n-gram analysis for distinguishing regional variants.

    Methodology:
    1. Tokenize input text
    2. Match against dialect-specific vocabulary markers
    3. Score each dialect based on marker frequency
    4. Return highest-scoring dialect with confidence
    """

    # ==========================================================================
    # VOCABULARY MARKERS
    # ==========================================================================
    # These are words/phrases that strongly indicate a specific dialect.
    # Compiled from linguistic research on Arabic dialectology.
    # ==========================================================================

    GULF_MARKERS: Set[str] = {
        # First person verbs (unique Gulf conjugation)
        "أبي", "أبغى", "أبا",           # "I want" (Gulf)
        "ودي", "ودّي",                  # "I wish/want" (Gulf)

        # Common Gulf vocabulary
        "زين", "زينة",                  # "good/fine" (Gulf)
        "مب", "مو", "موب",             # "not" (Gulf negation)
        "شلون", "شلونك",               # "how/how are you" (Gulf)
        "وايد", "واجد",                # "very/much" (Gulf)
        "هالحين", "الحين",              # "now" (Gulf)
        "شي", "شيء",                   # common usage pattern
        "يالله", "يلا",                 # "let's go/come on"
        "خوش",                         # "good/nice" (Gulf)
        "دراهم",                       # currency reference (UAE/Gulf)

        # Gulf-specific phrases
        "عيل",                         # "so/then" (Gulf)
        "هيه", "إيه",                  # "yes" (Gulf)
        "لا والله",                    # "no, by God" (common Gulf)
    }

    EGYPTIAN_MARKERS: Set[str] = {
        # Egyptian unique vocabulary
        "عايز", "عايزة", "عاوز",        # "I want" (Egyptian)
        "ازاي", "إزاي", "ازيك",        # "how/how are you" (Egyptian)
        "كده", "كدا", "كدة",           # "like this" (Egyptian)
        "دلوقتي", "دلوقت",             # "now" (Egyptian)
        "بتاع", "بتاعت", "بتوع",       # possessive particle (Egyptian)
        "قوي", "أوي",                  # "very" (Egyptian)
        "ليه",                         # "why" (Egyptian)
        "فين",                         # "where" (Egyptian)
        "معلش", "معليش",               # "never mind" (Egyptian)
        "خلاص",                        # "enough/done" (common but Egyptian usage)
        "جنيه",                        # "pound" (Egyptian currency)
        "حاجة", "حاجات",               # "thing/things" (Egyptian)
        "طب", "طيب",                   # "okay/well" (Egyptian filler)
        "يعني",                        # "meaning/like" (very common Egyptian)
        "برضه", "برضو",                # "also/still" (Egyptian)
    }

    LEVANTINE_MARKERS: Set[str] = {
        # Levantine unique vocabulary
        "بدي", "بدّي", "بدك",          # "I want" (Levantine)
        "كيف", "كيفك", "كيفك؟",        # "how/how are you" (Levantine)
        "هيك", "هيك؟", "هيكي",         # "like this" (Levantine)
        "هلق", "هلأ", "هلقيت",         # "now" (Levantine)
        "كتير", "كثير",                # "very/much" (Levantine)
        "شو",                          # "what" (Levantine)
        "ليش",                         # "why" (Levantine)
        "وين",                         # "where" (Levantine)
        "منيح", "منيحة",               # "good/fine" (Levantine)
        "يلا",                         # "let's go" (Levantine/common)
        "ليرة",                        # "lira" (Lebanese/Syrian currency)
        "هون",                         # "here" (Levantine)
        "شي",                          # "something" (Levantine usage)
        "معلوم",                       # "of course" (Levantine)
    }

    MAGHREBI_MARKERS: Set[str] = {
        # Maghrebi (North African) vocabulary
        "بغيت", "بغا", "نبغي",         # "I want" (Maghrebi)
        "كيفاش", "كيف داير",           # "how" (Maghrebi)
        "هكدا", "هاكا",                # "like this" (Maghrebi)
        "دابا", "دروك",                # "now" (Maghrebi)
        "بزاف",                        # "very/much" (Maghrebi)
        "شنو", "اشنو",                 # "what" (Maghrebi)
        "علاش", "عْلاش",               # "why" (Maghrebi)
        "فين", "فاين",                 # "where" (Maghrebi variant)
        "مزيان", "مليح",               # "good" (Maghrebi)
        "برشا",                        # "a lot" (Tunisian)
        "دينار",                       # "dinar" (North African currency)
        "والو",                        # "nothing" (Maghrebi)
        "خويا",                        # "brother" (Maghrebi)
        "ماشي",                        # "okay/not" (Maghrebi)
    }

    IRAQI_MARKERS: Set[str] = {
        # Iraqi unique vocabulary (distinct from Gulf)
        "اريد", "أريد",                # "I want" (Iraqi)
        "شلون", "شلونك",               # "how" (shared with Gulf but Iraqi usage)
        "هسه", "هسع",                  # "now" (Iraqi)
        "كلش", "كُلش",                 # "very" (Iraqi)
        "شكو", "شكومكو",               # "what's up" (Iraqi)
        "ليش",                         # "why" (Iraqi)
        "وين", "وينك",                 # "where" (Iraqi)
        "زين", "زينة",                 # "good" (shared with Gulf)
        "آني", "أني",                  # "I" (Iraqi)
        "شسالفة",                      # "what's the story" (Iraqi)
        "خوش",                         # "good" (Iraqi)
        "جاي", "جاية",                 # "coming" (Iraqi usage pattern)
    }

    MSA_MARKERS: Set[str] = {
        # Modern Standard Arabic (formal/media)
        "إن", "أن",                    # formal particles
        "الذي", "التي", "اللذان",      # relative pronouns (formal)
        "هذا", "هذه", "ذلك",           # demonstratives (formal)
        "لكن", "ولكن",                 # "but" (formal)
        "حيث",                         # "where/since" (formal)
        "إذ", "إذا",                   # conditional (formal)
        "قد",                          # perfective marker (formal)
        "سوف", "سـ",                   # future markers (formal)
        "يجب", "ينبغي",                # "must/should" (formal)
        "وفقاً", "وفقًا",              # "according to" (formal)
        "نظراً", "نظرًا",              # "given that" (formal)
        "بالتالي",                     # "therefore" (formal)
        "علاوة",                       # "moreover" (formal)
        "فضلاً",                       # "besides" (formal)
    }

    # Marker weights (some markers are stronger indicators)
    STRONG_MARKER_WEIGHT = 2.0
    NORMAL_MARKER_WEIGHT = 1.0

    # Strong markers (highly distinctive)
    STRONG_MARKERS: Dict[ArabicDialect, Set[str]] = {
        ArabicDialect.GULF: {"أبغى", "ودي", "مب", "وايد", "الحين"},
        ArabicDialect.EGYPTIAN: {"عايز", "ازاي", "بتاع", "دلوقتي", "أوي"},
        ArabicDialect.LEVANTINE: {"بدي", "هيك", "هلق", "كتير", "شو"},
        ArabicDialect.MAGHREBI: {"بغيت", "بزاف", "دابا", "والو", "خويا"},
        ArabicDialect.IRAQI: {"اريد", "هسه", "كلش", "شكو", "آني"},
        ArabicDialect.MSA: {"حيث", "وفقاً", "علاوة", "بالتالي", "نظراً"},
    }

    def __init__(self):
        """Initialize the dialect detector with marker dictionaries."""
        self.dialect_markers: Dict[ArabicDialect, Set[str]] = {
            ArabicDialect.GULF: self.GULF_MARKERS,
            ArabicDialect.EGYPTIAN: self.EGYPTIAN_MARKERS,
            ArabicDialect.LEVANTINE: self.LEVANTINE_MARKERS,
            ArabicDialect.MAGHREBI: self.MAGHREBI_MARKERS,
            ArabicDialect.IRAQI: self.IRAQI_MARKERS,
            ArabicDialect.MSA: self.MSA_MARKERS,
        }

        # Build reverse lookup for efficiency
        self._marker_to_dialect: Dict[str, List[ArabicDialect]] = {}
        for dialect, markers in self.dialect_markers.items():
            for marker in markers:
                if marker not in self._marker_to_dialect:
                    self._marker_to_dialect[marker] = []
                self._marker_to_dialect[marker].append(dialect)

    def detect(self, text: str, min_confidence: float = 0.3) -> DialectResult:
        """
        Detect the Arabic dialect of the given text.

        Args:
            text: Arabic text to analyze
            min_confidence: Minimum confidence threshold (default 0.3)

        Returns:
            DialectResult with detected dialect and confidence score
        """
        if not text or not self._contains_arabic(text):
            return DialectResult(
                dialect=ArabicDialect.UNKNOWN,
                confidence=0.0,
                markers_found=[],
                dialect_scores={},
                sample_text=text[:100] if text else ""
            )

        # Tokenize and normalize
        tokens = self._tokenize(text)

        # Score each dialect
        scores: Dict[ArabicDialect, float] = {d: 0.0 for d in ArabicDialect if d != ArabicDialect.UNKNOWN}
        markers_found: Dict[ArabicDialect, List[str]] = {d: [] for d in ArabicDialect if d != ArabicDialect.UNKNOWN}

        for token in tokens:
            # Check each dialect's markers
            for dialect, markers in self.dialect_markers.items():
                if token in markers:
                    # Apply weight based on marker strength
                    weight = self._get_marker_weight(dialect, token)
                    scores[dialect] += weight
                    markers_found[dialect].append(token)

        # Normalize scores
        total_score = sum(scores.values())
        if total_score == 0:
            # No markers found - likely MSA or unknown
            return DialectResult(
                dialect=ArabicDialect.MSA,
                confidence=0.5,  # Default to MSA with medium confidence
                markers_found=[],
                dialect_scores={d.value: 0.0 for d in scores.keys()},
                sample_text=text[:100]
            )

        normalized_scores = {d: s / total_score for d, s in scores.items()}

        # Find winning dialect
        winning_dialect = max(normalized_scores.keys(), key=lambda d: normalized_scores[d])
        confidence = normalized_scores[winning_dialect]

        # Apply confidence threshold
        if confidence < min_confidence:
            winning_dialect = ArabicDialect.UNKNOWN

        return DialectResult(
            dialect=winning_dialect,
            confidence=confidence,
            markers_found=markers_found[winning_dialect] if winning_dialect in markers_found else [],
            dialect_scores={d.value: s for d, s in normalized_scores.items()},
            sample_text=text[:100]
        )

    def detect_from_pages(self, pages: Dict[str, str]) -> DialectResult:
        """
        Detect dialect from multiple page contents.

        Args:
            pages: Dict mapping page path to text content

        Returns:
            Aggregated DialectResult
        """
        # Combine all page texts
        combined_text = "\n".join(pages.values())
        return self.detect(combined_text)

    def _tokenize(self, text: str) -> List[str]:
        """Tokenize Arabic text into words."""
        # Remove diacritics (harakat)
        text = re.sub(r'[\u064B-\u065F\u0670]', '', text)

        # Split on whitespace and punctuation
        tokens = re.findall(r'[\u0600-\u06FF]+', text)

        return tokens

    def _contains_arabic(self, text: str) -> bool:
        """Check if text contains Arabic characters."""
        return bool(re.search(r'[\u0600-\u06FF]', text))

    def _get_marker_weight(self, dialect: ArabicDialect, marker: str) -> float:
        """Get weight for a marker based on how distinctive it is."""
        if dialect in self.STRONG_MARKERS and marker in self.STRONG_MARKERS[dialect]:
            return self.STRONG_MARKER_WEIGHT
        return self.NORMAL_MARKER_WEIGHT


# =============================================================================
# TESTING EXAMPLES
# =============================================================================

def test_dialect_detector():
    """Test the dialect detector with sample texts."""
    detector = DialectDetector()

    test_cases = [
        # Gulf Arabic
        ("أبغى أحجز تذكرة طيران من دبي", ArabicDialect.GULF, "Gulf - UAE travel"),
        ("وايد حلو هالمكان والجو زين الحين", ArabicDialect.GULF, "Gulf - weather"),

        # Egyptian Arabic
        ("عايز أروح المطار دلوقتي ازاي", ArabicDialect.EGYPTIAN, "Egyptian - airport"),
        ("الموضوع ده كده مش صح أوي", ArabicDialect.EGYPTIAN, "Egyptian - conversation"),

        # Levantine Arabic
        ("بدي أسافر عبكرا كيف الطقس هونيك", ArabicDialect.LEVANTINE, "Levantine - travel"),
        ("شو هيك كتير منيح هلق", ArabicDialect.LEVANTINE, "Levantine - casual"),

        # Maghrebi Arabic
        ("بغيت نمشي للمطار دابا بزاف ضروري", ArabicDialect.MAGHREBI, "Maghrebi - airport"),

        # Iraqi Arabic
        ("اريد أروح للمطار هسه شكو ماكو", ArabicDialect.IRAQI, "Iraqi - travel"),

        # MSA (Formal)
        ("تعتبر الخدمات اللوجستية من أهم القطاعات الاقتصادية حيث تساهم في تطوير التجارة",
         ArabicDialect.MSA, "MSA - formal business"),
    ]

    print("=" * 70)
    print("DIALECT DETECTION TEST RESULTS")
    print("=" * 70)

    passed = 0
    failed = 0

    for text, expected_dialect, description in test_cases:
        result = detector.detect(text)
        status = "✅ PASS" if result.dialect == expected_dialect else "❌ FAIL"

        if result.dialect == expected_dialect:
            passed += 1
        else:
            failed += 1

        print(f"\n{status}: {description}")
        print(f"  Text: {text[:50]}...")
        print(f"  Expected: {expected_dialect.value}")
        print(f"  Detected: {result.dialect.value} (confidence: {result.confidence:.2f})")
        print(f"  Markers: {result.markers_found[:5]}")

    print("\n" + "=" * 70)
    print(f"SUMMARY: {passed}/{passed+failed} tests passed")
    print("=" * 70)

    return passed, failed


if __name__ == "__main__":
    test_dialect_detector()
