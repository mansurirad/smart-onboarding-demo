"""
People Also Ask (PAA) Extractor
Extracts question-based opportunities from Google.

Uses Google Suggest + question patterns to simulate PAA functionality.
For full PAA extraction, consider SerpAPI or DataForSEO (paid).
"""

import asyncio
import logging
from typing import List, Dict, Set
from .google_suggest import GoogleSuggestScraper

logger = logging.getLogger(__name__)


class PAAExtractor:
    """
    Extract question-based content opportunities.

    Uses Google Suggest with question prefixes to find real questions
    people are searching for - similar to People Also Ask results.

    This is a FREE alternative that provides 70%+ of PAA value.

    Usage:
        extractor = PAAExtractor()
        questions = await extractor.get_questions("kubernetes")
        # Returns: ["what is kubernetes", "how to use kubernetes", ...]
    """

    # Question patterns for different languages
    QUESTION_PATTERNS = {
        "en": [
            "what is", "what are", "what does", "what do",
            "how to", "how do", "how does", "how can",
            "why is", "why are", "why do", "why does",
            "when to", "when is", "when should",
            "where to", "where is", "where can",
            "which is", "which are",
            "who is", "who are",
            "can you", "can i", "should i",
            "is it", "are there", "does it",
        ],
        "fa": [
            "چیست", "چه است", "چگونه", "چطور",
            "چرا", "کی", "کجا", "آیا",
            "بهترین", "چه کسی",
        ],
        "ar": [
            "ما هو", "ما هي", "كيف", "لماذا",
            "متى", "أين", "من هو", "هل",
            "أفضل", "ما معنى",
        ],
        "ku": [
            "چی یە", "چۆن", "بۆچی", "کەی",
            "لەکوێ", "کێ یە", "ئایا",
        ],
    }

    def __init__(self):
        self.suggest_scraper = GoogleSuggestScraper()

    async def get_questions(
        self,
        keyword: str,
        language: str = "en",
        country: str = "us",
        max_questions: int = 30
    ) -> List[Dict[str, any]]:
        """
        Get question-based searches related to a keyword.

        Args:
            keyword: Topic to find questions about
            language: Language code
            country: Country code
            max_questions: Maximum questions to return

        Returns:
            List of question dicts with question, pattern, priority
        """
        patterns = self.QUESTION_PATTERNS.get(language, self.QUESTION_PATTERNS["en"])
        questions: Set[str] = set()
        question_details = []

        # Query each question pattern
        tasks = [
            self._fetch_pattern_questions(keyword, pattern, language, country)
            for pattern in patterns[:15]  # Limit to avoid rate limiting
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)

        for i, result in enumerate(results):
            if isinstance(result, list):
                pattern = patterns[i] if i < len(patterns) else "unknown"
                for q in result:
                    if q not in questions:
                        questions.add(q)
                        question_details.append({
                            "question": q,
                            "pattern": pattern,
                            "priority": self._calculate_question_priority(q, pattern),
                            "source": "paa_simulation"
                        })

        # Sort by priority and limit
        question_details.sort(key=lambda x: x["priority"], reverse=True)
        return question_details[:max_questions]

    async def _fetch_pattern_questions(
        self,
        keyword: str,
        pattern: str,
        language: str,
        country: str
    ) -> List[str]:
        """Fetch questions for a specific pattern."""
        query = f"{pattern} {keyword}"
        suggestions = await self.suggest_scraper.get_suggestions(query, language, country)
        # Filter to only actual questions
        return [s for s in suggestions if self._is_question(s, language)]

    def _is_question(self, text: str, language: str) -> bool:
        """Check if text is a question."""
        text_lower = text.lower()
        patterns = self.QUESTION_PATTERNS.get(language, self.QUESTION_PATTERNS["en"])
        return any(text_lower.startswith(p) for p in patterns) or text.endswith("?")

    def _calculate_question_priority(self, question: str, pattern: str) -> int:
        """
        Calculate priority score for a question.

        Higher scores for:
        - "How to" questions (actionable)
        - "What is" questions (definitional)
        - Longer, more specific questions
        """
        score = 50  # Base score

        # Pattern-based priority
        pattern_scores = {
            "how to": 20,
            "how do": 18,
            "what is": 15,
            "what are": 12,
            "why": 10,
            "best": 15,
            "vs": 12,
        }

        for p, bonus in pattern_scores.items():
            if pattern.lower().startswith(p):
                score += bonus
                break

        # Length bonus (more specific = better)
        word_count = len(question.split())
        if word_count >= 5:
            score += 10
        elif word_count >= 4:
            score += 5

        return min(score, 100)

    async def find_question_gaps(
        self,
        keyword: str,
        existing_faqs: List[str],
        language: str = "en",
        country: str = "us"
    ) -> Dict[str, any]:
        """
        Find question gaps by comparing against existing FAQs.

        Args:
            keyword: Main topic
            existing_faqs: Questions already answered on site
            language: Language code
            country: Country code

        Returns:
            Dict with question_gaps (questions not in existing FAQs)
        """
        # Normalize existing FAQs
        existing_normalized = {
            self._normalize_question(faq) for faq in existing_faqs
        }

        # Get questions from Google
        questions = await self.get_questions(keyword, language, country)

        # Find gaps
        gaps = []
        for q in questions:
            q_normalized = self._normalize_question(q["question"])
            if q_normalized not in existing_normalized:
                gaps.append(q)

        return {
            "keyword": keyword,
            "existing_faq_count": len(existing_faqs),
            "questions_found": len(questions),
            "question_gaps": gaps,
            "gap_count": len(gaps),
        }

    def _normalize_question(self, question: str) -> str:
        """Normalize question for comparison."""
        # Remove punctuation and lowercase
        import re
        normalized = re.sub(r'[^\w\s]', '', question.lower())
        # Remove common words
        stop_words = {'is', 'are', 'the', 'a', 'an', 'to', 'do', 'does', 'what', 'how'}
        words = [w for w in normalized.split() if w not in stop_words]
        return ' '.join(words)
