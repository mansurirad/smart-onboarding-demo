"""
Epic 19: KeywordGenerator - STORY-19-006

Generates content keywords and topic ideas based on brand analysis.
Creates seed keywords for the content pipeline.

Usage:
    generator = KeywordGenerator()
    keywords = await generator.generate(brand_analysis, language_code="fa")
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
from enum import Enum

from .models.brand_analysis import BrandAnalysis

logger = logging.getLogger(__name__)


class KeywordIntent(str, Enum):
    """Search intent classification."""
    INFORMATIONAL = "informational"  # How to, What is, Guide
    COMMERCIAL = "commercial"  # Best, Top, Reviews
    TRANSACTIONAL = "transactional"  # Buy, Order, Price
    NAVIGATIONAL = "navigational"  # Brand + product


@dataclass
class Keyword:
    """
    Represents a content keyword/topic.

    Enhanced with SERP competitive insights (Epic 19 v2).
    Enhanced with metadata enrichment (Epic 19 v3 - STORY-19-021).
    """
    keyword: str
    intent: KeywordIntent = KeywordIntent.INFORMATIONAL
    difficulty: str = "medium"  # easy, medium, hard
    priority: int = 5  # 1-10, higher = more important
    cluster: Optional[str] = None  # Hub topic it belongs to
    language: str = "en"
    notes: Optional[str] = None

    # Metadata enrichment fields (NEW - Epic 19 v3)
    suggested_title: Optional[str] = None  # SEO-optimized blog title
    lsi_keywords: List[str] = field(default_factory=list)  # Latent Semantic Indexing keywords

    # SERP-based competitive insights (NEW - Epic 19 v2)
    serp_competitors: int = 0           # How many competitors rank for this keyword
    serp_avg_position: float = 0.0      # Average position of competitors (lower = harder)
    serp_opportunity_score: float = 0.0  # 0-1, higher = better opportunity
    serp_top_competitor: Optional[str] = None  # Domain ranking #1 for this keyword
    serp_gap_type: Optional[str] = None  # "content_gap", "position_gap", "no_gap"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "keyword": self.keyword,
            "intent": self.intent.value,
            "difficulty": self.difficulty,
            "priority": self.priority,
            "cluster": self.cluster,
            "language": self.language,
            "notes": self.notes,
            # Metadata enrichment
            "suggested_title": self.suggested_title,
            "lsi_keywords": self.lsi_keywords,
            # SERP insights
            "serp_competitors": self.serp_competitors,
            "serp_avg_position": self.serp_avg_position,
            "serp_opportunity_score": self.serp_opportunity_score,
            "serp_top_competitor": self.serp_top_competitor,
            "serp_gap_type": self.serp_gap_type,
        }


@dataclass
class SpokeKeyword:
    """
    A spoke keyword with enriched metadata (Epic 19 v3 - STORY-19-021).
    """
    keyword: str
    suggested_title: Optional[str] = None
    lsi_keywords: List[str] = field(default_factory=list)
    intent: str = "informational"
    word_count: int = 1500

    def to_dict(self) -> Dict[str, Any]:
        return {
            "keyword": self.keyword,
            "suggested_title": self.suggested_title,
            "lsi_keywords": self.lsi_keywords,
            "intent": self.intent,
            "word_count": self.word_count,
        }


@dataclass
class KeywordCluster:
    """
    A group of related keywords (hub + spokes).

    Enhanced with SERP competitive analysis (Epic 19 v2).
    Enhanced with metadata enrichment (Epic 19 v3 - STORY-19-021).
    """
    hub_topic: str
    hub_keyword: str
    spoke_keywords: List[str] = field(default_factory=list)  # Simple strings for backwards compatibility
    spoke_keywords_enriched: List[SpokeKeyword] = field(default_factory=list)  # Enriched spokes with titles/LSI
    total_keywords: int = 0

    # Metadata enrichment fields (NEW - Epic 19 v3)
    suggested_title: Optional[str] = None  # SEO-optimized blog title for hub
    lsi_keywords: List[str] = field(default_factory=list)  # Latent Semantic Indexing keywords for hub

    # SERP-based competitive insights (NEW - Epic 19 v2)
    competition_level: str = "medium"    # easy, medium, hard, very_hard
    opportunity_score: float = 0.0       # 0-1, aggregated from keywords
    top_competitors: List[str] = field(default_factory=list)  # Domains competing for this hub
    gap_opportunities: List[str] = field(default_factory=list)  # Spokes with weak competition
    content_gaps: List[str] = field(default_factory=list)  # Topics competitors don't cover well

    def to_dict(self) -> Dict[str, Any]:
        return {
            "hub_topic": self.hub_topic,
            "hub_keyword": self.hub_keyword,
            "spoke_keywords": self.spoke_keywords,
            "spoke_keywords_enriched": [s.to_dict() for s in self.spoke_keywords_enriched],
            "total_keywords": self.total_keywords,
            # Metadata enrichment
            "suggested_title": self.suggested_title,
            "lsi_keywords": self.lsi_keywords,
            # Competitive insights
            "competition_level": self.competition_level,
            "opportunity_score": self.opportunity_score,
            "top_competitors": self.top_competitors,
            "gap_opportunities": self.gap_opportunities,
            "content_gaps": self.content_gaps,
        }


@dataclass
class KeywordPlan:
    """Complete keyword generation result."""
    keywords: List[Keyword] = field(default_factory=list)
    clusters: List[KeywordCluster] = field(default_factory=list)
    language: str = "en"
    industry: Optional[str] = None
    total_keywords: int = 0
    generation_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "keywords": [k.to_dict() for k in self.keywords],
            "clusters": [c.to_dict() for c in self.clusters],
            "language": self.language,
            "industry": self.industry,
            "total_keywords": self.total_keywords,
            "generation_notes": self.generation_notes,
        }

    def get_high_priority_keywords(self, min_priority: int = 7) -> List[Keyword]:
        """Get high priority keywords."""
        return [k for k in self.keywords if k.priority >= min_priority]

    def get_by_intent(self, intent: KeywordIntent) -> List[Keyword]:
        """Get keywords by search intent."""
        return [k for k in self.keywords if k.intent == intent]


class KeywordGenerator:
    """
    Generates content keywords using LLM analysis.

    Design Principles:
    - Industry-specific keyword generation
    - Multi-language support (en, fa, ar, ku)
    - Hub-and-spoke clustering
    - Search intent classification
    """

    # Language-specific templates
    LANGUAGE_PROMPTS = {
        "en": {
            "how_to": "How to",
            "what_is": "What is",
            "best": "Best",
            "guide": "Guide",
            "services": "services",
            "company": "company",
        },
        "fa": {
            "how_to": "چگونه",
            "what_is": "چیست",
            "best": "بهترین",
            "guide": "راهنمای",
            "services": "خدمات",
            "company": "شرکت",
        },
        "ar": {
            "how_to": "كيفية",
            "what_is": "ما هو",
            "best": "أفضل",
            "guide": "دليل",
            "services": "خدمات",
            "company": "شركة",
        },
        "ku": {
            "how_to": "چۆن",
            "what_is": "چییە",
            "best": "باشترین",
            "guide": "ڕێنمایی",
            "services": "خزمەتگوزاری",
            "company": "کۆمپانیا",
        },
    }

    SYSTEM_PROMPT = """You are an expert SEO content keyword researcher.

═══════════════════════════════════════════════════════════════════
CRITICAL MISSION: GENERATE SHORT KEYWORDS, NOT TITLES
═══════════════════════════════════════════════════════════════════

Keywords are what users TYPE into Google search (2-5 words).
Keywords are NOT blog titles, NOT sentences, NOT descriptions.

KEYWORD LENGTH RULE:
- CORRECT: 2-5 words (e.g., "moving services dubai")
- WRONG: 6+ words (e.g., "Complete Guide to Moving Services in Dubai")

═══════════════════════════════════════════════════════════════════
FARSI KEYWORD EXAMPLES
═══════════════════════════════════════════════════════════════════

GOOD KEYWORDS (2-5 words):
- "شرکت باربری تهران" (3 words - shipping company Tehran)
- "حمل بار به عراق" (4 words - cargo to Iraq)
- "بسته بندی اثاثیه" (2 words - furniture packing)
- "ترخیص کالا گمرک" (3 words - customs clearance)
- "هزینه حمل هوایی" (3 words - air freight cost)

BAD KEYWORDS (too long - these are TITLES):
- "راهنمای کامل شرکت‌های باربری و حمل و نقل بین‌المللی در تهران" (11 words)
- "همه چیز درباره خدمات حمل و نقل بین‌المللی" (7 words)
- "بهترین روش‌های حمل بار از ایران به کشورهای همسایه" (9 words)

═══════════════════════════════════════════════════════════════════
ARABIC KEYWORD EXAMPLES
═══════════════════════════════════════════════════════════════════

GOOD KEYWORDS (2-5 words):
- "شحن بضائع دبي" (3 words - cargo shipping Dubai)
- "تخليص جمركي" (2 words - customs clearance)
- "نقل أثاث الإمارات" (3 words - furniture moving UAE)

BAD KEYWORDS (too long - these are TITLES):
- "دليل شامل لخدمات الشحن الدولي في الإمارات العربية المتحدة" (9 words)
- "كل ما تحتاج معرفته عن التخليص الجمركي" (7 words)

═══════════════════════════════════════════════════════════════════
OUTPUT VALIDATION CHECKLIST
═══════════════════════════════════════════════════════════════════

Before returning your response, verify EACH keyword:
- Is it 2-5 words? (COUNT THE WORDS)
- Is it something a user would TYPE in Google?
- Is it in the correct language (not mixed)?
- Is it NOT a title/sentence?

If ANY keyword fails these checks, FIX IT before responding."""

    # ─────────────────────────────────────────────────────────────────
    # STAGE 1: LLM Cluster Intelligence (Epic 19 - Standalone Reduction)
    # Recommends optimal cluster count based on business analysis
    # ─────────────────────────────────────────────────────────────────

    CLUSTER_INTELLIGENCE_PROMPT = """You are an expert SEO content strategist.

Analyze this business and recommend the OPTIMAL number of topic clusters for their content strategy.

BUSINESS CONTEXT:
- Company: {company_name}
- Industry: {industry}
- Niche: {niche}
- Geographic Focus: {geographic_focus}
- Target Audience: {target_audience}
- Content Themes: {content_themes}
- Industry Terms: {industry_terms}
- USPs: {usps}
- Publishing Frequency: {publishing_frequency}
- Competitor Count: {competitor_count}

DECISION FACTORS:
1. INDUSTRY BREADTH: Narrow niche (2-3 clusters) vs broad industry (6-10 clusters)
2. CONTENT THEMES: Each distinct theme deserves its own cluster
3. PUBLISHING CAPACITY: Weekly = 3-5 clusters, 2x/week = 5-7, daily = 7-12
4. COMPETITIVE LANDSCAPE: More competitors = more clusters needed to cover gaps
5. GEOGRAPHIC SCOPE: Multi-region businesses need more clusters for local SEO

CLUSTER COUNT GUIDELINES:
- Minimum: 3 (ensures topical authority)
- Maximum: 12 (prevents content dilution)
- STRONG RECOMMENDATION: 4-7 clusters for 95% of businesses
- Only exceed 7 if: Multi-regional (3+ countries), 3+ product lines, or Daily publishing
- Only use 3 if: Single niche + Limited publishing (1 post/week)
- Each cluster should have 4-6 spoke articles
- Total content pieces = clusters × (1 hub + 4-6 spokes)

Return a JSON object:
{{
    "recommended_clusters": <integer between 3 and 12>,
    "rationale": "<1-2 sentence explanation of why this number>",
    "cluster_themes": ["<suggested theme 1>", "<suggested theme 2>", ...]
}}

Only output the JSON object, no additional text."""

    async def recommend_cluster_count(
        self,
        brand_analysis: BrandAnalysis,
        publishing_frequency: str = "weekly",
        competitor_count: int = 0,
    ) -> Dict[str, Any]:
        """
        Stage 1 LLM: Recommend optimal cluster count based on business context.

        Args:
            brand_analysis: BrandAnalysis from BrandAnalyzer
            publishing_frequency: How often content is published
            competitor_count: Number of competitors found

        Returns:
            Dict with recommended_clusters (int), rationale (str), cluster_themes (list)
        """
        import json

        logger.info(f"[CLUSTER-INTEL] Recommending cluster count for {brand_analysis.industry}")

        prompt = self.CLUSTER_INTELLIGENCE_PROMPT.format(
            company_name=brand_analysis.company_name or 'Unknown',
            industry=brand_analysis.industry or 'General',
            niche=brand_analysis.niche or 'Not specified',
            geographic_focus=', '.join(brand_analysis.geographic_focus[:5]) if brand_analysis.geographic_focus else 'Global',
            target_audience=', '.join(brand_analysis.target_audience[:5]) if brand_analysis.target_audience else 'General',
            content_themes=', '.join(brand_analysis.content_themes[:10]) if brand_analysis.content_themes else 'Not analyzed',
            industry_terms=', '.join((brand_analysis.terminology.industry_terms or [])[:10]) or 'None',
            usps=', '.join(brand_analysis.usps[:5]) if brand_analysis.usps else 'None',
            publishing_frequency=publishing_frequency,
            competitor_count=competitor_count,
        )

        try:
            llm_result = self.api_manager.generate(
                task_id="brand_analysis",
                prompt=prompt,
                system_prompt="You are an SEO strategist. Return only valid JSON.",
                temperature=0.3,  # Low for analytical decisions
                max_tokens=500,
            )

            # Parse response
            response_text = llm_result["output"].strip()
            if response_text.startswith("```json"):
                response_text = response_text[7:]
            if response_text.startswith("```"):
                response_text = response_text[3:]
            if response_text.endswith("```"):
                response_text = response_text[:-3]

            try:
                data = json.loads(response_text.strip())
            except json.JSONDecodeError:
                match = re.search(r'\{[\s\S]*\}', response_text)
                if match:
                    data = json.loads(match.group())
                else:
                    logger.warning("[CLUSTER-INTEL] Could not parse JSON, using default")
                    return {"recommended_clusters": 5, "rationale": "Default fallback", "cluster_themes": []}

            recommended = data.get("recommended_clusters", 5)
            # Track A: Validate range without silent clamping
            recommended = int(recommended)
            if not (3 <= recommended <= 12):
                logger.warning(
                    f"[CLUSTER-INTEL] LLM recommended {recommended} clusters (out of 3-12 range). "
                    f"Defaulting to 5."
                )
                recommended = 5

            result = {
                "recommended_clusters": recommended,
                "rationale": data.get("rationale", ""),
                "cluster_themes": data.get("cluster_themes", []),
            }

            logger.info(f"[CLUSTER-INTEL] Recommended {recommended} clusters: {result['rationale']}")
            return result

        except Exception as e:
            logger.error(f"[CLUSTER-INTEL] Failed: {e}, using default 5")
            return {"recommended_clusters": 5, "rationale": f"Fallback due to error: {str(e)}", "cluster_themes": []}

    OUTPUT_PROMPT = """
═══════════════════════════════════════════════════════════════════
JSON OUTPUT FORMAT
═══════════════════════════════════════════════════════════════════

Return a JSON object with keyword clusters.

FIELD DEFINITIONS:
- "hub_topic" = SHORT cluster name (1-3 words). Category label, NOT a title.
- "hub_keyword" = SHORT SEO keyword (2-5 words). What users TYPE in Google.
- "spoke_keywords" = SHORT related keywords (2-5 words each).

═══════════════════════════════════════════════════════════════════
LANGUAGE-SPECIFIC EXAMPLES
═══════════════════════════════════════════════════════════════════

ENGLISH CLUSTER:
{{
    "hub_topic": "Moving Services",
    "hub_keyword": "moving company dubai",
    "spoke_keywords": ["packing services", "furniture moving", "office relocation"]
}}

FARSI CLUSTER:
{{
    "hub_topic": "خدمات حمل",
    "hub_keyword": "شرکت باربری تهران",
    "spoke_keywords": ["بسته بندی اثاثیه", "حمل مبلمان", "اسباب کشی منزل"]
}}

ARABIC CLUSTER:
{{
    "hub_topic": "خدمات الشحن",
    "hub_keyword": "شحن بضائع دبي",
    "spoke_keywords": ["تغليف وتعبئة", "نقل أثاث", "شحن دولي"]
}}

═══════════════════════════════════════════════════════════════════
OUTPUT STRUCTURE
═══════════════════════════════════════════════════════════════════

{{
    "clusters": [
        {{
            "hub_topic": "SHORT cluster name (1-3 words)",
            "hub_keyword": "short seo keyword (2-5 words)",
            "spoke_keywords": ["keyword 1", "keyword 2", "keyword 3"]
        }}
    ],
    "standalone_keywords": [
        {{
            "keyword": "short keyword (2-5 words)",
            "intent": "informational|commercial|transactional",
            "priority": 1-10
        }}
    ]
}}

═══════════════════════════════════════════════════════════════════
FINAL REQUIREMENTS
═══════════════════════════════════════════════════════════════════

- Generate EXACTLY {num_clusters} clusters with 4-6 spoke keywords each.
- All keywords MUST be in the specified language.
- All keywords MUST be 2-5 words (COUNT THEM).
- FORBIDDEN: Sentences, titles, or phrases longer than 5 words.
- Only output the JSON object, no additional text."""

    def __init__(self, api_manager=None):
        """
        Initialize KeywordGenerator.

        Args:
            api_manager: Optional APIManager instance (for testing)
        """
        self._api_manager = api_manager

    @property
    def api_manager(self):
        """Lazy-load API manager."""
        if self._api_manager is None:
            from src.utils.api_manager import get_api_manager
            self._api_manager = get_api_manager()
        return self._api_manager

    async def generate(
        self,
        brand_analysis: BrandAnalysis,
        language_code: str = "en",
        num_clusters: int = 5,
    ) -> KeywordPlan:
        """
        Generate keywords based on brand analysis.

        Args:
            brand_analysis: BrandAnalysis from BrandAnalyzer
            language_code: Target language for keywords
            num_clusters: Number of topic clusters to generate

        Returns:
            KeywordPlan with generated keywords and clusters
        """
        logger.info(f"Generating keywords for {brand_analysis.industry} in {language_code}")

        result = KeywordPlan(
            language=language_code,
            industry=brand_analysis.industry,
        )

        # Build prompt
        prompt = self._build_prompt(brand_analysis, language_code, num_clusters)

        try:
            # Track A: Enhanced retry logic (3 attempts, explicit feedback, temperature escalation)
            for attempt in range(3):  # 3 attempts instead of 2
                # Temperature escalation: 0.7 → 0.85 → 1.0
                temp = 0.7 + (attempt * 0.15)

                # Explicit feedback on retry
                retry_prompt = prompt
                if attempt > 0:
                    retry_prompt += (
                        f"\n\nIMPORTANT: Previous attempt returned {len(result.clusters)} clusters, "
                        f"but you MUST generate EXACTLY {num_clusters} clusters."
                    )

                llm_result = self.api_manager.generate(
                    task_id="brand_analysis",  # Reuse brand_analysis routing
                    prompt=retry_prompt,
                    system_prompt=self.SYSTEM_PROMPT,
                    temperature=temp,
                    max_tokens=3000,
                )

                # Parse response
                self._parse_response(llm_result["output"], result)

                actual_count = len(result.clusters)
                if actual_count >= num_clusters:
                    break  # Got enough clusters

                if attempt < 2 and actual_count < num_clusters:  # Not last attempt
                    logger.warning(
                        f"[CLUSTER-ENFORCE] LLM returned {actual_count} clusters, "
                        f"requested {num_clusters}. Retrying (attempt {attempt + 2}/3, temp={temp + 0.15:.2f})..."
                    )
                    # Reset result for retry
                    result.clusters.clear()
                    result.keywords.clear()

            logger.info(
                f"[KEYWORDS] Generated {len(result.clusters)} clusters "
                f"(requested {num_clusters}) with {len(result.keywords)} keywords"
            )

            # Add seed keywords from brand analysis
            self._add_seed_keywords(brand_analysis, result, language_code)

            result.total_keywords = len(result.keywords)
            logger.info(f"Generated {result.total_keywords} total keywords in {len(result.clusters)} clusters")

        except Exception as e:
            logger.error(f"Keyword generation failed: {e}")
            result.generation_notes.append(f"Generation failed: {str(e)}")
            # Fall back to basic seed keywords
            self._add_seed_keywords(brand_analysis, result, language_code)
            result.total_keywords = len(result.keywords)

        return result

    def _build_prompt(
        self,
        brand_analysis: BrandAnalysis,
        language_code: str,
        num_clusters: int,
    ) -> str:
        """Build the generation prompt."""
        lang_templates = self.LANGUAGE_PROMPTS.get(language_code, self.LANGUAGE_PROMPTS["en"])
        lang_name = {"en": "English", "fa": "Persian/Farsi", "ar": "Arabic", "ku": "Kurdish"}.get(language_code, "English")

        # Build context from brand analysis
        industry_terms = brand_analysis.terminology.industry_terms[:10] if brand_analysis.terminology.industry_terms else []
        usps = brand_analysis.usps[:5] if brand_analysis.usps else []
        regions = brand_analysis.geographic_focus[:3] if brand_analysis.geographic_focus else []

        return f"""Generate content keywords for this business:

Industry: {brand_analysis.industry or 'General'}
Niche: {brand_analysis.niche or 'Not specified'}
Geographic Focus: {', '.join(regions) if regions else 'Global'}

Industry Terms to Include:
{', '.join(industry_terms) if industry_terms else 'None specified'}

Unique Selling Points:
{chr(10).join('- ' + usp for usp in usps) if usps else 'None specified'}

Target Audience:
{', '.join(brand_analysis.target_audience[:5]) if brand_analysis.target_audience else 'General audience'}

IMPORTANT: Generate all keywords in {lang_name} language.
Generate EXACTLY {num_clusters} topic clusters.

{self.OUTPUT_PROMPT.format(num_clusters=num_clusters)}"""

    def _parse_response(self, response_text: str, result: KeywordPlan) -> None:
        """Parse LLM response and populate result."""
        import json

        # Clean response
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
        except json.JSONDecodeError:
            # Try to extract JSON object
            match = re.search(r'\{[\s\S]*\}', response_text)
            if match:
                try:
                    data = json.loads(match.group())
                except json.JSONDecodeError:
                    logger.warning("Could not parse keyword JSON")
                    return
            else:
                return

        # Parse clusters
        for cluster_data in data.get("clusters", []):
            cluster = KeywordCluster(
                hub_topic=cluster_data.get("hub_topic", ""),
                hub_keyword=cluster_data.get("hub_keyword", ""),
                spoke_keywords=cluster_data.get("spoke_keywords", []),
            )
            cluster.total_keywords = 1 + len(cluster.spoke_keywords)
            result.clusters.append(cluster)

            # Add hub keyword
            result.keywords.append(Keyword(
                keyword=cluster.hub_keyword,
                intent=KeywordIntent.INFORMATIONAL,
                priority=8,
                cluster=cluster.hub_topic,
                language=result.language,
                notes="Hub article",
            ))

            # Add spoke keywords
            for spoke in cluster.spoke_keywords:
                result.keywords.append(Keyword(
                    keyword=spoke,
                    intent=KeywordIntent.INFORMATIONAL,
                    priority=6,
                    cluster=cluster.hub_topic,
                    language=result.language,
                ))

        # Parse standalone keywords
        for kw_data in data.get("standalone_keywords", []):
            intent_str = kw_data.get("intent", "informational").lower()
            intent = KeywordIntent.INFORMATIONAL
            if "commercial" in intent_str:
                intent = KeywordIntent.COMMERCIAL
            elif "transactional" in intent_str:
                intent = KeywordIntent.TRANSACTIONAL

            result.keywords.append(Keyword(
                keyword=kw_data.get("keyword", ""),
                intent=intent,
                priority=kw_data.get("priority", 5),
                language=result.language,
            ))

    def _add_seed_keywords(
        self,
        brand_analysis: BrandAnalysis,
        result: KeywordPlan,
        language_code: str,
    ) -> None:
        """Add seed keywords from brand analysis."""
        # Add industry terms as keywords
        for term in (brand_analysis.terminology.industry_terms or [])[:10]:
            if not any(k.keyword == term for k in result.keywords):
                result.keywords.append(Keyword(
                    keyword=term,
                    intent=KeywordIntent.INFORMATIONAL,
                    priority=5,
                    language=language_code,
                    notes="From industry terminology",
                ))

        # Add USP-based keywords
        for usp in (brand_analysis.usps or [])[:5]:
            if len(usp) < 100:  # Only short USPs make good keywords
                if not any(k.keyword == usp for k in result.keywords):
                    result.keywords.append(Keyword(
                        keyword=usp,
                        intent=KeywordIntent.COMMERCIAL,
                        priority=7,
                        language=language_code,
                        notes="From USP",
                    ))


    # ─────────────────────────────────────────────────────────────────
    # METADATA ENRICHMENT (Epic 19 v3 - STORY-19-021)
    # Generates suggested_title and lsi_keywords for each topic
    # ─────────────────────────────────────────────────────────────────

    METADATA_ENRICHMENT_PROMPT = """You are an expert SEO content strategist.

Generate metadata for each content topic in the specified language.

LANGUAGE: {language_name}

IMPORTANT RULES:
1. ALL titles and LSI keywords MUST be in {language_name}
2. Titles should be compelling and include the primary keyword naturally
3. LSI keywords should be semantically related, NOT synonyms
4. For RTL languages (Farsi, Arabic, Kurdish), maintain proper RTL text

TITLE PATTERNS BY LANGUAGE:

ENGLISH:
- "Complete Guide to [keyword]"
- "How to [action] in [year]"
- "Best [keyword] for [audience]"
- "[Number] Ways to [benefit]"

FARSI (فارسی):
- "راهنمای کامل [keyword]"
- "چگونه [action] کنیم؟"
- "بهترین [keyword] برای [audience]"
- "[عدد] روش برای [benefit]"

ARABIC (العربية):
- "دليل شامل لـ[keyword]"
- "كيفية [action]"
- "أفضل [keyword] لـ[audience]"
- "[عدد] طرق لـ[benefit]"

KURDISH (کوردی):
- "ڕێنمایی تەواو بۆ [keyword]"
- "چۆن [action] بکەین؟"
- "باشترین [keyword] بۆ [audience]"

LSI KEYWORD GUIDELINES:
- 3-5 related terms per topic
- Semantically related (not synonyms)
- Same language as the primary keyword
- Focus on search intent variations

Return JSON in this format:
{{
    "enriched_topics": [
        {{
            "keyword": "original keyword",
            "suggested_title": "SEO-optimized title in {language_name}",
            "lsi_keywords": ["related term 1", "related term 2", "related term 3"]
        }}
    ]
}}"""

    async def enrich_metadata(
        self,
        result: KeywordPlan,
        brand_analysis: BrandAnalysis,
    ) -> None:
        """
        Enrich keywords and clusters with suggested_title and lsi_keywords.

        This method is called after keyword generation to add metadata
        that helps users preview content before deployment.

        Args:
            result: KeywordPlan to enrich in-place
            brand_analysis: Brand context for better titles
        """
        import json

        logger.info(f"[ENRICH] Starting metadata enrichment - {len(result.clusters)} clusters, lang={result.language}")

        if not result.clusters:
            logger.info("[ENRICH] No clusters to enrich")
            return

        language_name = {
            "en": "English",
            "fa": "Persian/Farsi",
            "ar": "Arabic",
            "ku": "Kurdish"
        }.get(result.language, "English")

        # Build list of all keywords to enrich (hubs + spokes)
        keywords_to_enrich = []
        for cluster in result.clusters:
            keywords_to_enrich.append({
                "keyword": cluster.hub_keyword,
                "type": "hub",
                "cluster_topic": cluster.hub_topic
            })
            for spoke in cluster.spoke_keywords:
                keywords_to_enrich.append({
                    "keyword": spoke,
                    "type": "spoke",
                    "cluster_topic": cluster.hub_topic
                })

        logger.info(f"[ENRICH] Enriching {len(keywords_to_enrich)} keywords with titles and LSI")

        # Build prompt
        prompt = f"""Enrich these content topics with titles and LSI keywords:

Industry: {brand_analysis.industry or 'General'}
Brand: {brand_analysis.company_name or 'Unknown'}

Keywords to enrich:
{json.dumps(keywords_to_enrich, ensure_ascii=False, indent=2)}

{self.METADATA_ENRICHMENT_PROMPT.format(language_name=language_name)}"""

        try:
            logger.info(f"[ENRICH] Calling LLM for metadata enrichment...")
            llm_result = self.api_manager.generate(
                task_id="brand_analysis",  # Reuse routing
                prompt=prompt,
                system_prompt="You are an SEO metadata expert. Return only valid JSON.",
                temperature=0.5,
                max_tokens=4000,
            )
            logger.info(f"[ENRICH] LLM response received: {len(llm_result.get('output', ''))} chars")

            # Parse response
            response_text = llm_result["output"].strip()
            if response_text.startswith("```json"):
                response_text = response_text[7:]
            if response_text.startswith("```"):
                response_text = response_text[3:]
            if response_text.endswith("```"):
                response_text = response_text[:-3]

            try:
                enrichment_data = json.loads(response_text.strip())
            except json.JSONDecodeError:
                # Try to extract JSON
                match = re.search(r'\{[\s\S]*\}', response_text)
                if match:
                    enrichment_data = json.loads(match.group())
                else:
                    logger.warning("[ENRICH] Could not parse enrichment JSON")
                    return

            # Build lookup map
            enrichment_map = {}
            for item in enrichment_data.get("enriched_topics", []):
                keyword = item.get("keyword", "")
                enrichment_map[keyword] = {
                    "suggested_title": item.get("suggested_title", ""),
                    "lsi_keywords": item.get("lsi_keywords", [])
                }

            # Apply enrichment to clusters
            for cluster in result.clusters:
                # Enrich hub
                hub_data = enrichment_map.get(cluster.hub_keyword, {})
                cluster.suggested_title = hub_data.get("suggested_title", "")
                cluster.lsi_keywords = hub_data.get("lsi_keywords", [])

                # Enrich spokes and create enriched spoke objects
                cluster.spoke_keywords_enriched = []
                for spoke_keyword in cluster.spoke_keywords:
                    spoke_data = enrichment_map.get(spoke_keyword, {})
                    enriched_spoke = SpokeKeyword(
                        keyword=spoke_keyword,
                        suggested_title=spoke_data.get("suggested_title", ""),
                        lsi_keywords=spoke_data.get("lsi_keywords", []),
                        intent="informational",
                        word_count=1500
                    )
                    cluster.spoke_keywords_enriched.append(enriched_spoke)

            # Also enrich individual keywords in the plan
            for kw in result.keywords:
                kw_data = enrichment_map.get(kw.keyword, {})
                kw.suggested_title = kw_data.get("suggested_title", "")
                kw.lsi_keywords = kw_data.get("lsi_keywords", [])

            logger.info(f"[ENRICH] Successfully enriched {len(enrichment_map)} keywords")
            # Log sample of enriched data for debugging
            if enrichment_map:
                sample_key = list(enrichment_map.keys())[0]
                logger.info(f"[ENRICH] Sample: {sample_key[:30]}... -> title: {enrichment_map[sample_key].get('suggested_title', '')[:50]}...")

        except Exception as e:
            import traceback
            logger.error(f"[ENRICH] Metadata enrichment failed: {e}")
            logger.error(f"[ENRICH] Traceback: {traceback.format_exc()}")
            # Non-fatal - continue without enrichment


# Convenience function
async def generate_keywords(
    brand_analysis: BrandAnalysis,
    language_code: str = "en",
    enrich: bool = True
) -> KeywordPlan:
    """
    Convenience function to generate keywords.

    Args:
        brand_analysis: BrandAnalysis from BrandAnalyzer
        language_code: Target language
        enrich: Whether to enrich with titles and LSI keywords

    Returns:
        KeywordPlan with generated keywords
    """
    generator = KeywordGenerator()
    result = await generator.generate(brand_analysis, language_code)

    if enrich:
        await generator.enrich_metadata(result, brand_analysis)

    return result
