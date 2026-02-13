"""
Epic 19: ContentStrategyGenerator (Leg 1 - The Translator) v2.0

Transforms raw analysis data from Smart Onboarding into CCSC v2.2.0 compliant
content strategy rows ready for Google Sheets.

Part of the "Three-Legged Stool" Architecture:
- Leg 1: ContentStrategyGenerator (THIS FILE) - The Translator
- Leg 2: SheetsStrategyWriter - The Writer
- Leg 3: API Router - The Controller

Key Responsibilities:
1. Schema Transformation: Convert keyword objects to 18-column CCSC format
2. Symbolic Linking: Use temp_id/parent_ref during preview phase
3. Hub-First Sorting: Ensure Hubs written before their Spokes
4. Orphan Healing: Convert orphaned Spokes to Standalone
5. Deduplication: Remove duplicate topics before output
6. Intent-Based Word Counts: Dynamic word counts based on content type and intent

CCSC v2.2.0 Keywords Sheet Schema (18 columns) - imported from models/ccsc.py

Usage:
    from src.services.onboarding.content_strategy_generator import (
        ContentStrategyGenerator,
        CCSCRow  # Canonical row type
    )

    generator = ContentStrategyGenerator()

    # Phase 1: Generate preview (symbolic linking)
    preview = generator.generate_preview(
        keywords=session['keywords'],
        hubs=session['hubs'],
        gaps=session['gap_analysis']['top_opportunities'],
        publishing_schedule={'frequency': 'weekly'},
        language='fa'
    )

    # Phase 2: Finalize with resolution (user-filtered rows)
    result = generator.finalize_with_resolution(
        filtered_rows=user_selected_rows
    )
"""

from dataclasses import dataclass, asdict
from typing import List, Dict, Optional, Any, Tuple
from datetime import datetime, timedelta
import hashlib
from difflib import SequenceMatcher

from loguru import logger

# Track A: Semantic Embeddings
from src.utils.embedding_manager import EmbeddingManager

# Import CCSC v2.2.0 schema (Single Source of Truth)
from src.services.onboarding.models.ccsc import (
    CCSC_COLUMNS,
    CCSC_COLUMN_COUNT,
    CCSCRow,
    ContentType,
    SearchIntent,
    Priority,
    Status,
    get_target_wordcount,
    generate_blog_title,
    validate_row,
    get_header_row,
)


# =====================================================================
# LEGACY COMPATIBILITY (Deprecated - Use CCSCRow instead)
# =====================================================================
@dataclass
class ContentStrategyRow:
    """
    DEPRECATED: Use CCSCRow from models/ccsc.py instead.

    Kept for backward compatibility with existing code.
    Will be removed in v3.0.
    """
    topic: str                          # Column A: Primary keyword
    status: str = "Pending"             # Column B: Pending/In Progress/Published
    secondary_keywords: str = ""        # Column C: Comma-separated
    target_word_count: int = 2000       # Column D: Word count target
    priority: str = "Medium"            # Column E: Critical/High/Medium/Low
    assigned_date: str = ""             # Column F: YYYY-MM-DD
    due_date: str = ""                  # Column G: YYYY-MM-DD
    notes: str = ""                     # Column H: Hub/Spoke info, intent
    created_at: str = ""                # Column I: Auto-generated
    updated_at: str = ""                # Column J: Auto-generated

    def to_list(self) -> List[str]:
        """Convert to list for Google Sheets API (single row of values)."""
        return [
            self.topic,
            self.status,
            self.secondary_keywords,
            str(self.target_word_count),
            self.priority,
            self.assigned_date,
            self.due_date,
            self.notes,
            self.created_at,
            self.updated_at
        ]

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return asdict(self)


class ContentStrategyGenerator:
    """
    Leg 1: The Translator (v2.1 - CCSC v2.2.0 Compliant)

    Transforms raw analysis data from Smart Onboarding into CCSC v2.2.0
    compliant content strategy rows with 18-column schema.

    Design Principles:
    1. Pure transformation - no side effects (no API calls)
    2. Deterministic output for same input
    3. CCSC v2.2.0 schema compliance (18 columns)
    4. Symbolic Linking during preview (temp_id, parent_ref)
    5. Hub-First Sorting during finalize
    6. Orphan Healing (Spoke→Standalone if Hub deleted)
    7. Deduplication of topics (fuzzy matching)
    8. Intent-aware classification (not hardcoded)
    9. Gap-to-cluster assignment (not orphaned)

    Two-Phase Workflow:
    - generate_preview(): Returns CCSCRow list with symbolic linking
    - finalize_with_resolution(): Resolves to physical row numbers
    """

    # Priority mapping from difficulty
    PRIORITY_MAP = {
        'easy': Priority.P2.value,      # Easy = High priority
        'medium': Priority.P2.value,
        'hard': Priority.P3.value       # Hard = Lower priority
    }

    # Epic 19 Remediation: Valid intent values for mapping
    VALID_INTENTS = {
        'informational': SearchIntent.INFORMATIONAL.value,
        'commercial': SearchIntent.COMMERCIAL.value,
        'transactional': SearchIntent.TRANSACTIONAL.value,
        'navigational': SearchIntent.NAVIGATIONAL.value,
    }

    # Epic 19 Remediation: Fuzzy dedup threshold (configurable)
    DEDUP_SIMILARITY_THRESHOLD = 0.85
    # Epic 19 Remediation: Gap-to-cluster matching threshold (Jaccard)
    # Lowered from 0.3 → 0.15 after standalone reduction analysis
    GAP_CLUSTER_THRESHOLD = 0.15

    # Track A: Semantic Embeddings Thresholds
    SEMANTIC_DEDUP_THRESHOLD = 0.65      # Default dedup threshold (English)
    SEMANTIC_CLUSTER_THRESHOLD = 0.55    # Gap-to-cluster matching (cosine similarity)

    # Wave 1 Fix: Language-specific semantic dedup thresholds
    # Farsi/Arabic root-based morphology causes false positives at lower thresholds
    # e.g., "قیمت پنجره آلومینیومی" ≠ "پنجره آلومینیومی ترمال بریک" despite shared roots
    SEMANTIC_DEDUP_THRESHOLDS = {
        'en': 0.65,   # English: tight dedup OK
        'fa': 0.85,   # Farsi: shared roots ≠ same SERP
        'ar': 0.85,   # Arabic: same root-based morphology
        'ku': 0.85,   # Kurdish: similar patterns
    }

    # Standalone Reduction: Stop words to exclude from Jaccard matching
    # These inflate the union denominator, causing multi-word keywords to fail matching
    STOP_WORDS = frozenset({
        'the', 'a', 'an', 'in', 'on', 'at', 'for', 'to', 'of', 'and', 'or',
        'is', 'are', 'was', 'were', 'be', 'been', 'with', 'by', 'from',
        'how', 'what', 'why', 'when', 'where', 'which', 'who',
        'best', 'top', 'new', 'your', 'our', 'vs', 'that', 'this',
        'do', 'does', 'did', 'can', 'will', 'should', 'would', 'could',
        'it', 'its', 'my', 'we', 'you', 'they', 'their',
    })

    # Legacy word count map (use get_target_wordcount from ccsc.py instead)
    WORD_COUNT_MAP = {
        'hub': 3000,
        'spoke': 1500,
        'pillar': 4000,
        'gap': 2000,
        'keyword': 2000
    }

    # ═══════════════════════════════════════════════════════════════════════════
    # PHASE 1: PREVIEW GENERATION (Symbolic Linking)
    # ═══════════════════════════════════════════════════════════════════════════

    def generate_preview(
        self,
        keywords: List[Dict] = None,
        hubs: List[Dict] = None,
        gaps: List[Dict] = None,
        enriched_gaps: List[Dict] = None,
        publishing_schedule: Dict = None,
        language: str = 'en',
        custom_topics: List[Dict] = None,
        style: str = '',
        customer_offer: str = '',
        brand_analysis: Dict = None
    ) -> Dict[str, Any]:
        """
        Generate CCSC v2.2.0 preview with Symbolic Linking (Phase 1).

        This method generates preview rows using symbolic IDs (temp_id, parent_ref)
        instead of physical row numbers. This allows users to:
        1. Review and edit rows in the UI
        2. Delete/uncheck rows without breaking hub/spoke links
        3. See the final structure before committing to GSheet

        Args:
            keywords: List of keyword objects from KeywordGenerator
            hubs: Hub/spoke structure from analysis
            gaps: Gap analysis opportunities (from SERP analysis)
            enriched_gaps: Discovery opportunities (from Google Suggest / PAA)
            publishing_schedule: Schedule configuration
            language: Target language code (en, fa, ar, ku)
            custom_topics: User-added standalone topics
            style: Default writing style from brand config
            customer_offer: Default CTA from brand config
            brand_analysis: Brand analysis data (for USP filtering)

        Returns:
            Dict with:
                - rows: List[CCSCRow] with symbolic linking
                - stats: {hubs, spokes, gaps, standalones, total}
                - dedup_removed: Count of duplicates removed

        Example:
            >>> preview = generator.generate_preview(
            ...     hubs=[{'title': 'Freight Guide', 'spokes': ['customs', 'shipping']}],
            ...     language='fa'
            ... )
            >>> preview['stats']['total']
            3
        """
        keywords = keywords or []
        hubs = hubs or []
        gaps = gaps or []
        enriched_gaps = enriched_gaps or []
        custom_topics = custom_topics or []
        brand_analysis = brand_analysis or {}
        publishing_schedule = publishing_schedule or {
            'frequency': 'weekly',
            'preferred_days': ['monday', 'wednesday', 'friday']
        }

        # Wave 1 v2 - Item 4a: Extract USPs for fuzzy filtering
        brand_usps = brand_analysis.get('usps', []) if brand_analysis else []

        logger.info(
            f"[ContentStrategyGenerator] Generating CCSC v2.2.0 preview: "
            f"{len(keywords)} keywords, {len(hubs)} hubs, {len(gaps)} gaps, "
            f"{len(enriched_gaps)} discoveries, {len(custom_topics)} custom topics"
        )

        # Wave 1: Set language-specific dedup threshold
        self._active_dedup_threshold = self.SEMANTIC_DEDUP_THRESHOLDS.get(
            language, self.SEMANTIC_DEDUP_THRESHOLD
        )
        logger.info(f"[DEDUP] Using semantic threshold {self._active_dedup_threshold} for language '{language}'")

        rows: List[CCSCRow] = []
        seen_topics: set = set()  # For deduplication (normalized keywords)
        dedup_removed = 0
        now = datetime.now()
        # Epic 19 Remediation: Track title sources and gap clustering stats
        titles_from_suggestion = 0
        titles_from_template = 0
        gaps_clustered = 0
        gaps_standalone = 0
        discoveries_clustered = 0
        discoveries_standalone = 0
        duplicates_merged = 0

        # Calculate total items for scheduling
        total_items = len(hubs)
        for hub in hubs:
            total_items += len(hub.get('spokes', []))
        total_items += len(gaps) + len(enriched_gaps) + len(keywords) + len(custom_topics)

        # Generate schedule dates
        schedule_dates = self._generate_schedule(total_items, publishing_schedule)
        schedule_index = 0

        # Epic 19 Remediation: Build hub cluster lookup for gap assignment (STORY-1.4)
        hub_clusters: Dict[str, str] = {}  # cluster_name -> hub_temp_id

        # ═══════════════════════════════════════════════════════════════
        # PHASE 1: Process Hub pages first (Priority P1)
        # ═══════════════════════════════════════════════════════════════
        for hub in hubs:
            # Epic 19: Use proper field mapping
            # hub_keyword = SHORT SEO keyword (2-5 words) → becomes primary_keyword
            # topic_cluster = SHORT cluster name (1-3 words) → becomes topic_cluster
            hub_keyword = hub.get('hub_keyword', hub.get('title', hub.get('hub_topic', 'Untitled Hub')))
            cluster_name = hub.get('topic_cluster', hub.get('title', hub.get('hub_topic', 'Untitled Cluster')))
            hub_lsi_keywords = hub.get('keywords', hub.get('lsi_keywords', []))
            # Epic 19 Remediation (STORY-1.3): Use _map_intent instead of raw fallback
            hub_intent = self._map_intent(hub.get('intent', 'informational'))

            # Wave 1 Hub Protection: EXACT-MATCH dedup only for hubs
            # Hubs are immutable — fuzzy/semantic dedup would kill entire cluster trees
            # (e.g., "شیشه سکوریت" vs "شیشه دوجداره" share "شیشه" but are different products)
            normalized_key = self._normalize_keyword(hub_keyword)
            if normalized_key in seen_topics:
                dedup_removed += 1
                duplicates_merged += 1
                logger.info(f"[HUB-DEDUP] Exact duplicate hub skipped: '{hub_keyword}'")
                continue
            seen_topics.add(normalized_key)

            # Generate symbolic temp_id for hub
            temp_id = self._generate_temp_id('hub', cluster_name)
            # Epic 19 Remediation (STORY-1.4): Register hub for gap matching
            hub_clusters[cluster_name] = temp_id

            assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
            schedule_index += 1

            # Epic 19 Remediation (STORY-1.2): Honor suggested_title from enrichment
            suggested_title = hub.get('suggested_title', '')
            if suggested_title and suggested_title.strip():
                blog_title = suggested_title.strip()
                titles_from_suggestion += 1
            else:
                blog_title = generate_blog_title(hub_keyword, hub_intent, language)
                titles_from_template += 1

            row = CCSCRow(
                keyword_id='',  # Will be assigned during finalize
                primary_keyword=hub_keyword,  # SHORT SEO keyword (2-5 words)
                blog_title=blog_title,
                lsi_keywords=', '.join(hub_lsi_keywords[:5]) if hub_lsi_keywords else '',
                topic_cluster=cluster_name,  # SHORT cluster name (1-3 words)
                content_type=ContentType.HUB.value,
                pillar_page_id='',  # Hubs don't have a parent
                search_intent=hub_intent,
                target_wordcount=get_target_wordcount(ContentType.HUB.value, hub_intent),
                style=style,
                customer_offer=customer_offer,
                language=language,
                priority=Priority.P1.value,  # Hubs are always P1
                status=Status.PENDING.value,
                assigned_date=assigned,
                completed_date='',
                post_url='',
                notes=f"[HUB] Pillar page for {cluster_name} cluster",
                temp_id=temp_id,
                parent_ref='',
            )
            rows.append(row)

            logger.debug(f"[Preview] Created Hub: {hub_keyword} in cluster '{cluster_name}' (temp_id={temp_id})")

        # ═══════════════════════════════════════════════════════════════
        # PHASE 2: Process Spoke articles (linked via parent_ref)
        # ═══════════════════════════════════════════════════════════════
        for hub in hubs:
            # Use cluster_name (SHORT, 1-3 words) for linking, not hub_keyword
            cluster_name = hub.get('topic_cluster', hub.get('title', hub.get('hub_topic', 'Untitled Cluster')))
            hub_temp_id = self._generate_temp_id('hub', cluster_name)
            spokes = hub.get('spokes', [])
            hub_keyword = hub.get('hub_keyword', '')

            # Pre-collect all spoke texts for sibling LSI keywords
            all_spoke_texts = []
            for s in spokes:
                if isinstance(s, str):
                    all_spoke_texts.append(s)
                else:
                    all_spoke_texts.append(s.get('title', s.get('keyword', str(s))))

            for spoke in spokes:
                # Handle spoke as string or dict (enriched spokes are dicts)
                if isinstance(spoke, str):
                    spoke_text = spoke
                    # Epic 19 Remediation (STORY-1.3): Use _map_intent
                    spoke_intent = self._map_intent('informational')
                    spoke_suggested_title = ''
                else:
                    spoke_text = spoke.get('title', spoke.get('keyword', str(spoke)))
                    # Epic 19 Remediation (STORY-1.3): Read intent from enriched spoke data
                    spoke_intent = self._map_intent(spoke.get('intent', 'informational'))
                    spoke_suggested_title = spoke.get('suggested_title', '')

                # Wave 1 Vertical Protection: Spoke never deduped against its own hub
                # A spoke is SUPPOSED to share root words with its hub (e.g., "قیمت پنجره" under hub "پنجره")
                normalized_key = self._normalize_keyword(spoke_text)
                if self._is_near_duplicate(spoke_text, seen_topics, exclude_from_dedup=hub_keyword):
                    dedup_removed += 1
                    duplicates_merged += 1
                    continue
                seen_topics.add(normalized_key)

                temp_id = self._generate_temp_id('spoke', spoke_text)

                assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
                schedule_index += 1

                # Epic 19 Remediation (STORY-1.2): Honor suggested_title
                if spoke_suggested_title and spoke_suggested_title.strip():
                    blog_title = spoke_suggested_title.strip()
                    titles_from_suggestion += 1
                else:
                    blog_title = generate_blog_title(spoke_text, spoke_intent, language)
                    titles_from_template += 1

                # Build LSI from hub keyword + sibling spokes (excluding self)
                sibling_keywords = [s for s in all_spoke_texts if s != spoke_text]
                if hub_keyword and hub_keyword != spoke_text:
                    sibling_keywords = [hub_keyword] + sibling_keywords
                spoke_lsi = ', '.join(sibling_keywords[:5])

                row = CCSCRow(
                    keyword_id='',
                    primary_keyword=spoke_text,
                    blog_title=blog_title,
                    lsi_keywords=spoke_lsi,
                    topic_cluster=cluster_name,  # Links to parent hub's SHORT cluster name
                    content_type=ContentType.SPOKE.value,
                    pillar_page_id='',  # Will be resolved during finalize
                    search_intent=spoke_intent,
                    target_wordcount=get_target_wordcount(ContentType.SPOKE.value, spoke_intent),
                    style=style,
                    customer_offer=customer_offer,
                    language=language,
                    priority=Priority.P2.value,  # Spokes are P2
                    status=Status.PENDING.value,
                    assigned_date=assigned,
                    completed_date='',
                    post_url='',
                    notes=f"[SPOKE] Part of {cluster_name} cluster",
                    temp_id=temp_id,
                    parent_ref=hub_temp_id,  # Symbolic link to parent
                )
                rows.append(row)

        # ═══════════════════════════════════════════════════════════════
        # PHASE 3: Process Gap opportunities (Cluster-Assigned or Standalone)
        # Epic 19 Remediation (STORY-1.4): Match gaps to existing clusters
        # ═══════════════════════════════════════════════════════════════
        for gap in gaps:
            keyword = gap.get('keyword', gap.get('topic', ''))
            if not keyword:
                continue

            # Epic 19 Remediation (STORY-1.5): Fuzzy deduplication
            normalized_key = self._normalize_keyword(keyword)
            if self._is_near_duplicate(keyword, seen_topics):
                dedup_removed += 1
                duplicates_merged += 1
                continue
            seen_topics.add(normalized_key)

            score = gap.get('opportunity_score', 50)
            gap_type = gap.get('gap_type', 'content_gap')
            # Epic 19 Remediation (STORY-1.3): Use _map_intent for gap keywords
            gap_intent = self._map_intent(gap.get('intent', 'informational'))

            temp_id = self._generate_temp_id('gap', keyword)

            assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
            schedule_index += 1

            # Epic 19 Remediation (STORY-1.4): Try to assign gap to closest hub cluster
            # Standalone Reduction: Pass hubs for widened matching surface
            cluster_match = self._find_best_cluster(keyword, hub_clusters, hubs)
            if cluster_match:
                # Gap matched a hub cluster → create as SPOKE
                matched_cluster_name, matched_hub_temp_id = cluster_match
                content_type = ContentType.SPOKE.value
                topic_cluster = matched_cluster_name
                parent_ref = matched_hub_temp_id
                notes_text = f"[GAP→SPOKE] {gap_type} | Score: {score} | Matched to '{matched_cluster_name}'"
                gaps_clustered += 1
            else:
                # No match → remains Standalone
                content_type = ContentType.STANDALONE.value
                topic_cluster = f"Gap: {gap_type}"
                parent_ref = ''
                notes_text = f"[GAP] {gap_type} | Score: {score}"
                gaps_standalone += 1

            # Epic 19 Remediation (STORY-1.2): Honor suggested_title from gap data
            gap_suggested_title = gap.get('suggested_title', '')
            if gap_suggested_title and gap_suggested_title.strip():
                blog_title = gap_suggested_title.strip()
                titles_from_suggestion += 1
            else:
                blog_title = generate_blog_title(keyword, gap_intent, language)
                titles_from_template += 1

            row = CCSCRow(
                keyword_id='',
                primary_keyword=keyword,
                blog_title=blog_title,
                lsi_keywords='',
                topic_cluster=topic_cluster,
                content_type=content_type,
                pillar_page_id='',
                search_intent=gap_intent,
                target_wordcount=get_target_wordcount(content_type, gap_intent),
                style=style,
                customer_offer=customer_offer,
                language=language,
                priority=self._score_to_priority(score),
                status=Status.PENDING.value,
                assigned_date=assigned,
                completed_date='',
                post_url='',
                notes=notes_text,
                temp_id=temp_id,
                parent_ref=parent_ref,
            )
            rows.append(row)

        # ═══════════════════════════════════════════════════════════════
        # PHASE 3b: Process Discovery gaps (Google Suggest / PAA)
        # Real search queries found by enrichment, separate from SERP gaps
        # ═══════════════════════════════════════════════════════════════
        for gap in enriched_gaps:
            keyword = gap.get('keyword', gap.get('topic', ''))
            if not keyword:
                continue

            normalized_key = self._normalize_keyword(keyword)
            if self._is_near_duplicate(keyword, seen_topics):
                dedup_removed += 1
                duplicates_merged += 1
                continue
            seen_topics.add(normalized_key)

            score = gap.get('opportunity_score', 50)
            gap_type = gap.get('gap_type', 'content_gap')
            gap_intent = self._map_intent(gap.get('intent', 'informational'))
            source = gap.get('source', 'google_suggest')

            temp_id = self._generate_temp_id('discovery', keyword)

            assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
            schedule_index += 1

            cluster_match = self._find_best_cluster(keyword, hub_clusters, hubs)
            if cluster_match:
                matched_cluster_name, matched_hub_temp_id = cluster_match
                content_type = ContentType.SPOKE.value
                topic_cluster = matched_cluster_name
                parent_ref = matched_hub_temp_id
                notes_text = f"[DISCOVERY→SPOKE] {source} | Score: {score} | Matched to '{matched_cluster_name}'"
                discoveries_clustered += 1
            else:
                content_type = ContentType.STANDALONE.value
                topic_cluster = f"Discovery: {source}"
                parent_ref = ''
                notes_text = f"[DISCOVERY] {source} | Score: {score}"
                discoveries_standalone += 1

            gap_suggested_title = gap.get('suggested_title', '')
            if gap_suggested_title and gap_suggested_title.strip():
                blog_title = gap_suggested_title.strip()
                titles_from_suggestion += 1
            else:
                blog_title = generate_blog_title(keyword, gap_intent, language)
                titles_from_template += 1

            row = CCSCRow(
                keyword_id='',
                primary_keyword=keyword,
                blog_title=blog_title,
                lsi_keywords='',
                topic_cluster=topic_cluster,
                content_type=content_type,
                pillar_page_id='',
                search_intent=gap_intent,
                target_wordcount=get_target_wordcount(content_type, gap_intent),
                style=style,
                customer_offer=customer_offer,
                language=language,
                priority=self._score_to_priority(score),
                status=Status.PENDING.value,
                assigned_date=assigned,
                completed_date='',
                post_url='',
                notes=notes_text,
                temp_id=temp_id,
                parent_ref=parent_ref,
            )
            rows.append(row)

        # ═══════════════════════════════════════════════════════════════
        # PHASE 4: Process remaining keywords — TRY CLUSTER FIRST
        # Standalone Reduction: Attempt cluster assignment before Standalone
        # ═══════════════════════════════════════════════════════════════
        keywords_clustered = 0
        usps_filtered = 0
        for kw in keywords:
            kw_text = kw.get('keyword', kw.get('text', ''))
            if not kw_text:
                continue

            # Wave 1 USP Filter: Skip full sentences and bilingual format keywords
            # USPs like "تولید محصولات با بهترین کیفیت (Producing products...)" are NOT keywords
            kw_word_count = len(kw_text.split())
            has_parenthetical = '(' in kw_text and ')' in kw_text
            if kw_word_count > 6 or has_parenthetical:
                logger.info(f"[USP-FILTER] Skipping USP-length keyword: '{kw_text}' ({kw_word_count} words)")
                usps_filtered += 1
                continue

            # Wave 1 Bilingual Strip: "درب اتوماتیک / Automatic door" → "درب اتوماتیک"
            if ' / ' in kw_text:
                original = kw_text
                kw_text = kw_text.split(' / ')[0].strip()
                logger.info(f"[BILINGUAL-STRIP] Cleaned: '{original}' → '{kw_text}'")

            # Epic 19 Remediation (STORY-1.5): Fuzzy deduplication
            normalized_key = self._normalize_keyword(kw_text)
            if self._is_near_duplicate(kw_text, seen_topics):
                dedup_removed += 1
                duplicates_merged += 1
                continue
            seen_topics.add(normalized_key)

            # Wave 1 v2 - Item 4a: USP Fuzzy Filter (Enhanced)
            # Match Phase 4 keywords against brand USPs with SequenceMatcher > 0.8
            # Catches short USPs that word-count filter misses
            if brand_usps:
                is_usp_match = False
                for usp in brand_usps:
                    if not usp:
                        continue
                    similarity = SequenceMatcher(None, kw_text.lower(), usp.lower()).ratio()
                    if similarity >= 0.8:
                        logger.info(f"[USP-FUZZY-FILTER] Skipping USP match (similarity={similarity:.2f}): '{kw_text}' ≈ '{usp}'")
                        usps_filtered += 1
                        is_usp_match = True
                        break
                if is_usp_match:
                    continue

            # Epic 19 Remediation (STORY-1.3): Use _map_intent
            kw_intent = self._map_intent(kw.get('intent', 'informational'))

            temp_id = self._generate_temp_id('kw', kw_text)

            assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
            schedule_index += 1

            # Standalone Reduction: Try to assign to existing cluster before Standalone
            cluster_match = self._find_best_cluster(kw_text, hub_clusters, hubs)
            if cluster_match:
                matched_cluster_name, matched_hub_temp_id = cluster_match
                content_type = ContentType.SPOKE.value
                topic_cluster = matched_cluster_name
                parent_ref = matched_hub_temp_id
                notes_text = f"[KW→SPOKE] Matched to '{matched_cluster_name}'"
                keywords_clustered += 1
            else:
                content_type = ContentType.STANDALONE.value
                topic_cluster = 'Standalone Keywords'
                parent_ref = ''
                notes_text = f"[KEYWORD] Volume: {kw.get('volume', 'N/A')}"

            # Wave 1 v2 - Item 4b: Commercial Intent Signals
            # Detect commercial keywords (خرید/قیمت/فروش/سفارش)
            # Force commercial intent + 1500 word count
            commercial_terms = ['خرید', 'قیمت', 'فروش', 'سفارش', 'price', 'buy', 'order', 'purchase']
            has_commercial_intent = any(term in kw_text.lower() for term in commercial_terms)

            if has_commercial_intent and kw_intent != SearchIntent.COMMERCIAL.value:
                logger.info(f"[COMMERCIAL-SIGNAL] Forcing commercial intent for: '{kw_text}'")
                kw_intent = SearchIntent.COMMERCIAL.value

            row = CCSCRow(
                keyword_id='',
                primary_keyword=kw_text,
                blog_title=generate_blog_title(kw_text, kw_intent, language),
                lsi_keywords=kw.get('related', ''),
                topic_cluster=topic_cluster,
                content_type=content_type,
                pillar_page_id='',
                search_intent=kw_intent,
                target_wordcount=get_target_wordcount(content_type, kw_intent),
                style=style,
                customer_offer=customer_offer,
                language=language,
                priority=self.PRIORITY_MAP.get(kw.get('difficulty', 'medium'), Priority.P2.value),
                status=Status.PENDING.value,
                assigned_date=assigned,
                completed_date='',
                post_url='',
                notes=notes_text,
                temp_id=temp_id,
                parent_ref=parent_ref,
            )

            # Wave 1 v2 - Item 4b: Override wordcount for commercial keywords
            if has_commercial_intent:
                row.target_wordcount = 1500
                logger.info(f"[COMMERCIAL-SIGNAL] Set wordcount=1500 for: '{kw_text}'")

            rows.append(row)

        # ═══════════════════════════════════════════════════════════════
        # PHASE 5: Process Custom Topics (User-Added)
        # ═══════════════════════════════════════════════════════════════
        for ct in custom_topics:
            topic_text = ct.get('topic', '')
            if not topic_text:
                continue

            # Epic 19 Remediation (STORY-1.5): Fuzzy deduplication
            normalized_key = self._normalize_keyword(topic_text)
            if self._is_near_duplicate(topic_text, seen_topics):
                dedup_removed += 1
                duplicates_merged += 1
                continue
            seen_topics.add(normalized_key)

            # Epic 19 Remediation (STORY-1.3): Use _map_intent
            ct_intent = self._map_intent(ct.get('intent', 'informational'))

            temp_id = self._generate_temp_id('custom', topic_text)

            assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
            schedule_index += 1

            row = CCSCRow(
                keyword_id='',
                primary_keyword=topic_text,
                blog_title=generate_blog_title(topic_text, ct_intent, language),
                lsi_keywords='',
                topic_cluster='Custom Topics',
                content_type=ContentType.STANDALONE.value,
                pillar_page_id='',
                search_intent=ct_intent,
                target_wordcount=ct.get('wordCount', get_target_wordcount(ContentType.STANDALONE.value, ct_intent)),
                style=style,
                customer_offer=customer_offer,
                language=language,
                priority=ct.get('priority', Priority.P2.value),
                status=Status.PENDING.value,
                assigned_date=assigned,
                completed_date='',
                post_url='',
                notes=f"[CUSTOM] User-added topic",
                temp_id=temp_id,
                parent_ref='',
            )
            rows.append(row)

        # Calculate stats
        hub_count = len([r for r in rows if r.content_type == ContentType.HUB.value])
        spoke_count = len([r for r in rows if r.content_type == ContentType.SPOKE.value])
        standalone_count = len([r for r in rows if r.content_type == ContentType.STANDALONE.value])
        total_count = len(rows)
        standalone_pct = round(standalone_count / max(total_count, 1) * 100, 1)

        stats = {
            'hubs': hub_count,
            'spokes': spoke_count,
            'standalones': standalone_count,
            'total': total_count,
            # Standalone Reduction: Quality gate metrics
            'standalone_percentage': standalone_pct,
            'keywords_clustered': keywords_clustered,
            # Epic 19 Remediation: Quality metrics
            'titles_from_suggestion': titles_from_suggestion,
            'titles_from_template': titles_from_template,
            'gaps_clustered': gaps_clustered,
            'gaps_standalone': gaps_standalone,
            'discoveries_clustered': discoveries_clustered,
            'discoveries_standalone': discoveries_standalone,
            'duplicates_merged': duplicates_merged,
            'usps_filtered': usps_filtered,
            'dedup_threshold': self._active_dedup_threshold,
        }

        # Standalone Reduction: Quality gate warning
        if standalone_pct > 15:
            logger.warning(
                f"[QUALITY-GATE] High standalone ratio: {standalone_pct}% "
                f"({standalone_count}/{total_count}). Target: <15%"
            )

        # Epic 19 Remediation: Compute intent distribution
        intent_distribution = {}
        for row in rows:
            intent = row.search_intent
            intent_distribution[intent] = intent_distribution.get(intent, 0) + 1
        stats['intent_distribution'] = intent_distribution

        # Epic 19 Remediation: Compute spoke-to-hub ratio per cluster
        cluster_spoke_counts = {}
        for row in rows:
            if row.content_type == ContentType.SPOKE.value and row.topic_cluster:
                cluster_spoke_counts[row.topic_cluster] = cluster_spoke_counts.get(row.topic_cluster, 0) + 1
        stats['spoke_counts_per_cluster'] = cluster_spoke_counts

        # Epic 19 Phase 3: Cross-cluster linking hints
        self._add_linking_hints(rows)

        logger.success(
            f"[ContentStrategyGenerator] Generated CCSC v2.2.0 preview: "
            f"{hub_count} hubs, {spoke_count} spokes, "
            f"{standalone_count} standalones ({standalone_pct}%) | "
            f"{dedup_removed} duplicates removed, {usps_filtered} USPs filtered | "
            f"Titles: {titles_from_suggestion} enriched, {titles_from_template} template | "
            f"Gaps: {gaps_clustered} clustered, {gaps_standalone} standalone | "
            f"Discoveries: {discoveries_clustered} clustered, {discoveries_standalone} standalone | "
            f"KW→Spoke: {keywords_clustered} | Intent: {intent_distribution}"
        )

        return {
            'rows': rows,
            'stats': stats,
            'dedup_removed': dedup_removed,
        }

    # ═══════════════════════════════════════════════════════════════════════════
    # PHASE 2: FINALIZE WITH RESOLUTION (Physical Row Numbers)
    # ═══════════════════════════════════════════════════════════════════════════

    def finalize_with_resolution(
        self,
        filtered_rows: List[CCSCRow]
    ) -> Dict[str, Any]:
        """
        Finalize rows with Hub-First Sorting and Orphan Healing (Phase 2).

        This method:
        1. Sorts rows: Hubs first, then Spokes, then Standalones
        2. Assigns physical keyword_id (KW-001, KW-002, ...)
        3. Resolves parent_ref to physical pillar_page_id (row numbers)
        4. Heals orphans: Converts Spokes with deleted Hubs to Standalone

        Args:
            filtered_rows: List of CCSCRow objects (user-selected from preview)

        Returns:
            Dict with:
                - rows: List[CCSCRow] ready for sheet writing
                - stats: {rows_written, orphans_healed}

        Example:
            >>> result = generator.finalize_with_resolution(user_selected_rows)
            >>> result['stats']['orphans_healed']
            2
        """
        if not filtered_rows:
            return {
                'rows': [],
                'stats': {'rows_written': 0, 'orphans_healed': 0}
            }

        # Step 1: Sort - Hubs first, then Spokes, then Standalones
        hubs = [r for r in filtered_rows if r.content_type == ContentType.HUB.value]
        spokes = [r for r in filtered_rows if r.content_type == ContentType.SPOKE.value]
        standalones = [r for r in filtered_rows if r.content_type == ContentType.STANDALONE.value]

        sorted_rows = hubs + spokes + standalones

        logger.info(
            f"[Finalize] Sorting: {len(hubs)} hubs → {len(spokes)} spokes → "
            f"{len(standalones)} standalones"
        )

        # Step 2: Build hub_lookup {topic_cluster: physical_row_number}
        hub_lookup: Dict[str, int] = {}
        for i, row in enumerate(sorted_rows):
            if row.content_type == ContentType.HUB.value:
                # Row 1 = header, so first data row is 2
                hub_lookup[row.topic_cluster] = i + 2

        logger.debug(f"[Finalize] Hub lookup: {hub_lookup}")

        # Step 3: Resolve symbolic refs and heal orphans
        orphans_healed = 0
        finalized_rows: List[CCSCRow] = []

        for i, row in enumerate(sorted_rows):
            # Assign keyword_id (KW-001, KW-002, ...)
            row.keyword_id = f"KW-{str(i + 1).zfill(3)}"

            if row.content_type == ContentType.SPOKE.value:
                # Try to resolve parent
                if row.topic_cluster in hub_lookup:
                    row.pillar_page_id = str(hub_lookup[row.topic_cluster])
                else:
                    # Orphan Healing: Hub was deleted, convert to Standalone
                    row.content_type = ContentType.STANDALONE.value
                    row.pillar_page_id = ''
                    row.notes = f"[ORPHAN → Standalone] {row.notes}"
                    orphans_healed += 1
                    logger.warning(
                        f"[Finalize] Orphan healed: {row.primary_keyword} → Standalone"
                    )

            # Clear symbolic fields (not written to sheet)
            row.temp_id = ''
            row.parent_ref = ''

            finalized_rows.append(row)

        stats = {
            'rows_written': len(finalized_rows),
            'orphans_healed': orphans_healed,
        }

        logger.success(
            f"[ContentStrategyGenerator] Finalized {stats['rows_written']} rows, "
            f"{stats['orphans_healed']} orphans healed"
        )

        return {
            'rows': finalized_rows,
            'stats': stats,
        }

    # ═══════════════════════════════════════════════════════════════════════════
    # HELPER METHODS
    # ═══════════════════════════════════════════════════════════════════════════

    def _generate_temp_id(self, prefix: str, text: str) -> str:
        """
        Generate a unique symbolic temp_id for preview phase.

        Format: {prefix}_{hash[:8]}

        Args:
            prefix: Type prefix (hub, spoke, gap, kw, custom)
            text: Source text for hashing

        Returns:
            Symbolic ID like "hub_a1b2c3d4"
        """
        hash_input = f"{prefix}:{text.lower().strip()}"
        hash_value = hashlib.md5(hash_input.encode()).hexdigest()[:8]
        return f"{prefix}_{hash_value}"

    # ═══════════════════════════════════════════════════════════════════════════
    # EPIC 19 REMEDIATION: Intent Mapping, Fuzzy Dedup, Gap Clustering
    # ═══════════════════════════════════════════════════════════════════════════

    def _map_intent(self, intent_str: str) -> str:
        """
        Map intent string to valid SearchIntent enum value.
        Case-insensitive lookup with fallback to INFORMATIONAL.

        Args:
            intent_str: Raw intent string (e.g., "commercial", "TRANSACTIONAL")

        Returns:
            Valid SearchIntent value string
        """
        if not intent_str or not isinstance(intent_str, str):
            return SearchIntent.INFORMATIONAL.value
        normalized = intent_str.lower().strip()
        result = self.VALID_INTENTS.get(normalized, SearchIntent.INFORMATIONAL.value)
        if normalized not in self.VALID_INTENTS and normalized != 'informational':
            logger.warning(f"[Intent] Unknown intent '{intent_str}' → defaulting to informational")
        return result

    @staticmethod
    def _normalize_keyword(keyword: str) -> str:
        """
        Normalize keyword for fuzzy comparison.
        Lowercase, strip, collapse spaces, basic singular/plural.
        """
        if not keyword:
            return ''
        # Lowercase, strip, collapse multiple spaces
        normalized = ' '.join(keyword.lower().strip().split())
        return normalized

    def _is_near_duplicate(self, keyword: str, seen_keywords: set, exclude_from_dedup: str = None) -> bool:
        """
        Check if keyword is a near-duplicate of any seen keyword.

        Track A: Uses semantic embeddings (primary) + Jaccard fallback.
        Catches word order variants and synonyms that Jaccard misses.

        Wave 1 Enhancements:
        - Uses language-specific threshold (self._active_dedup_threshold)
        - Supports exclude_from_dedup for vertical protection (spoke vs own hub)

        Args:
            keyword: The keyword to check
            seen_keywords: Set of normalized keywords already processed
            exclude_from_dedup: Keyword to exclude from comparison (e.g., hub keyword
                               when checking its own spoke — vertical protection)

        Returns True if similarity >= threshold with any existing keyword.
        """
        normalized = self._normalize_keyword(keyword)
        if not normalized:
            return False

        # Exact match first (fast path)
        if normalized in seen_keywords:
            return True

        # Build comparison set (exclude hub keyword for vertical protection)
        compare_set = seen_keywords
        if exclude_from_dedup:
            excluded_norm = self._normalize_keyword(exclude_from_dedup)
            compare_set = seen_keywords - {excluded_norm}

        # Use language-specific threshold (set in generate_preview)
        active_threshold = getattr(self, '_active_dedup_threshold', self.SEMANTIC_DEDUP_THRESHOLD)

        # Track A: Semantic primary (if embeddings available)
        embedding_mgr = EmbeddingManager.get_instance()
        if embedding_mgr.is_available():
            for existing in compare_set:
                similarity = embedding_mgr.compute_similarity(normalized, existing)
                if similarity is not None and similarity >= active_threshold:
                    logger.info(
                        f"[SEMANTIC-DEDUP] Near-duplicate: '{keyword}' ≈ '{existing}' "
                        f"(semantic={similarity:.2f}, threshold={active_threshold})"
                    )
                    return True

        # Jaccard fallback (if embeddings unavailable or no semantic match)
        new_tokens = set(normalized.split())
        for existing in compare_set:
            existing_tokens = set(existing.split())
            intersection = len(new_tokens & existing_tokens)
            union = len(new_tokens | existing_tokens)
            if union > 0 and (intersection / union) >= self.DEDUP_SIMILARITY_THRESHOLD:
                logger.info(f"[Dedup] Near-duplicate: '{keyword}' ≈ '{existing}' (Jaccard={intersection/union:.2f})")
                return True
        return False

    def _find_best_cluster(
        self,
        keyword: str,
        hub_clusters: Dict[str, str],
        hub_data: List[Dict] = None,
    ) -> Optional[Tuple[str, str]]:
        """
        Match a keyword to the closest existing hub cluster.

        Track A: Uses semantic embeddings (primary) + Jaccard fallback.
        Matches against hub_keyword + spoke keywords for wider matching surface.

        Args:
            keyword: The keyword to match (gap or standalone)
            hub_clusters: Dict mapping cluster_name -> hub_temp_id
            hub_data: Raw hub dicts with hub_keyword/spokes for widened matching

        Returns:
            Tuple of (cluster_name, hub_temp_id) if matched, else None
        """
        if not keyword or not hub_clusters:
            return None

        # Track A: Semantic matching primary (if embeddings available)
        embedding_mgr = EmbeddingManager.get_instance()
        if embedding_mgr.is_available():
            best_match = None
            best_score = 0.0

            for cluster_name, hub_temp_id in hub_clusters.items():
                # Build cluster text: hub_keyword + spoke keywords
                cluster_text = cluster_name
                if hub_data:
                    for h in hub_data:
                        if h.get('topic_cluster', h.get('title', '')) == cluster_name:
                            cluster_text += " " + h.get('hub_keyword', '')
                            for s in h.get('spokes', []):
                                st = s if isinstance(s, str) else s.get('title', s.get('keyword', ''))
                                cluster_text += " " + st

                similarity = embedding_mgr.compute_similarity(keyword, cluster_text)
                if similarity is not None and similarity > best_score:
                    best_score = similarity
                    best_match = (cluster_name, hub_temp_id)

            if best_match and best_score >= self.SEMANTIC_CLUSTER_THRESHOLD:
                logger.info(
                    f"[SEMANTIC-CLUSTER] '{keyword}' → cluster '{best_match[0]}' "
                    f"(semantic={best_score:.2f})"
                )
                return best_match

        # Jaccard fallback (if embeddings unavailable or no semantic match)
        # Filter stop words from keyword for better Jaccard
        kw_words = set(keyword.lower().split()) - self.STOP_WORDS
        if not kw_words:
            kw_words = set(keyword.lower().split())  # fallback: no filtering

        # Pre-build enriched word sets per cluster from hub_data
        hub_lookup: Dict[str, set] = {}
        if hub_data:
            for h in hub_data:
                cname = h.get('topic_cluster', h.get('title', h.get('hub_topic', '')))
                words = set(cname.lower().split()) - self.STOP_WORDS
                words |= set(h.get('hub_keyword', '').lower().split()) - self.STOP_WORDS
                for s in h.get('spokes', []):
                    st = s if isinstance(s, str) else s.get('title', s.get('keyword', ''))
                    words |= set(st.lower().split()) - self.STOP_WORDS
                words.discard('')  # remove empty strings
                hub_lookup[cname] = words

        best_match = None
        best_score = 0.0

        for cluster_name, hub_temp_id in hub_clusters.items():
            # Use enriched word set if available, else cluster_name only
            cluster_words = hub_lookup.get(cluster_name)
            if not cluster_words:
                cluster_words = set(cluster_name.lower().split()) - self.STOP_WORDS
                if not cluster_words:
                    cluster_words = set(cluster_name.lower().split())

            intersection = len(kw_words & cluster_words)
            union = len(kw_words | cluster_words)
            score = intersection / union if union > 0 else 0.0

            if score > best_score:
                best_score = score
                best_match = (cluster_name, hub_temp_id)

        if best_match and best_score >= self.GAP_CLUSTER_THRESHOLD:
            logger.info(f"[Cluster-Match] '{keyword}' → cluster '{best_match[0]}' (Jaccard={best_score:.2f})")
            return best_match
        return None

    def _add_linking_hints(self, rows: List[CCSCRow]) -> None:
        """
        Phase 3: Add cross-cluster linking hints to hub row notes.
        For each hub, compute word overlap with other clusters and suggest
        related clusters for internal linking (80% in-cluster, 20% cross-cluster).
        """
        # Collect cluster names and their keyword sets
        cluster_keywords: Dict[str, set] = {}
        hub_rows: Dict[str, CCSCRow] = {}
        for row in rows:
            cluster = row.topic_cluster
            if not cluster:
                continue
            if cluster not in cluster_keywords:
                cluster_keywords[cluster] = set()
            cluster_keywords[cluster].update(row.primary_keyword.lower().split())
            if row.content_type == ContentType.HUB.value:
                hub_rows[cluster] = row

        cluster_names = list(cluster_keywords.keys())
        if len(cluster_names) < 2:
            return

        for cluster_name, hub_row in hub_rows.items():
            words = cluster_keywords.get(cluster_name, set())
            if not words:
                continue

            # Compute overlap with other clusters
            overlaps = []
            for other_name in cluster_names:
                if other_name == cluster_name:
                    continue
                other_words = cluster_keywords.get(other_name, set())
                intersection = len(words & other_words)
                if intersection > 0:
                    union = len(words | other_words)
                    score = intersection / union if union > 0 else 0
                    overlaps.append((other_name, score))

            # Sort by overlap score descending, take top 2
            overlaps.sort(key=lambda x: x[1], reverse=True)
            related = [name for name, _ in overlaps[:2]]

            if related:
                hint = f" | [LINK-HINT] 80% in-cluster, suggest: [{', '.join(related)}]"
                hub_row.notes = hub_row.notes + hint

    def deduplicate_rows(self, rows: List[CCSCRow]) -> Tuple[List[CCSCRow], int]:
        """
        Remove duplicate rows based on primary_keyword.

        Args:
            rows: List of CCSCRow objects

        Returns:
            Tuple of (deduplicated_rows, removed_count)
        """
        seen = set()
        unique_rows = []
        removed = 0

        for row in rows:
            key = row.primary_keyword.lower().strip()
            if key not in seen:
                seen.add(key)
                unique_rows.append(row)
            else:
                removed += 1

        return unique_rows, removed

    # ═══════════════════════════════════════════════════════════════════════════
    # LEGACY METHOD (Deprecated - Use generate_preview + finalize_with_resolution)
    # ═══════════════════════════════════════════════════════════════════════════

    def generate(
        self,
        keywords: List[Dict] = None,
        hubs: List[Dict] = None,
        gaps: List[Dict] = None,
        enriched_gaps: List[Dict] = None,
        publishing_schedule: Dict = None,
        language: str = 'en',
        custom_topics: List[Dict] = None
    ) -> List[ContentStrategyRow]:
        """
        Generate CCSC-compliant content strategy rows.

        This is the main entry point for Leg 1. It takes raw session data
        and transforms it into structured rows ready for sheet writing.

        Args:
            keywords: List of keyword objects from KeywordGenerator
                      Each has: keyword, intent, difficulty, priority, volume
            hubs: Hub/spoke structure from analysis
                  Each has: title, keywords[], spokes[]
            gaps: Gap analysis opportunities
                  Each has: keyword, gap_type, opportunity_score, reason
            publishing_schedule: Schedule configuration
                  {frequency, preferred_days, custom_per_week}
            language: Target language code (en, fa, ar, ku)
            custom_topics: User-added standalone topics (Epic 19)
                  Each has: topic, priority, wordCount, intent

        Returns:
            List of ContentStrategyRow objects ready for sheet writing

        Example:
            >>> generator = ContentStrategyGenerator()
            >>> rows = generator.generate(
            ...     keywords=[{'keyword': 'freight iraq', 'intent': 'commercial'}],
            ...     hubs=[{'title': 'Logistics Guide', 'spokes': ['customs', 'shipping']}],
            ...     gaps=[{'keyword': 'incoterms 2020', 'opportunity_score': 85}],
            ...     publishing_schedule={'frequency': 'weekly'},
            ...     language='fa',
            ...     custom_topics=[{'topic': 'Interview with CEO', 'priority': 'High'}]
            ... )
            >>> len(rows)
            6
        """
        keywords = keywords or []
        hubs = hubs or []
        gaps = gaps or []
        enriched_gaps = enriched_gaps or []
        publishing_schedule = publishing_schedule or {
            'frequency': 'weekly',
            'preferred_days': ['monday', 'wednesday', 'friday']
        }

        logger.info(
            f"[ContentStrategyGenerator] Generating strategy: "
            f"{len(keywords)} keywords, {len(hubs)} hubs, {len(gaps)} gaps, "
            f"{len(enriched_gaps)} discoveries"
        )

        rows: List[ContentStrategyRow] = []
        now = datetime.now()

        # Calculate total items for scheduling
        total_items = len(hubs)  # Count hubs
        for hub in hubs:
            total_items += len(hub.get('spokes', []))  # Count spokes
        total_items += len(gaps) + len(enriched_gaps)  # Count gaps + discoveries

        # Generate schedule dates
        schedule_dates = self._generate_schedule(total_items, publishing_schedule)
        schedule_index = 0

        # Track row numbers for Hub/Spoke linking
        hub_row_map: Dict[str, int] = {}
        current_row = 2  # Row 1 is header

        # ═══════════════════════════════════════════════════════════════
        # PHASE 1: Process Hub pages first (they get priority)
        # ═══════════════════════════════════════════════════════════════
        for hub in hubs:
            # Epic 19: Use proper field mapping
            hub_keyword = hub.get('hub_keyword', hub.get('title', hub.get('hub_topic', 'Untitled Hub')))
            cluster_name = hub.get('topic_cluster', hub.get('title', hub.get('hub_topic', 'Untitled Cluster')))
            hub_lsi = hub.get('keywords', [])

            # Create Hub row
            assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
            schedule_index += 1

            row = ContentStrategyRow(
                topic=hub_keyword,  # Use SHORT keyword, not title
                status='Pending',
                secondary_keywords=', '.join(hub_lsi[:5]) if hub_lsi else '',
                target_word_count=self.WORD_COUNT_MAP['hub'],
                priority='Critical',  # Hubs are always critical
                assigned_date=assigned,
                due_date=self._add_days(assigned, 7),
                notes=f"[HUB PAGE] Cluster: {cluster_name} | Intent: {hub.get('intent', 'informational')}",
                created_at=now.isoformat(),
                updated_at=now.isoformat()
            )
            rows.append(row)

            # Store hub row number for spoke linking (use cluster_name for lookup)
            hub_row_map[cluster_name] = current_row
            current_row += 1

            logger.debug(f"[ContentStrategyGenerator] Created Hub row: {hub_keyword} in cluster '{cluster_name}' (row {hub_row_map[cluster_name]})")

        # ═══════════════════════════════════════════════════════════════
        # PHASE 2: Process Spoke articles (linked to their hubs)
        # ═══════════════════════════════════════════════════════════════
        for hub in hubs:
            # Use cluster_name for linking (consistent with PHASE 1)
            cluster_name = hub.get('topic_cluster', hub.get('title', hub.get('hub_topic', 'Untitled Cluster')))
            hub_row = hub_row_map.get(cluster_name, 0)
            spokes = hub.get('spokes', [])

            for spoke in spokes:
                # Handle spoke as string or dict
                if isinstance(spoke, str):
                    spoke_text = spoke
                    spoke_intent = 'informational'
                else:
                    spoke_text = spoke.get('title', spoke.get('keyword', str(spoke)))
                    spoke_intent = spoke.get('intent', 'informational')

                assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
                schedule_index += 1

                row = ContentStrategyRow(
                    topic=spoke_text,
                    status='Pending',
                    secondary_keywords='',
                    target_word_count=self.WORD_COUNT_MAP['spoke'],
                    priority='High',
                    assigned_date=assigned,
                    due_date=self._add_days(assigned, 7),
                    notes=f"[SPOKE → Hub Row {hub_row}] Cluster: {cluster_name} | Intent: {spoke_intent}",
                    created_at=now.isoformat(),
                    updated_at=now.isoformat()
                )
                rows.append(row)
                current_row += 1

        # ═══════════════════════════════════════════════════════════════
        # PHASE 3: Process Gap opportunities
        # ═══════════════════════════════════════════════════════════════
        for gap in gaps:
            keyword = gap.get('keyword', gap.get('topic', ''))
            if not keyword:
                continue

            score = gap.get('opportunity_score', 50)
            gap_type = gap.get('gap_type', 'content_gap')
            reason = gap.get('reason', '')

            assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
            schedule_index += 1

            row = ContentStrategyRow(
                topic=keyword,
                status='Pending',
                secondary_keywords='',
                target_word_count=self.WORD_COUNT_MAP['gap'],
                priority=self._score_to_priority(score),
                assigned_date=assigned,
                due_date=self._add_days(assigned, 10),  # Gaps get longer deadline
                notes=f"[GAP] Type: {gap_type} | Score: {score} | {reason[:50]}",
                created_at=now.isoformat(),
                updated_at=now.isoformat()
            )
            rows.append(row)
            current_row += 1

        # ═══════════════════════════════════════════════════════════════
        # PHASE 3b: Process Discovery gaps (Google Suggest / PAA)
        # ═══════════════════════════════════════════════════════════════
        for gap in enriched_gaps:
            keyword = gap.get('keyword', gap.get('topic', ''))
            if not keyword:
                continue

            # Skip duplicates already processed
            if keyword.lower() in {row.topic.lower() for row in rows}:
                continue

            score = gap.get('opportunity_score', 50)
            gap_type = gap.get('gap_type', 'content_gap')
            source = gap.get('source', 'google_suggest')
            reason = gap.get('reason', '')

            assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
            schedule_index += 1

            row = ContentStrategyRow(
                topic=keyword,
                status='Pending',
                secondary_keywords='',
                target_word_count=self.WORD_COUNT_MAP['gap'],
                priority=self._score_to_priority(score),
                assigned_date=assigned,
                due_date=self._add_days(assigned, 10),
                notes=f"[DISCOVERY] {source} | Score: {score} | {reason[:50]}",
                created_at=now.isoformat(),
                updated_at=now.isoformat()
            )
            rows.append(row)
            current_row += 1

        # ═══════════════════════════════════════════════════════════════
        # PHASE 4: Process remaining standalone keywords (if any)
        # ═══════════════════════════════════════════════════════════════
        # Skip keywords that are already in hubs or spokes
        processed_topics = {row.topic.lower() for row in rows}

        for kw in keywords:
            kw_text = kw.get('keyword', kw.get('text', ''))
            if not kw_text or kw_text.lower() in processed_topics:
                continue

            assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
            schedule_index += 1

            row = ContentStrategyRow(
                topic=kw_text,
                status='Pending',
                secondary_keywords=kw.get('related', ''),
                target_word_count=self.WORD_COUNT_MAP['keyword'],
                priority=self.PRIORITY_MAP.get(kw.get('difficulty', 'medium'), 'Medium'),
                assigned_date=assigned,
                due_date=self._add_days(assigned, 7),
                notes=f"[KEYWORD] Intent: {kw.get('intent', 'informational')} | Volume: {kw.get('volume', 'N/A')}",
                created_at=now.isoformat(),
                updated_at=now.isoformat()
            )
            rows.append(row)

        # ═══════════════════════════════════════════════════════════════
        # PHASE 5: Process Custom Topics (User-Added via "Add Custom Topic")
        # These are standalone articles added by the user in the UI
        # ═══════════════════════════════════════════════════════════════
        custom_topics = custom_topics or []
        processed_topics = {row.topic.lower() for row in rows}  # Refresh after Phase 4

        for ct in custom_topics:
            topic_text = ct.get('topic', '')
            if not topic_text or topic_text.lower() in processed_topics:
                continue

            assigned = schedule_dates[schedule_index] if schedule_index < len(schedule_dates) else ''
            schedule_index += 1

            row = ContentStrategyRow(
                topic=topic_text,
                status='Pending',
                secondary_keywords='',
                target_word_count=ct.get('wordCount', 2000),
                priority=ct.get('priority', 'Medium'),
                assigned_date=assigned,
                due_date=self._add_days(assigned, 7),
                notes=f"[CUSTOM] User-added topic | Intent: {ct.get('intent', 'informational')}",
                created_at=now.isoformat(),
                updated_at=now.isoformat()
            )
            rows.append(row)
            processed_topics.add(topic_text.lower())

        logger.success(
            f"[ContentStrategyGenerator] Generated {len(rows)} rows: "
            f"{len([r for r in rows if '[HUB' in r.notes])} hubs, "
            f"{len([r for r in rows if '[SPOKE' in r.notes])} spokes, "
            f"{len([r for r in rows if '[GAP' in r.notes])} gaps, "
            f"{len([r for r in rows if '[DISCOVERY' in r.notes])} discoveries, "
            f"{len([r for r in rows if '[CUSTOM' in r.notes])} custom"
        )

        return rows

    def _generate_schedule(self, count: int, schedule: Dict) -> List[str]:
        """
        Generate publication dates based on publishing schedule.

        Args:
            count: Number of dates to generate
            schedule: {frequency, preferred_days, custom_per_week}

        Returns:
            List of date strings in YYYY-MM-DD format
        """
        if count <= 0:
            return []

        dates = []
        frequency = schedule.get('frequency', 'weekly')
        preferred_days = schedule.get('preferred_days', ['monday', 'wednesday', 'friday'])

        # Ensure preferred_days is a list
        if isinstance(preferred_days, str):
            preferred_days = [preferred_days]
        if not preferred_days:
            preferred_days = ['monday', 'wednesday', 'friday']

        # Map day names to weekday numbers (Monday=0, Sunday=6)
        day_map = {
            'monday': 0, 'tuesday': 1, 'wednesday': 2, 'thursday': 3,
            'friday': 4, 'saturday': 5, 'sunday': 6
        }

        preferred_weekdays = [
            day_map.get(d.lower(), 0)
            for d in preferred_days
            if d.lower() in day_map
        ]
        if not preferred_weekdays:
            preferred_weekdays = [0, 2, 4]  # Mon, Wed, Fri

        # Calculate posts per week based on frequency
        posts_per_week = {
            'daily': 7,
            '3x_weekly': 3,
            'weekly': 1,
            'biweekly': 0.5
        }.get(frequency, 1)

        if schedule.get('custom_per_week'):
            try:
                posts_per_week = float(schedule['custom_per_week'])
            except (ValueError, TypeError):
                pass

        # Generate dates starting from today
        current_date = datetime.now()
        week_offset = 0

        while len(dates) < count:
            week_start = current_date + timedelta(weeks=week_offset)

            for weekday in sorted(preferred_weekdays):
                if len(dates) >= count:
                    break

                # Calculate the next occurrence of this weekday
                days_ahead = weekday - week_start.weekday()
                if days_ahead <= 0 and week_offset == 0:
                    days_ahead += 7  # Skip past days in first week

                target_date = week_start + timedelta(days=days_ahead)

                # Only add if it's in the future
                if target_date > current_date:
                    dates.append(target_date.strftime('%Y-%m-%d'))

                    # If not enough posts per week, skip some
                    if posts_per_week < len(preferred_weekdays):
                        break

            week_offset += 1

            # Safety limit
            if week_offset > 52:
                break

        return dates[:count]

    def _score_to_priority(self, score: int) -> str:
        """
        Convert opportunity score (0-100) to CCSC Priority enum.

        Args:
            score: Numeric score from 0-100

        Returns:
            Priority string: P1, P2, or P3

        Note: Uses CCSC v2.2.0 Priority enum values instead of legacy Critical/High/Medium/Low
        """
        try:
            score = int(score)
        except (ValueError, TypeError):
            return Priority.P2.value

        if score >= 80:
            return Priority.P1.value  # High opportunity = P1
        if score >= 50:
            return Priority.P2.value
        return Priority.P3.value

    def _add_days(self, date_str: str, days: int) -> str:
        """
        Add days to a date string.

        Args:
            date_str: Date in YYYY-MM-DD format
            days: Number of days to add

        Returns:
            New date string or empty if input invalid
        """
        if not date_str:
            return ''
        try:
            date = datetime.strptime(date_str, '%Y-%m-%d')
            return (date + timedelta(days=days)).strftime('%Y-%m-%d')
        except (ValueError, TypeError):
            return ''


# ═══════════════════════════════════════════════════════════════════════════
# CONVENIENCE FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════

def generate_content_strategy(
    keywords: List[Dict] = None,
    hubs: List[Dict] = None,
    gaps: List[Dict] = None,
    enriched_gaps: List[Dict] = None,
    publishing_schedule: Dict = None,
    language: str = 'en',
    custom_topics: List[Dict] = None
) -> List[ContentStrategyRow]:
    """
    DEPRECATED: Use generate_preview_strategy + finalize_strategy instead.

    Legacy convenience function for backward compatibility.

    Args:
        keywords: Keyword objects from analysis
        hubs: Hub/spoke structure
        gaps: Gap opportunities
        enriched_gaps: Discovery opportunities (Google Suggest / PAA)
        publishing_schedule: Schedule config
        language: Target language
        custom_topics: User-added standalone topics (Epic 19)

    Returns:
        List of ContentStrategyRow objects (legacy 10-column format)
    """
    generator = ContentStrategyGenerator()
    return generator.generate(
        keywords=keywords,
        hubs=hubs,
        gaps=gaps,
        enriched_gaps=enriched_gaps,
        publishing_schedule=publishing_schedule,
        language=language,
        custom_topics=custom_topics
    )


def generate_preview_strategy(
    keywords: List[Dict] = None,
    hubs: List[Dict] = None,
    gaps: List[Dict] = None,
    enriched_gaps: List[Dict] = None,
    publishing_schedule: Dict = None,
    language: str = 'en',
    custom_topics: List[Dict] = None,
    style: str = '',
    customer_offer: str = ''
) -> Dict[str, Any]:
    """
    Generate CCSC v2.2.0 preview (Phase 1 - Symbolic Linking).

    This is the recommended entry point for new code.

    Args:
        keywords: Keyword objects from analysis
        hubs: Hub/spoke structure
        gaps: Gap opportunities
        enriched_gaps: Discovery opportunities (Google Suggest / PAA)
        publishing_schedule: Schedule config
        language: Target language
        custom_topics: User-added standalone topics
        style: Default writing style
        customer_offer: Default CTA

    Returns:
        Dict with rows (List[CCSCRow]), stats, dedup_removed
    """
    generator = ContentStrategyGenerator()
    return generator.generate_preview(
        keywords=keywords,
        hubs=hubs,
        gaps=gaps,
        enriched_gaps=enriched_gaps,
        publishing_schedule=publishing_schedule,
        language=language,
        custom_topics=custom_topics,
        style=style,
        customer_offer=customer_offer
    )


def finalize_strategy(filtered_rows: List[CCSCRow]) -> Dict[str, Any]:
    """
    Finalize CCSC v2.2.0 rows (Phase 2 - Resolution).

    Resolves symbolic IDs to physical row numbers and heals orphans.

    Args:
        filtered_rows: User-selected CCSCRow objects from preview

    Returns:
        Dict with rows (finalized), stats (rows_written, orphans_healed)
    """
    generator = ContentStrategyGenerator()
    return generator.finalize_with_resolution(filtered_rows)


# ═══════════════════════════════════════════════════════════════════════════
# EXPORTS
# ═══════════════════════════════════════════════════════════════════════════

__all__ = [
    # Classes
    'ContentStrategyGenerator',
    'ContentStrategyRow',  # Legacy
    'CCSCRow',  # CCSC v2.2.0

    # Convenience Functions
    'generate_content_strategy',  # Legacy
    'generate_preview_strategy',  # CCSC v2.2.0
    'finalize_strategy',  # CCSC v2.2.0

    # Re-export CCSC schema
    'CCSC_COLUMNS',
    'ContentType',
    'SearchIntent',
    'Priority',
    'Status',
    'get_target_wordcount',
    'generate_blog_title',
]
