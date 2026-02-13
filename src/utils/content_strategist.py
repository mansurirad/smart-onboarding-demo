"""
DirectDrive Content Engine v5 - Content Strategist
BCG Matrix approach for SEO content portfolio management

Categories:
- CASH COW: Page 1 + High CTR → PROTECT
- RISING STAR: Page 2 + High Impressions → BOOST LINKS
- UNDERACHIEVER: Page 1 + Low CTR → FIX TITLE
- ZOMBIE: Old + Low Impressions → PRUNE/MERGE
- GHOST: Not Indexed → INDEX CHECK
- INCUBATING: New Content → WAIT
"""

from datetime import datetime, timedelta
from typing import Dict, Any, List, Optional
from loguru import logger


class ContentStrategist:
    """
    BCG Matrix-inspired content classification for SEO.
    Evaluates each article and assigns strategic action.
    """

    def __init__(self, site_metrics: Optional[Dict] = None):
        """
        Initialize with optional site-wide metrics for percentile-based thresholds.

        Args:
            site_metrics: Dict with median_impressions, median_ctr, etc.
        """
        # Default thresholds (can be overridden with site_metrics)
        self.thresholds = {
            'high_impressions': 500,
            'low_impressions': 50,
            'high_ctr': 0.02,  # 2%
            'low_ctr': 0.01,   # 1%
            'page_1_max': 10,
            'page_2_max': 20,
            'new_content_days': 30,
            'zombie_age_days': 90
        }

        if site_metrics:
            self._calibrate_thresholds(site_metrics)

    def _calibrate_thresholds(self, metrics: Dict):
        """Adjust thresholds based on site-wide performance."""
        if 'median_impressions' in metrics:
            self.thresholds['high_impressions'] = max(100, metrics['median_impressions'] * 1.5)
            self.thresholds['low_impressions'] = max(10, metrics['median_impressions'] * 0.2)
        if 'median_ctr' in metrics:
            self.thresholds['high_ctr'] = max(0.01, metrics['median_ctr'] * 1.2)
            self.thresholds['low_ctr'] = max(0.005, metrics['median_ctr'] * 0.5)

    def evaluate_article(self, article: Dict[str, Any]) -> Dict[str, Any]:
        """
        Evaluate a single article and return strategic classification.

        Args:
            article: Dict with clicks, impressions, position, ctr, publish_date (optional)

        Returns:
            Strategy dict with label, color, action, tip, priority
        """
        impressions = article.get('impressions', 0)
        position = article.get('position', 0)
        ctr = article.get('ctr', 0)
        clicks = article.get('clicks', 0)

        # Convert CTR from percentage to decimal if needed
        if ctr > 1:
            ctr = ctr / 100

        # Calculate age if publish_date available
        age_days = 60  # Default assumption
        if 'publish_date' in article and article['publish_date']:
            try:
                if isinstance(article['publish_date'], str):
                    pub_date = datetime.fromisoformat(article['publish_date'].replace('Z', '+00:00'))
                else:
                    pub_date = article['publish_date']
                age_days = (datetime.now(pub_date.tzinfo) - pub_date).days
            except:
                age_days = 60

        # Priority score for sorting within category
        impact_score = impressions * (1 + clicks)

        # ===== CLASSIFICATION LOGIC (Order matters!) =====

        # 1. GHOST - Not indexed (check first - definitive)
        if impressions == 0:
            return {
                "label": "GHOST",
                "color": "secondary",
                "action": "INDEX CHECK",
                "tip": "Page not appearing in search. Inspect URL in Google Search Console and request indexing.",
                "priority": 1,
                "impact_score": 0,
                "icon": "bi-ghost"
            }

        # 2. INCUBATING - Too new to judge (BUT if performing well, let it graduate!)
        # Expert rule: "If a baby starts running, treat it like an athlete"
        if age_days < self.thresholds['new_content_days'] and impressions < 500:
            return {
                "label": "INCUBATING",
                "color": "dark",
                "action": "WAIT",
                "tip": f"Published {age_days} days ago. Give it 30+ days before optimizing.",
                "priority": 6,
                "impact_score": impact_score,
                "icon": "bi-egg"
            }
        # High-traffic new content graduates immediately - continue to other checks

        # 3. CASH COW - Winning (Page 1 + High CTR)
        if position > 0 and position <= self.thresholds['page_1_max'] and ctr >= self.thresholds['high_ctr']:
            return {
                "label": "CASH COW",
                "color": "success",
                "action": "PROTECT",
                "tip": f"Ranking #{position:.0f} with {ctr*100:.1f}% CTR. Don't change URL/title. Update 'Last Modified' monthly.",
                "priority": 5,
                "impact_score": impact_score,
                "icon": "bi-trophy"
            }

        # 4. RISING STAR - Page 2 with good impressions (so close!)
        if position > self.thresholds['page_1_max'] and position <= self.thresholds['page_2_max'] and impressions >= self.thresholds['high_impressions']:
            return {
                "label": "RISING STAR",
                "color": "info",
                "action": "BOOST LINKS",
                "tip": f"Ranking #{position:.0f} with {impressions} impressions. Add 3 internal links from Cash Cows to push to Page 1.",
                "priority": 2,
                "impact_score": impact_score,
                "icon": "bi-rocket-takeoff"
            }

        # 5. UNDERACHIEVER - Page 1 but terrible CTR
        if position > 0 and position <= self.thresholds['page_1_max'] and ctr < self.thresholds['low_ctr'] and impressions >= 100:
            return {
                "label": "UNDERACHIEVER",
                "color": "warning",
                "action": "FIX TITLE",
                "tip": f"Ranking #{position:.0f} but only {ctr*100:.2f}% CTR. Rewrite title with brackets/numbers (e.g. '[2025 Guide]').",
                "priority": 3,
                "impact_score": impact_score,
                "icon": "bi-pencil-square"
            }

        # 6. ZOMBIE - Old content with no traction
        if age_days >= self.thresholds['zombie_age_days'] and impressions < self.thresholds['low_impressions']:
            return {
                "label": "ZOMBIE",
                "color": "danger",
                "action": "PRUNE OR REWRITE",
                "tip": f"Published {age_days} days ago, only {impressions} impressions. Rewrite 50% or 301 redirect to a Cash Cow.",
                "priority": 4,
                "impact_score": impact_score,
                "icon": "bi-trash"
            }

        # 7. STEADY - Default category for everything else
        return {
            "label": "STEADY",
            "color": "light",
            "action": "MONITOR",
            "tip": f"Position #{position:.0f}, {impressions} impressions. Continue monitoring for trends.",
            "priority": 7,
            "impact_score": impact_score,
            "icon": "bi-activity"
        }

    def analyze_portfolio(self, articles: List[Dict]) -> Dict[str, Any]:
        """
        Analyze entire content portfolio and return strategic summary.

        Returns:
            Dict with category counts, priority actions, and health score
        """
        categories = {
            'CASH COW': [],
            'RISING STAR': [],
            'UNDERACHIEVER': [],
            'ZOMBIE': [],
            'GHOST': [],
            'INCUBATING': [],
            'STEADY': []
        }

        for article in articles:
            strategy = self.evaluate_article(article)
            article['strategy'] = strategy
            categories[strategy['label']].append(article)

        # Calculate portfolio health score (0-100)
        total = len(articles) or 1
        health_score = (
            (len(categories['CASH COW']) * 3 +
             len(categories['RISING STAR']) * 2 +
             len(categories['STEADY']) * 1 -
             len(categories['ZOMBIE']) * 2 -
             len(categories['GHOST']) * 1) / total * 20
        )
        health_score = max(0, min(100, health_score + 50))  # Normalize to 0-100

        # Top priority actions
        priority_actions = []

        # Rising Stars are highest priority (quick wins)
        for article in sorted(categories['RISING STAR'], key=lambda x: x['strategy']['impact_score'], reverse=True)[:3]:
            priority_actions.append({
                'type': 'BOOST',
                'url': article.get('url', ''),
                'title': article.get('title', ''),
                'reason': article['strategy']['tip']
            })

        # Underachievers next
        for article in sorted(categories['UNDERACHIEVER'], key=lambda x: x['strategy']['impact_score'], reverse=True)[:3]:
            priority_actions.append({
                'type': 'FIX TITLE',
                'url': article.get('url', ''),
                'title': article.get('title', ''),
                'reason': article['strategy']['tip']
            })

        return {
            'health_score': round(health_score),
            'category_counts': {k: len(v) for k, v in categories.items()},
            'priority_actions': priority_actions[:5],
            'articles': articles
        }


class CannibalizationAdvisor:
    """
    Expert advisor for keyword cannibalization issues.
    Analyzes competing pages and provides specific resolution strategies.
    """

    def analyze(self, keyword: str, pages: List[Dict]) -> Dict[str, Any]:
        """
        Analyze cannibalization and provide expert advice.

        Args:
            keyword: The cannibalized keyword
            pages: List of page dicts with url, clicks, impressions

        Returns:
            Dict with winner, losers, and specific advice
        """
        if not pages:
            return {'error': 'No pages provided'}

        count = len(pages)

        # Find the winner (highest clicks, then impressions)
        winner = max(pages, key=lambda x: (x.get('clicks', 0), x.get('impressions', 0)))
        losers = [p for p in pages if p != winner]

        # Determine strategy based on page count
        if count >= 3:
            strategy = self._get_merge_strategy(keyword, winner, losers, count)
        elif count == 2:
            strategy = self._get_differentiate_strategy(keyword, winner, losers)
        else:
            strategy = {
                "action": "MONITOR",
                "color": "secondary",
                "icon": "bi-eye",
                "title": "Single Page - No Conflict",
                "reason": "Only one page ranks for this keyword.",
                "steps": []
            }

        return {
            "keyword": keyword,
            "page_count": count,
            "winner": winner,
            "losing_pages": losers,
            "advice": strategy,
            "total_impressions": sum(p.get('impressions', 0) for p in pages),
            "total_clicks": sum(p.get('clicks', 0) for p in pages)
        }

    def _get_merge_strategy(self, keyword: str, winner: Dict, losers: List[Dict], count: int) -> Dict:
        """Strategy for 3+ pages (severe cannibalization)."""
        winner_url = winner.get('page', winner.get('url', 'Unknown'))

        return {
            "action": "MERGE & REDIRECT",
            "color": "danger",
            "icon": "bi-arrows-collapse",
            "title": "Content Consolidation Required",
            "reason": f"You have {count} pages diluting your authority for '{keyword}'. Google is confused about which page to rank.",
            "steps": [
                f"1. Select '{self._truncate_url(winner_url)}' as your Master Page (highest traffic).",
                "2. Copy unique value from other pages into the Master Page.",
                "3. Setup 301 redirects from the losers to the Master Page.",
                "4. Delete the old pages from WordPress.",
                "5. Update internal links to point to the Master Page."
            ]
        }

    def _get_differentiate_strategy(self, keyword: str, winner: Dict, losers: List[Dict]) -> Dict:
        """Strategy for 2 pages (moderate cannibalization)."""
        winner_url = winner.get('page', winner.get('url', 'Unknown'))
        loser_url = losers[0].get('page', losers[0].get('url', 'Unknown')) if losers else 'Unknown'

        return {
            "action": "DIFFERENTIATE",
            "color": "warning",
            "icon": "bi-signpost-split",
            "title": "Keyword Differentiation Needed",
            "reason": f"Two pages are fighting for '{keyword}'. Split their intent to avoid competing.",
            "steps": [
                f"1. Keep '{self._truncate_url(winner_url)}' targeting '{keyword}'.",
                f"2. Edit the loser page's title and focus keyword.",
                f"3. Change '{self._truncate_url(loser_url)}' to target a long-tail variation (e.g., '{keyword} for small business').",
                "4. Add internal link from the loser page to the winner.",
                "5. Update meta description to reflect new focus."
            ]
        }

    def _truncate_url(self, url: str, max_length: int = 40) -> str:
        """Truncate URL for display."""
        if len(url) <= max_length:
            return url
        return url[:max_length-3] + '...'


# Singleton instance for easy access
_strategist_instance = None
_advisor_instance = None

def get_content_strategist() -> ContentStrategist:
    """Get singleton ContentStrategist instance."""
    global _strategist_instance
    if _strategist_instance is None:
        _strategist_instance = ContentStrategist()
    return _strategist_instance

def get_cannibalization_advisor() -> CannibalizationAdvisor:
    """Get singleton CannibalizationAdvisor instance."""
    global _advisor_instance
    if _advisor_instance is None:
        _advisor_instance = CannibalizationAdvisor()
    return _advisor_instance
