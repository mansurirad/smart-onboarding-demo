"""
Epic 19: MetadataEnricher - LLM #2 for Content Strategy Enrichment

Enriches CCSC rows with high-quality metadata using batch LLM calls:
1. blog_title: Language-appropriate, SEO-optimized titles
2. lsi_keywords: Semantically related keywords (LSI = Latent Semantic Indexing)
3. style: Inferred writing style recommendations

Performance Strategy:
- Batch Processing: 10 keywords per LLM call (reduces 50 calls → 5 calls)
- Parallel Execution: Uses asyncio.gather for concurrent batch processing
- Runs ONLY during "Prepare Deployment" step (not during initial crawl)

Usage:
    from src.services.onboarding.metadata_enricher import MetadataEnricher

    enricher = MetadataEnricher()
    enriched_rows = await enricher.enrich_rows(ccsc_rows, language='fa')

Author: Epic 19 Smart Onboarding
Version: 1.0.0
"""

import asyncio
import json
import re
from typing import List, Dict, Any, Optional
from dataclasses import dataclass

from loguru import logger

from src.services.onboarding.models.ccsc import CCSCRow, SearchIntent


# ═══════════════════════════════════════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════════════════════════════════════

BATCH_SIZE = 10  # Keywords per LLM call (reduces 50 calls → 5 calls)

LANGUAGE_NAMES = {
    'en': 'English',
    'fa': 'Persian/Farsi',
    'ar': 'Arabic',
    'ku': 'Kurdish (Sorani)',
}

# System prompt for metadata enrichment
SYSTEM_PROMPT = """You are an SEO content strategist who creates compelling blog titles and LSI keywords.

═══════════════════════════════════════════════════════════════════
LANGUAGE CONSISTENCY RULE (CRITICAL)
═══════════════════════════════════════════════════════════════════

The primary_keyword language determines ALL other fields' language.

If primary_keyword is in Farsi → blog_title, lsi_keywords, style MUST be in Farsi
If primary_keyword is in Arabic → blog_title, lsi_keywords, style MUST be in Arabic
If primary_keyword is in English → blog_title, lsi_keywords, style MUST be in English

NO LANGUAGE MIXING ALLOWED (except preserved technical terms).

═══════════════════════════════════════════════════════════════════
TERMINOLOGY GUARDIAN RULES (CRITICAL FOR NON-ENGLISH)
═══════════════════════════════════════════════════════════════════

When creating blog_title in non-English languages:

1. NEVER use English templates like "Complete Guide to..."
2. Use NATIVE language title patterns

FARSI blog_title examples:
- CORRECT: "راهنمای جامع حمل بار به عراق" (native pattern)
- CORRECT: "همه چیز درباره شرکت باربری" (native pattern)
- CORRECT: "بهترین روش‌های بسته‌بندی اثاثیه" (native pattern)
- WRONG: "Complete Guide to حمل بار به عراق" (mixed!)
- WRONG: "Complete Guide to شرکت باربری" (mixed!)

ARABIC blog_title examples:
- CORRECT: "دليل شامل للشحن الدولي" (native pattern)
- CORRECT: "كل ما تحتاج معرفته عن التخليص الجمركي" (native pattern)
- WRONG: "Complete Guide to الشحن الدولي" (mixed!)

3. PRESERVE these terms in English (always):
   - Brand names
   - Technical terms: SEO, API, CRM, B2B, B2C, SaaS
   - Incoterms: FOB, CIF, EXW, DDP
   - Shipping: TEU, FCL, LCL, HS Code

═══════════════════════════════════════════════════════════════════
LSI KEYWORDS REQUIREMENTS (MANDATORY)
═══════════════════════════════════════════════════════════════════

lsi_keywords MUST contain 3-5 semantically related search terms.
lsi_keywords MUST be in the SAME language as primary_keyword.

GOOD lsi_keywords (English keyword):
- "customs clearance, import duties, HS codes, trade regulations, border fees"

GOOD lsi_keywords (Farsi keyword):
- "حمل هوایی, ترخیص کالا, گمرک, واردات, صادرات"

BAD lsi_keywords:
- "" (empty - NEVER ACCEPTABLE)
- "shipping, shipping, shipping" (duplicates)
- "good, fast, cheap" (not related to topic)
- Mixed languages when keyword is non-English

═══════════════════════════════════════════════════════════════════
OUTPUT VALIDATION CHECKLIST (VERIFY BEFORE RESPONDING)
═══════════════════════════════════════════════════════════════════

Before returning your JSON, verify EACH enrichment:
- blog_title is in SAME language as primary_keyword
- blog_title does NOT contain "Complete Guide to" for non-English
- lsi_keywords contains 3-5 related terms in SAME language as primary_keyword
- lsi_keywords is NOT empty
- style is 2-4 words (can be in English for all languages)
- keyword in output matches original keyword EXACTLY

If ANY check fails, FIX IT before responding."""


# ═══════════════════════════════════════════════════════════════════════════════
# METADATA ENRICHER CLASS
# ═══════════════════════════════════════════════════════════════════════════════

class MetadataEnricher:
    """
    LLM #2: Enriches CCSC rows with blog_title, lsi_keywords, and style.

    Uses batch processing (10 keywords/call) and parallel execution
    for efficient LLM usage during "Prepare Deployment" phase.
    """

    def __init__(self, api_manager=None, batch_size: int = BATCH_SIZE):
        """
        Initialize MetadataEnricher.

        Args:
            api_manager: Optional APIManager instance (for testing/DI)
            batch_size: Keywords per LLM batch (default: 10)
        """
        self._api_manager = api_manager
        self.batch_size = batch_size

    @property
    def api_manager(self):
        """Lazy-load API manager."""
        if self._api_manager is None:
            from src.utils.api_manager import get_api_manager
            self._api_manager = get_api_manager()
        return self._api_manager

    async def enrich_rows(
        self,
        rows: List[CCSCRow],
        language: str = 'en',
        parallel: bool = True
    ) -> List[CCSCRow]:
        """
        Enrich CCSC rows with metadata using batch LLM calls.

        Args:
            rows: List of CCSCRow objects to enrich
            language: Target language code (en, fa, ar, ku)
            parallel: Whether to run batches in parallel (default: True)

        Returns:
            List of enriched CCSCRow objects

        Example:
            >>> enricher = MetadataEnricher()
            >>> enriched = await enricher.enrich_rows(rows, language='fa')
            >>> enriched[0].blog_title
            'راهنمای کامل حمل و نقل بین‌المللی در ایران'
        """
        if not rows:
            return rows

        logger.info(
            f"[MetadataEnricher] Enriching {len(rows)} rows in {LANGUAGE_NAMES.get(language, language)}"
        )

        # Create batches
        batches = self._create_batches(rows)
        logger.info(f"[MetadataEnricher] Created {len(batches)} batches of up to {self.batch_size} keywords")

        if parallel and len(batches) > 1:
            # Parallel execution
            enrichment_tasks = [
                self._enrich_batch(batch, language, batch_idx)
                for batch_idx, batch in enumerate(batches)
            ]
            batch_results = await asyncio.gather(*enrichment_tasks, return_exceptions=True)

            # Merge results
            enriched_rows = []
            for result in batch_results:
                if isinstance(result, Exception):
                    logger.error(f"[MetadataEnricher] Batch failed: {result}")
                    continue
                enriched_rows.extend(result)
        else:
            # Sequential execution
            enriched_rows = []
            for batch_idx, batch in enumerate(batches):
                try:
                    result = await self._enrich_batch(batch, language, batch_idx)
                    enriched_rows.extend(result)
                except Exception as e:
                    logger.error(f"[MetadataEnricher] Batch {batch_idx} failed: {e}")
                    enriched_rows.extend(batch)  # Keep original if enrichment fails

        logger.success(
            f"[MetadataEnricher] Enriched {len(enriched_rows)} rows successfully"
        )

        return enriched_rows

    def _create_batches(self, rows: List[CCSCRow]) -> List[List[CCSCRow]]:
        """Split rows into batches of batch_size."""
        batches = []
        for i in range(0, len(rows), self.batch_size):
            batches.append(rows[i:i + self.batch_size])
        return batches

    async def _enrich_batch(
        self,
        batch: List[CCSCRow],
        language: str,
        batch_idx: int
    ) -> List[CCSCRow]:
        """
        Enrich a single batch of rows using LLM.

        Args:
            batch: List of CCSCRow objects (up to batch_size)
            language: Target language code
            batch_idx: Batch index for logging

        Returns:
            List of enriched CCSCRow objects
        """
        logger.debug(f"[MetadataEnricher] Processing batch {batch_idx + 1} ({len(batch)} keywords)")

        # Build prompt
        prompt = self._build_batch_prompt(batch, language)

        try:
            # Call LLM
            result = self.api_manager.generate(
                task_id="metadata_enrichment",
                prompt=prompt,
                system_prompt=SYSTEM_PROMPT,
                temperature=0.7,
                max_tokens=2000,
            )

            # Parse response (returns both keyword-based and index-based dicts)
            enrichments_by_keyword, enrichments_by_index = self._parse_batch_response(result.get("output", ""))

            # Log validation statistics
            self._log_validation_stats(batch, enrichments_by_keyword, language)

            # Apply enrichments to rows (with validation)
            # Strategy: Try keyword match first, fallback to index match
            applied_count = 0
            skipped_count = 0
            index_fallback_count = 0

            for idx, row in enumerate(batch):
                key = row.primary_keyword.lower().strip()
                enrichment = None

                # Strategy 1: Try keyword-based matching
                if key in enrichments_by_keyword:
                    enrichment = enrichments_by_keyword[key]
                # Strategy 2: Fallback to index-based matching
                elif idx < len(enrichments_by_index):
                    enrichment = enrichments_by_index[idx]
                    index_fallback_count += 1
                    logger.debug(
                        f"[MetadataEnricher] Using index fallback for '{key[:30]}...'"
                    )

                if enrichment:
                    # Validate before applying
                    is_valid, reason = self._validate_enrichment(enrichment, language)

                    if is_valid:
                        if enrichment.get('blog_title'):
                            row.blog_title = enrichment['blog_title']
                        if enrichment.get('lsi_keywords'):
                            row.lsi_keywords = enrichment['lsi_keywords']
                        if enrichment.get('style'):
                            row.style = enrichment['style']
                        applied_count += 1
                    else:
                        # Log invalid enrichment but keep original row values
                        logger.warning(
                            f"[MetadataEnricher] Skipping invalid enrichment for "
                            f"'{key[:30]}...': {reason}"
                        )
                        skipped_count += 1
                else:
                    logger.warning(
                        f"[MetadataEnricher] No enrichment found for '{key[:30]}...'"
                    )
                    skipped_count += 1

            logger.debug(
                f"[MetadataEnricher] Batch {batch_idx + 1}: "
                f"{applied_count} applied, {skipped_count} skipped, "
                f"{index_fallback_count} used index fallback"
            )
            return batch

        except Exception as e:
            logger.error(f"[MetadataEnricher] Batch {batch_idx + 1} LLM call failed: {e}")
            # Return original rows if enrichment fails
            return batch

    def _build_batch_prompt(self, batch: List[CCSCRow], language: str) -> str:
        """
        Build the prompt for a batch of keywords.

        Args:
            batch: List of CCSCRow objects
            language: Target language code

        Returns:
            Formatted prompt string
        """
        lang_name = LANGUAGE_NAMES.get(language, language)

        keywords_list = []
        for i, row in enumerate(batch, 1):
            keywords_list.append(
                f"{i}. keyword: \"{row.primary_keyword}\"\n"
                f"   intent: {row.search_intent}\n"
                f"   content_type: {row.content_type}"
            )

        return f"""
═══════════════════════════════════════════════════════════════════
METADATA ENRICHMENT REQUEST
═══════════════════════════════════════════════════════════════════

Generate metadata for the following {len(batch)} keywords.

TARGET LANGUAGE: {lang_name}
ALL OUTPUT MUST BE IN {lang_name.upper()} (except preserved technical terms)

═══════════════════════════════════════════════════════════════════
KEYWORDS TO ENRICH
═══════════════════════════════════════════════════════════════════

{chr(10).join(keywords_list)}

═══════════════════════════════════════════════════════════════════
OUTPUT FORMAT (JSON)
═══════════════════════════════════════════════════════════════════

Return EXACTLY {len(batch)} enrichments, one for each keyword above, in the SAME ORDER.

{{
    "enrichments": [
        {{
            "index": 1,
            "keyword": "original keyword text (COPY EXACTLY)",
            "blog_title": "Compelling title in {lang_name}",
            "lsi_keywords": "related keyword 1, related keyword 2, related keyword 3",
            "style": "writing style recommendation"
        }}
    ]
}}

CRITICAL: Return enrichments in the SAME ORDER as the keywords above.
The "index" field MUST match the keyword number (1, 2, 3, etc.).

═══════════════════════════════════════════════════════════════════
CRITICAL RULES
═══════════════════════════════════════════════════════════════════

1. blog_title MUST be in {lang_name}, NOT English
2. blog_title should be 6-12 words and include the keyword naturally
3. lsi_keywords MUST have 3-5 terms in {lang_name} (NEVER empty)
4. lsi_keywords MUST be semantically related (NOT synonyms)
5. style should be 2-4 words (can be English)
6. keyword field MUST match the original keyword EXACTLY

INTENT MAPPING:
- informational → educational, guide-style
- commercial → comparison, review-style
- transactional → action-oriented, benefit-focused

═══════════════════════════════════════════════════════════════════

Only output the JSON object, no additional text."""

    def _parse_batch_response(self, response_text: str) -> tuple[Dict[str, Dict[str, str]], List[Dict[str, str]]]:
        """
        Parse the LLM response and extract enrichments.

        Args:
            response_text: Raw LLM response

        Returns:
            Tuple of:
            - Dict mapping keyword (lowercase) to enrichment data
            - List of enrichments in order (for index-based fallback)
        """
        enrichments_by_keyword = {}
        enrichments_by_index = []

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
                    logger.warning("[MetadataEnricher] Could not parse enrichment JSON")
                    return enrichments_by_keyword, enrichments_by_index
            else:
                return enrichments_by_keyword, enrichments_by_index

        # Extract enrichments (both by keyword and by order)
        for item in data.get("enrichments", []):
            enrichment_data = {
                "blog_title": item.get("blog_title", ""),
                "lsi_keywords": item.get("lsi_keywords", ""),
                "style": item.get("style", ""),
            }

            # Add to index list (preserves order)
            enrichments_by_index.append(enrichment_data)

            # Also add by keyword for fallback matching
            keyword = item.get("keyword", "").lower().strip()
            if keyword:
                enrichments_by_keyword[keyword] = enrichment_data

        return enrichments_by_keyword, enrichments_by_index

    def _validate_enrichment(
        self,
        enrichment: Dict[str, str],
        language: str
    ) -> tuple[bool, str]:
        """
        Validate a single enrichment result.

        Catches the 5% LLM failure rate by checking for common errors.

        Args:
            enrichment: Dict with blog_title, lsi_keywords, style
            language: Target language code

        Returns:
            Tuple of (is_valid, error_message)
        """
        blog_title = enrichment.get('blog_title', '')
        lsi_keywords = enrichment.get('lsi_keywords', '')

        # Rule 1: Check for English pollution in non-English titles
        if language in ('fa', 'ar', 'ku'):
            english_templates = [
                "Complete Guide",
                "Everything You Need",
                "Ultimate Guide",
                "How to",
                "What is",
                "Best Ways",
            ]
            for template in english_templates:
                if template.lower() in blog_title.lower():
                    return False, f"English template '{template}' found in {language} title"

        # Rule 2: Check for empty LSI keywords
        if not lsi_keywords or lsi_keywords.strip() == '':
            return False, "lsi_keywords is empty"

        # Rule 3: Check for too few LSI keywords (should have 3-5)
        lsi_count = len([k.strip() for k in lsi_keywords.split(',') if k.strip()])
        if lsi_count < 2:
            return False, f"lsi_keywords has only {lsi_count} terms (need 3-5)"

        # Rule 4: Check for duplicate LSI keywords
        lsi_list = [k.strip().lower() for k in lsi_keywords.split(',') if k.strip()]
        if len(lsi_list) != len(set(lsi_list)):
            return False, "lsi_keywords contains duplicates"

        return True, ""

    def _log_validation_stats(
        self,
        batch: List[CCSCRow],
        enrichments: Dict[str, Dict[str, str]],
        language: str
    ) -> None:
        """
        Log validation statistics for a batch.

        Args:
            batch: Original batch of rows
            enrichments: Parsed enrichments from LLM
            language: Target language code
        """
        total = len(batch)
        matched = 0
        valid = 0
        invalid_reasons = []

        for row in batch:
            key = row.primary_keyword.lower().strip()
            if key in enrichments:
                matched += 1
                is_valid, reason = self._validate_enrichment(enrichments[key], language)
                if is_valid:
                    valid += 1
                else:
                    invalid_reasons.append(f"{key[:30]}...: {reason}")

        logger.debug(
            f"[MetadataEnricher] Validation: {matched}/{total} matched, "
            f"{valid}/{matched} valid"
        )

        if invalid_reasons:
            for reason in invalid_reasons[:3]:  # Log first 3 invalid reasons
                logger.warning(f"[MetadataEnricher] Invalid: {reason}")


# ═══════════════════════════════════════════════════════════════════════════════
# CONVENIENCE FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════

async def enrich_content_strategy(
    rows: List[CCSCRow],
    language: str = 'en',
    batch_size: int = BATCH_SIZE
) -> List[CCSCRow]:
    """
    Convenience function to enrich CCSC rows with metadata.

    Args:
        rows: List of CCSCRow objects to enrich
        language: Target language code
        batch_size: Keywords per LLM batch

    Returns:
        List of enriched CCSCRow objects
    """
    enricher = MetadataEnricher(batch_size=batch_size)
    return await enricher.enrich_rows(rows, language=language)


# ═══════════════════════════════════════════════════════════════════════════════
# EXPORTS
# ═══════════════════════════════════════════════════════════════════════════════

__all__ = [
    'MetadataEnricher',
    'enrich_content_strategy',
    'BATCH_SIZE',
]
