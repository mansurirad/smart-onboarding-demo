"""
Epic 19 Phase 2: Cluster Optimizer (STORY-2.1 + STORY-2.2)

Optimizes hub/spoke keyword clusters using data-driven algorithms.
Designed as a post-processing step after KeywordGenerator and GapAnalyzer.

5-Phase Algorithm:
1. Gap Integration — assign gap opportunities as spokes to matching clusters
2. Cannibalization Detection — find near-duplicate keywords across clusters
3. Intent Diversification — ensure clusters aren't all informational
4. Rebalancing — merge thin clusters, flag fat ones
5. Quality Report — compute health scores and warnings

Feature-flagged: ENABLE_CLUSTER_OPTIMIZER (default false).
On failure: returns (original_plan, None) — never raises.

Usage:
    from src.services.onboarding.cluster_optimizer import optimize_clusters

    optimized_plan, quality_report = await optimize_clusters(
        keyword_plan=keyword_plan,
        gap_result=gap_result,
        brand_analysis=brand_dict,
        serp_competitors=serp_dict,
        crawl_data=crawl_dict,
        language="en"
    )
"""

import logging
from copy import deepcopy
from difflib import SequenceMatcher
from typing import Dict, List, Optional, Tuple, Any

# Track A: Semantic Embeddings
from src.utils.embedding_manager import EmbeddingManager

from .keyword_generator import KeywordPlan, KeywordCluster, Keyword, KeywordIntent, SpokeKeyword
from .gap_analyzer import GapAnalysisResult

logger = logging.getLogger(__name__)

# ═══════════════════════════════════════════════════════════════════════════
# Constants (per SPEC 1)
# ═══════════════════════════════════════════════════════════════════════════

MIN_SPOKES = 3           # Clusters with fewer spokes get "thin" warning
MAX_SPOKES = 10          # Clusters with more get "fat" warning
CANNIB_THRESHOLD = 0.8   # SequenceMatcher ratio for cannibalization
CANNIB_SEMANTIC_THRESHOLD = 0.70  # Track A: Semantic similarity for cannibalization (stricter than clustering)
JACCARD_PREFILTER = 0.3  # Fast pre-filter before expensive SequenceMatcher
MAX_KEYWORDS_PAIRWISE = 200  # Cap on keywords for O(n^2) pairwise comparison
GAP_MATCH_THRESHOLD = 0.3   # Jaccard threshold for gap-to-cluster matching


# ═══════════════════════════════════════════════════════════════════════════
# Main Entry Point
# ═══════════════════════════════════════════════════════════════════════════

async def optimize_clusters(
    keyword_plan: KeywordPlan,
    gap_result: Optional[GapAnalysisResult] = None,
    brand_analysis: Optional[Dict[str, Any]] = None,
    serp_competitors: Optional[Dict[str, Any]] = None,
    crawl_data: Optional[Dict[str, Any]] = None,
    language: str = "en",
) -> Tuple[KeywordPlan, Optional[Dict[str, Any]]]:
    """
    Optimize keyword clusters using data-driven algorithms.

    Returns (optimized_plan, quality_report_dict).
    On failure: returns (original_plan, None) — never raises.

    5-phase algorithm:
    1. Gap Integration
    2. Cannibalization Detection
    3. Intent Diversification
    4. Rebalancing
    5. Quality Report
    """
    try:
        # Work on a deep copy to preserve original
        plan = deepcopy(keyword_plan)

        logger.info(
            f"[ClusterOptimizer] Starting optimization: "
            f"{len(plan.clusters)} clusters, {len(plan.keywords)} keywords"
        )

        # Phase 1: Gap Integration
        gap_stats = _integrate_gaps(plan, gap_result)

        # Phase 2: Cannibalization Detection (STORY-2.2)
        cannib_warnings = detect_cannibalization_from_plan(plan)

        # Phase 3: Intent Diversification
        intent_adjustments = _diversify_intents(plan, serp_competitors)

        # Phase 4: Rebalancing
        rebalance_actions = _rebalance_clusters(plan)

        # Phase 5: Quality Report
        quality_report = _compute_quality_report(
            plan, cannib_warnings, gap_stats, intent_adjustments, rebalance_actions
        )

        logger.info(
            f"[ClusterOptimizer] Optimization complete: "
            f"health={quality_report['summary']['avg_health_score']:.2f}, "
            f"cannib_warnings={len(cannib_warnings)}, "
            f"gaps_integrated={gap_stats.get('integrated', 0)}"
        )

        return plan, quality_report

    except Exception as e:
        logger.error(f"[ClusterOptimizer] Optimization failed: {e}")
        import traceback
        logger.error(traceback.format_exc())
        return keyword_plan, None


# ═══════════════════════════════════════════════════════════════════════════
# Phase 1: Gap Integration
# ═══════════════════════════════════════════════════════════════════════════

def _integrate_gaps(
    plan: KeywordPlan,
    gap_result: Optional[GapAnalysisResult],
) -> Dict[str, int]:
    """Assign top gap opportunities as spokes to matching clusters."""
    stats = {"integrated": 0, "skipped": 0, "no_match": 0}

    if not gap_result or not gap_result.top_opportunities:
        return stats

    # Build set of existing keywords to avoid duplicates
    existing_keywords = set()
    for cluster in plan.clusters:
        existing_keywords.add(cluster.hub_keyword.lower().strip())
        for spoke in cluster.spoke_keywords:
            existing_keywords.add(spoke.lower().strip())

    for opportunity in gap_result.top_opportunities:
        kw = opportunity.keyword.lower().strip()

        # Skip if already in a cluster
        if kw in existing_keywords:
            stats["skipped"] += 1
            continue

        # Find best matching cluster via Jaccard word overlap
        best_cluster = None
        best_score = 0.0
        gap_words = set(kw.split())

        for cluster in plan.clusters:
            hub_words = set(cluster.hub_keyword.lower().split())
            topic_words = set(cluster.hub_topic.lower().split())
            cluster_words = hub_words | topic_words

            intersection = len(gap_words & cluster_words)
            union = len(gap_words | cluster_words)
            score = intersection / union if union > 0 else 0.0

            if score > best_score:
                best_score = score
                best_cluster = cluster

        if best_cluster and best_score >= GAP_MATCH_THRESHOLD:
            # Add as spoke keyword
            best_cluster.spoke_keywords.append(opportunity.keyword)
            best_cluster.spoke_keywords_enriched.append(SpokeKeyword(
                keyword=opportunity.keyword,
                suggested_title=None,
                lsi_keywords=[],
                intent=_gap_type_to_intent(opportunity.gap_type),
                word_count=1500,
            ))
            best_cluster.total_keywords += 1
            existing_keywords.add(kw)
            stats["integrated"] += 1
            logger.debug(
                f"[Gap→Cluster] '{opportunity.keyword}' → "
                f"'{best_cluster.hub_topic}' (score={best_score:.2f})"
            )
        else:
            stats["no_match"] += 1

    logger.info(
        f"[ClusterOptimizer] Gap integration: {stats['integrated']} integrated, "
        f"{stats['skipped']} skipped, {stats['no_match']} unmatched"
    )
    return stats


def _gap_type_to_intent(gap_type: str) -> str:
    """Map gap type to likely search intent."""
    mapping = {
        "content_gap": "informational",
        "position_gap": "commercial",
        "question_gap": "informational",
    }
    return mapping.get(gap_type, "informational")


# ═══════════════════════════════════════════════════════════════════════════
# Phase 2: Cannibalization Detection (STORY-2.2 — per SPEC 3)
# ═══════════════════════════════════════════════════════════════════════════

def detect_cannibalization(
    keywords_by_cluster: Dict[str, List[str]]
) -> List[Dict[str, Any]]:
    """
    Detect keyword cannibalization across clusters.

    Two-phase approach (per SPEC 3):
    1. Pre-filter: Jaccard word overlap >= 0.3 (fast, O(n^2))
    2. Deep check: SequenceMatcher ratio >= 0.8 (accurate)

    Args:
        keywords_by_cluster: Dict mapping cluster_name -> list of keywords

    Returns:
        List of cannibalization warnings with similarity scores
    """
    warnings = []

    # Collect all (keyword, cluster) pairs
    all_pairs: List[Tuple[str, str]] = []
    for cluster_name, keywords in keywords_by_cluster.items():
        for kw in keywords:
            all_pairs.append((kw, cluster_name))

    # Cap pairwise comparisons for performance
    if len(all_pairs) > MAX_KEYWORDS_PAIRWISE:
        logger.warning(
            f"[Cannibalization] {len(all_pairs)} keywords exceeds cap "
            f"{MAX_KEYWORDS_PAIRWISE}. Truncating."
        )
        all_pairs = all_pairs[:MAX_KEYWORDS_PAIRWISE]

    # Track A: Get embedding manager
    embedding_mgr = EmbeddingManager.get_instance()
    semantic_available = embedding_mgr.is_available()

    # Pairwise cross-cluster comparison
    for i, (kw_a, cluster_a) in enumerate(all_pairs):
        for kw_b, cluster_b in all_pairs[i + 1:]:
            if cluster_a == cluster_b:
                continue  # Skip within-cluster

            # Track A Phase 1: Semantic primary (if available)
            if semantic_available:
                semantic_sim = embedding_mgr.compute_similarity(kw_a, kw_b)
                if semantic_sim is not None and semantic_sim >= CANNIB_SEMANTIC_THRESHOLD:
                    warnings.append({
                        "keyword_a": kw_a,
                        "cluster_a_id": cluster_a,
                        "keyword_b": kw_b,
                        "cluster_b_id": cluster_b,
                        "similarity_score": round(semantic_sim, 3),
                        "resolution": "merge_to_a",
                        "rationale": (
                            f"Keywords '{kw_a}' and '{kw_b}' are "
                            f"{semantic_sim:.0%} semantically similar across clusters"
                        ),
                    })
                    continue  # Found via semantic, skip other checks

            # Phase 2: Jaccard pre-filter (fallback or additional check)
            words_a = set(kw_a.lower().split())
            words_b = set(kw_b.lower().split())
            intersection = len(words_a & words_b)
            union = len(words_a | words_b)
            jaccard = intersection / union if union > 0 else 0.0

            if jaccard < JACCARD_PREFILTER:
                continue

            # Phase 3: SequenceMatcher deep check
            similarity = SequenceMatcher(
                None, kw_a.lower(), kw_b.lower()
            ).ratio()

            if similarity >= CANNIB_THRESHOLD:
                warnings.append({
                    "keyword_a": kw_a,
                    "cluster_a_id": cluster_a,
                    "keyword_b": kw_b,
                    "cluster_b_id": cluster_b,
                    "similarity_score": round(similarity, 3),
                    "resolution": "merge_to_a",
                    "rationale": (
                        f"Keywords '{kw_a}' and '{kw_b}' are "
                        f"{similarity:.0%} similar across clusters"
                    ),
                })

    if warnings:
        logger.info(
            f"[Cannibalization] Found {len(warnings)} cross-cluster duplicates"
        )

    return warnings


def detect_cannibalization_from_plan(
    plan: KeywordPlan,
) -> List[Dict[str, Any]]:
    """
    Convenience wrapper: extract keywords by cluster from KeywordPlan
    and run cannibalization detection.
    """
    keywords_by_cluster: Dict[str, List[str]] = {}

    for cluster in plan.clusters:
        cluster_kws = [cluster.hub_keyword]
        cluster_kws.extend(cluster.spoke_keywords)
        keywords_by_cluster[cluster.hub_topic] = cluster_kws

    return detect_cannibalization(keywords_by_cluster)


# ═══════════════════════════════════════════════════════════════════════════
# Phase 3: Intent Diversification
# ═══════════════════════════════════════════════════════════════════════════

# Buying signal keywords for auto-intent adjustment
_BUYING_SIGNALS = [
    # English
    "best", "top", "price", "cost", "buy", "compare", "review",
    "cheap", "affordable", "premium", "vs",
    # Farsi
    "بهترین", "قیمت", "خرید", "مقایسه", "ارزان",
    # Arabic
    "أفضل", "سعر", "شراء", "مقارنة", "أرخص",
    # Kurdish
    "باشترین", "نرخ", "کڕین",
]


def _diversify_intents(
    plan: KeywordPlan,
    serp_competitors: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """
    Check intent distribution and auto-adjust where buying signals detected.

    If > 85% informational, flag it and auto-reclassify keywords with
    buying signals to COMMERCIAL.
    """
    adjustments = []

    # Count intents
    intent_counts: Dict[str, int] = {}
    total = 0
    for kw in plan.keywords:
        intent_val = (
            kw.intent.value if isinstance(kw.intent, KeywordIntent)
            else str(kw.intent)
        )
        intent_counts[intent_val] = intent_counts.get(intent_val, 0) + 1
        total += 1

    if total == 0:
        return adjustments

    info_ratio = intent_counts.get("informational", 0) / total

    if info_ratio > 0.85:
        adjustments.append({
            "type": "intent_imbalance",
            "message": (
                f"Intent distribution skewed: {info_ratio:.0%} informational. "
                f"Auto-adjusting keywords with buying signals."
            ),
            "current_distribution": dict(intent_counts),
        })

        # Auto-reclassify keywords with buying signals
        for kw in plan.keywords:
            intent_val = (
                kw.intent.value if isinstance(kw.intent, KeywordIntent)
                else str(kw.intent)
            )
            if intent_val != "informational":
                continue

            kw_lower = kw.keyword.lower()
            for signal in _BUYING_SIGNALS:
                if signal in kw_lower:
                    adjustments.append({
                        "type": "intent_suggestion",
                        "keyword": kw.keyword,
                        "current_intent": "informational",
                        "suggested_intent": "commercial",
                        "reason": f"Contains buying signal '{signal}'",
                    })
                    kw.intent = KeywordIntent.COMMERCIAL
                    break

    return adjustments


# ═══════════════════════════════════════════════════════════════════════════
# Phase 4: Rebalancing
# ═══════════════════════════════════════════════════════════════════════════

def _rebalance_clusters(plan: KeywordPlan) -> List[Dict[str, Any]]:
    """
    Identify clusters that need rebalancing.

    - Thin clusters (< MIN_SPOKES): warn
    - Fat clusters (> MAX_SPOKES): warn
    """
    actions = []

    for cluster in plan.clusters:
        spoke_count = len(cluster.spoke_keywords)

        if spoke_count < MIN_SPOKES:
            actions.append({
                "type": "thin_cluster",
                "cluster": cluster.hub_topic,
                "hub_keyword": cluster.hub_keyword,
                "spoke_count": spoke_count,
                "target": MIN_SPOKES,
                "action": (
                    f"Cluster '{cluster.hub_topic}' has {spoke_count} spokes "
                    f"(minimum {MIN_SPOKES}). Consider adding spokes."
                ),
            })
        elif spoke_count > MAX_SPOKES:
            actions.append({
                "type": "fat_cluster",
                "cluster": cluster.hub_topic,
                "hub_keyword": cluster.hub_keyword,
                "spoke_count": spoke_count,
                "target": MAX_SPOKES,
                "action": (
                    f"Cluster '{cluster.hub_topic}' has {spoke_count} spokes "
                    f"(maximum {MAX_SPOKES}). Consider splitting."
                ),
            })

    return actions


# ═══════════════════════════════════════════════════════════════════════════
# Phase 5: Quality Report (per SPEC 2)
# ═══════════════════════════════════════════════════════════════════════════

def _compute_quality_report(
    plan: KeywordPlan,
    cannib_warnings: List[Dict[str, Any]],
    gap_stats: Dict[str, int],
    intent_adjustments: List[Dict[str, Any]],
    rebalance_actions: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """
    Compute comprehensive quality report with per-cluster health scores.

    Health score formula (per plan SPEC 2):
    (spoke_score * 0.4) + (intent_score * 0.3) +
    (source_score * 0.2) + (balance_score * 0.1)
    """
    clusters_report = []
    health_scores = []

    for cluster in plan.clusters:
        spoke_count = len(cluster.spoke_keywords)

        # --- Spoke score (0.4 weight) ---
        # 1.0 at 5-8 spokes, penalized outside range
        if MIN_SPOKES <= spoke_count <= MAX_SPOKES:
            spoke_score = min(1.0, spoke_count / 5)
        elif spoke_count < MIN_SPOKES:
            spoke_score = spoke_count / MIN_SPOKES if MIN_SPOKES > 0 else 0
        else:
            spoke_score = max(0.5, 1.0 - (spoke_count - MAX_SPOKES) * 0.1)

        # --- Intent score (0.3 weight) ---
        cluster_intents: Dict[str, int] = {}
        for spoke in cluster.spoke_keywords_enriched:
            intent = getattr(spoke, 'intent', 'informational')
            cluster_intents[intent] = cluster_intents.get(intent, 0) + 1

        # Count hub intent too
        hub_kw = next(
            (k for k in plan.keywords if k.keyword == cluster.hub_keyword),
            None
        )
        if hub_kw:
            hub_intent = (
                hub_kw.intent.value if isinstance(hub_kw.intent, KeywordIntent)
                else str(hub_kw.intent)
            )
            cluster_intents[hub_intent] = cluster_intents.get(hub_intent, 0) + 1

        total_intents = sum(cluster_intents.values())
        if total_intents > 0:
            max_ratio = max(cluster_intents.values()) / total_intents
            intent_score = max(0.0, min(1.0, 1.0 - (max_ratio - 0.5)))
        else:
            intent_score = 0.5

        # --- Source score (0.2 weight) ---
        enriched_count = len([
            s for s in cluster.spoke_keywords_enriched
            if s.suggested_title
        ])
        source_score = min(1.0, enriched_count / max(spoke_count, 1))

        # --- Balance score (0.1 weight) ---
        if MIN_SPOKES <= spoke_count <= MAX_SPOKES:
            balance_score = 1.0
        else:
            midpoint = (MIN_SPOKES + MAX_SPOKES) / 2
            diff = abs(spoke_count - midpoint) / MAX_SPOKES
            balance_score = max(0.0, 1.0 - diff)

        # Weighted health score
        health_score = round(
            (spoke_score * 0.4) +
            (intent_score * 0.3) +
            (source_score * 0.2) +
            (balance_score * 0.1),
            2
        )
        health_scores.append(health_score)

        # Cluster warnings
        cluster_warnings = []
        if spoke_count < MIN_SPOKES:
            cluster_warnings.append(
                f"Only {spoke_count} spokes (minimum {MIN_SPOKES})"
            )
        if spoke_count > MAX_SPOKES:
            cluster_warnings.append(
                f"{spoke_count} spokes exceeds maximum {MAX_SPOKES}"
            )

        # Cannibalization warnings for this cluster
        cluster_cannib = [
            w for w in cannib_warnings
            if w["cluster_a_id"] == cluster.hub_topic
            or w["cluster_b_id"] == cluster.hub_topic
        ]
        if cluster_cannib:
            cluster_warnings.append(
                f"{len(cluster_cannib)} cannibalization warning(s)"
            )

        clusters_report.append({
            "cluster_id": cluster.hub_topic,
            "hub": cluster.hub_keyword,
            "spoke_count": spoke_count,
            "target_spokes": 8,  # ideal target
            "intent_distribution": cluster_intents,
            "health_score": health_score,
            "warnings": cluster_warnings,
            "errors": [],
            "gap_spokes": gap_stats.get("integrated", 0),
        })

    # --- Summary ---
    total_clusters = len(plan.clusters)
    total_keywords = sum(1 + len(c.spoke_keywords) for c in plan.clusters)
    avg_health = (
        round(sum(health_scores) / len(health_scores), 2)
        if health_scores else 0.0
    )

    healthy = sum(1 for h in health_scores if h >= 0.7)
    warning_count = sum(1 for h in health_scores if 0.4 <= h < 0.7)
    error_count = sum(1 for h in health_scores if h < 0.4)

    # Intent coverage across all keywords
    all_intents: Dict[str, int] = {}
    for kw in plan.keywords:
        intent_val = (
            kw.intent.value if isinstance(kw.intent, KeywordIntent)
            else str(kw.intent)
        )
        all_intents[intent_val] = all_intents.get(intent_val, 0) + 1

    total_kw = sum(all_intents.values())
    intent_coverage = {
        k: round(v / total_kw * 100, 1) if total_kw > 0 else 0
        for k, v in all_intents.items()
    }

    # Cluster balance score (std dev of spoke counts)
    spoke_counts = [len(c.spoke_keywords) for c in plan.clusters]
    if spoke_counts:
        avg_spokes = sum(spoke_counts) / len(spoke_counts)
        variance = sum(
            (s - avg_spokes) ** 2 for s in spoke_counts
        ) / len(spoke_counts)
        std_dev = variance ** 0.5
        cluster_balance = round(
            max(0.0, 1.0 - std_dev / (avg_spokes or 1)), 2
        )
    else:
        cluster_balance = 0.0

    return {
        "clusters": clusters_report,
        "cannibalization_warnings": cannib_warnings,
        "summary": {
            "total_clusters": total_clusters,
            "total_keywords": total_keywords,
            "avg_health_score": avg_health,
            "healthy_clusters": healthy,
            "warning_clusters": warning_count,
            "error_clusters": error_count,
            "intent_coverage": intent_coverage,
            "cluster_balance_score": cluster_balance,
            # Standalone Reduction: standalone health gate
            # Note: actual standalone % computed at preview level, not optimizer level
            "standalone_health_note": "Check preview stats for standalone_percentage (<15% target)",
        },
        "gap_integration": gap_stats,
        "intent_adjustments": [
            a for a in intent_adjustments
            if a.get("type") == "intent_suggestion"
        ],
        "rebalance_actions": rebalance_actions,
    }
