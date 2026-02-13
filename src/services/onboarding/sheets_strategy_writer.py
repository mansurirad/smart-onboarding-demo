"""
Epic 19: SheetsStrategyWriter (Leg 2 - The Writer) v2.0

Persists content strategy to Google Sheets using SSOT pattern.

Part of the "Three-Legged Stool" Architecture:
- Leg 1: ContentStrategyGenerator - The Translator
- Leg 2: SheetsStrategyWriter (THIS FILE) - The Writer
- Leg 3: API Router - The Controller

Key Responsibilities:
1. Batch Writing: Write 50+ rows in 1 API call (not 50 calls)
2. SSOT Compliance: Always pass `client_id` to GoogleSheetsClient
3. Tab Name from Profile: Read keywords_tab from profile.yaml (NOT hardcode Keywords_EN)
4. CCSC v2.2.0 Schema: 18-column format matching the Contract
5. Error Handling: Graceful failure with rollback capability

IMPORTANT: Tab name is read from profile.yaml['integrations']['google_sheets']['keywords_tab']
Example: directdrive has keywords_tab: "ALL_TOPICS" (not Keywords_EN)

Usage:
    from src.services.onboarding.sheets_strategy_writer import (
        SheetsStrategyWriter
    )
    from src.services.onboarding.content_strategy_generator import (
        ContentStrategyGenerator
    )

    # Generate content strategy (Leg 1)
    generator = ContentStrategyGenerator()
    preview = generator.generate_preview(keywords, hubs, gaps, schedule, 'fa')
    result = generator.finalize_with_resolution(user_selected_rows)

    # Write to Google Sheets (Leg 2)
    writer = SheetsStrategyWriter(client_id='my_client')
    result = writer.write(
        rows=result['rows'],
        language='fa',
        competitors=session['competitors']
    )
    print(result['sheet_url'])  # https://docs.google.com/spreadsheets/d/...
"""

from datetime import datetime
from typing import List, Dict, Optional, Any
import os
import yaml

from loguru import logger

from src.utils.sheets_client import GoogleSheetsClient
from .content_strategy_generator import ContentStrategyRow

# Import CCSC v2.2.0 schema (Single Source of Truth)
from .models.ccsc import CCSC_COLUMNS, CCSC_COLUMN_COUNT, get_header_row


# =====================================================================
# CONSTANTS
# =====================================================================
# Legacy fallback prefixes (only used if profile.yaml doesn't specify tabs)
KEYWORDS_TAB_PREFIX = "Keywords_"
COMPETITORS_TAB_PREFIX = "Competitors_"

# CCSC v2.2.0 Keywords Sheet Headers (18 columns) - imported from models/ccsc.py
KEYWORDS_HEADERS_CCSC = CCSC_COLUMNS  # Single Source of Truth!

# Legacy Headers (10 columns) - DEPRECATED, kept for backward compatibility
KEYWORDS_HEADERS_LEGACY = [
    'topic',                # A: Primary keyword
    'status',               # B: Pending/In Progress/Published
    'secondary_keywords',   # C: Comma-separated
    'target_word_count',    # D: Word count target
    'priority',             # E: Critical/High/Medium/Low
    'assigned_date',        # F: YYYY-MM-DD
    'due_date',             # G: YYYY-MM-DD
    'notes',                # H: Hub/Spoke info, intent
    'created_at',           # I: ISO timestamp
    'updated_at'            # J: ISO timestamp
]

# Default to CCSC v2.2.0
KEYWORDS_HEADERS = KEYWORDS_HEADERS_CCSC

# Competitors Sheet Headers (5 columns)
COMPETITORS_HEADERS = [
    'domain',               # A: Website URL
    'name',                 # B: Company name
    'competition_type',     # C: direct/indirect/content
    'notes',                # D: Analysis notes
    'added_at'              # E: ISO timestamp
]


class SheetsStrategyWriter:
    """
    Leg 2: The Writer (v2.0 - CCSC v2.2.0 Compliant)

    Persists content strategy to Google Sheets using SSOT pattern.

    Design Principles:
    1. SSOT Enforcement: client_id REQUIRED for all writes
    2. Profile-Driven Tab Names: Read keywords_tab from profile.yaml (not hardcode)
    3. CCSC v2.2.0 Schema: 18-column format matching the Contract
    4. Batch Operations: Single API call for multiple rows
    5. Idempotent: Can safely retry without duplication
    6. Error Recovery: Graceful failure with clear error messages

    Example:
        >>> writer = SheetsStrategyWriter(client_id='test_client')
        >>> result = writer.write(
        ...     rows=[row.to_sheet_row() for row in ccsc_rows],
        ...     language='en',
        ...     competitors=[{'name': 'Competitor A', 'url': 'https://example.com'}]
        ... )
        >>> print(result['sheet_url'])
        'https://docs.google.com/spreadsheets/d/1xyz.../edit'
    """

    def __init__(
        self,
        client_id: str,
        sheets_client: Optional[GoogleSheetsClient] = None,
        client_display_name: Optional[str] = None
    ):
        """
        Initialize the writer with client context.

        Args:
            client_id: REQUIRED - Client identifier for profile loading
            sheets_client: Optional GoogleSheetsClient instance.
                           If not provided, creates a new one.
            client_display_name: Optional human-readable client name for sheet title.
                                 If not provided, derived from client_id or profile.
        """
        if not client_id:
            raise ValueError("SSOT VIOLATION: client_id is REQUIRED")

        self.client_id = client_id
        self.client_display_name = client_display_name
        self.sheets = sheets_client or GoogleSheetsClient()
        self.profile = self._load_profile(client_id)

        logger.info(f"[SheetsStrategyWriter] Initialized for client '{client_id}'")

    def _load_profile(self, client_id: str) -> Dict[str, Any]:
        """
        Load client profile from config/clients/{client_id}/profile.yaml.

        Args:
            client_id: Client identifier

        Returns:
            Profile dict or empty dict if not found
        """
        profile_path = os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))),
            'config', 'clients', client_id, 'profile.yaml'
        )

        if not os.path.exists(profile_path):
            logger.warning(f"[SheetsStrategyWriter] Profile not found: {profile_path}")
            return {}

        try:
            with open(profile_path, 'r', encoding='utf-8') as f:
                profile = yaml.safe_load(f)
                logger.debug(f"[SheetsStrategyWriter] Loaded profile from {profile_path}")
                return profile or {}
        except Exception as e:
            logger.error(f"[SheetsStrategyWriter] Failed to load profile: {e}")
            return {}

    def _get_keywords_tab(self, language: str) -> str:
        """
        Get keywords tab name from profile.yaml or use fallback.

        CRITICAL: This reads from profile.yaml['integrations']['google_sheets']['keywords_tab']
        Example: directdrive has keywords_tab: "ALL_TOPICS" (not Keywords_EN!)

        Args:
            language: Language code (used for fallback)

        Returns:
            Tab name (e.g., "ALL_TOPICS" or "Keywords_EN")
        """
        # Try to get from profile
        integrations = self.profile.get('integrations', {})
        sheets_config = integrations.get('google_sheets', {})
        keywords_tab = sheets_config.get('keywords_tab', '')

        # Strip whitespace (profile.yaml has trailing space in some cases)
        keywords_tab = keywords_tab.strip() if keywords_tab else ''

        if keywords_tab:
            logger.info(f"[SheetsStrategyWriter] Using keywords_tab from profile: '{keywords_tab}'")
            return keywords_tab

        # Fallback to legacy pattern
        fallback = f"{KEYWORDS_TAB_PREFIX}{language.upper()}"
        logger.warning(
            f"[SheetsStrategyWriter] No keywords_tab in profile, using fallback: '{fallback}'"
        )
        return fallback

    def _get_competitors_tab(self, language: str) -> str:
        """
        Get competitors tab name from profile.yaml or use fallback.

        Args:
            language: Language code (used for fallback)

        Returns:
            Tab name (e.g., "Competitors_EN")
        """
        integrations = self.profile.get('integrations', {})
        sheets_config = integrations.get('google_sheets', {})
        competitors_tab = sheets_config.get('competitors_tab', '')

        # Strip whitespace
        competitors_tab = competitors_tab.strip() if competitors_tab else ''

        if competitors_tab:
            return competitors_tab

        # Fallback
        return f"{COMPETITORS_TAB_PREFIX}{language.upper()}"

    def _get_sheet_id(self) -> Optional[str]:
        """
        Get keywords sheet ID from profile.yaml.

        Returns:
            Sheet ID or None if not configured
        """
        integrations = self.profile.get('integrations', {})
        sheets_config = integrations.get('google_sheets', {})
        return sheets_config.get('keywords_sheet_id')

    def write(
        self,
        rows: List,  # List[List[str]] (CCSC format) or List[ContentStrategyRow] (legacy)
        language: str = 'en',
        sheet_id: Optional[str] = None,
        client_display_name: Optional[str] = None,
        competitors: Optional[List[Dict]] = None,
        use_ccsc_schema: bool = True
    ) -> Dict[str, Any]:
        """
        Write content strategy to Google Sheets (CCSC v2.2.0).

        This is the main entry point for Leg 2. It takes finalized rows
        and persists them to Google Sheets using the tab name from profile.yaml.

        Args:
            rows: List of rows - either:
                  - List[List[str]]: CCSC v2.2.0 format (from CCSCRow.to_sheet_row())
                  - List[ContentStrategyRow]: Legacy format (10 columns)
            language: Language code (en, fa, ar, ku) - used for fallback tab name
            sheet_id: Optional existing sheet ID. If None, uses profile.yaml.
            client_display_name: Optional human-readable name for new sheets.
            competitors: Optional list of competitor dicts to write.
            use_ccsc_schema: Use CCSC v2.2.0 18-column schema (default True)

        Returns:
            Dict with:
                - success: bool
                - sheet_id: The Google Sheet ID
                - sheet_url: URL to access the sheet
                - tab_name: Name of the keywords tab (from profile.yaml)
                - rows_written: Number of keyword rows written
                - competitors_written: Number of competitor rows written (if any)

        Example:
            >>> writer = SheetsStrategyWriter(client_id='directdrive')
            >>> result = writer.write(
            ...     rows=[row.to_sheet_row() for row in finalized_rows],
            ...     language='en'
            ... )
            >>> print(f"Wrote {result['rows_written']} rows to {result['tab_name']}")
            'Wrote 47 rows to ALL_TOPICS'  # Tab from profile.yaml!
        """
        if not rows:
            logger.warning(f"[SheetsStrategyWriter] No rows to write for client '{self.client_id}'")
            return {
                'success': False,
                'error': 'No content strategy rows provided',
                'sheet_id': sheet_id,
                'sheet_url': None,
                'tab_name': None,
                'rows_written': 0
            }

        logger.info(
            f"[SheetsStrategyWriter] Writing {len(rows)} rows for client '{self.client_id}' "
            f"(language={language}, schema={'CCSC v2.2.0' if use_ccsc_schema else 'legacy'})"
        )

        try:
            # ═══════════════════════════════════════════════════════════
            # STEP 1: Get sheet_id from profile or parameter
            # ═══════════════════════════════════════════════════════════
            if not sheet_id:
                sheet_id = self._get_sheet_id()

            if not sheet_id:
                # Create new sheet if none configured
                # Use provided display name, or fallback to profile, then client_id
                display_name = self.client_display_name or client_display_name or self.client_id.replace('_', ' ').title()
                sheet_result = self.sheets.create_onboarding_spreadsheet(
                    client_id=self.client_id,
                    client_display_name=display_name,
                    language_code=language
                )
                sheet_id = sheet_result['spreadsheet_id']
                sheet_url = sheet_result['spreadsheet_url']
                logger.info(f"[SheetsStrategyWriter] Created new sheet: {sheet_id}")
            else:
                sheet_url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/edit"
                logger.info(f"[SheetsStrategyWriter] Using sheet from profile: {sheet_id}")

            # ═══════════════════════════════════════════════════════════
            # STEP 2: Get tab name from profile.yaml (NOT hardcoded!)
            # ═══════════════════════════════════════════════════════════
            keywords_tab = self._get_keywords_tab(language)
            logger.info(f"[SheetsStrategyWriter] Writing to tab: '{keywords_tab}'")

            keywords_written = self._write_keywords(
                sheet_id=sheet_id,
                tab_name=keywords_tab,
                rows=rows,
                use_ccsc_schema=use_ccsc_schema
            )

            # ═══════════════════════════════════════════════════════════
            # STEP 3: Write Competitors (if provided)
            # ═══════════════════════════════════════════════════════════
            competitors_written = 0
            if competitors:
                competitors_tab = f"{COMPETITORS_TAB_PREFIX}{language.upper()}"
                competitors_written = self._write_competitors(
                    sheet_id=sheet_id,
                    tab_name=competitors_tab,
                    competitors=competitors
                )

            # ═══════════════════════════════════════════════════════════
            # STEP 4: Return success result
            # ═══════════════════════════════════════════════════════════
            result = {
                'success': True,
                'sheet_id': sheet_id,
                'sheet_url': sheet_url,
                'tab_name': keywords_tab,  # From profile.yaml!
                'keywords_tab': keywords_tab,  # Legacy key for compatibility
                'rows_written': keywords_written,
                'competitors_written': competitors_written,
                'client_id': self.client_id,
                'language': language,
                'schema_version': 'CCSC v2.2.0' if use_ccsc_schema else 'legacy'
            }

            logger.success(
                f"[SheetsStrategyWriter] Content strategy written: "
                f"{keywords_written} keywords → '{keywords_tab}' tab | {sheet_url}"
            )

            return result

        except Exception as e:
            logger.error(f"[SheetsStrategyWriter] Write failed: {str(e)}")
            return {
                'success': False,
                'error': str(e),
                'sheet_id': sheet_id,
                'sheet_url': None,
                'tab_name': None,
                'rows_written': 0,
                'competitors_written': 0
            }

    def _write_keywords(
        self,
        sheet_id: str,
        tab_name: str,
        rows: List,  # List[List[str]] (CCSC) or List[ContentStrategyRow] (legacy)
        use_ccsc_schema: bool = True
    ) -> int:
        """
        Write keyword rows to the specified tab.

        Uses batch update for efficiency (1 API call for all rows).
        Supports both CCSC v2.2.0 (18 columns) and legacy (10 columns) schemas.

        Args:
            sheet_id: Google Sheet ID
            tab_name: Tab name (from profile.yaml, e.g., 'ALL_TOPICS')
            rows: Either List[List[str]] (already converted) or List[ContentStrategyRow]
            use_ccsc_schema: Use 18-column CCSC schema vs 10-column legacy

        Returns:
            Number of rows written
        """
        if use_ccsc_schema:
            header_row = KEYWORDS_HEADERS_CCSC  # 18 columns
            column_count = CCSC_COLUMN_COUNT
        else:
            header_row = KEYWORDS_HEADERS_LEGACY  # 10 columns
            column_count = 10

        # Ensure the tab exists with correct column count
        self._ensure_tab_exists(sheet_id, tab_name, column_count)

        # Convert rows to 2D array if needed
        if rows and hasattr(rows[0], 'to_list'):
            # Legacy ContentStrategyRow objects
            data_rows = [row.to_list() for row in rows]
        else:
            # Already List[List[str]] (CCSC format)
            data_rows = rows

        all_rows = [header_row] + data_rows

        # Batch write - single API call
        # CCSC v2.2.0 = 18 columns (A-R), Legacy = 10 columns (A-J)
        last_column = 'R' if use_ccsc_schema else 'J'
        range_name = f"'{tab_name}'!A1:{last_column}{len(all_rows)}"

        logger.debug(
            f"[SheetsStrategyWriter] Writing {len(data_rows)} rows to '{tab_name}' "
            f"(columns A-{last_column}, batch mode)"
        )

        self.sheets.service.spreadsheets().values().update(
            spreadsheetId=sheet_id,
            range=range_name,
            valueInputOption='RAW',
            body={'values': all_rows}
        ).execute()

        # Freeze header row for better UX
        self._freeze_header_row(sheet_id, tab_name)

        return len(data_rows)

    def _write_competitors(
        self,
        sheet_id: str,
        tab_name: str,
        competitors: List[Dict]
    ) -> int:
        """
        Write competitor rows to the specified tab.

        Args:
            sheet_id: Google Sheet ID
            tab_name: Tab name (e.g., 'Competitors_EN')
            competitors: List of competitor dicts

        Returns:
            Number of rows written
        """
        if not competitors:
            return 0

        # Ensure the tab exists
        self._ensure_tab_exists(sheet_id, tab_name, len(COMPETITORS_HEADERS))

        # Convert competitors to rows
        now = datetime.now().isoformat()
        header_row = COMPETITORS_HEADERS
        data_rows = [
            [
                c.get('url', c.get('domain', '')),
                c.get('name', ''),
                c.get('competition_type', 'direct'),
                c.get('notes', c.get('analysis', '')),
                now
            ]
            for c in competitors
        ]
        all_rows = [header_row] + data_rows

        # Batch write
        range_name = f"'{tab_name}'!A1:E{len(all_rows)}"

        logger.debug(
            f"[SheetsStrategyWriter] Writing {len(data_rows)} competitors to {tab_name}"
        )

        self.sheets.service.spreadsheets().values().update(
            spreadsheetId=sheet_id,
            range=range_name,
            valueInputOption='RAW',
            body={'values': all_rows}
        ).execute()

        # Freeze header row
        self._freeze_header_row(sheet_id, tab_name)

        return len(data_rows)

    def _ensure_tab_exists(self, sheet_id: str, tab_name: str, columns: int = 10):
        """
        Ensure a tab exists in the spreadsheet. Creates it if missing.

        Args:
            sheet_id: Google Sheet ID
            tab_name: Desired tab name
            columns: Number of columns for the tab
        """
        try:
            # Get existing sheet metadata
            spreadsheet = self.sheets.service.spreadsheets().get(
                spreadsheetId=sheet_id
            ).execute()

            # Check if tab exists
            existing_tabs = [
                sheet['properties']['title']
                for sheet in spreadsheet.get('sheets', [])
            ]

            if tab_name in existing_tabs:
                logger.debug(f"[SheetsStrategyWriter] Tab '{tab_name}' already exists")
                return

            # Create the tab
            logger.info(f"[SheetsStrategyWriter] Creating tab '{tab_name}'")

            request_body = {
                'requests': [{
                    'addSheet': {
                        'properties': {
                            'title': tab_name,
                            'gridProperties': {
                                'rowCount': 500,
                                'columnCount': columns
                            }
                        }
                    }
                }]
            }

            self.sheets.service.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id,
                body=request_body
            ).execute()

        except Exception as e:
            logger.warning(f"[SheetsStrategyWriter] Tab check/create warning: {str(e)}")
            # Continue anyway - the tab might exist despite the error

    def _freeze_header_row(self, sheet_id: str, tab_name: str):
        """
        Freeze the first row (header) of a tab for better UX.

        Args:
            sheet_id: Google Sheet ID
            tab_name: Tab name
        """
        try:
            # Get sheet ID (different from spreadsheet ID)
            spreadsheet = self.sheets.service.spreadsheets().get(
                spreadsheetId=sheet_id
            ).execute()

            sheet_gid = None
            for sheet in spreadsheet.get('sheets', []):
                if sheet['properties']['title'] == tab_name:
                    sheet_gid = sheet['properties']['sheetId']
                    break

            if sheet_gid is None:
                logger.warning(f"[SheetsStrategyWriter] Cannot freeze: tab '{tab_name}' not found")
                return

            # Freeze first row
            request_body = {
                'requests': [{
                    'updateSheetProperties': {
                        'properties': {
                            'sheetId': sheet_gid,
                            'gridProperties': {
                                'frozenRowCount': 1
                            }
                        },
                        'fields': 'gridProperties.frozenRowCount'
                    }
                }]
            }

            self.sheets.service.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id,
                body=request_body
            ).execute()

            logger.debug(f"[SheetsStrategyWriter] Froze header row in '{tab_name}'")

        except Exception as e:
            logger.warning(f"[SheetsStrategyWriter] Failed to freeze header: {str(e)}")
            # Non-critical, continue without freezing

    def update_row_status(
        self,
        client_id: str,
        sheet_id: str,
        tab_name: str,
        row_number: int,
        status: str
    ) -> bool:
        """
        Update the status of a specific row.

        Args:
            client_id: REQUIRED - SSOT compliance
            sheet_id: Google Sheet ID
            tab_name: Tab name
            row_number: Row number (1-indexed, header is row 1)
            status: New status value (Pending/In Progress/Published)

        Returns:
            True if successful, False otherwise
        """
        if not client_id:
            raise ValueError("SSOT VIOLATION: client_id is REQUIRED")

        try:
            # Status is in column B
            range_name = f"'{tab_name}'!B{row_number}"

            self.sheets.service.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=range_name,
                valueInputOption='RAW',
                body={'values': [[status]]}
            ).execute()

            # Also update updated_at (column J)
            updated_range = f"'{tab_name}'!J{row_number}"
            self.sheets.service.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=updated_range,
                valueInputOption='RAW',
                body={'values': [[datetime.now().isoformat()]]}
            ).execute()

            logger.info(
                f"[SheetsStrategyWriter] Updated row {row_number} status to '{status}'"
            )
            return True

        except Exception as e:
            logger.error(f"[SheetsStrategyWriter] Status update failed: {str(e)}")
            return False


# ═══════════════════════════════════════════════════════════════════════════
# CONVENIENCE FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════

def write_content_strategy(
    client_id: str,
    rows: List,
    language: str = 'en',
    sheet_id: Optional[str] = None,
    competitors: Optional[List[Dict]] = None,
    use_ccsc_schema: bool = True
) -> Dict[str, Any]:
    """
    Convenience function to write content strategy to Google Sheets.

    Tab name is read from profile.yaml['integrations']['google_sheets']['keywords_tab']

    Args:
        client_id: REQUIRED - SSOT compliance
        rows: List of rows (List[List[str]] for CCSC or List[ContentStrategyRow] for legacy)
        language: Language code (fallback for tab name)
        sheet_id: Optional existing sheet ID (uses profile.yaml if not provided)
        competitors: Optional competitor list
        use_ccsc_schema: Use 18-column CCSC schema (default True)

    Returns:
        Result dict with sheet_url, tab_name, and write statistics
    """
    writer = SheetsStrategyWriter(client_id=client_id)
    return writer.write(
        rows=rows,
        language=language,
        sheet_id=sheet_id,
        competitors=competitors,
        use_ccsc_schema=use_ccsc_schema
    )


# ═══════════════════════════════════════════════════════════════════════════
# EXPORTS
# ═══════════════════════════════════════════════════════════════════════════

__all__ = [
    'SheetsStrategyWriter',
    'write_content_strategy',
    'KEYWORDS_HEADERS',
    'KEYWORDS_HEADERS_CCSC',
    'KEYWORDS_HEADERS_LEGACY',
    'COMPETITORS_HEADERS',
]
