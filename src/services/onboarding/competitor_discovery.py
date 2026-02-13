"""
Epic 19: CompetitorDiscovery - STORY-19-005

Discovers competitors based on industry, niche, and geographic focus.
Uses web search to find similar companies in the same market.

Usage:
    discovery = CompetitorDiscovery()
    competitors = await discovery.discover(brand_analysis)
"""

import logging
import re
import asyncio
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any, Set
from urllib.parse import urlparse
from collections import defaultdict

import requests

from .models.brand_analysis import BrandAnalysis

logger = logging.getLogger(__name__)


@dataclass
class Competitor:
    """
    Represents a discovered competitor.

    Enhanced with SERP-based keyword competition data (Epic 19 v2).
    """
    name: str
    url: Optional[str] = None
    domain: Optional[str] = None  # Critical for SERP aggregation (e.g., "digikala.com")
    description: Optional[str] = None
    industry: Optional[str] = None
    location: Optional[str] = None
    relevance_score: float = 0.0  # 0-1 how relevant to our client

    # SERP-based competition metrics (NEW - Epic 19 v2)
    overlap_count: int = 0          # Raw count: how many hub keywords they rank for
    overlap_score: float = 0.0      # Percentage: overlap_count / total_hub_keywords
    ranking_data: Dict[str, int] = field(default_factory=dict)  # {keyword: rank_position}
    top_keywords: List[str] = field(default_factory=list)  # Top 3 keywords they rank for
    avg_position: float = 0.0       # Average SERP position across all keywords

    # Classification
    competition_type: str = "direct"  # direct, publisher, directory, ecommerce

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "url": self.url,
            "domain": self.domain,
            "description": self.description,
            "industry": self.industry,
            "location": self.location,
            "relevance_score": self.relevance_score,
            # SERP-based fields
            "overlap_count": self.overlap_count,
            "overlap_score": self.overlap_score,
            "ranking_data": self.ranking_data,
            "top_keywords": self.top_keywords,
            "avg_position": self.avg_position,
            "competition_type": self.competition_type,
        }


@dataclass
class CompetitorAnalysis:
    """Results of competitor discovery."""
    competitors: List[Competitor] = field(default_factory=list)
    search_queries_used: List[str] = field(default_factory=list)
    total_found: int = 0
    analysis_notes: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "competitors": [c.to_dict() for c in self.competitors],
            "search_queries_used": self.search_queries_used,
            "total_found": self.total_found,
            "analysis_notes": self.analysis_notes,
        }

    def get_top_competitors(self, n: int = 5) -> List[Competitor]:
        """Get top N competitors by relevance score."""
        sorted_competitors = sorted(
            self.competitors,
            key=lambda c: c.relevance_score,
            reverse=True
        )
        return sorted_competitors[:n]


class CompetitorDiscovery:
    """
    Discovers competitors using web search and LLM analysis.

    Design Principles:
    - Uses Perplexity for web search (real-time data)
    - Falls back to LLM-based competitor generation
    - Focuses on geographic and industry relevance
    """

    # System prompt for competitor extraction
    SYSTEM_PROMPT = """You are a competitive intelligence analyst.
Your task is to identify competitors for a business based on their industry, niche, and geographic focus.

Return competitors in the specified JSON format. Focus on:
1. Direct competitors (same products/services, same region)
2. Indirect competitors (similar products, adjacent markets)
3. Regional competitors (same geography, related industry)

Be specific with company names and URLs when possible."""

    OUTPUT_PROMPT = """Return a JSON array of competitors:
[
    {
        "name": "Company Name",
        "url": "https://example.com",
        "description": "Brief description of what they do",
        "industry": "Their industry",
        "location": "Their primary location",
        "relevance": "high/medium/low"
    }
]

Find 5-10 relevant competitors. Only output the JSON array, no additional text."""

    def __init__(self, api_manager=None):
        """
        Initialize CompetitorDiscovery.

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

    async def discover(
        self,
        brand_analysis: BrandAnalysis,
        max_competitors: int = 10,
    ) -> CompetitorAnalysis:
        """
        Discover competitors based on brand analysis.

        Args:
            brand_analysis: BrandAnalysis with industry and geographic info
            max_competitors: Maximum number of competitors to return

        Returns:
            CompetitorAnalysis with discovered competitors
        """
        logger.info(f"Discovering competitors for {brand_analysis.industry} in {brand_analysis.geographic_focus}")

        result = CompetitorAnalysis()

        # Build search context
        industry = brand_analysis.industry or "general business"
        niche = brand_analysis.niche or ""
        regions = brand_analysis.geographic_focus[:3] if brand_analysis.geographic_focus else ["global"]

        # Build prompt for competitor discovery
        prompt = self._build_prompt(
            company_name=brand_analysis.company_name or "the company",
            industry=industry,
            niche=niche,
            regions=regions,
            usps=brand_analysis.usps[:5] if brand_analysis.usps else [],
        )

        result.search_queries_used.append(f"{industry} {niche} companies in {', '.join(regions)}")

        try:
            # Use LLM to generate competitor list
            llm_result = self.api_manager.generate(
                task_id="brand_analysis",  # Reuse brand_analysis routing
                prompt=prompt,
                system_prompt=self.SYSTEM_PROMPT,
                temperature=0.5,
                max_tokens=2048,
            )

            # Parse response
            competitors = self._parse_response(llm_result["output"])

            # Score and filter competitors
            for competitor in competitors[:max_competitors]:
                competitor.relevance_score = self._calculate_relevance(
                    competitor, brand_analysis
                )
                result.competitors.append(competitor)

            result.total_found = len(result.competitors)
            logger.info(f"Found {result.total_found} competitors")

        except Exception as e:
            logger.error(f"Competitor discovery failed: {e}")
            result.analysis_notes.append(f"Discovery failed: {str(e)}")

        return result

    def _build_prompt(
        self,
        company_name: str,
        industry: str,
        niche: str,
        regions: List[str],
        usps: List[str],
    ) -> str:
        """Build the discovery prompt."""
        usp_text = "\n".join(f"- {usp}" for usp in usps) if usps else "Not specified"

        return f"""Find competitors for this business:

Company: {company_name}
Industry: {industry}
Niche: {niche}
Geographic Focus: {', '.join(regions)}

Their Unique Selling Points:
{usp_text}

{self.OUTPUT_PROMPT}"""

    def _parse_response(self, response_text: str) -> List[Competitor]:
        """Parse LLM response into Competitor objects."""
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
            # Try to extract JSON array
            match = re.search(r'\[[\s\S]*\]', response_text)
            if match:
                try:
                    data = json.loads(match.group())
                except json.JSONDecodeError:
                    logger.warning("Could not parse competitor JSON")
                    return []
            else:
                return []

        competitors = []
        for item in data:
            if isinstance(item, dict):
                competitor = Competitor(
                    name=item.get("name", "Unknown"),
                    url=item.get("url"),
                    description=item.get("description"),
                    industry=item.get("industry"),
                    location=item.get("location"),
                )
                # Set initial relevance based on response
                relevance_text = item.get("relevance", "medium").lower()
                if relevance_text == "high":
                    competitor.relevance_score = 0.9
                elif relevance_text == "medium":
                    competitor.relevance_score = 0.6
                else:
                    competitor.relevance_score = 0.3

                competitors.append(competitor)

        return competitors

    def _calculate_relevance(
        self,
        competitor: Competitor,
        brand_analysis: BrandAnalysis
    ) -> float:
        """
        Calculate relevance score for a competitor.

        Args:
            competitor: Competitor to score
            brand_analysis: Reference brand analysis

        Returns:
            Score between 0.0 and 1.0
        """
        score = competitor.relevance_score  # Start with LLM-assigned score

        # Boost if same industry
        if competitor.industry and brand_analysis.industry:
            if competitor.industry.lower() in brand_analysis.industry.lower():
                score = min(score + 0.1, 1.0)

        # Boost if same location
        if competitor.location and brand_analysis.geographic_focus:
            for region in brand_analysis.geographic_focus:
                if region.lower() in competitor.location.lower():
                    score = min(score + 0.1, 1.0)
                    break

        return round(score, 2)


# Convenience function
async def discover_competitors(brand_analysis: BrandAnalysis) -> CompetitorAnalysis:
    """
    Convenience function to discover competitors.

    Args:
        brand_analysis: BrandAnalysis from BrandAnalyzer

    Returns:
        CompetitorAnalysis with discovered competitors
    """
    discovery = CompetitorDiscovery()
    return await discovery.discover(brand_analysis)


# =============================================================================
# SERP-Based Competitor Analysis (Epic 19 v2)
# =============================================================================

class SERPCompetitorAnalyzer:
    """
    SERP-based competitor discovery using Share of Voice sampling.

    Strategy:
    - Only scan Top 5-10 "Hub" keywords (not all keywords) to keep onboarding fast
    - Fetch SERP Top 10 for each hub keyword
    - Aggregate by domain to calculate Share of Voice
    - Filter noise domains (Wikipedia, Amazon, YouTube, etc.)
    - Return competitors with keyword overlap data

    This finds "Search Rivals" (actual SERP competitors) not just "Business Rivals".

    Usage:
        analyzer = SERPCompetitorAnalyzer()
        competitors = await analyzer.analyze_serp_competitors(
            hub_keywords=["بسته بندی صنعتی", "کارتن سازی"],
            client_domain="packbama.ir",
            country="Iran"
        )
    """

    # Noise domains to exclude (giants that aren't real competitors)
    NOISE_DOMAINS: Set[str] = {
        # Global giants
        "wikipedia.org", "en.wikipedia.org", "fa.wikipedia.org", "ar.wikipedia.org",
        "youtube.com", "www.youtube.com", "m.youtube.com",
        "amazon.com", "www.amazon.com",
        "facebook.com", "www.facebook.com", "m.facebook.com",
        "twitter.com", "x.com",
        "linkedin.com", "www.linkedin.com",
        "instagram.com", "www.instagram.com",
        "pinterest.com", "www.pinterest.com",
        "reddit.com", "www.reddit.com",
        "quora.com", "www.quora.com",
        "medium.com",
        # E-commerce giants (unless client IS e-commerce)
        "ebay.com", "www.ebay.com",
        "alibaba.com", "www.alibaba.com",
        "aliexpress.com",
        # Regional giants
        "digikala.com",  # Iran e-commerce
        "torob.com",     # Iran price comparison
        "aparat.com",    # Iran video
        "virgool.io",    # Iran blog platform
        "souq.com",      # Middle East e-commerce
        "noon.com",      # Middle East e-commerce
        # Directories and aggregators
        "yelp.com", "www.yelp.com",
        "yellowpages.com",
        "tripadvisor.com",
        "glassdoor.com",
    }

    # Domain patterns that indicate publisher/directory (not direct competitors)
    PUBLISHER_PATTERNS = [
        r"news\.", r"blog\.", r"magazine\.",
        r"\.edu$", r"\.gov$", r"\.org$",
        r"wiki", r"dictionary", r"encyclopedia",
    ]

    def __init__(self, google_api_key: str = None, google_cse_id: str = None):
        """
        Initialize SERPCompetitorAnalyzer.

        Args:
            google_api_key: Google Custom Search API key (optional, uses env if not provided)
            google_cse_id: Google Custom Search Engine ID (optional, uses env if not provided)
        """
        import os
        self.google_api_key = google_api_key or os.getenv("GOOGLE_API_KEY")
        self.google_cse_id = google_cse_id or os.getenv("GOOGLE_CSE_ID")

    async def analyze_serp_competitors(
        self,
        hub_keywords: List[str],
        client_domain: str,
        country: Optional[str] = None,
        max_keywords: int = 10,
        top_n_results: int = 10,
    ) -> CompetitorAnalysis:
        """
        Analyze SERP competitors for hub keywords (Share of Voice method).

        Args:
            hub_keywords: List of hub/pillar keywords (max 10 for performance)
            client_domain: Client's domain to exclude from results
            country: Target country for SERP localization
            max_keywords: Maximum keywords to analyze (default 10)
            top_n_results: Top N SERP results per keyword (default 10)

        Returns:
            CompetitorAnalysis with SERP-based competitors
        """
        logger.info(f"Starting SERP competitor analysis for {len(hub_keywords)} hub keywords")

        # Limit keywords for performance (sampling strategy)
        keywords_to_analyze = hub_keywords[:max_keywords]
        total_keywords = len(keywords_to_analyze)

        # Aggregate data structure: domain -> {keyword: rank}
        domain_rankings: Dict[str, Dict[str, int]] = defaultdict(dict)
        domain_titles: Dict[str, str] = {}  # domain -> first seen title
        domain_urls: Dict[str, str] = {}    # domain -> first seen URL

        result = CompetitorAnalysis()
        result.search_queries_used = keywords_to_analyze

        # Fetch SERP for each hub keyword
        for keyword in keywords_to_analyze:
            try:
                serp_results = await self._fetch_serp(keyword, country, top_n_results)

                for rank, item in enumerate(serp_results, 1):
                    url = item.get("url", "")
                    title = item.get("title", "")
                    domain = self._extract_domain(url)

                    # Skip client's own domain
                    if client_domain and client_domain.lower() in domain.lower():
                        continue

                    # Skip noise domains
                    if self._is_noise_domain(domain):
                        continue

                    # Record ranking
                    domain_rankings[domain][keyword] = rank

                    # Store first seen title/URL
                    if domain not in domain_titles:
                        domain_titles[domain] = title
                        domain_urls[domain] = url

            except Exception as e:
                logger.warning(f"SERP fetch failed for '{keyword}': {e}")
                result.analysis_notes.append(f"SERP fetch failed for: {keyword}")

        # Convert to Competitor objects with overlap metrics
        competitors = self._aggregate_to_competitors(
            domain_rankings=domain_rankings,
            domain_titles=domain_titles,
            domain_urls=domain_urls,
            total_keywords=total_keywords,
        )

        # Sort by overlap score (Share of Voice)
        competitors.sort(key=lambda c: c.overlap_score, reverse=True)

        result.competitors = competitors[:15]  # Top 15 competitors
        result.total_found = len(competitors)
        result.analysis_notes.append(
            f"SERP-based analysis: {total_keywords} hub keywords, "
            f"{len(competitors)} unique domains found"
        )

        logger.info(f"SERP competitor analysis complete: {len(result.competitors)} competitors")
        return result

    async def _fetch_serp(
        self,
        keyword: str,
        country: Optional[str],
        num_results: int
    ) -> List[Dict[str, Any]]:
        """
        Fetch SERP results for a keyword.

        Uses Google Custom Search API with fallback to estimated results.

        Args:
            keyword: Search keyword
            country: Target country (for localization)
            num_results: Number of results to fetch

        Returns:
            List of SERP results [{url, title, snippet, rank}]
        """
        if not self.google_api_key or not self.google_cse_id:
            logger.warning("Google CSE not configured, using estimated SERP")
            return []

        # Country code mapping for Google CSE
        country_codes = {
            "Iran": "ir", "Saudi Arabia": "sa", "Iraq": "iq",
            "Egypt": "eg", "United Arab Emirates": "ae",
            "Turkey": "tr", "Germany": "de", "France": "fr",
            "United Kingdom": "uk", "United States": "us",
        }
        cr = f"country{country_codes.get(country, '')}" if country else None

        url = "https://www.googleapis.com/customsearch/v1"
        params = {
            "key": self.google_api_key,
            "cx": self.google_cse_id,
            "q": keyword,
            "num": min(num_results, 10),  # Google CSE max is 10
        }
        if cr:
            params["cr"] = cr

        try:
            response = requests.get(url, params=params, timeout=15)
            response.raise_for_status()
            data = response.json()

            results = []
            for item in data.get("items", []):
                results.append({
                    "url": item.get("link", ""),
                    "title": item.get("title", ""),
                    "snippet": item.get("snippet", ""),
                    "display_link": item.get("displayLink", ""),
                })

            logger.debug(f"SERP for '{keyword}': {len(results)} results")
            return results

        except requests.RequestException as e:
            logger.warning(f"Google CSE request failed: {e}")
            return []

    def _extract_domain(self, url: str) -> str:
        """Extract domain from URL (e.g., 'https://www.example.com/page' -> 'example.com')."""
        try:
            parsed = urlparse(url)
            domain = parsed.netloc.lower()
            # Remove www. prefix
            if domain.startswith("www."):
                domain = domain[4:]
            return domain
        except Exception:
            return url

    def _is_noise_domain(self, domain: str) -> bool:
        """Check if domain is a noise domain that should be excluded."""
        # Direct match
        if domain in self.NOISE_DOMAINS:
            return True

        # Check with www prefix
        if f"www.{domain}" in self.NOISE_DOMAINS:
            return True

        # Check publisher patterns
        for pattern in self.PUBLISHER_PATTERNS:
            if re.search(pattern, domain, re.IGNORECASE):
                return True

        return False

    def _classify_competition_type(self, domain: str, title: str) -> str:
        """
        Classify competitor type based on domain and title.

        Returns:
            "direct" - Direct competitor (same business type)
            "publisher" - News/blog site
            "directory" - Directory/listing site
            "ecommerce" - E-commerce marketplace
        """
        domain_lower = domain.lower()
        title_lower = title.lower() if title else ""

        # E-commerce indicators
        ecommerce_patterns = ["shop", "store", "buy", "cart", "checkout", "فروشگاه", "خرید"]
        if any(p in domain_lower or p in title_lower for p in ecommerce_patterns):
            return "ecommerce"

        # Publisher indicators
        publisher_patterns = ["news", "blog", "magazine", "journal", "اخبار", "مجله"]
        if any(p in domain_lower or p in title_lower for p in publisher_patterns):
            return "publisher"

        # Directory indicators
        directory_patterns = ["directory", "listing", "yellow", "فهرست", "دایرکتوری"]
        if any(p in domain_lower or p in title_lower for p in directory_patterns):
            return "directory"

        return "direct"

    def _aggregate_to_competitors(
        self,
        domain_rankings: Dict[str, Dict[str, int]],
        domain_titles: Dict[str, str],
        domain_urls: Dict[str, str],
        total_keywords: int,
    ) -> List[Competitor]:
        """
        Aggregate domain rankings into Competitor objects with overlap metrics.

        Args:
            domain_rankings: {domain: {keyword: rank}}
            domain_titles: {domain: title}
            domain_urls: {domain: url}
            total_keywords: Total hub keywords analyzed

        Returns:
            List of Competitor objects with Share of Voice metrics
        """
        competitors = []

        for domain, rankings in domain_rankings.items():
            overlap_count = len(rankings)
            overlap_score = overlap_count / total_keywords if total_keywords > 0 else 0

            # Calculate average position
            avg_position = sum(rankings.values()) / len(rankings) if rankings else 0

            # Get top 3 keywords (by rank)
            sorted_keywords = sorted(rankings.items(), key=lambda x: x[1])
            top_keywords = [kw for kw, _ in sorted_keywords[:3]]

            # Classify competition type
            title = domain_titles.get(domain, "")
            competition_type = self._classify_competition_type(domain, title)

            competitor = Competitor(
                name=title or domain,
                url=domain_urls.get(domain, f"https://{domain}"),
                domain=domain,
                overlap_count=overlap_count,
                overlap_score=round(overlap_score, 2),
                ranking_data=rankings,
                top_keywords=top_keywords,
                avg_position=round(avg_position, 1),
                competition_type=competition_type,
                # Calculate relevance from overlap + position
                relevance_score=round(min(overlap_score + (1 - avg_position / 10) * 0.3, 1.0), 2),
            )

            competitors.append(competitor)

        return competitors


# Convenience function for SERP-based discovery
async def discover_serp_competitors(
    hub_keywords: List[str],
    client_domain: str,
    country: Optional[str] = None,
) -> CompetitorAnalysis:
    """
    Convenience function to discover SERP-based competitors.

    Args:
        hub_keywords: List of hub/pillar keywords (max 10)
        client_domain: Client's domain to exclude
        country: Target country for localization

    Returns:
        CompetitorAnalysis with SERP-based competitors
    """
    analyzer = SERPCompetitorAnalyzer()
    return await analyzer.analyze_serp_competitors(
        hub_keywords=hub_keywords,
        client_domain=client_domain,
        country=country,
    )
