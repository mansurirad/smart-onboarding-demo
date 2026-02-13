"""
Session Storage Service
EPIC-19 API Contract v1.1.0

Provides a shared session store for onboarding sessions.
Both v1 API endpoints and legacy endpoints use this store.

Usage:
    from src.api.services import get_session_store

    store = get_session_store()
    session = store.get("abc123")
    store.create("xyz789", url="https://example.com")
"""

import uuid
import json
import os
from datetime import datetime
from typing import Dict, Any, Optional, List, TypedDict
from enum import Enum
import logging

logger = logging.getLogger(__name__)


class SessionStatus(str, Enum):
    """Onboarding session status values."""
    INITIATED = "initiated"
    CRAWLING = "crawling"
    ANALYZING = "analyzing"
    COMPLETE = "complete"
    ERROR = "error"


class OnboardingSession(TypedDict, total=False):
    """Type definition for an onboarding session."""
    session_id: str
    url: str
    status: str
    progress: int
    current_step: str
    crawl_data: Optional[Dict[str, Any]]
    contact_info: Optional[Dict[str, Any]]
    brand_analysis: Optional[Dict[str, Any]]
    competitors: Optional[Dict[str, Any]]
    keywords: Optional[Dict[str, Any]]
    gap_analysis: Optional[Dict[str, Any]]  # EPIC-19: Gap analysis results
    content_strategy: Optional[Dict[str, Dict[str, Any]]]
    detected_language: Optional[str]
    detected_dialect: Optional[Dict[str, Any]]
    error: Optional[str]
    created_at: str
    updated_at: Optional[str]


class SessionStore:
    """
    In-memory session store for onboarding sessions.

    This is a singleton that can be shared between:
    - Legacy endpoints in dev_dashboard.py
    - v1 API endpoints

    Note: In production, this would be backed by Redis or a database.
    """

    _instance: Optional["SessionStore"] = None
    _sessions: Dict[str, OnboardingSession]

    def __new__(cls) -> "SessionStore":
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._sessions = {}
        return cls._instance

    @property
    def sessions(self) -> Dict[str, OnboardingSession]:
        """Direct access to sessions dict for backward compatibility."""
        return self._sessions

    def create(
        self,
        url: str,
        session_id: Optional[str] = None,
        force: bool = True,
    ) -> OnboardingSession:
        """
        Create a new onboarding session.

        Args:
            url: Website URL to analyze
            session_id: Optional custom session ID (auto-generated if not provided)
            force: If True, ignore robots.txt (default for UI)

        Returns:
            The created session object
        """
        if session_id is None:
            session_id = f"ses_{uuid.uuid4().hex[:8]}"

        # Normalize URL
        if not url.startswith(("http://", "https://")):
            url = f"https://{url}"

        session: OnboardingSession = {
            "session_id": session_id,
            "url": url,
            "status": SessionStatus.CRAWLING.value,
            "progress": 0,
            "current_step": "Initializing...",
            "crawl_data": None,
            "contact_info": None,
            "brand_analysis": None,
            "competitors": None,
            "keywords": None,
            "gap_analysis": None,  # EPIC-19: Gap analysis results
            "content_strategy": None,
            "detected_language": None,
            "detected_dialect": None,
            "error": None,
            "created_at": datetime.now().isoformat(),
            "updated_at": None,
        }

        self._sessions[session_id] = session
        logger.info(f"Created session {session_id} for URL: {url}")

        return session

    def get(self, session_id: str) -> Optional[OnboardingSession]:
        """Get a session by ID."""
        return self._sessions.get(session_id)

    def update(self, session_id: str, **updates: Any) -> Optional[OnboardingSession]:
        """
        Update a session with new data.

        Args:
            session_id: Session to update
            **updates: Fields to update

        Returns:
            Updated session or None if not found
        """
        session = self._sessions.get(session_id)
        if session is None:
            return None

        session.update(updates)  # type: ignore
        session["updated_at"] = datetime.now().isoformat()

        return session

    def delete(self, session_id: str) -> bool:
        """Delete a session."""
        if session_id in self._sessions:
            del self._sessions[session_id]
            logger.info(f"Deleted session {session_id}")
            return True
        return False

    def list_all(
        self,
        status: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> tuple[List[OnboardingSession], int]:
        """
        List sessions with optional filtering and pagination.

        Args:
            status: Filter by status
            page: Page number (1-indexed)
            per_page: Items per page

        Returns:
            Tuple of (sessions list, total count)
        """
        sessions = list(self._sessions.values())

        # Filter by status if specified
        if status:
            sessions = [s for s in sessions if s.get("status") == status]

        total = len(sessions)

        # Sort by created_at descending (newest first)
        sessions.sort(key=lambda s: s.get("created_at", ""), reverse=True)

        # Paginate
        start = (page - 1) * per_page
        end = start + per_page
        paginated = sessions[start:end]

        return paginated, total

    def exists(self, session_id: str) -> bool:
        """Check if a session exists."""
        return session_id in self._sessions

    def clear_all(self) -> int:
        """Clear all sessions (for testing). Returns count of cleared sessions."""
        count = len(self._sessions)
        self._sessions.clear()
        logger.warning(f"Cleared {count} sessions")
        return count

    def save_checkpoint(
        self,
        session_id: str,
        checkpoint_file: str = "output/checkpoints/onboarding_checkpoint.json",
        workflow_metadata: Optional[Dict[str, Any]] = None,
        execution_summary: Optional[Dict[str, Any]] = None
    ) -> Optional[str]:
        """
        Save session to single checkpoint file for Epic 19 analysis.

        Similar to Epic 18's workflow_checkpoint.json, this creates a
        persistent snapshot that gets REPLACED with each new session.

        Args:
            session_id: Session to save
            checkpoint_file: Path to checkpoint file (single file, always overwritten)
            workflow_metadata: Additional workflow stats (dedup, enrichment, quality gates)
            execution_summary: Execution timing and error data

        Returns:
            Path to saved checkpoint file, or None if session not found
        """
        session = self._sessions.get(session_id)
        if session is None:
            logger.warning(f"Cannot save checkpoint: session {session_id} not found")
            return None

        # Create checkpoint directory
        checkpoint_dir = os.path.dirname(checkpoint_file)
        if checkpoint_dir:
            os.makedirs(checkpoint_dir, exist_ok=True)

        # Prepare checkpoint data with enhanced metadata
        checkpoint_data = {
            "_description": "Epic 19 Smart Client Onboarding Checkpoint - Contains complete session data, workflow metrics, quality gates, and debugging information for workflow analysis.",
            "checkpoint_version": "1.1.0",
            "epic": "Epic 19 - Smart Client Intelligence",
            "created_at": datetime.now().isoformat(),
            "session": dict(session),  # Convert TypedDict to regular dict
        }

        # Add workflow metadata if provided
        if workflow_metadata:
            checkpoint_data["workflow_metadata"] = {
                "_description": "Workflow execution metrics including content strategy stats, deduplication counts, quality gates, and semantic matching results.",
                **workflow_metadata
            }

        # Add execution summary if provided
        if execution_summary:
            checkpoint_data["execution_summary"] = {
                "_description": "Execution timing, step durations, errors, and performance metrics for debugging workflow issues.",
                **execution_summary
            }

        # Write to file (overwrites previous checkpoint)
        try:
            with open(checkpoint_file, "w", encoding="utf-8") as f:
                json.dump(checkpoint_data, f, indent=2, ensure_ascii=False)

            logger.info(f"[CHECKPOINT] Saved Epic 19 session to: {checkpoint_file}")
            return checkpoint_file

        except Exception as e:
            logger.error(f"[CHECKPOINT] Failed to save: {e}")
            return None



# Singleton instance getter
def get_session_store() -> SessionStore:
    """Get the shared session store instance."""
    return SessionStore()


# For backward compatibility with existing code that uses a dict directly
# This allows: from src.api.services.session_store import onboarding_sessions
onboarding_sessions = get_session_store().sessions
