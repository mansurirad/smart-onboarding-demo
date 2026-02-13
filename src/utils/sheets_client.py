"""
DirectDrive Content Engine v5 - Google Sheets Client
Handles all interactions with Google Sheets for reading and writing data

Epic 18 Enhancement: Added tenacity retry logic for API rate limiting
"""

import json
import random
from typing import List, Dict, Any, Optional, Tuple
from pathlib import Path
from datetime import datetime
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from loguru import logger
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential_jitter,
    retry_if_exception_type,
    before_sleep_log
)

from src.config import settings


# ===== Epic 18: Rate Limit Protection =====
# Retry configuration for Google Sheets API calls
# Addresses "Thundering Herd" vulnerability in multi-tenant scenarios

def is_rate_limit_error(exception: Exception) -> bool:
    """
    Check if exception is a rate limit (429) or quota exceeded error.

    Args:
        exception: The exception to check

    Returns:
        True if this is a retryable rate limit error
    """
    if isinstance(exception, HttpError):
        # Check for 429 Too Many Requests
        if exception.resp.status == 429:
            return True
        # Check for quota exceeded in error content
        if exception.resp.status == 403:
            error_content = str(exception.content).lower()
            if 'quotaexceeded' in error_content or 'rate limit' in error_content:
                return True
    return False


# Decorator for API calls with retry logic
sheets_retry = retry(
    retry=retry_if_exception_type(HttpError),
    stop=stop_after_attempt(3),
    wait=wait_exponential_jitter(
        initial=2,      # Start with 2 second wait
        max=60,         # Max 60 second wait
        jitter=5        # Add random 0-5 second jitter to prevent thundering herd
    ),
    before_sleep=before_sleep_log(logger, log_level=20),  # Log retries at INFO level
    reraise=True  # Re-raise if all retries fail
)


class GoogleSheetsClient:
    """
    Client for Google Sheets API operations
    Supports dual-sheet architecture:
    - KEYWORDS sheet: Source queue for new keywords to process
    - COMPLETED sheet: Reference database for published articles (internal linking)
    """

    def __init__(self, credentials_file: Optional[str] = None, client_config: Optional[dict] = None):
        """
        Initialize Google Sheets client with dual-sheet support

        Args:
            credentials_file: Path to credentials JSON file
            client_config: Optional client configuration dict with integrations.google_sheets settings
        """
        self.credentials_file = credentials_file or settings.GOOGLE_SHEETS_CREDENTIALS_FILE

        # Epic 18: Multi-tenant support - use client-specific sheet IDs if provided
        if client_config and 'integrations' in client_config and 'google_sheets' in client_config['integrations']:
            gs_config = client_config['integrations']['google_sheets']
            self.keywords_sheet_id = gs_config.get('keywords_sheet_id', settings.GOOGLE_SHEETS_KEYWORDS_ID)
            self.keywords_sheet_tab = gs_config.get('keywords_tab', settings.GOOGLE_SHEETS_KEYWORDS_TAB)
            self.completed_sheet_id = gs_config.get('completed_sheet_id', settings.GOOGLE_SHEETS_COMPLETED_ID)
            self.completed_sheet_tab = gs_config.get('completed_tab', settings.GOOGLE_SHEETS_COMPLETED_TAB)
            self.competitors_sheet_id = gs_config.get('competitors_sheet_id', settings.GOOGLE_SHEETS_COMPETITORS_ID) if 'competitors_sheet_id' in gs_config else self.completed_sheet_id
            self.competitors_sheet_tab = gs_config.get('competitors_tab', settings.GOOGLE_SHEETS_COMPETITORS_TAB)

            client_id = client_config.get('client_id', 'unknown')
            logger.info(f"GoogleSheetsClient initialized for client '{client_id}' with sheet_id={self.keywords_sheet_id[:20]}...")
        else:
            # Fallback to settings.py (legacy/default behavior)
            self.keywords_sheet_id = settings.GOOGLE_SHEETS_KEYWORDS_ID
            self.keywords_sheet_tab = settings.GOOGLE_SHEETS_KEYWORDS_TAB
            self.completed_sheet_id = settings.GOOGLE_SHEETS_COMPLETED_ID
            self.completed_sheet_tab = settings.GOOGLE_SHEETS_COMPLETED_TAB
            self.competitors_sheet_id = settings.GOOGLE_SHEETS_COMPETITORS_ID
            self.competitors_sheet_tab = settings.GOOGLE_SHEETS_COMPETITORS_TAB

        # Legacy single-sheet support (defaults to COMPLETED sheet)
        self.spreadsheet_id = settings.GOOGLE_SHEETS_ID
        self.sheet_name = settings.GOOGLE_SHEET_NAME

        self.service = None
        self._authenticate()

    def _authenticate(self):
        """Authenticate with Google Sheets API with automatic token refresh"""
        try:
            # Load credentials from file
            with open(self.credentials_file, 'r') as f:
                token_data = json.load(f)

            creds = Credentials(
                token=token_data.get('token'),
                refresh_token=token_data.get('refresh_token'),
                token_uri=token_data.get('token_uri'),
                client_id=token_data.get('client_id'),
                client_secret=token_data.get('client_secret'),
                scopes=token_data.get('scopes')
            )

            # Auto-refresh token if expired
            if creds.expired or not creds.valid:
                logger.info("Access token expired, refreshing automatically...")
                from google.auth.transport.requests import Request
                creds.refresh(Request())

                # Save refreshed token back to file
                token_data['token'] = creds.token
                token_data['expiry'] = creds.expiry.isoformat() if creds.expiry else None

                with open(self.credentials_file, 'w') as f:
                    json.dump(token_data, f, indent=2)

                logger.info(f"✅ Token auto-refreshed! New expiry: {token_data['expiry']}")

            # Build service
            self.service = build('sheets', 'v4', credentials=creds)
            logger.info("Google Sheets client authenticated successfully")

        except Exception as e:
            logger.error(f"Failed to authenticate with Google Sheets: {str(e)}")
            raise

    # ===== Epic 18 Phase 2.2: SSOT Helper for Write Operations =====
    def _resolve_sheet_config(self, client_id: str, sheet_type: str = 'keywords') -> tuple:
        """
        SSOT: Resolve sheet ID and tab name from ConfigManager.

        This method enforces the Single Source of Truth principle for write operations.
        Instead of using cached self.* values from __init__, it queries ConfigManager
        fresh each time to get the correct sheet configuration for the specified client.

        Args:
            client_id: Client ID to look up (REQUIRED for multi-tenant safety)
            sheet_type: 'keywords', 'completed', 'competitors', or 'ghost_update'

        Returns:
            Tuple of (sheet_id, tab_name)

        Raises:
            ValueError: If client_id not provided (guardrail against silent data corruption)

        Example:
            >>> sheet_id, tab_name = self._resolve_sheet_config('test_farsi', 'competitors')
            >>> # sheet_id = '1y7XzdQyd_YwMVvh3ZEfClzMwj6RvAe16FUZIEu-W_4Y'
            >>> # tab_name = 'Competitors_FA'
        """
        # GUARDRAIL: Prevent silent data corruption from missing client_id
        if not client_id:
            raise ValueError(
                "SSOT VIOLATION: client_id is REQUIRED for write operations. "
                "This prevents data from being written to the wrong Google Sheet. "
                "Pass client_id from orchestrator context or task inputs."
            )

        from src.utils.config_manager import get_config_manager
        config = get_config_manager(client_id=client_id)

        # Map sheet_type to ConfigManager keys
        if sheet_type == 'keywords':
            sheet_id = config.get_integration(
                'google_sheets.keywords_sheet_id',
                self.keywords_sheet_id  # fallback to __init__ value
            )
            tab_name = config.get_integration(
                'google_sheets.keywords_tab',
                self.keywords_sheet_tab
            )
        elif sheet_type == 'completed':
            sheet_id = config.get_integration(
                'google_sheets.completed_sheet_id',
                self.completed_sheet_id
            )
            tab_name = config.get_integration(
                'google_sheets.completed_tab',
                self.completed_sheet_tab
            )
        elif sheet_type == 'competitors':
            # Competitors tab is in the KEYWORDS sheet (same sheet_id)
            sheet_id = config.get_integration(
                'google_sheets.keywords_sheet_id',
                self.keywords_sheet_id
            )
            tab_name = config.get_integration(
                'google_sheets.competitors_tab',
                self.competitors_sheet_tab
            )
        elif sheet_type == 'ghost_update':
            # GHOST_UPDATE tab is in the KEYWORDS sheet (same sheet_id)
            sheet_id = config.get_integration(
                'google_sheets.keywords_sheet_id',
                self.keywords_sheet_id
            )
            tab_name = config.get_integration(
                'google_sheets.ghost_update_tab',
                'GHOST_UPDATE'  # Default fallback
            )
        else:
            raise ValueError(f"Unknown sheet_type: {sheet_type}. Use 'keywords', 'completed', 'competitors', or 'ghost_update'")

        logger.debug(f"[SSOT] Resolved {sheet_type} config for '{client_id}': sheet_id={sheet_id[:20]}..., tab={tab_name}")
        return sheet_id, tab_name

    @sheets_retry
    def fetch_next_keyword(self) -> Optional[Dict[str, Any]]:
        """
        Fetch the next keyword from the KEYWORDS queue sheet
        Uses HEADER NAMES instead of hardcoded indices for resilience to column changes
        Searches for first row where 'completed' column is not "YES" or "yes"

        Returns:
            Dictionary with keyword data or None if queue is empty
        """
        try:
            # Wrap tab name in single quotes if it contains spaces
            tab_name = f"'{self.keywords_sheet_tab}'" if ' ' in self.keywords_sheet_tab else self.keywords_sheet_tab

            # Read HEADER ROW first to get column mapping
            header_range = f'{tab_name}!A1:Z1'
            header_result = self.service.spreadsheets().values().get(
                spreadsheetId=self.keywords_sheet_id,
                range=header_range
            ).execute()

            headers = header_result.get('values', [[]])[0] if header_result.get('values') else []

            if not headers:
                logger.error("No headers found in KEYWORDS sheet")
                return None

            # Create column index mapping based on header names
            column_map = {header.strip().lower(): idx for idx, header in enumerate(headers)}

            # Read data rows (read enough columns to cover all headers)
            data_range = f'{tab_name}!A2:Z200'
            result = self.service.spreadsheets().values().get(
                spreadsheetId=self.keywords_sheet_id,
                range=data_range
            ).execute()

            rows = result.get('values', [])

            # Find first row where 'completed' column is not "YES"
            for i, row in enumerate(rows, start=2):
                # Ensure row has enough columns
                while len(row) < len(headers):
                    row.append('')

                # Get 'completed' column value by header name
                completed_idx = column_map.get('completed')
                if completed_idx is None:
                    logger.error("'completed' column not found in sheet headers")
                    return None

                completed = row[completed_idx].strip().upper() if len(row) > completed_idx and row[completed_idx] else ''

                if completed != 'YES':
                    # Build output using header names (fallback to index if header missing)
                    primary_keyword = row[column_map.get('primary keyword', 5)] if column_map.get('primary keyword') is not None else row[5] if len(row) > 5 else ''

                    logger.info(f"Fetched keyword from KEYWORDS sheet row {i}: {primary_keyword} (completed={completed})")

                    # Epic 9: Read cluster metadata columns
                    # FIXED indices based on actual test_farsi sheet structure:
                    # Column K (index 10): topic cluster
                    # Column L (index 11): content type
                    # Column N (index 13): pillar page id
                    topic_cluster_idx = column_map.get('topic cluster', column_map.get('topic_cluster', 10))
                    content_type_idx = column_map.get('content type', 11)       # Column L (index 11)
                    pillar_page_id_idx = column_map.get('pillar page id', 13)   # Column N (index 13)

                    # ═══════════════════════════════════════════════════════════════
                    # Epic 18 Phase 2.2 FIX: Use flexible header matching with fallbacks
                    # Headers may have various formats: "Keywords", "Keywords / LSI Keywords", etc.
                    # ═══════════════════════════════════════════════════════════════
                    def get_col(primary_key: str, fallback_keys: list = None, default_idx: int = None) -> str:
                        """Get column value with flexible header matching"""
                        # Try primary key first
                        idx = column_map.get(primary_key)
                        # Try fallback keys
                        if idx is None and fallback_keys:
                            for fallback in fallback_keys:
                                idx = column_map.get(fallback)
                                if idx is not None:
                                    break
                        # Use default index if still not found
                        if idx is None:
                            idx = default_idx
                        # Return value or empty string
                        if idx is not None and len(row) > idx:
                            return row[idx]
                        return ''

                    return {
                        'row_number': i,
                        # Column A: Blog Title (multiple possible header names)
                        'pillar_page': get_col('pillar page', ['blog title / pillar page', 'blog title', 'title'], 0),
                        # Column B: Cluster (legacy field, may have different names)
                        'cluster': get_col('cluster', ['cluster (legacy)', 'topic cluster'], 1),
                        # Column C: Intent
                        'intent': get_col('intent', ['search intent'], 2),
                        # Column D: Style
                        'style': get_col('in the style of', ['style', 'content style'], 3),
                        # Column E: LSI Keywords (FIXED: was missing "keywords / lsi keywords")
                        'keywords': get_col('keywords', ['keywords / lsi keywords', 'lsi keywords', 'lsi_keywords'], 4),
                        'primary_keyword': primary_keyword,
                        # Column G: Category ID
                        'category_id': get_col('category id', ['category'], 6),
                        # Column H: Author
                        'author': get_col('author id/name', ['author', 'author id'], 7),
                        # Column I: Word Count
                        'word_count': get_col('word count', ['wordcount', 'target wordcount'], 8),
                        # Column J: Image Number
                        'image_no': get_col('image no.', ['image no', 'images'], 9),
                        # Legacy columns (may not exist in all sheets)
                        'cta_url': get_col('call to action url', ['cta url', 'cta'], None),
                        'customer_offer': get_col('customer offer/ brand view', ['customer offer'], None),
                        'completed': row[completed_idx] if len(row) > completed_idx else '',
                        # Epic 9: Topical Clustering metadata (K, L, M columns)
                        'topic_cluster': row[topic_cluster_idx] if len(row) > topic_cluster_idx else '',
                        'content_type': row[content_type_idx] if len(row) > content_type_idx else 'Spoke',  # Default to Spoke
                        'pillar_page_id': row[pillar_page_id_idx] if len(row) > pillar_page_id_idx else '',
                        # Epic 18: Language support for multi-language content
                        'language': get_col('language', ['lang', 'output language'], 17) or 'en'
                    }

            logger.info("No pending keywords found in KEYWORDS queue sheet")
            return None

        except HttpError as e:
            logger.error(f"Google Sheets API error while fetching from KEYWORDS sheet: {str(e)}")
            return None
        except Exception as e:
            logger.error(f"Failed to fetch keyword from KEYWORDS sheet: {str(e)}")
            return None

    @sheets_retry
    def update_row_status(
        self,
        row_number: int,
        status_data: Dict[str, Any],
        sheet_type: str = 'keywords',
        client_id: str = None
    ) -> bool:
        """
        Update status columns for a specific row

        Epic 18 Phase 2.2: SSOT refactor - requires client_id for multi-tenant safety.

        Args:
            row_number: Row number to update (1-based)
            status_data: Dictionary with column updates
            sheet_type: 'keywords' (queue) or 'completed' (database)
            client_id: Client ID for SSOT sheet resolution (REQUIRED)

        Returns:
            True if update successful

        Raises:
            ValueError: If client_id not provided (SSOT guardrail)
        """
        try:
            # SSOT: Resolve sheet config from ConfigManager (not cached self.* values)
            spreadsheet_id, sheet_name = self._resolve_sheet_config(client_id, sheet_type)

            updates = []

            # Map status data to column updates
            # ✅ FIXED 2025-11-09: Corrected based on actual Google Sheets structure
            column_map = {
                'completed': 'M',  # Column M (KEYWORDS sheet: "completed")
                'word_count': 'I',  # Column I (KEYWORDS sheet: "Word count")
                # Note: KEYWORDS sheet only has 13 columns (A-M)
                # The following fields are for COMPLETED sheet or future features:
                'ga4_views': 'AC',  # Column AC (COMPLETED sheet - Week 10)
                'search_clicks': 'AD',  # Column AD (COMPLETED sheet - Week 10)
                'search_impressions': 'AE',  # Column AE (COMPLETED sheet - Week 10)
                'ranking_position': 'AF',  # Column AF (COMPLETED sheet - Week 10)
                'voice_audio_url': 'AG',  # Column AG (COMPLETED sheet - Week 10)
                'last_analytics_update': 'AH'  # Column AH (COMPLETED sheet - Week 10)
            }

            for field, column in column_map.items():
                if field in status_data:
                    value = status_data[field]

                    # Format datetime values
                    if isinstance(value, datetime):
                        value = value.strftime('%Y-%m-%d %H:%M:%S')

                    updates.append({
                        'range': f'{sheet_name}!{column}{row_number}',
                        'values': [[str(value)]]
                    })

            if updates:
                # Batch update
                body = {
                    'valueInputOption': 'RAW',
                    'data': updates
                }

                result = self.service.spreadsheets().values().batchUpdate(
                    spreadsheetId=spreadsheet_id,
                    body=body
                ).execute()

                logger.success(
                    f"Updated row {row_number} in {sheet_type.upper()} sheet with {result.get('totalUpdatedCells', 0)} cells (client: {client_id})"
                )
                return True

            return False

        except ValueError as e:
            # SSOT violation - re-raise to fail loudly
            raise
        except HttpError as e:
            logger.error(f"Google Sheets API error while updating {sheet_type} sheet: {str(e)}")
            return False
        except Exception as e:
            logger.error(f"Failed to update row status in {sheet_type} sheet: {str(e)}")
            return False

    def get_keyword_queue(self, limit: int = 10) -> List[Dict[str, Any]]:
        """
        Get multiple keywords from the queue

        Args:
            limit: Maximum number of keywords to fetch

        Returns:
            List of keyword dictionaries
        """
        keywords = []

        for _ in range(limit):
            keyword = self.fetch_next_keyword()
            if keyword:
                keywords.append(keyword)

                # Mark as in-progress to avoid duplicates
                self.update_row_status(
                    keyword['row_number'],
                    {'completed': 'IN_PROGRESS'}
                )

        logger.info(f"Fetched {len(keywords)} keywords from queue")
        return keywords

    def get_cluster_articles(
        self,
        cluster_name: str,
        content_type: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """
        Get all articles in a specific cluster

        Args:
            cluster_name: Topic cluster name
            content_type: Optional filter by Hub/Spoke

        Returns:
            List of articles in the cluster
        """
        try:
            # Read all data
            range_name = f'{self.sheet_name}!A2:L200'
            result = self.service.spreadsheets().values().get(
                spreadsheetId=self.spreadsheet_id,
                range=range_name
            ).execute()

            rows = result.get('values', [])
            cluster_articles = []

            for i, row in enumerate(rows, start=2):
                # Ensure row has enough columns
                while len(row) < 12:
                    row.append('')

                # Check cluster (Column K, index 10)
                if len(row) > 10 and row[10] == cluster_name:
                    # Check content type if specified (Column L, index 11)
                    if content_type and len(row) > 11 and row[11] != content_type:
                        continue

                    cluster_articles.append({
                        'row_number': i,
                        'blog_title': row[0],
                        'url': row[4] if len(row) > 4 else '',
                        'topic_cluster': row[10],
                        'content_type': row[11] if len(row) > 11 else ''
                    })

            logger.info(f"Found {len(cluster_articles)} articles in cluster '{cluster_name}'")
            return cluster_articles

        except Exception as e:
            logger.error(f"Failed to get cluster articles: {str(e)}")
            return []

    def get_analytics_data(self, row_number: int) -> Dict[str, Any]:
        """
        Get analytics data for a specific article (Week 10)

        Args:
            row_number: Row number to fetch

        Returns:
            Dictionary with analytics data
        """
        try:
            # Read analytics columns AC-AH
            range_name = f'{self.sheet_name}!AC{row_number}:AH{row_number}'
            result = self.service.spreadsheets().values().get(
                spreadsheetId=self.spreadsheet_id,
                range=range_name
            ).execute()

            values = result.get('values', [[]])[0] if result.get('values') else []

            return {
                'ga4_views': int(values[0]) if len(values) > 0 and values[0] else 0,
                'search_clicks': int(values[1]) if len(values) > 1 and values[1] else 0,
                'search_impressions': int(values[2]) if len(values) > 2 and values[2] else 0,
                'ranking_position': float(values[3]) if len(values) > 3 and values[3] else 0.0,
                'voice_audio_url': values[4] if len(values) > 4 else '',
                'last_analytics_update': values[5] if len(values) > 5 else ''
            }

        except Exception as e:
            logger.error(f"Failed to get analytics data: {str(e)}")
            return {}

    def batch_update_analytics(
        self,
        analytics_updates: List[Tuple[int, Dict[str, Any]]]
    ) -> bool:
        """
        Batch update analytics data for multiple rows (Week 10)

        Args:
            analytics_updates: List of (row_number, analytics_data) tuples

        Returns:
            True if update successful
        """
        try:
            updates = []

            for row_number, analytics_data in analytics_updates:
                # Add timestamp
                analytics_data['last_analytics_update'] = datetime.now().strftime('%Y-%m-%d %H:%M')

                # Create update requests
                column_values = [
                    ('AC', analytics_data.get('ga4_views', 0)),
                    ('AD', analytics_data.get('search_clicks', 0)),
                    ('AE', analytics_data.get('search_impressions', 0)),
                    ('AF', analytics_data.get('ranking_position', 0)),
                    ('AG', analytics_data.get('voice_audio_url', '')),
                    ('AH', analytics_data.get('last_analytics_update', ''))
                ]

                for column, value in column_values:
                    updates.append({
                        'range': f'{self.sheet_name}!{column}{row_number}',
                        'values': [[str(value)]]
                    })

            if updates:
                body = {
                    'valueInputOption': 'RAW',
                    'data': updates
                }

                result = self.service.spreadsheets().values().batchUpdate(
                    spreadsheetId=self.spreadsheet_id,
                    body=body
                ).execute()

                logger.success(
                    f"Batch updated {len(analytics_updates)} rows with analytics data"
                )
                return True

            return False

        except Exception as e:
            logger.error(f"Failed to batch update analytics: {str(e)}")
            return False

    @sheets_retry
    def fetch_all_articles(self, client_id: str = None) -> List[Dict[str, Any]]:
        """
        Fetch all completed articles from the COMPLETED database sheet for internal linking
        This method is used by Task 16 to get available articles for linking

        Epic 18 Phase 2.3: SSOT refactor for READ operations - accepts client_id for
        multi-tenant safety. When client_id is provided, resolves sheet config from
        ConfigManager instead of using cached __init__ values.

        Args:
            client_id: Client ID for SSOT sheet resolution (recommended for multi-tenant)
                       If None, falls back to cached self.* values for backwards compatibility

        Returns:
            List of dictionaries containing article data with columns:
            - row_number: Row number in sheet
            - blog_title: Article title (Column A)
            - primary_keyword: Main keyword (Column B)
            - url: WordPress URL (Column E)
            - completed: Completion status (Column F)
            - topic_cluster: Cluster name (Column K)
            - content_type: Hub/Spoke (Column L)
            - pillar_id: Pillar identifier (Column M)
            - link_count: Number of times linked (Column O)
        """
        try:
            # Epic 18 Phase 2.3: SSOT for READ operations
            # If client_id provided, resolve sheet config fresh from ConfigManager
            # Otherwise fall back to cached values for backwards compatibility
            if client_id:
                sheet_id, tab_name = self._resolve_sheet_config(client_id, 'completed')
                logger.debug(f"[SSOT] fetch_all_articles using client '{client_id}': sheet={sheet_id[:20]}..., tab={tab_name}")
            else:
                sheet_id = self.completed_sheet_id
                tab_name = self.completed_sheet_tab
                logger.debug(f"[SSOT] fetch_all_articles using cached config (no client_id)")

            # Read from COMPLETED sheet, columns A-O (includes linking columns M and O)
            range_name = f'{tab_name}!A2:O200'
            result = self.service.spreadsheets().values().get(
                spreadsheetId=sheet_id,
                range=range_name
            ).execute()

            rows = result.get('values', [])
            articles = []

            for i, row in enumerate(rows, start=2):
                # Ensure row has enough columns
                while len(row) < 15:
                    row.append('')

                # Only include completed articles (Column F = "YES")
                completed = row[5].upper() if len(row) > 5 and row[5] else ''

                # Include article if it's completed and has a URL
                if completed == 'YES' and len(row) > 4 and row[4]:
                    # ✅ BUG #36 FIX: Strip whitespace/newlines from URL to prevent validation mismatches
                    url = row[4].strip() if len(row) > 4 and row[4] else ''

                    # Extract slug from URL for internal link validation
                    slug = ''
                    if url:
                        # Extract slug from URL (last part after final /)
                        slug = url.rstrip('/').split('/')[-1] if '/' in url else ''

                    articles.append({
                        'row_number': i,
                        'blog_title': row[0].strip() if len(row) > 0 and row[0] else '',
                        'primary_keyword': row[1].strip() if len(row) > 1 and row[1] else '',
                        'url': url,
                        'slug': slug,  # ✅ NEW: Add slug field for Task 17.5 validation
                        'completed': row[5] if len(row) > 5 else '',
                        # ✅ EPIC 9 FIX: Corrected column indices to match actual COMPLETED sheet structure
                        # Column I (index 8): "Topic Cluster"
                        # Column J (index 9): "Content Type"
                        # Column K (index 10): "Pillar Page ID"
                        'topic_cluster': row[8] if len(row) > 8 else '',   # Column I (was row[10])
                        'content_type': row[9] if len(row) > 9 else '',    # Column J (was row[11])
                        'pillar_id': row[10] if len(row) > 10 else '',     # Column K (was row[12])
                        'link_count': int(row[14]) if len(row) > 14 and row[14] and row[14].isdigit() else 0  # Column O
                    })

            logger.info(f"Fetched {len(articles)} completed articles for internal linking (client: {client_id or 'default'})")
            return articles

        except HttpError as e:
            logger.error(f"Google Sheets API error while fetching articles (client: {client_id or 'default'}): {str(e)}")
            return []
        except Exception as e:
            logger.error(f"Failed to fetch all articles (client: {client_id or 'default'}): {str(e)}")
            return []

    @sheets_retry
    def update_link_count(self, row_number: int, client_id: str = None) -> bool:
        """
        Increment the link count for an article in COMPLETED sheet (Column O)

        Epic 18 Phase 2.2: SSOT refactor - requires client_id for multi-tenant safety.

        Args:
            row_number: Row number of the article that was linked to
            client_id: Client ID for SSOT sheet resolution (REQUIRED)

        Returns:
            True if update successful

        Raises:
            ValueError: If client_id not provided (SSOT guardrail)
        """
        try:
            # SSOT: Resolve sheet config from ConfigManager (not cached self.* values)
            sheet_id, tab_name = self._resolve_sheet_config(client_id, 'completed')

            # Get current link count from COMPLETED sheet
            range_name = f'{tab_name}!O{row_number}'
            result = self.service.spreadsheets().values().get(
                spreadsheetId=sheet_id,
                range=range_name
            ).execute()

            current_count = 0
            values = result.get('values', [])
            if values and values[0]:
                try:
                    current_count = int(values[0][0])
                except (ValueError, IndexError):
                    current_count = 0

            # Increment and update
            new_count = current_count + 1
            update_result = self.service.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=range_name,
                valueInputOption='RAW',
                body={'values': [[str(new_count)]]}
            ).execute()

            logger.debug(f"Updated link count in COMPLETED sheet for row {row_number}: {current_count} -> {new_count} (client: {client_id})")
            return True

        except ValueError as e:
            # SSOT violation - re-raise to fail loudly
            raise
        except Exception as e:
            logger.error(f"Failed to update link count in COMPLETED sheet: {str(e)}")
            return False

    @sheets_retry
    def add_to_completed_database(self, article_data: Dict[str, Any], client_id: str = None) -> bool:
        """
        Add a completed article to the COMPLETED database sheet

        This method appends a new row with the completed article data.
        Used after successful workflow execution and publishing.

        Epic 18 Phase 2.2: SSOT refactor - requires client_id for multi-tenant safety.
        ✅ FIX 2025-12-10: Now checks for existing URL before inserting to prevent duplicates.

        Args:
            article_data: Dictionary with article information containing:
                - blog_title: Article title (Column A)
                - primary_keyword: Main keyword (Column B)
                - lsi_keywords: LSI keywords (Column C)
                - summary: Article summary (Column D)
                - url: WordPress URL (Column E)
                - internal_links: Number of internal links (Column G)
                - external_links: Number of external links (Column H)
                - word_count: Total word count (Column I)
                - publish_date: Publication date (Column J)
                - topic_cluster: Cluster name (Column K)
                - content_type: Hub/Spoke (Column L)
                - pillar_id: Pillar identifier (Column M)
                - wordpress_id: WordPress post ID (Column N)
                - quality_score: Quality score (Column O)
            client_id: Client ID for SSOT sheet resolution (REQUIRED)

        Returns:
            True if successfully added to COMPLETED sheet

        Raises:
            ValueError: If client_id not provided (SSOT guardrail)
        """
        try:
            # SSOT: Resolve sheet config from ConfigManager (not cached self.* values)
            sheet_id, tab_name = self._resolve_sheet_config(client_id, 'completed')

            # ✅ FIX 2025-12-10: Check if URL already exists to prevent duplicates
            url = article_data.get('url', '')
            if url:
                existing = self.fetch_article_by_url(url)
                if existing:
                    logger.warning(f"[add_to_completed_database] URL already exists in COMPLETED sheet (row {existing.get('row_number')}): {url}")
                    logger.info("[add_to_completed_database] Updating existing row instead of creating duplicate")
                    # Update existing row instead of creating duplicate
                    # SSOT: Pass client_id to nested call
                    return self.update_completed_last_updated(
                        url=url,
                        update_data={
                            'word_count': article_data.get('word_count', 0),
                            'internal_links': article_data.get('internal_links', 0),
                            'quality_score': article_data.get('quality_score', 0)
                        },
                        client_id=client_id
                    )

            # ✅ FIXED 2025-11-09: Updated to match actual COMPLETED sheet structure (26 columns A-Z)
            # Prepare row data for all 26 columns based on actual sheet structure
            row_data = [
                article_data.get('blog_title', ''),                          # A: Blog Title
                article_data.get('primary_keyword', ''),                     # B: Primary Keyword
                article_data.get('lsi_keywords', ''),                        # C: Keywords (LSI)
                article_data.get('summary', ''),                             # D: Summary
                article_data.get('url', ''),                                 # E: URL
                'YES',                                                        # F: Completed
                article_data.get('id', ''),                                  # G: ID (blank or UUID)
                article_data.get('wordpress_id', ''),                        # H: WordPress ID
                article_data.get('topic_cluster', ''),                       # I: Topic Cluster
                article_data.get('content_type', 'Article'),                 # J: Content Type
                article_data.get('pillar_id', ''),                           # K: Pillar Page ID
                str(article_data.get('word_count', 0)),                      # L: Word Count
                str(article_data.get('internal_links', 0)),                  # M: Internal Links Count
                str(article_data.get('incoming_links', 0)),                  # N: Incoming Links Count
                article_data.get('embedding_hash', ''),                      # O: Embedding Hash
                article_data.get('semantic_keywords', article_data.get('lsi_keywords', '')),  # P: Semantic Keywords
                article_data.get('publish_date', datetime.now().strftime('%Y-%m-%d')),  # Q: Publish Date
                datetime.now().strftime('%Y-%m-%d'),                         # R: Last Updated
                article_data.get('last_audit_date', ''),                     # S: Last Audit Date
                str(article_data.get('quality_score', 0)),                   # T: Health Score
                article_data.get('orphan_status', 'No'),                     # U: Orphan Status
                str(article_data.get('broken_links', 0)),                    # V: Broken Links Count
                article_data.get('status', 'publish'),                       # W: Status
                article_data.get('related_articles', ''),                    # X: Related Article IDs
                article_data.get('priority_score', ''),                      # Y: Priority Score
                article_data.get('notes', 'Auto-generated by DirectDrive Content Engine v5')  # Z: Notes
            ]

            # Append to COMPLETED sheet (now all 26 columns)
            range_name = f'{tab_name}!A:Z'
            body = {
                'values': [row_data]
            }

            result = self.service.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range=range_name,
                valueInputOption='RAW',
                insertDataOption='INSERT_ROWS',
                body=body
            ).execute()

            logger.success(
                f"Added article '{article_data.get('blog_title', '')}' to COMPLETED database sheet (client: {client_id})"
            )
            return True

        except ValueError as e:
            # SSOT violation - re-raise to fail loudly
            raise
        except HttpError as e:
            logger.error(f"Google Sheets API error while adding to COMPLETED sheet: {str(e)}")
            return False
        except Exception as e:
            logger.error(f"Failed to add article to COMPLETED database: {str(e)}")
            return False

    def get_sheet_stats(self) -> Dict[str, Any]:
        """
        Get statistics about the Google Sheet

        Returns:
            Dictionary with sheet statistics
        """
        try:
            # Read all data
            range_name = f'{self.sheet_name}!A2:L200'
            result = self.service.spreadsheets().values().get(
                spreadsheetId=self.spreadsheet_id,
                range=range_name
            ).execute()

            rows = result.get('values', [])

            # Calculate statistics
            stats = {
                'total_articles': len(rows),
                'completed': 0,
                'in_progress': 0,
                'pending': 0,
                'clusters': {},
                'content_types': {'Hub': 0, 'Spoke': 0}
            }

            for row in rows:
                # Completed status (Column F, index 5)
                if len(row) > 5:
                    status = row[5].upper() if row[5] else ''
                    if status == 'YES':
                        stats['completed'] += 1
                    elif status == 'IN_PROGRESS':
                        stats['in_progress'] += 1
                    else:
                        stats['pending'] += 1

                # Cluster (Column K, index 10)
                if len(row) > 10 and row[10]:
                    cluster = row[10]
                    stats['clusters'][cluster] = stats['clusters'].get(cluster, 0) + 1

                # Content type (Column L, index 11)
                if len(row) > 11 and row[11]:
                    content_type = row[11]
                    if content_type in stats['content_types']:
                        stats['content_types'][content_type] += 1

            return stats

        except Exception as e:
            logger.error(f"Failed to get sheet stats: {str(e)}")
            return {}

    @sheets_retry
    def fetch_competitors(self, client_id: str = None) -> List[tuple[str, bool]]:
        """
        Fetch all competitor domains from COMPETITORS sheet with whitelist flags.

        Epic 18 Batch 1.5: Supports per-client competitor loading.

        Args:
            client_id: Optional client ID to load per-client config. If None, uses global settings.

        Returns:
            List of tuples (domain, is_whitelist) where is_whitelist=True means domain should NOT be filtered
        """
        try:
            # Epic 18 Batch 1.5: Per-client configuration
            if client_id:
                from src.utils.config_manager import get_config_manager
                config = get_config_manager(client_id=client_id)

                # Get per-client sheet config from profile.yaml
                competitors_tab = config.get_integration(
                    'google_sheets.competitors_tab',
                    self.competitors_sheet_tab  # fallback to global
                )
                sheet_id = config.get_integration(
                    'google_sheets.keywords_sheet_id',
                    self.keywords_sheet_id  # competitors now in keywords sheet
                )
                logger.info(f"[Epic 18] Loading competitors for client '{client_id}' from tab '{competitors_tab}'")
            else:
                # Legacy: use global settings
                competitors_tab = self.competitors_sheet_tab
                sheet_id = self.competitors_sheet_id

            # Read from COMPETITORS tab, Columns C (Website) and G (Is_Whitelist)
            # NOTE: No row limit - reads ALL rows from row 2 onwards
            range_name = f'{competitors_tab}!C2:G'
            result = self.service.spreadsheets().values().get(
                spreadsheetId=sheet_id,
                range=range_name
            ).execute()

            rows = result.get('values', [])

            # Extract URLs and whitelist flags
            competitors = []
            for row in rows:
                if row and row[0]:  # Column C (Website URL)
                    url = row[0].strip()
                    # Extract domain from full URL
                    domain = self._extract_domain_from_url(url)

                    # Column G (Is_Whitelist) - index 4 in range starting from C
                    is_whitelist = False
                    if len(row) > 4 and row[4]:  # G is 5th column from C
                        whitelist_value = row[4].strip().upper()
                        is_whitelist = whitelist_value == 'TRUE'

                    if domain:
                        competitors.append((domain, is_whitelist))

            whitelist_count = sum(1 for _, is_wl in competitors if is_wl)
            competitor_count = len(competitors) - whitelist_count

            logger.info(f"Fetched {len(competitors)} domains from COMPETITORS sheet: {whitelist_count} whitelisted, {competitor_count} competitors")
            return competitors

        except HttpError as e:
            logger.error(f"Google Sheets API error while fetching competitors: {str(e)}")
            return []
        except Exception as e:
            logger.error(f"Failed to fetch competitors: {str(e)}")
            return []

    def fetch_all_competitors(self) -> List[Dict[str, Any]]:
        """
        Fetch all competitor data from COMPETITORS sheet

        Returns:
            List of dictionaries with full competitor information

        Sheet Structure:
            A: # (row number)
            B: Company Name
            C: Website (URL)
            D: Services
            E: Location
            F: Contact Info
        """
        try:
            # Read all columns from COMPETITORS tab
            range_name = f'{self.competitors_sheet_tab}!A2:F100'
            result = self.service.spreadsheets().values().get(
                spreadsheetId=self.competitors_sheet_id,
                range=range_name
            ).execute()

            rows = result.get('values', [])
            competitors = []

            for i, row in enumerate(rows, start=2):
                # Ensure row has enough columns
                while len(row) < 6:
                    row.append('')

                # Only include if company name and website exist (columns B and C)
                if len(row) > 2 and row[1] and row[2]:
                    website_url = row[2].strip()
                    domain = self._extract_domain_from_url(website_url)

                    competitors.append({
                        'row_number': i,
                        'company_name': row[1] if len(row) > 1 else '',
                        'website': website_url,
                        'domain': domain,
                        'services': row[3] if len(row) > 3 else '',
                        'location': row[4] if len(row) > 4 else '',
                        'contact_info': row[5] if len(row) > 5 else ''
                    })

            logger.info(f"Fetched {len(competitors)} full competitor records")
            return competitors

        except HttpError as e:
            logger.error(f"Google Sheets API error while fetching competitor data: {str(e)}")
            return []
        except Exception as e:
            logger.error(f"Failed to fetch competitor data: {str(e)}")
            return []

    def add_competitors(self, competitors: List[Dict[str, str]], client_id: str = None) -> bool:
        """
        Add new competitors to COMPETITORS sheet

        Epic 18 Phase 2.2: SSOT refactor - requires client_id for multi-tenant safety.

        Args:
            competitors: List of dictionaries with competitor data:
                - domain: str (required)
                - company_name: str (optional)
                - service_type: str (optional)
                - region: str (optional)
            client_id: Client ID for SSOT sheet resolution (REQUIRED)

        Returns:
            True if successfully added

        Raises:
            ValueError: If client_id not provided (SSOT guardrail)

        Sheet Structure:
            A: # (row number - auto-numbered, leave empty)
            B: Company Name
            C: Website (URL)
            D: Services
            E: Location
            F: Contact Info
        """
        try:
            # SSOT: Resolve sheet config from ConfigManager (not cached self.* values)
            sheet_id, tab_name = self._resolve_sheet_config(client_id, 'competitors')

            # Prepare rows for batch insert (matching sheet structure A:F)
            rows = []
            for comp in competitors:
                # Extract domain and format as URL
                domain = comp.get('domain', '')
                website_url = f"https://{domain}" if domain and not domain.startswith('http') else domain

                row = [
                    '',  # Column A: # (auto-numbered by sheets)
                    comp.get('company_name', ''),  # Column B: Company Name
                    website_url,  # Column C: Website (URL)
                    comp.get('service_type', 'Logistics'),  # Column D: Services
                    comp.get('region', 'Iraq'),  # Column E: Location
                    'Auto-discovered'  # Column F: Contact Info
                ]
                rows.append(row)

            if not rows:
                logger.warning("No competitors to add")
                return False

            # Append to COMPETITORS sheet (Columns A-F)
            range_name = f'{tab_name}!A:F'
            body = {
                'values': rows
            }

            result = self.service.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range=range_name,
                valueInputOption='RAW',
                insertDataOption='INSERT_ROWS',
                body=body
            ).execute()

            logger.success(
                f"Added {len(rows)} new competitors to COMPETITORS sheet (client: {client_id})"
            )
            return True

        except ValueError as e:
            # SSOT violation - re-raise to fail loudly
            raise
        except HttpError as e:
            logger.error(f"Google Sheets API error while adding competitors: {str(e)}")
            return False
        except Exception as e:
            logger.error(f"Failed to add competitors: {str(e)}")
            return False

    def update_competitor_status(self, domain: str, status: str, client_id: str = None) -> bool:
        """
        Update the status of a competitor (ACTIVE/INACTIVE)

        Epic 18 Phase 2.2: SSOT refactor - requires client_id for multi-tenant safety.

        Args:
            domain: Competitor domain to update
            status: New status (ACTIVE or INACTIVE)
            client_id: Client ID for SSOT sheet resolution (REQUIRED)

        Returns:
            True if update successful

        Raises:
            ValueError: If client_id not provided (SSOT guardrail)
        """
        try:
            # SSOT: Resolve sheet config from ConfigManager (not cached self.* values)
            sheet_id, tab_name = self._resolve_sheet_config(client_id, 'competitors')

            # Find the row with this domain
            range_name = f'{tab_name}!A2:A100'
            result = self.service.spreadsheets().values().get(
                spreadsheetId=sheet_id,
                range=range_name
            ).execute()

            rows = result.get('values', [])

            # Find matching row
            row_number = None
            for i, row in enumerate(rows, start=2):
                if row and row[0] == domain:
                    row_number = i
                    break

            if not row_number:
                logger.warning(f"Competitor domain '{domain}' not found")
                return False

            # Update status (Column G)
            update_range = f'{tab_name}!G{row_number}'
            self.service.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=update_range,
                valueInputOption='RAW',
                body={'values': [[status]]}
            ).execute()

            logger.success(f"Updated competitor '{domain}' status to {status} (client: {client_id})")
            return True

        except ValueError as e:
            # SSOT violation - re-raise to fail loudly
            raise
        except Exception as e:
            logger.error(f"Failed to update competitor status: {str(e)}")
            return False

    def _extract_domain_from_url(self, url: str) -> str:
        """
        Extract clean domain from URL

        Args:
            url: Full URL (e.g., "https://silkroad-iraq.com/" or "www.example.com")

        Returns:
            Clean domain (e.g., "silkroad-iraq.com")
        """
        from urllib.parse import urlparse

        if not url:
            return ""

        # Add scheme if missing
        if not url.startswith(('http://', 'https://')):
            url = 'https://' + url

        try:
            parsed = urlparse(url)
            domain = parsed.netloc.lower()

            # Remove www. prefix if present
            if domain.startswith('www.'):
                domain = domain[4:]

            return domain

        except Exception as e:
            logger.warning(f"Failed to parse URL '{url}': {e}")
            return ""

    def update_article_status(self, row_number: int, status_data: Dict[str, Any], client_id: str = None) -> bool:
        """
        Update article status in COMPLETED sheet after WordPress publishing (Task 18)

        This is a convenience wrapper around update_row_status() specifically for
        updating the COMPLETED sheet with WordPress publishing data.

        Epic 18 Phase 2.2: SSOT refactor - requires client_id for multi-tenant safety.

        Args:
            row_number: Row number in COMPLETED sheet to update (1-based)
            status_data: Dictionary with article status updates
                Supported fields:
                - wordpress_url: Published article URL
                - publish_status: WordPress status (draft/publish)
                - seo_score: SEO quality score (e.g., "81.4%")
                - seo_grade: SEO letter grade (A+/A/B+/etc.)
                - wordpress_id: WordPress post ID
                - word_count: Total word count
                - publish_date: Publication timestamp
                - quality_score: Overall quality score
            client_id: Client ID for SSOT sheet resolution (REQUIRED)

        Returns:
            True if update successful, False otherwise

        Raises:
            ValueError: If client_id not provided (SSOT guardrail)

        Example:
            >>> sheets_client = GoogleSheetsClient()
            >>> updates = {
            ...     'wordpress_url': 'https://example.com/post',
            ...     'publish_status': 'publish',
            ...     'seo_score': '81.4%',
            ...     'seo_grade': 'A'
            ... }
            >>> sheets_client.update_article_status(15, updates, client_id='test_farsi')
            True
        """
        logger.info(f"Updating article status for row {row_number} in COMPLETED sheet (client: {client_id})")

        # SSOT: Pass client_id through to update_row_status()
        return self.update_row_status(
            row_number=row_number,
            status_data=status_data,
            sheet_type='completed',
            client_id=client_id
        )

    # ========================================================================
    # GHOST UPDATE MODE - Methods for updating ghost articles (Epic-16.5)
    # ========================================================================

    @sheets_retry
    def fetch_next_ghost(self) -> Optional[Dict[str, Any]]:
        """
        Fetch next pending ghost URL from GHOST_UPDATE tab in KEYWORDS sheet.

        Returns:
            dict with ghost article data including:
                - url: Target WordPress URL
                - keyword: Primary keyword
                - title: Original title
                - priority: High/Medium/Low
                - row_number: Row in GHOST_UPDATE tab (for marking complete)
            Or None if no pending ghosts
        """
        try:
            # Read from GHOST_UPDATE tab (Columns A-L, includes Epic 9 metadata + LSI Keywords)
            range_name = 'GHOST_UPDATE!A2:L200'
            result = self.service.spreadsheets().values().get(
                spreadsheetId=self.keywords_sheet_id,
                range=range_name
            ).execute()

            rows = result.get('values', [])

            # Find first row with Status = "Pending"
            for i, row in enumerate(rows, start=2):
                # Ensure row has enough columns
                while len(row) < 8:
                    row.append('')

                status = row[3].strip() if len(row) > 3 and row[3] else ''

                if status.lower() == 'pending':
                    ghost = {
                        'url': row[0].strip() if row[0] else '',
                        'keyword': row[1].strip() if len(row) > 1 and row[1] else '',
                        'title': row[2].strip() if len(row) > 2 and row[2] else '',
                        'priority': row[4].strip() if len(row) > 4 and row[4] else 'Medium',
                        'row_number': i,
                        # Epic 9 metadata (Columns I, J, K = indices 8, 9, 10)
                        'topic_cluster': row[8].strip() if len(row) > 8 and row[8] else '',
                        'content_type': row[9].strip() if len(row) > 9 and row[9] else 'Spoke',
                        'pillar_page_id': row[10].strip() if len(row) > 10 and row[10] else '',
                        # Bug #7 FIX: LSI Keywords (Column L = index 11)
                        'lsi_keywords': row[11].strip() if len(row) > 11 and row[11] else ''
                    }

                    if ghost['url']:
                        logger.info(f"Found pending ghost: {ghost['url'][:60]}... (Row {i})")
                        return ghost

            logger.info("No pending ghost URLs in queue")
            return None

        except HttpError as e:
            logger.error(f"Google Sheets API error fetching ghost: {str(e)}")
            return None
        except Exception as e:
            logger.error(f"Failed to fetch next ghost: {str(e)}")
            return None

    @sheets_retry
    def mark_ghost_completed(self, row_number: int, notes: str = '', client_id: str = None) -> bool:
        """
        Mark a ghost URL as completed in GHOST_UPDATE tab.

        Args:
            row_number: Row number in GHOST_UPDATE tab
            notes: Optional notes about the update
            client_id: Epic 18 SSOT - Required for multi-tenant write safety

        Returns:
            True if successfully updated
        """
        try:
            from datetime import datetime

            # Epic 18 Phase 2.2: SSOT - resolve sheet config fresh for multi-tenant safety
            sheet_id, tab_name = self._resolve_sheet_config(client_id, sheet_type='ghost_update')

            # Update Status (Column D) and Completed_At (Column F)
            completed_at = datetime.now().strftime('%Y-%m-%d %H:%M')

            # Batch update: Status and Completed_At
            batch_data = [
                {
                    'range': f'{tab_name}!D{row_number}',
                    'values': [['Completed']]
                },
                {
                    'range': f'{tab_name}!F{row_number}',
                    'values': [[completed_at]]
                }
            ]

            # Add notes if provided
            if notes:
                batch_data.append({
                    'range': f'{tab_name}!G{row_number}',
                    'values': [[notes]]
                })

            body = {
                'valueInputOption': 'RAW',
                'data': batch_data
            }

            self.service.spreadsheets().values().batchUpdate(
                spreadsheetId=sheet_id,
                body=body
            ).execute()

            logger.success(f"Marked ghost row {row_number} as Completed")
            return True

        except HttpError as e:
            logger.error(f"Google Sheets API error marking ghost complete: {str(e)}")
            return False
        except Exception as e:
            logger.error(f"Failed to mark ghost completed: {str(e)}")
            return False

    # ========================================================================
    # SMART ONBOARDING - Auto-Create Spreadsheet (Epic 19)
    # ========================================================================

    @sheets_retry
    def create_onboarding_spreadsheet(
        self,
        client_id: str,
        client_display_name: str,
        language_code: str = "en"
    ) -> Dict[str, str]:
        """
        Create a new Google Sheet for a freshly onboarded client.

        Epic 19: Smart Client Intelligence - 1-Click Onboarding
        This method enables true "zero config" onboarding by auto-creating
        the required Google Sheet with proper tabs and headers.

        Args:
            client_id: Client identifier (e.g., "acme_corp")
            client_display_name: Human-readable client name (e.g., "Acme Corporation")
            language_code: Primary language (en, fa, ar, ku)

        Returns:
            Dict with:
                - spreadsheet_id: The new Google Sheet ID
                - spreadsheet_url: URL to access the sheet
                - tabs_created: List of tab names created

        Example:
            >>> result = sheets_client.create_onboarding_spreadsheet(
            ...     client_id="acme_corp",
            ...     client_display_name="Acme Corporation",
            ...     language_code="en"
            ... )
            >>> print(result['spreadsheet_id'])
            '1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms'
        """
        try:
            from datetime import datetime

            lang_upper = language_code.upper()
            timestamp = datetime.now().strftime('%Y%m%d')

            # Tab names based on language
            keywords_tab = "ALL_TOPICS"
            completed_tab = f"Completed_{lang_upper}"
            competitors_tab = f"Competitors_{lang_upper}"

            # Create spreadsheet with multiple tabs
            spreadsheet_body = {
                'properties': {
                    'title': f'{client_display_name} - Content Engine ({timestamp})'
                },
                'sheets': [
                    {
                        'properties': {
                            'title': keywords_tab,
                            'gridProperties': {
                                'rowCount': 500,
                                'columnCount': 20
                            }
                        }
                    },
                    {
                        'properties': {
                            'title': completed_tab,
                            'gridProperties': {
                                'rowCount': 500,
                                'columnCount': 26
                            }
                        }
                    },
                    {
                        'properties': {
                            'title': competitors_tab,
                            'gridProperties': {
                                'rowCount': 100,
                                'columnCount': 10
                            }
                        }
                    },
                    {
                        'properties': {
                            'title': 'GHOST_UPDATE',
                            'gridProperties': {
                                'rowCount': 200,
                                'columnCount': 15
                            }
                        }
                    }
                ]
            }

            spreadsheet = self.service.spreadsheets().create(
                body=spreadsheet_body,
                fields='spreadsheetId,spreadsheetUrl'
            ).execute()

            spreadsheet_id = spreadsheet['spreadsheetId']
            spreadsheet_url = spreadsheet['spreadsheetUrl']

            logger.info(f"Created spreadsheet for {client_id}: {spreadsheet_id}")

            # Add headers to each tab
            self._add_keywords_headers(spreadsheet_id, keywords_tab)
            self._add_completed_headers(spreadsheet_id, completed_tab)
            self._add_competitors_headers(spreadsheet_id, competitors_tab)
            self._add_ghost_headers(spreadsheet_id, 'GHOST_UPDATE')

            logger.success(f"[Epic 19] Created onboarding spreadsheet for '{client_display_name}': {spreadsheet_url}")

            return {
                'spreadsheet_id': spreadsheet_id,
                'spreadsheet_url': spreadsheet_url,
                'tabs_created': [keywords_tab, completed_tab, competitors_tab, 'GHOST_UPDATE']
            }

        except HttpError as e:
            logger.error(f"Google Sheets API error creating spreadsheet: {str(e)}")
            raise
        except Exception as e:
            logger.error(f"Failed to create onboarding spreadsheet: {str(e)}")
            raise

    def _add_keywords_headers(self, spreadsheet_id: str, tab_name: str):
        """Add headers to the ALL_TOPICS (keywords) tab."""
        headers = [
            ['Blog Title / Pillar Page', 'Cluster (legacy)', 'Intent', 'In the style of',
             'Keywords / LSI Keywords', 'Primary Keyword', 'Category ID', 'Author ID/Name',
             'Word count', 'Image No.', 'topic cluster', 'Content Type', 'completed',
             'Pillar Page ID', 'Call to Action URL', 'Customer offer/ Brand View',
             'Notes', 'Language']
        ]
        self.service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f'{tab_name}!A1:R1',
            valueInputOption='RAW',
            body={'values': headers}
        ).execute()

    def _add_completed_headers(self, spreadsheet_id: str, tab_name: str):
        """Add headers to the Completed tab."""
        headers = [
            ['Blog Title', 'Primary Keyword', 'Keywords (LSI)', 'Summary', 'URL',
             'Completed', 'ID', 'WordPress ID', 'Topic Cluster', 'Content Type',
             'Pillar Page ID', 'Word Count', 'Internal Links Count', 'Incoming Links Count',
             'Embedding Hash', 'Semantic Keywords', 'Publish Date', 'Last Updated',
             'Last Audit Date', 'Health Score', 'Orphan Status', 'Broken Links Count',
             'Status', 'Related Article IDs', 'Priority Score', 'Notes']
        ]
        self.service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f'{tab_name}!A1:Z1',
            valueInputOption='RAW',
            body={'values': headers}
        ).execute()

    def _add_competitors_headers(self, spreadsheet_id: str, tab_name: str):
        """Add headers to the Competitors tab."""
        headers = [
            ['#', 'Company Name', 'Website', 'Services', 'Location',
             'Contact Info', 'Is_Whitelist', 'Status', 'Notes']
        ]
        self.service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f'{tab_name}!A1:I1',
            valueInputOption='RAW',
            body={'values': headers}
        ).execute()

    def _add_ghost_headers(self, spreadsheet_id: str, tab_name: str):
        """Add headers to the GHOST_UPDATE tab."""
        headers = [
            ['URL', 'Primary Keyword', 'Title', 'Status', 'Priority',
             'Completed_At', 'Notes', 'Error', 'Topic Cluster',
             'Content Type', 'Pillar Page ID', 'LSI Keywords']
        ]
        self.service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range=f'{tab_name}!A1:L1',
            valueInputOption='RAW',
            body={'values': headers}
        ).execute()

    def fetch_article_by_url(self, url: str) -> Optional[Dict[str, Any]]:
        """
        Find article in COMPLETED sheet by URL (Column E).

        Priority:
        1. Exact URL match (preserves trailing slash)
        2. Normalized match (if no exact match found)

        Args:
            url: Full WordPress URL of the article

        Returns:
            dict with article data including row_number, or None if not found
        """
        try:
            articles = self.fetch_all_articles()

            # First pass: Try exact URL match (preserves trailing slash)
            for article in articles:
                article_url = article.get('url', '')
                if article_url == url:
                    logger.info(f"Found article in COMPLETED sheet (exact match): {article.get('primary_keyword')} (row {article.get('row_number')})")
                    return article

            # Second pass: Try normalized match (without trailing slash)
            url_normalized = url.rstrip('/')
            for article in articles:
                article_url = article.get('url', '').rstrip('/')
                if article_url == url_normalized:
                    logger.info(f"Found article in COMPLETED sheet (normalized match): {article.get('primary_keyword')} (row {article.get('row_number')})")
                    return article

            logger.warning(f"Article not found in COMPLETED sheet: {url}")
            return None

        except Exception as e:
            logger.error(f"Failed to fetch article by URL: {str(e)}")
            return None

    @sheets_retry
    def update_completed_last_updated(self, url: str, update_data: Dict[str, Any] = None, client_id: str = None) -> bool:
        """
        Update an existing article's "Last Updated" column (R) in COMPLETED sheet.
        Used by UPDATE MODE to reflect ghost article regeneration.

        Epic 18 Phase 2.2: SSOT refactor - requires client_id for multi-tenant safety.

        Args:
            url: Full WordPress URL of the article to update
            update_data: Optional dict with additional fields to update:
                - word_count: Updated word count (Column L)
                - internal_links: Updated internal links count (Column M)
                - quality_score: Updated quality score (Column T)
            client_id: Client ID for SSOT sheet resolution (REQUIRED)

        Returns:
            True if successfully updated

        Raises:
            ValueError: If client_id not provided (SSOT guardrail)
        """
        try:
            # SSOT: Resolve sheet config from ConfigManager (not cached self.* values)
            sheet_id, tab_name = self._resolve_sheet_config(client_id, 'completed')

            from datetime import datetime

            # Find the article row by URL
            article = self.fetch_article_by_url(url)
            if not article:
                logger.warning(f"Cannot update Last Updated - article not found: {url}")
                return False

            row_number = article.get('row_number')
            if not row_number:
                logger.warning(f"No row_number for article: {url}")
                return False

            # Prepare batch update data
            last_updated = datetime.now().strftime('%Y-%m-%d')
            batch_data = [
                {
                    'range': f'{tab_name}!R{row_number}',
                    'values': [[last_updated]]
                }
            ]

            # Add optional update fields if provided
            if update_data:
                if 'word_count' in update_data:
                    batch_data.append({
                        'range': f'{tab_name}!L{row_number}',
                        'values': [[str(update_data['word_count'])]]
                    })
                if 'internal_links' in update_data:
                    batch_data.append({
                        'range': f'{tab_name}!M{row_number}',
                        'values': [[str(update_data['internal_links'])]]
                    })
                if 'quality_score' in update_data:
                    batch_data.append({
                        'range': f'{tab_name}!T{row_number}',
                        'values': [[str(update_data['quality_score'])]]
                    })

            body = {
                'valueInputOption': 'RAW',
                'data': batch_data
            }

            self.service.spreadsheets().values().batchUpdate(
                spreadsheetId=sheet_id,
                body=body
            ).execute()

            logger.success(f"Updated COMPLETED sheet row {row_number} - Last Updated: {last_updated} (client: {client_id})")
            return True

        except ValueError as e:
            # SSOT violation - re-raise to fail loudly
            raise
        except HttpError as e:
            logger.error(f"Google Sheets API error updating COMPLETED sheet: {str(e)}")
            return False
        except Exception as e:
            logger.error(f"Failed to update COMPLETED Last Updated: {str(e)}")
            return False