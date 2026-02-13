"""
Epic 19: BrandAnalyzer - STORY-19-003

Analyzes brand voice, tone, and terminology from crawled website content using LLM.
Part of Phase 2 (Transform) of the onboarding pipeline.

Usage:
    analyzer = BrandAnalyzer()
    brand_analysis = await analyzer.analyze(crawl_data)
"""

import json
import logging
import re
from typing import Dict, List, Optional, Any

from .models import RawCrawlData
from .models.brand_analysis import (
    BrandAnalysis,
    BrandVoice,
    TerminologyGlossary,
)

logger = logging.getLogger(__name__)


class BrandAnalyzer:
    """
    Analyzes brand characteristics from website content using LLM.

    Design Principles:
    - Single Responsibility: Only analyzes brand voice (no crawling, no config gen)
    - LLM-Powered: Uses Gemini for nuanced brand analysis
    - Structured Output: Returns typed BrandAnalysis dataclass
    - Multi-language: Supports English, Persian, Arabic analysis

    Extracts:
    - Brand voice and tone
    - Industry terminology
    - Unique selling propositions (USPs)
    - Target audience
    - Geographic focus
    - Content themes
    """

    # System prompt for brand analysis
    SYSTEM_PROMPT = """You are an expert brand analyst specializing in B2B companies.
Your task is to analyze website content and extract brand characteristics.

Analyze the provided website text and extract:
1. Company name and tagline
2. Brand voice characteristics (tone, formality, style)
3. Industry-specific terminology
4. Unique selling propositions (USPs)
5. Target audience
6. Geographic focus areas
7. Key content themes

Be precise and factual. Only include information directly supported by the text.
If information is not present, mark it as null or empty.

For Arabic/Persian content, also identify the dialect if possible."""

    # Structured output prompt
    OUTPUT_PROMPT = """Respond with a valid JSON object in this exact format:
{
    "company_name": "string or null",
    "tagline": "string or null",
    "brand_voice": {
        "primary_tone": "one of: professional, casual, authoritative, friendly, technical, inspirational, corporate, conversational",
        "secondary_tones": ["list of additional tones"],
        "formality_level": "integer 1-5 (1=very casual, 5=very formal)",
        "uses_first_person": "boolean - does content use 'we/our' vs 'the company'",
        "uses_technical_jargon": "boolean",
        "uses_emotional_language": "boolean",
        "sentence_complexity": "one of: simple, medium, complex",
        "sample_phrases": ["2-3 phrases that exemplify the brand voice"]
    },
    "detected_dialect": "for Arabic: msa, iraqi, gulf, levantine, egyptian, maghrebi. For Persian: standard. For others: unknown",
    "terminology": {
        "industry_terms": ["list of industry-specific terms found"],
        "preferred_terms": {"term": "preferred_alternative"},
        "branded_terms": ["company-specific branded terms"]
    },
    "usps": ["list of unique selling propositions"],
    "target_audience": ["list of target customer segments"],
    "industry": "primary industry",
    "niche": "specific niche within industry",
    "geographic_focus": ["list of regions/countries mentioned"],
    "content_themes": ["list of recurring themes in content"]
}

Only output the JSON object, no additional text."""

    # Maximum text to analyze (to stay within token limits)
    MAX_TEXT_LENGTH = 15000  # ~4000 tokens

    # Domain TLD to country/region mapping for geographic inference
    DOMAIN_TO_COUNTRY = {
        # Middle East & Central Asia
        ".ir": "Iran",
        ".ae": "United Arab Emirates",
        ".sa": "Saudi Arabia",
        ".kw": "Kuwait",
        ".qa": "Qatar",
        ".bh": "Bahrain",
        ".om": "Oman",
        ".iq": "Iraq",
        ".jo": "Jordan",
        ".lb": "Lebanon",
        ".sy": "Syria",
        ".ps": "Palestine",
        ".ye": "Yemen",
        ".af": "Afghanistan",
        ".pk": "Pakistan",
        ".tr": "Turkey",
        ".il": "Israel",
        # North Africa
        ".eg": "Egypt",
        ".ly": "Libya",
        ".tn": "Tunisia",
        ".dz": "Algeria",
        ".ma": "Morocco",
        ".sd": "Sudan",
        # Europe
        ".de": "Germany",
        ".fr": "France",
        ".uk": "United Kingdom",
        ".co.uk": "United Kingdom",
        ".it": "Italy",
        ".es": "Spain",
        ".nl": "Netherlands",
        ".be": "Belgium",
        ".ch": "Switzerland",
        ".at": "Austria",
        ".se": "Sweden",
        ".no": "Norway",
        ".dk": "Denmark",
        ".fi": "Finland",
        ".pl": "Poland",
        ".cz": "Czech Republic",
        ".gr": "Greece",
        ".pt": "Portugal",
        ".ie": "Ireland",
        ".ru": "Russia",
        # Americas
        ".us": "United States",
        ".ca": "Canada",
        ".mx": "Mexico",
        ".br": "Brazil",
        ".ar": "Argentina",
        ".cl": "Chile",
        ".co": "Colombia",
        # Asia Pacific
        ".cn": "China",
        ".jp": "Japan",
        ".kr": "South Korea",
        ".in": "India",
        ".au": "Australia",
        ".nz": "New Zealand",
        ".sg": "Singapore",
        ".my": "Malaysia",
        ".th": "Thailand",
        ".id": "Indonesia",
        ".ph": "Philippines",
        ".vn": "Vietnam",
        ".hk": "Hong Kong",
        ".tw": "Taiwan",
    }

    # Language code to PRIMARY country (for competitor discovery)
    # Only the main country where this language is predominantly used
    LANGUAGE_TO_PRIMARY_COUNTRY = {
        "fa": "Iran",  # Persian/Farsi - primary is Iran
        "ar": "Saudi Arabia",  # Arabic - use Saudi as default (most common)
        "ku": "Iraq",  # Kurdish - primary is Iraqi Kurdistan
        "tr": "Turkey",
        "he": "Israel",
        "ur": "Pakistan",
        "hi": "India",
        "bn": "Bangladesh",
        "zh": "China",
        "ja": "Japan",
        "ko": "South Korea",
        "de": "Germany",
        "fr": "France",
        "es": "Spain",
        "pt": "Portugal",
        "it": "Italy",
        "nl": "Netherlands",
        "ru": "Russia",
        "pl": "Poland",
        "cs": "Czech Republic",
        "el": "Greece",
        "sv": "Sweden",
        "no": "Norway",
        "da": "Denmark",
        "fi": "Finland",
        "th": "Thailand",
        "vi": "Vietnam",
        "id": "Indonesia",
        "ms": "Malaysia",
        "tl": "Philippines",
    }

    def __init__(self, api_manager=None):
        """
        Initialize BrandAnalyzer.

        Args:
            api_manager: Optional APIManager instance (for dependency injection in tests)
        """
        self._api_manager = api_manager

    @property
    def api_manager(self):
        """Lazy-load API manager to avoid circular imports."""
        if self._api_manager is None:
            from src.utils.api_manager import get_api_manager
            self._api_manager = get_api_manager()
        return self._api_manager

    async def analyze(self, crawl_data: RawCrawlData) -> BrandAnalysis:
        """
        Analyze brand characteristics from crawled website content.

        Args:
            crawl_data: RawCrawlData from WebsiteCrawler

        Returns:
            BrandAnalysis with extracted brand characteristics
        """
        logger.info(f"Analyzing brand for {crawl_data.url} ({len(crawl_data.pages)} pages)")

        # Prepare text for analysis
        text_content = self._prepare_text(crawl_data)
        total_chars = len(text_content)

        if not text_content.strip():
            logger.warning("No text content to analyze")
            return BrandAnalysis(
                analysis_notes=["No text content available for analysis"]
            )

        # Build prompt
        prompt = self._build_prompt(text_content, crawl_data)

        try:
            # Call LLM via API Manager
            # Use task_id "brand_analysis" - configured in api_routing.yaml
            result = self.api_manager.generate(
                task_id="brand_analysis",
                prompt=prompt,
                system_prompt=self.SYSTEM_PROMPT,
                temperature=0.3,  # Lower temperature for more consistent extraction
                max_tokens=2048,
            )

            # Parse LLM response
            analysis = self._parse_response(result["output"])

            # Auto-infer geographic focus if LLM didn't detect it
            if not analysis.geographic_focus:
                inferred_geo = self._infer_geographic_from_signals(analysis, crawl_data)
                if inferred_geo:
                    analysis.geographic_focus = inferred_geo
                    analysis.analysis_notes.append(
                        f"Geographic focus auto-inferred from domain/language: {', '.join(inferred_geo)}"
                    )

            # Add metadata
            analysis.source_pages_analyzed = len(crawl_data.pages)
            analysis.total_text_analyzed = total_chars

            # Calculate confidence based on data completeness
            analysis.confidence = self._calculate_confidence(analysis)

            logger.info(
                f"Brand analysis complete: {analysis.company_name or 'Unknown'}, "
                f"confidence={analysis.confidence:.2f}"
            )

            return analysis

        except Exception as e:
            logger.error(f"Brand analysis failed: {e}")
            return BrandAnalysis(
                source_pages_analyzed=len(crawl_data.pages),
                total_text_analyzed=total_chars,
                confidence=0.0,
                analysis_notes=[f"Analysis failed: {str(e)}"]
            )

    def _prepare_text(self, crawl_data: RawCrawlData) -> str:
        """
        Prepare text content for LLM analysis.

        Prioritizes homepage, about, and services pages.
        Truncates to stay within token limits.

        Args:
            crawl_data: RawCrawlData from crawler

        Returns:
            Prepared text string
        """
        # Priority order for pages
        priority_paths = ["/", "/about", "/about-us", "/services", "/contact"]
        priority_paths_rtl = ["/درباره-ما", "/خدمات", "/تماس"]

        texts = []
        total_length = 0

        # First, add priority pages
        for path in priority_paths + priority_paths_rtl:
            if path in crawl_data.pages:
                page = crawl_data.pages[path]
                page_text = f"=== Page: {page.title or path} ===\n{page.text}\n\n"

                if total_length + len(page_text) <= self.MAX_TEXT_LENGTH:
                    texts.append(page_text)
                    total_length += len(page_text)

        # Then add remaining pages if space allows
        for path, page in crawl_data.pages.items():
            if path not in priority_paths and path not in priority_paths_rtl:
                page_text = f"=== Page: {page.title or path} ===\n{page.text}\n\n"

                if total_length + len(page_text) <= self.MAX_TEXT_LENGTH:
                    texts.append(page_text)
                    total_length += len(page_text)

        return "\n".join(texts)

    def _build_prompt(self, text_content: str, crawl_data: RawCrawlData) -> str:
        """
        Build the analysis prompt.

        Args:
            text_content: Prepared text content
            crawl_data: Original crawl data (for metadata)

        Returns:
            Complete prompt string
        """
        # Detect language hints
        language_hints = crawl_data.get_language_hints()
        language_context = ""
        if language_hints:
            language_context = f"Language hints from website: {', '.join(language_hints)}\n\n"

        prompt = f"""Analyze this website content for brand characteristics.

Website URL: {crawl_data.url}
{language_context}
=== WEBSITE CONTENT ===
{text_content}
=== END CONTENT ===

{self.OUTPUT_PROMPT}"""

        return prompt

    def _parse_response(self, response_text: str) -> BrandAnalysis:
        """
        Parse LLM response into BrandAnalysis object.

        Args:
            response_text: Raw LLM response

        Returns:
            BrandAnalysis object
        """
        # Clean response (remove markdown code blocks if present)
        cleaned = response_text.strip()
        if cleaned.startswith("```json"):
            cleaned = cleaned[7:]
        if cleaned.startswith("```"):
            cleaned = cleaned[3:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
        cleaned = cleaned.strip()

        try:
            data = json.loads(cleaned)
        except json.JSONDecodeError as e:
            logger.warning(f"Failed to parse JSON response: {e}")
            # Try to extract JSON from response
            json_match = re.search(r'\{[\s\S]*\}', response_text)
            if json_match:
                try:
                    data = json.loads(json_match.group())
                except json.JSONDecodeError:
                    logger.error("Could not extract valid JSON from response")
                    return BrandAnalysis(
                        analysis_notes=["Failed to parse LLM response as JSON"]
                    )
            else:
                return BrandAnalysis(
                    analysis_notes=["Failed to parse LLM response as JSON"]
                )

        # Build BrandVoice
        voice_data = data.get("brand_voice", {})
        brand_voice = BrandVoice(
            primary_tone=voice_data.get("primary_tone", "professional"),
            secondary_tones=voice_data.get("secondary_tones", []),
            formality_level=int(voice_data.get("formality_level", 3)),
            uses_first_person=voice_data.get("uses_first_person", True),
            uses_technical_jargon=voice_data.get("uses_technical_jargon", False),
            uses_emotional_language=voice_data.get("uses_emotional_language", False),
            sentence_complexity=voice_data.get("sentence_complexity", "medium"),
            sample_phrases=voice_data.get("sample_phrases", []),
        )

        # Build TerminologyGlossary
        term_data = data.get("terminology", {})
        terminology = TerminologyGlossary(
            industry_terms=term_data.get("industry_terms", []),
            preferred_terms=term_data.get("preferred_terms", {}),
            branded_terms=term_data.get("branded_terms", []),
        )

        # Build BrandAnalysis
        return BrandAnalysis(
            company_name=data.get("company_name"),
            tagline=data.get("tagline"),
            brand_voice=brand_voice,
            detected_dialect=data.get("detected_dialect", "unknown"),
            terminology=terminology,
            usps=data.get("usps", []),
            target_audience=data.get("target_audience", []),
            industry=data.get("industry"),
            niche=data.get("niche"),
            geographic_focus=data.get("geographic_focus", []),
            content_themes=data.get("content_themes", []),
        )

    def _calculate_confidence(self, analysis: BrandAnalysis) -> float:
        """
        Calculate confidence score based on extracted data completeness.

        Args:
            analysis: BrandAnalysis to score

        Returns:
            Confidence score between 0.0 and 1.0
        """
        score = 0.0
        max_score = 10.0

        # Company name: +2.0
        if analysis.company_name:
            score += 2.0

        # USPs: +2.0 (at least 2)
        if len(analysis.usps) >= 2:
            score += 2.0
        elif len(analysis.usps) >= 1:
            score += 1.0

        # Industry terms: +1.5
        if len(analysis.terminology.industry_terms) >= 3:
            score += 1.5
        elif len(analysis.terminology.industry_terms) >= 1:
            score += 0.75

        # Target audience: +1.5
        if len(analysis.target_audience) >= 1:
            score += 1.5

        # Industry identification: +1.0
        if analysis.industry:
            score += 1.0

        # Geographic focus: +1.0
        if len(analysis.geographic_focus) >= 1:
            score += 1.0

        # Content themes: +1.0
        if len(analysis.content_themes) >= 2:
            score += 1.0

        return min(score / max_score, 1.0)

    def _infer_geographic_from_signals(
        self,
        analysis: BrandAnalysis,
        crawl_data: RawCrawlData
    ) -> List[str]:
        """
        Infer geographic focus from URL domain and detected language.

        This is a fallback when LLM analysis doesn't extract geographic info.
        Uses domain TLD (.ir → Iran) and language (fa → Iran) as signals.

        Args:
            analysis: BrandAnalysis (may have empty geographic_focus)
            crawl_data: RawCrawlData with URL and language hints

        Returns:
            List of inferred geographic regions
        """
        # If LLM already found geographic focus, don't override
        if analysis.geographic_focus:
            return analysis.geographic_focus

        inferred = []

        # 1. Infer from domain TLD
        url = crawl_data.url.lower()
        for tld, country in self.DOMAIN_TO_COUNTRY.items():
            # Check both exact TLD and subdomain patterns
            if url.endswith(tld) or url.endswith(tld + "/") or (tld + "/" in url):
                inferred.append(country)
                logger.debug(f"Inferred geographic focus from domain {tld}: {country}")
                break

        # 2. Infer from detected language (only if domain didn't give us a country)
        if not inferred:
            language_hints = crawl_data.get_language_hints()
            for hint in language_hints:
                # Extract language code (e.g., "fa" from "fa-IR" or "fa")
                lang_code = hint.split("-")[0].lower() if "-" in hint else hint.lower()

                if lang_code in self.LANGUAGE_TO_PRIMARY_COUNTRY:
                    country = self.LANGUAGE_TO_PRIMARY_COUNTRY[lang_code]
                    inferred.append(country)
                    logger.debug(f"Inferred geographic focus from language {lang_code}: {country}")
                    break  # Only use first detected language

        # 3. Infer from Arabic dialect (only if still no country)
        if not inferred and analysis.detected_dialect and analysis.detected_dialect != "unknown":
            dialect_to_country = {
                "iraqi": "Iraq",
                "gulf": "Saudi Arabia",  # Use Saudi as default for Gulf
                "levantine": "Jordan",  # Use Jordan as default for Levant
                "egyptian": "Egypt",
                "maghrebi": "Morocco",  # Use Morocco as default for Maghreb
                "msa": "Saudi Arabia",  # MSA defaults to Saudi
            }
            if analysis.detected_dialect in dialect_to_country:
                country = dialect_to_country[analysis.detected_dialect]
                inferred.append(country)
                logger.debug(f"Inferred geographic focus from dialect: {country}")

        if inferred:
            logger.info(f"Auto-inferred geographic focus: {inferred}")

        return inferred


# Convenience function
async def analyze_brand(crawl_data: RawCrawlData) -> BrandAnalysis:
    """
    Convenience function to analyze brand.

    Args:
        crawl_data: RawCrawlData from WebsiteCrawler

    Returns:
        BrandAnalysis
    """
    analyzer = BrandAnalyzer()
    return await analyzer.analyze(crawl_data)
