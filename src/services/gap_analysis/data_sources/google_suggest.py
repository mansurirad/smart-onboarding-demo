"""
Google Suggest (Autocomplete) Scraper
FREE - No API key required.

Uses Google's public autocomplete API to get real search suggestions.
"""

import asyncio
import logging
from typing import List, Dict, Optional, Set
from urllib.parse import quote_plus

import httpx

logger = logging.getLogger(__name__)


class GoogleSuggestScraper:
    """
    Scrape Google Autocomplete suggestions for keyword gap analysis.

    100% FREE - uses public Google Suggest API.

    Usage:
        scraper = GoogleSuggestScraper()
        suggestions = await scraper.get_suggestions("kubernetes security")
        # Returns: ["kubernetes security best practices", "kubernetes security tools", ...]
    """

    # Google Suggest endpoint
    BASE_URL = "https://suggestqueries.google.com/complete/search"

    # Question prefixes for finding question-based gaps
    QUESTION_PREFIXES = ["how to", "what is", "why", "when", "where", "which", "who"]

    # Alphabet expansion for more suggestions
    ALPHABET = "abcdefghijklmnopqrstuvwxyz"

    def __init__(self, timeout: float = 10.0):
        self.timeout = timeout
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }

    async def get_suggestions(
        self,
        keyword: str,
        language: str = "en",
        country: str = "us"
    ) -> List[str]:
        """
        Get Google Autocomplete suggestions for a keyword.

        Args:
            keyword: Seed keyword to get suggestions for
            language: Language code (en, fa, ar, ku)
            country: Country code (us, ir, sa, iq)

        Returns:
            List of suggestion strings
        """
        params = {
            "client": "firefox",
            "q": keyword,
            "hl": language,
            "gl": country,
        }

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(
                    self.BASE_URL,
                    params=params,
                    headers=self.headers
                )

                if response.status_code == 200:
                    data = response.json()
                    # Response format: [query, [suggestions], ...]
                    if len(data) >= 2 and isinstance(data[1], list):
                        return data[1]

        except Exception as e:
            logger.warning(f"[GoogleSuggest] Error fetching suggestions: {e}")

        return []

    async def get_expanded_suggestions(
        self,
        seed_keyword: str,
        language: str = "en",
        country: str = "us",
        include_questions: bool = True,
        include_alphabet: bool = True,
        max_total: int = 100
    ) -> Dict[str, any]:
        """
        Get expanded suggestions using multiple techniques.

        Techniques:
        1. Direct suggestions for seed keyword
        2. Alphabet expansion (keyword + a, keyword + b, etc.)
        3. Question prefix expansion (how to keyword, what is keyword, etc.)

        Returns:
            Dict with all_suggestions, question_suggestions, regular_suggestions, counts
        """
        all_suggestions: Set[str] = set()
        question_suggestions: Set[str] = set()

        # 1. Direct suggestions
        direct = await self.get_suggestions(seed_keyword, language, country)
        all_suggestions.update(direct)

        # 2. Question prefix expansion
        if include_questions:
            question_tasks = [
                self.get_suggestions(f"{prefix} {seed_keyword}", language, country)
                for prefix in self.QUESTION_PREFIXES
            ]
            question_results = await asyncio.gather(*question_tasks, return_exceptions=True)

            for result in question_results:
                if isinstance(result, list):
                    for suggestion in result:
                        all_suggestions.add(suggestion)
                        # Mark as question if starts with question word
                        if any(suggestion.lower().startswith(q) for q in self.QUESTION_PREFIXES):
                            question_suggestions.add(suggestion)

        # 3. Alphabet expansion
        if include_alphabet and len(all_suggestions) < max_total:
            # Only do first 10 letters to avoid rate limiting
            alphabet_tasks = [
                self.get_suggestions(f"{seed_keyword} {letter}", language, country)
                for letter in self.ALPHABET[:10]
            ]
            alphabet_results = await asyncio.gather(*alphabet_tasks, return_exceptions=True)

            for result in alphabet_results:
                if isinstance(result, list):
                    all_suggestions.update(result)

        # Build result
        regular_suggestions = all_suggestions - question_suggestions

        return {
            "seed_keyword": seed_keyword,
            "all_suggestions": sorted(list(all_suggestions))[:max_total],
            "question_suggestions": sorted(list(question_suggestions)),
            "regular_suggestions": sorted(list(regular_suggestions)),
            "total_count": min(len(all_suggestions), max_total),
            "question_count": len(question_suggestions),
        }

    async def find_keyword_gaps(
        self,
        seed_keyword: str,
        existing_keywords: List[str],
        language: str = "en",
        country: str = "us"
    ) -> Dict[str, any]:
        """
        Find keyword gaps by comparing suggestions against existing keywords.

        Args:
            seed_keyword: Main topic/keyword
            existing_keywords: Keywords already being targeted
            language: Language code
            country: Country code

        Returns:
            Dict with gaps (suggestions not in existing_keywords)
        """
        # Normalize existing keywords for comparison
        existing_normalized = {kw.lower().strip() for kw in existing_keywords}

        # Get expanded suggestions
        suggestions = await self.get_expanded_suggestions(
            seed_keyword, language, country,
            include_questions=True,
            include_alphabet=True
        )

        # Find gaps (suggestions not already targeted)
        gaps = []
        for suggestion in suggestions["all_suggestions"]:
            suggestion_normalized = suggestion.lower().strip()
            if suggestion_normalized not in existing_normalized:
                is_question = suggestion in suggestions["question_suggestions"]
                gaps.append({
                    "keyword": suggestion,
                    "is_question": is_question,
                    "source": "google_suggest"
                })

        return {
            "seed_keyword": seed_keyword,
            "existing_count": len(existing_keywords),
            "suggestions_found": suggestions["total_count"],
            "gaps_found": len(gaps),
            "gaps": gaps,
            "question_gaps": [g for g in gaps if g["is_question"]],
        }
