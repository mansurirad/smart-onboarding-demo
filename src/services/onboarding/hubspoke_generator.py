"""
Epic 19: HubSpokeGenerator - STORY-19-012

Populates Google Sheets with Hub & Spoke content strategy.
Implements the "Decoupled Data Architecture" where:
- System A (Epic 19 - Onboarding): WRITES the sheet correctly
- System B (Epic 18 - Workflow): READS the sheet (no changes needed)

Key Features:
- 1 Hub per cluster (first keyword)
- Remaining keywords become Spokes
- pillar_page_id links Spokes to their Hub's row
- Word counts: 3500 for Hubs, 1500-2000 for Spokes

Algorithm: In-memory row ID calculation with single batch write.
This avoids Google API rate limits (60 req/min) by using 1 API call
instead of N calls (where N = total rows).

Usage:
    from src.services.onboarding import HubSpokeGenerator, KeywordCluster

    generator = HubSpokeGenerator(sheets_client, client_config)
    result = generator.populate_sheet(clusters)
"""

import random
from dataclasses import dataclass, field
from typing import List, Dict, Any, Optional

from loguru import logger

from .keyword_generator import KeywordCluster


# =====================================================================
# CONSTANTS: Hub/Spoke Word Count Rules (from EPIC-9 PRD)
# =====================================================================
WORDCOUNT_HUB = 3500           # Comprehensive pillar content
WORDCOUNT_SPOKE_MIN = 1500     # Minimum spoke length
WORDCOUNT_SPOKE_MAX = 2000     # Maximum spoke length


@dataclass
class SheetRow:
    """
    Represents a single row in the KEYWORDS (ALL_TOPICS) sheet.

    Maps to CCSC v2.2.0 columns A-R:
    - A: Blog Title / Pillar Page
    - B: Cluster (legacy)
    - C: Intent
    - D: In the style of
    - E: Keywords / LSI Keywords
    - F: Primary Keyword
    - G: Category ID
    - H: Author ID/Name
    - I: Word count
    - J: Image No.
    - K: topic cluster
    - L: Content Type (Hub/Spoke)
    - M: completed
    - N: Pillar Page ID
    - O: Call to Action URL
    - P: Customer offer/ Brand View
    - Q: Notes
    - R: Language
    """
    # Required fields
    primary_keyword: str
    topic_cluster: str
    content_type: str  # "Hub" or "Spoke"

    # Optional fields with defaults
    blog_title: str = ""
    cluster_legacy: str = ""
    intent: str = "informational"
    style: str = ""
    lsi_keywords: str = ""
    category_id: str = ""
    author_id: str = ""
    word_count: int = WORDCOUNT_SPOKE_MIN
    image_no: int = 3
    completed: str = ""
    pillar_page_id: Optional[int] = None
    cta_url: str = ""
    customer_offer: str = ""
    notes: str = ""
    language: str = "en"

    def to_list(self) -> List[str]:
        """
        Convert to list for Google Sheets API.

        Returns:
            List of 18 values matching columns A-R
        """
        return [
            self.blog_title or self.primary_keyword,  # A: Blog Title
            self.cluster_legacy,                       # B: Cluster (legacy)
            self.intent,                               # C: Intent
            self.style,                                # D: Style
            self.lsi_keywords,                         # E: LSI Keywords
            self.primary_keyword,                      # F: Primary Keyword
            self.category_id,                          # G: Category ID
            self.author_id,                            # H: Author
            str(self.word_count),                      # I: Word count
            str(self.image_no),                        # J: Image No.
            self.topic_cluster,                        # K: topic cluster
            self.content_type,                         # L: Content Type
            self.completed,                            # M: completed
            str(self.pillar_page_id) if self.pillar_page_id else "",  # N: Pillar Page ID
            self.cta_url,                              # O: CTA URL
            self.customer_offer,                       # P: Customer offer
            self.notes,                                # Q: Notes
            self.language,                             # R: Language
        ]


class HubSpokeGenerator:
    """
    Generates Hub & Spoke content strategy rows for Google Sheets.

    Design Principles:
    1. Decoupled Architecture: This class WRITES, Workflow READS
    2. Single Batch Write: 1 API call instead of N (rate limit safe)
    3. In-Memory Calculation: Row IDs computed before writing
    4. CCSC v2.2.0 Compliance: Matches documented schema

    Three Core Rules:
    - Rule 1 (Ratio): 1 Hub per cluster, rest are Spokes
    - Rule 2 (Linking): Spokes get pillar_page_id = Hub's row number
    - Rule 3 (WordCount): Hub=3500, Spoke=1500-2000
    """

    def __init__(
        self,
        sheets_client,
        client_config: Dict[str, Any],
        google_sheet_id: Optional[str] = None
    ):
        """
        Initialize HubSpokeGenerator.

        Args:
            sheets_client: GoogleSheetsClient instance
            client_config: Client configuration dict with:
                - client_id: Client identifier
                - language: Target language code (en, fa, ar, ku)
                - category_id: Default WordPress category
                - author_id: Default author
            google_sheet_id: Optional explicit sheet ID to write to.
                If provided, bypasses ConfigManager lookup (useful for onboarding
                when the sheet was just created and not yet in config).
        """
        self.sheets = sheets_client
        self.client_id = client_config.get('client_id', '')
        self.language = client_config.get('language', 'en')
        self.category_id = client_config.get('category_id', '')
        self.author_id = client_config.get('author_id', '')
        self.google_sheet_id = google_sheet_id  # Explicit sheet ID (bypasses ConfigManager)

        logger.info(f"[HubSpokeGenerator] Initialized for client '{self.client_id}' (lang={self.language})")

    def populate_sheet(
        self,
        clusters: List[KeywordCluster],
        start_row: int = 2
    ) -> Dict[str, Any]:
        """
        Populate Google Sheet with Hub & Spoke strategy.

        OPTIMIZED ALGORITHM (1 API Call):
        1. Calculate all row IDs in memory
        2. Build all rows with correct pillar_page_id references
        3. Batch write everything in a single API call

        Args:
            clusters: List of KeywordCluster objects from KeywordGenerator
            start_row: Starting row in sheet (default 2, assuming row 1 has headers)

        Returns:
            Dict with:
                - hubs_created: Number of hub rows
                - spokes_created: Number of spoke rows
                - total_rows: Total rows written
                - hub_row_map: Dict mapping cluster_name -> row_number

        Example:
            >>> generator = HubSpokeGenerator(sheets_client, config)
            >>> result = generator.populate_sheet(clusters)
            >>> print(f"Created {result['hubs_created']} hubs and {result['spokes_created']} spokes")
        """
        logger.info(f"[HubSpokeGenerator] Starting batch population for {len(clusters)} clusters")

        # Track current row position (starting at row 2 for data, row 1 is headers)
        current_row_index = start_row

        # Storage for all rows to write
        all_rows_to_write: List[List[str]] = []

        # Map cluster -> hub row number (for spokes to reference)
        hub_row_map: Dict[str, int] = {}

        # Statistics
        hub_count = 0
        spoke_count = 0

        # ═══════════════════════════════════════════════════════════════════
        # OPTIMIZED: Single-pass in-memory calculation
        # ═══════════════════════════════════════════════════════════════════
        for cluster in clusters:
            # A. Create Hub row (first keyword in cluster)
            hub_row = self._create_hub_row(cluster)
            hub_id = current_row_index  # This is the row number the Hub will occupy

            # Store hub row number for spokes to reference
            hub_row_map[cluster.hub_topic] = hub_id

            all_rows_to_write.append(hub_row.to_list())
            current_row_index += 1
            hub_count += 1

            # B. Create Spoke rows (remaining keywords)
            for spoke_keyword in cluster.spoke_keywords:
                spoke_row = self._create_spoke_row(
                    keyword=spoke_keyword,
                    cluster_name=cluster.hub_topic,
                    pillar_page_id=hub_id  # Link to the Hub's row number
                )
                all_rows_to_write.append(spoke_row.to_list())
                current_row_index += 1
                spoke_count += 1

        # ═══════════════════════════════════════════════════════════════════
        # BATCH WRITE: Single API call (avoids rate limits)
        # ═══════════════════════════════════════════════════════════════════
        if all_rows_to_write:
            success = self._batch_append_rows(all_rows_to_write)

            if success:
                logger.success(
                    f"[HubSpokeGenerator] Batch wrote {len(all_rows_to_write)} rows "
                    f"({hub_count} hubs, {spoke_count} spokes) in 1 API call"
                )
            else:
                logger.error("[HubSpokeGenerator] Batch write failed")
                return {
                    "hubs_created": 0,
                    "spokes_created": 0,
                    "total_rows": 0,
                    "hub_row_map": {},
                    "error": "Batch write failed"
                }

        return {
            "hubs_created": hub_count,
            "spokes_created": spoke_count,
            "total_rows": len(all_rows_to_write),
            "hub_row_map": hub_row_map
        }

    def _create_hub_row(self, cluster: KeywordCluster) -> SheetRow:
        """
        Create a Hub row for a cluster.

        Hub Rules:
        - content_type = "Hub"
        - pillar_page_id = None (Hubs have no parent)
        - word_count = 3500
        - priority = high (via notes field)

        Args:
            cluster: KeywordCluster with hub_keyword and hub_topic

        Returns:
            SheetRow configured for Hub content
        """
        return SheetRow(
            primary_keyword=cluster.hub_keyword,
            topic_cluster=cluster.hub_topic,
            content_type="Hub",
            blog_title=cluster.hub_keyword,  # Use keyword as initial title
            intent="informational",
            word_count=WORDCOUNT_HUB,
            pillar_page_id=None,  # Hubs have no parent
            category_id=self.category_id,
            author_id=self.author_id,
            language=self.language,
            notes="Hub article - comprehensive pillar content",
            image_no=5,  # More images for comprehensive content
        )

    def _create_spoke_row(
        self,
        keyword: str,
        cluster_name: str,
        pillar_page_id: int
    ) -> SheetRow:
        """
        Create a Spoke row linked to its Hub.

        Spoke Rules:
        - content_type = "Spoke"
        - pillar_page_id = Hub's row number
        - word_count = random(1500, 2000)

        Args:
            keyword: The spoke keyword
            cluster_name: Name of the cluster (hub_topic)
            pillar_page_id: Row number of the Hub this spoke links to

        Returns:
            SheetRow configured for Spoke content
        """
        return SheetRow(
            primary_keyword=keyword,
            topic_cluster=cluster_name,
            content_type="Spoke",
            blog_title=keyword,
            intent="informational",
            word_count=random.randint(WORDCOUNT_SPOKE_MIN, WORDCOUNT_SPOKE_MAX),
            pillar_page_id=pillar_page_id,
            category_id=self.category_id,
            author_id=self.author_id,
            language=self.language,
            notes=f"Spoke article - links to Hub (row {pillar_page_id})",
            image_no=3,
        )

    def _batch_append_rows(self, rows: List[List[str]]) -> bool:
        """
        Append multiple rows to Google Sheet in a single API call.

        This method is critical for avoiding Google API rate limits:
        - Google Sheets API: 60 requests/minute per user
        - Without batching: 50 rows = 50 API calls = potential timeout
        - With batching: 50 rows = 1 API call = ~1 second

        Args:
            rows: List of row data (each row is a list of strings)

        Returns:
            True if successful, False otherwise
        """
        try:
            # Use explicit sheet ID if provided (onboarding flow),
            # otherwise resolve via ConfigManager (normal workflow)
            if self.google_sheet_id:
                sheet_id = self.google_sheet_id
                tab_name = 'ALL_TOPICS'  # Default tab for keywords
                logger.debug(f"[HubSpokeGenerator] Using explicit sheet_id: {sheet_id[:20]}...")
            else:
                sheet_id, tab_name = self.sheets._resolve_sheet_config(
                    self.client_id,
                    'keywords'
                )

            # Prepare batch append request
            range_name = f'{tab_name}!A:R'  # Columns A through R
            body = {
                'values': rows
            }

            result = self.sheets.service.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range=range_name,
                valueInputOption='RAW',
                insertDataOption='INSERT_ROWS',
                body=body
            ).execute()

            updated_rows = result.get('updates', {}).get('updatedRows', 0)
            logger.info(f"[HubSpokeGenerator] Batch append successful: {updated_rows} rows added")

            return True

        except Exception as e:
            logger.error(f"[HubSpokeGenerator] Batch append failed: {str(e)}")
            return False

    def validate_clusters(self, clusters: List[KeywordCluster]) -> Dict[str, Any]:
        """
        Validate clusters before population.

        Checks:
        1. Each cluster has a hub_keyword
        2. Each cluster has at least 1 spoke_keyword
        3. No duplicate hub_keywords across clusters

        Args:
            clusters: List of KeywordCluster to validate

        Returns:
            Dict with:
                - valid: bool
                - errors: List of error messages
                - warnings: List of warning messages
        """
        errors = []
        warnings = []
        hub_keywords = set()

        for i, cluster in enumerate(clusters):
            # Check hub_keyword exists
            if not cluster.hub_keyword:
                errors.append(f"Cluster {i} ({cluster.hub_topic}): Missing hub_keyword")

            # Check for duplicate hub_keywords
            if cluster.hub_keyword in hub_keywords:
                errors.append(f"Duplicate hub_keyword: '{cluster.hub_keyword}'")
            hub_keywords.add(cluster.hub_keyword)

            # Check spoke_keywords exist
            if not cluster.spoke_keywords or len(cluster.spoke_keywords) == 0:
                warnings.append(f"Cluster '{cluster.hub_topic}': No spoke_keywords (Hub-only cluster)")

            # Check cluster name (hub_topic)
            if not cluster.hub_topic:
                errors.append(f"Cluster {i}: Missing hub_topic (cluster name)")

        valid = len(errors) == 0

        if not valid:
            logger.error(f"[HubSpokeGenerator] Validation failed: {len(errors)} errors")
            for err in errors:
                logger.error(f"  - {err}")

        if warnings:
            logger.warning(f"[HubSpokeGenerator] Validation warnings: {len(warnings)}")
            for warn in warnings:
                logger.warning(f"  - {warn}")

        return {
            "valid": valid,
            "errors": errors,
            "warnings": warnings,
            "cluster_count": len(clusters),
            "total_keywords": sum(1 + len(c.spoke_keywords) for c in clusters)
        }


# ═══════════════════════════════════════════════════════════════════════════
# CONVENIENCE FUNCTION
# ═══════════════════════════════════════════════════════════════════════════

def populate_hubspoke_sheet(
    sheets_client,
    client_config: Dict[str, Any],
    clusters: List[KeywordCluster]
) -> Dict[str, Any]:
    """
    Convenience function to populate Hub/Spoke strategy in Google Sheet.

    Args:
        sheets_client: GoogleSheetsClient instance
        client_config: Client configuration dict
        clusters: List of KeywordCluster from KeywordGenerator

    Returns:
        Dict with population results

    Example:
        >>> from src.services.onboarding import populate_hubspoke_sheet
        >>> result = populate_hubspoke_sheet(sheets_client, config, clusters)
        >>> print(f"Created {result['total_rows']} rows")
    """
    generator = HubSpokeGenerator(sheets_client, client_config)

    # Validate first
    validation = generator.validate_clusters(clusters)
    if not validation['valid']:
        return {
            "error": "Validation failed",
            "validation": validation
        }

    # Populate sheet
    return generator.populate_sheet(clusters)
