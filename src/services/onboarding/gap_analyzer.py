"""
Epic 19: GapAnalyzer - STORY-19-007

Analyzes SERP competitor data to identify content gaps and opportunities.
Enriches keywords with competitive insights for prioritization.

Enhanced with FREE data sources:
- Google Suggest for additional keyword opportunities
- PAA simulation for question-based gaps

Usage:
    from src.services.onboarding import GapAnalyzer

    analyzer = GapAnalyzer()
    enriched_plan = analyzer.analyze(
        keyword_plan=keyword_plan,
        competitor_analysis=serp_competitors
    )

    # Access enriched data:
    for cluster in enriched_plan.clusters:
        print(f"Hub: {cluster.hub_keyword}")
        print(f"  Competition: {cluster.competition_level}")
        print(f"  Opportunity: {cluster.opportunity_score}")
        print(f"  Gaps: {cluster.content_gaps}")
"""

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Any
from collections import defaultdict

from .keyword_generator import KeywordPlan, Keyword, KeywordCluster, KeywordIntent
from .competitor_discovery import CompetitorAnalysis, Competitor

logger = logging.getLogger(__name__)

# Import free data sources
try:
    from src.services.gap_analysis.data_sources.google_suggest import GoogleSuggestScraper
    from src.services.gap_analysis.data_sources.paa_extractor import PAAExtractor
    FREE_SOURCES_AVAILABLE = True
except ImportError:
    FREE_SOURCES_AVAILABLE = False
    logger.warning("[GapAnalyzer] Free data sources not available")


@dataclass
class GapOpportunity:
    """Represents a content gap opportunity."""
    keyword: str
    gap_type: str  # "content_gap", "position_gap", "weak_coverage", "question_gap"
    opportunity_score: float  # 0-1, higher = better opportunity
    reason: str  # Human-readable explanation
    competing_domains: List[str] = field(default_factory=list)
    avg_competitor_rank: float = 0.0
    recommendation: str = ""  # Action recommendation

    # Enrichment metadata (from PAA/Google Suggest)
    source: str = "unknown"  # "google_suggest", "paa_simulation", "serp_analysis", "llm_generated"
    pattern: Optional[str] = None  # "how to", "what is", "چگونه", etc. (for questions)
    priority: Optional[int] = None  # 0-100 score from PAA extractor


@dataclass
class GapAnalysisResult:
    """Complete gap analysis result."""
    enriched_plan: KeywordPlan
    top_opportunities: List[GapOpportunity] = field(default_factory=list)
    enriched_opportunities: List[GapOpportunity] = field(default_factory=list)
    cluster_priorities: List[Dict[str, Any]] = field(default_factory=list)
    overall_competition_level: str = "medium"
    analysis_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "enriched_plan": self.enriched_plan.to_dict(),
            "top_opportunities": [
                {
                    "keyword": op.keyword,
                    "gap_type": op.gap_type,
                    # Convert 0-1 to 0-100 for frontend compatibility
                    "opportunity_score": int(op.opportunity_score * 100) if op.opportunity_score <= 1 else int(op.opportunity_score),
                    "reason": op.reason,
                    "competing_domains": op.competing_domains,
                    "avg_competitor_rank": op.avg_competitor_rank,
                    "recommendation": op.recommendation,
                    # Enrichment metadata
                    "source": op.source,
                    "pattern": op.pattern,
                    "priority": op.priority,
                }
                for op in self.top_opportunities
            ],
            "enriched_opportunities": [
                {
                    "keyword": op.keyword,
                    "gap_type": op.gap_type,
                    "opportunity_score": int(op.opportunity_score * 100) if op.opportunity_score <= 1 else int(op.opportunity_score),
                    "reason": op.reason,
                    "source": op.source,
                    "pattern": op.pattern,
                    "priority": op.priority,
                }
                for op in self.enriched_opportunities
            ],
            "cluster_priorities": self.cluster_priorities,
            "overall_competition_level": self.overall_competition_level,
            "analysis_notes": self.analysis_notes,
        }


class GapAnalyzer:
    """
    Analyzes SERP competitor data to identify content gaps and opportunities.

    Strategy:
    1. For each hub keyword, count how many competitors rank and at what positions
    2. Calculate opportunity scores based on competitor weakness:
       - Few competitors ranking = content gap (high opportunity)
       - Competitors ranking 7-10 = position gap (medium opportunity)
       - All competitors ranking 1-3 = saturated (low opportunity)
    3. Prioritize hubs based on aggregated opportunity scores
    4. Identify spoke opportunities within each hub cluster

    Scoring Logic:
    - Keywords with 0-2 competitors in Top 10 = "content_gap" (opportunity: 0.8-1.0)
    - Keywords with competitors at positions 5-10 = "position_gap" (opportunity: 0.5-0.7)
    - Keywords with competitors at positions 1-4 = "saturated" (opportunity: 0.1-0.4)
    """

    # Thresholds for gap classification
    CONTENT_GAP_MAX_COMPETITORS = 2  # 0-2 competitors = content gap
    WEAK_POSITION_THRESHOLD = 5  # Positions 5+ considered weak
    STRONG_POSITION_THRESHOLD = 3  # Positions 1-3 considered strong

    def analyze(
        self,
        keyword_plan: KeywordPlan,
        competitor_analysis: CompetitorAnalysis,
    ) -> GapAnalysisResult:
        """
        Analyze keyword plan against SERP competitors to find gaps.

        Args:
            keyword_plan: KeywordPlan with hub/spoke keywords
            competitor_analysis: CompetitorAnalysis from SERPCompetitorAnalyzer

        Returns:
            GapAnalysisResult with enriched plan and opportunities
        """
        logger.info(f"Starting gap analysis for {len(keyword_plan.clusters)} clusters")

        result = GapAnalysisResult(enriched_plan=keyword_plan)

        # Build keyword -> competitor rankings lookup
        keyword_rankings = self._build_keyword_rankings(competitor_analysis)

        # Analyze each cluster
        cluster_scores = []
        for cluster in keyword_plan.clusters:
            self._analyze_cluster(cluster, keyword_rankings, result)
            cluster_scores.append({
                "hub_topic": cluster.hub_topic,
                "hub_keyword": cluster.hub_keyword,
                "competition_level": cluster.competition_level,
                "opportunity_score": cluster.opportunity_score,
                "gap_opportunities": cluster.gap_opportunities,
                "content_gaps": cluster.content_gaps,
            })

        # Analyze standalone keywords
        for keyword in keyword_plan.keywords:
            self._analyze_keyword(keyword, keyword_rankings)

        # Find top opportunities across all keywords
        result.top_opportunities = self._find_top_opportunities(
            keyword_plan, keyword_rankings
        )

        # Prioritize clusters by opportunity
        result.cluster_priorities = sorted(
            cluster_scores,
            key=lambda x: x["opportunity_score"],
            reverse=True
        )

        # Calculate overall competition level
        result.overall_competition_level = self._calculate_overall_competition(
            keyword_plan
        )

        # Add analysis notes
        result.analysis_notes = [
            f"Analyzed {len(competitor_analysis.competitors)} SERP competitors",
            f"Found {len(result.top_opportunities)} gap opportunities",
            f"Overall competition: {result.overall_competition_level}",
        ]

        logger.info(
            f"Gap analysis complete: {len(result.top_opportunities)} opportunities found"
        )

        return result

    def _build_keyword_rankings(
        self,
        competitor_analysis: CompetitorAnalysis
    ) -> Dict[str, List[Tuple[str, int]]]:
        """
        Build lookup: keyword -> [(domain, rank), ...]

        Args:
            competitor_analysis: SERP competitor data

        Returns:
            Dict mapping each keyword to list of (domain, rank) tuples
        """
        keyword_rankings: Dict[str, List[Tuple[str, int]]] = defaultdict(list)

        for competitor in competitor_analysis.competitors:
            for keyword, rank in competitor.ranking_data.items():
                keyword_rankings[keyword].append((competitor.domain, rank))

        # Sort each keyword's rankings by position
        for keyword in keyword_rankings:
            keyword_rankings[keyword].sort(key=lambda x: x[1])

        return keyword_rankings

    def _analyze_cluster(
        self,
        cluster: KeywordCluster,
        keyword_rankings: Dict[str, List[Tuple[str, int]]],
        result: GapAnalysisResult,
    ) -> None:
        """
        Analyze a keyword cluster for competition and opportunities.

        Updates cluster fields:
        - competition_level: easy/medium/hard/very_hard
        - opportunity_score: 0-1
        - top_competitors: domains competing for this hub
        - gap_opportunities: spoke keywords with weak competition
        - content_gaps: topics not well covered
        """
        # Analyze hub keyword
        hub_competitors = keyword_rankings.get(cluster.hub_keyword, [])
        hub_score = self._calculate_keyword_opportunity(hub_competitors)

        # Collect competitors for this hub
        cluster.top_competitors = [domain for domain, _ in hub_competitors[:5]]

        # Analyze spoke keywords
        spoke_scores = []
        gap_opportunities = []
        content_gaps = []

        for spoke in cluster.spoke_keywords:
            spoke_competitors = keyword_rankings.get(spoke, [])
            spoke_score = self._calculate_keyword_opportunity(spoke_competitors)
            spoke_scores.append(spoke_score)

            # Identify gaps
            if len(spoke_competitors) <= self.CONTENT_GAP_MAX_COMPETITORS:
                content_gaps.append(spoke)
            elif spoke_score >= 0.6:
                gap_opportunities.append(spoke)

        # Aggregate cluster metrics
        all_scores = [hub_score] + spoke_scores
        cluster.opportunity_score = round(sum(all_scores) / len(all_scores), 2) if all_scores else 0.5
        cluster.gap_opportunities = gap_opportunities
        cluster.content_gaps = content_gaps

        # Determine competition level
        cluster.competition_level = self._score_to_competition_level(
            1 - cluster.opportunity_score  # Invert: high opportunity = low competition
        )

    def _analyze_keyword(
        self,
        keyword: Keyword,
        keyword_rankings: Dict[str, List[Tuple[str, int]]],
    ) -> None:
        """
        Analyze a single keyword for SERP competition.

        Updates keyword SERP fields:
        - serp_competitors: count of competitors
        - serp_avg_position: average position
        - serp_opportunity_score: 0-1
        - serp_top_competitor: domain at #1
        - serp_gap_type: content_gap/position_gap/no_gap
        """
        competitors = keyword_rankings.get(keyword.keyword, [])

        keyword.serp_competitors = len(competitors)
        keyword.serp_opportunity_score = self._calculate_keyword_opportunity(competitors)

        if competitors:
            keyword.serp_top_competitor = competitors[0][0]  # Domain at position 1
            positions = [rank for _, rank in competitors]
            keyword.serp_avg_position = round(sum(positions) / len(positions), 1)
        else:
            keyword.serp_top_competitor = None
            keyword.serp_avg_position = 0.0

        # Classify gap type
        keyword.serp_gap_type = self._classify_gap_type(competitors)

        # Update difficulty based on competition
        if keyword.serp_competitors <= 2:
            keyword.difficulty = "easy"
        elif keyword.serp_avg_position >= 5:
            keyword.difficulty = "medium"
        else:
            keyword.difficulty = "hard"

        # Track A: Zero-volume mitigation via SERP proxy
        # Check if keyword has volume attribute (may not exist in older code)
        keyword_volume = getattr(keyword, 'volume', 0)
        if keyword_volume == 0 and keyword.serp_competitors >= 3:
            # Check if dominated by low-intent domains (Wikipedia, dictionaries)
            info_domains = sum(
                1 for domain, _ in competitors[:5]
                if any(x in domain.lower() for x in ['wikipedia', 'dict', 'definition', 'wikihow', 'quora'])
            )

            if competitors[:5] and info_domains >= len(competitors[:5]) / 2:
                # Dictionary/Wikipedia dominated → downgrade priority
                keyword.priority = max(1, keyword.priority - 3)
                keyword.notes = (keyword.notes or '') + " | [ZERO-VOLUME-LOW-INTENT] Dictionary-dominated"
            elif competitors:
                # High SERP competition despite 0 volume → niche opportunity
                keyword.notes = (keyword.notes or '') + " | [ZERO-VOLUME-HIGH-INTENT] Niche keyword"

    def _calculate_keyword_opportunity(
        self,
        competitors: List[Tuple[str, int]]
    ) -> float:
        """
        Calculate opportunity score for a keyword based on competitor positions.

        Scoring:
        - 0 competitors = 1.0 (wide open)
        - 1-2 competitors at weak positions (5+) = 0.8
        - 3-5 competitors at weak positions = 0.6
        - Competitors at strong positions (1-4) = penalty

        Returns:
            Float 0-1, higher = better opportunity
        """
        if not competitors:
            return 1.0  # No competition = maximum opportunity

        num_competitors = len(competitors)

        # Count strong vs weak positions
        strong_positions = sum(1 for _, rank in competitors if rank <= self.STRONG_POSITION_THRESHOLD)
        weak_positions = sum(1 for _, rank in competitors if rank >= self.WEAK_POSITION_THRESHOLD)

        # Base score on competitor count
        if num_competitors <= self.CONTENT_GAP_MAX_COMPETITORS:
            base_score = 0.9
        elif num_competitors <= 5:
            base_score = 0.7
        else:
            base_score = 0.4

        # Adjust for position strength
        # Penalty for strong positions, bonus for weak positions
        position_adjustment = (weak_positions * 0.05) - (strong_positions * 0.1)

        final_score = base_score + position_adjustment

        return round(max(0.0, min(1.0, final_score)), 2)

    def _classify_gap_type(
        self,
        competitors: List[Tuple[str, int]]
    ) -> str:
        """
        Classify the type of gap based on competitor data.

        Returns:
            "content_gap" - Few/no competitors (create content)
            "position_gap" - Competitors exist but weak (outrank them)
            "no_gap" - Strong competition (avoid or differentiate)
        """
        if len(competitors) <= self.CONTENT_GAP_MAX_COMPETITORS:
            return "content_gap"

        # Check if competitors are in weak positions
        weak_count = sum(1 for _, rank in competitors if rank >= self.WEAK_POSITION_THRESHOLD)
        if weak_count >= len(competitors) / 2:
            return "position_gap"

        return "no_gap"

    def _score_to_competition_level(self, competition_score: float) -> str:
        """Convert competition score to level string."""
        if competition_score <= 0.25:
            return "easy"
        elif competition_score <= 0.5:
            return "medium"
        elif competition_score <= 0.75:
            return "hard"
        else:
            return "very_hard"

    def _find_top_opportunities(
        self,
        keyword_plan: KeywordPlan,
        keyword_rankings: Dict[str, List[Tuple[str, int]]],
    ) -> List[GapOpportunity]:
        """
        Find the top gap opportunities across all keywords.

        Returns list of opportunities sorted by score.
        """
        opportunities = []

        for keyword in keyword_plan.keywords:
            if keyword.serp_opportunity_score >= 0.6:  # Only high opportunity
                competitors = keyword_rankings.get(keyword.keyword, [])

                opportunity = GapOpportunity(
                    keyword=keyword.keyword,
                    gap_type=keyword.serp_gap_type or "unknown",
                    opportunity_score=keyword.serp_opportunity_score,
                    reason=self._generate_opportunity_reason(
                        keyword.serp_gap_type,
                        len(competitors),
                        keyword.serp_avg_position
                    ),
                    competing_domains=[d for d, _ in competitors[:5]],
                    avg_competitor_rank=keyword.serp_avg_position,
                    recommendation=self._generate_recommendation(
                        keyword.serp_gap_type,
                        keyword.intent
                    ),
                    source="serp_analysis",
                )
                opportunities.append(opportunity)

        # Sort by opportunity score
        opportunities.sort(key=lambda x: x.opportunity_score, reverse=True)

        return opportunities[:20]  # Top 20 opportunities

    def _generate_opportunity_reason(
        self,
        gap_type: Optional[str],
        competitor_count: int,
        avg_position: float
    ) -> str:
        """Generate human-readable reason for opportunity."""
        if gap_type == "content_gap":
            if competitor_count == 0:
                return "No competitors ranking for this keyword - untapped opportunity"
            return f"Only {competitor_count} competitors - underserved topic"

        elif gap_type == "position_gap":
            return f"Competitors ranking poorly (avg position {avg_position:.1f}) - can outrank"

        return f"{competitor_count} competitors with average rank {avg_position:.1f}"

    def _generate_recommendation(
        self,
        gap_type: Optional[str],
        intent: KeywordIntent
    ) -> str:
        """Generate action recommendation based on gap type and intent."""
        if gap_type == "content_gap":
            if intent == KeywordIntent.INFORMATIONAL:
                return "Create comprehensive guide or how-to content"
            elif intent == KeywordIntent.COMMERCIAL:
                return "Create comparison or review content"
            elif intent == KeywordIntent.TRANSACTIONAL:
                return "Create landing page with strong CTA"
            return "Create in-depth content to capture this keyword"

        elif gap_type == "position_gap":
            return "Create superior content with better depth, freshness, and UX"

        return "High competition - focus on differentiation and unique value"

    def _calculate_overall_competition(
        self,
        keyword_plan: KeywordPlan
    ) -> str:
        """Calculate overall market competition level."""
        if not keyword_plan.keywords:
            return "unknown"

        avg_opportunity = sum(
            k.serp_opportunity_score for k in keyword_plan.keywords
        ) / len(keyword_plan.keywords)

        # Invert: high opportunity = low competition
        competition_score = 1 - avg_opportunity

        return self._score_to_competition_level(competition_score)

    def enrich_with_free_sources(
        self,
        result: GapAnalysisResult,
        language: str = "en",
        country: str = "us"
    ) -> GapAnalysisResult:
        """
        Enrich gap analysis with FREE data sources (Google Suggest, PAA).

        This adds real keyword/question opportunities without paid APIs.

        Args:
            result: Existing GapAnalysisResult to enrich
            language: Language code (en, fa, ar, ku)
            country: Country code

        Returns:
            Enriched GapAnalysisResult with additional opportunities
        """
        if not FREE_SOURCES_AVAILABLE:
            logger.warning("[GapAnalyzer] Skipping free source enrichment - modules not available")
            return result

        try:
            # Run async enrichment in sync context
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                enriched = loop.run_until_complete(
                    self._async_enrich(result, language, country)
                )
                return enriched
            finally:
                loop.close()
        except Exception as e:
            logger.error(f"[GapAnalyzer] Free source enrichment failed: {e}")
            return result

    async def _async_enrich(
        self,
        result: GapAnalysisResult,
        language: str,
        country: str
    ) -> GapAnalysisResult:
        """
        Async implementation of free source enrichment.
        """
        suggest_scraper = GoogleSuggestScraper()
        paa_extractor = PAAExtractor()

        # Get hub keywords to analyze
        hub_keywords = [c.hub_keyword for c in result.enriched_plan.clusters[:5]]
        if not hub_keywords:
            hub_keywords = [k.keyword for k in result.enriched_plan.keywords[:3]]

        existing_keywords = [k.keyword for k in result.enriched_plan.keywords]

        # Gather data from free sources in parallel
        tasks = []
        for hub_kw in hub_keywords[:3]:  # Limit to avoid rate limiting
            tasks.append(
                suggest_scraper.find_keyword_gaps(hub_kw, existing_keywords, language, country)
            )
            tasks.append(
                paa_extractor.find_question_gaps(hub_kw, [], language, country)
            )

        results = await asyncio.gather(*tasks, return_exceptions=True)

        # Process Google Suggest gaps
        suggest_opportunities = []
        question_opportunities = []

        for i, res in enumerate(results):
            if isinstance(res, Exception):
                logger.warning(f"[GapAnalyzer] Free source task {i} failed: {res}")
                continue

            if "gaps" in res:  # Google Suggest result
                for gap in res.get("gaps", [])[:5]:
                    opp = GapOpportunity(
                        keyword=gap["keyword"],
                        gap_type="content_gap" if not gap.get("is_question") else "question_gap",
                        opportunity_score=0.75,  # High opportunity (discovered gaps)
                        reason="Real search query from Google Suggest - untapped opportunity",
                        competing_domains=[],
                        avg_competitor_rank=0.0,
                        recommendation="Create content targeting this search query",
                        source="google_suggest",
                        pattern=None,  # Google Suggest doesn't provide patterns
                        priority=75  # High priority (discovered gap)
                    )
                    suggest_opportunities.append(opp)

            if "question_gaps" in res:  # PAA result
                for q in res.get("question_gaps", [])[:5]:
                    opp = GapOpportunity(
                        keyword=q.get("question", ""),
                        gap_type="question_gap",
                        opportunity_score=0.80,  # High opportunity (question = intent)
                        reason=f"Real question from Google (priority: {q.get('priority', 50)})",
                        competing_domains=[],
                        avg_competitor_rank=0.0,
                        recommendation="Answer this question in FAQ or dedicated content",
                        source="paa_simulation",
                        pattern=q.get("pattern", "unknown"),  # e.g., "how to", "چگونه"
                        priority=q.get("priority", 50)  # PAA priority score
                    )
                    question_opportunities.append(opp)

        # SERP gaps and enrichment gaps are disjoint by design:
        # - SERP gaps come from keywords IN the plan (via _find_top_opportunities)
        # - Google Suggest gaps are keywords NOT in the plan (filtered by find_keyword_gaps)
        # Route enriched gaps to separate list for clean UI separation (Option D)

        existing_keywords_lower = {op.keyword.lower() for op in result.top_opportunities}
        for opp in suggest_opportunities + question_opportunities:
            if opp.keyword.lower() not in existing_keywords_lower:
                result.enriched_opportunities.append(opp)

        # Sort enriched by score, limit to 15
        result.enriched_opportunities.sort(key=lambda x: x.opportunity_score, reverse=True)
        result.enriched_opportunities = result.enriched_opportunities[:15]

        # Add analysis notes
        result.analysis_notes.append(
            f"Enriched with FREE sources: {len(suggest_opportunities)} from Google Suggest, "
            f"{len(question_opportunities)} from PAA simulation "
            f"({len(result.enriched_opportunities)} discovery opportunities)"
        )

        logger.info(
            f"[GapAnalyzer] Enrichment: {len(result.enriched_opportunities)} discovery opportunities "
            f"({len(suggest_opportunities)} suggest, {len(question_opportunities)} PAA)"
        )

        return result


# Convenience function
def analyze_gaps(
    keyword_plan: KeywordPlan,
    competitor_analysis: CompetitorAnalysis,
) -> GapAnalysisResult:
    """
    Convenience function to analyze content gaps.

    Args:
        keyword_plan: KeywordPlan from KeywordGenerator
        competitor_analysis: CompetitorAnalysis from SERPCompetitorAnalyzer

    Returns:
        GapAnalysisResult with enriched plan and opportunities
    """
    analyzer = GapAnalyzer()
    return analyzer.analyze(keyword_plan, competitor_analysis)
