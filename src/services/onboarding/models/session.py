"""
Epic 19: Onboarding Session State Model

The central state container for tracking progress through the onboarding pipeline.
"""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Optional, List
from enum import Enum
import json
import os


class OnboardingStatus(Enum):
    """Status of an onboarding session."""
    INITIATED = "initiated"      # Session created, not started
    CRAWLING = "crawling"        # Phase 1: Fetching website pages
    ANALYZING = "analyzing"      # Phase 2: Running AI analysis
    GENERATING = "generating"    # Phase 3: Creating config files
    REVIEW = "review"            # Awaiting user approval
    APPROVED = "approved"        # User approved, ready to finalize
    FINALIZED = "finalized"      # Configs committed to final location
    FAILED = "failed"            # Pipeline failed


@dataclass
class OnboardingSession:
    """
    State container for a single onboarding session.

    This object tracks progress through all phases of the pipeline
    and is persisted to a checkpoint file after each phase.
    """

    # Required fields
    session_id: str                        # UUID
    website_url: str                       # Input URL

    # Status tracking
    status: OnboardingStatus = OnboardingStatus.INITIATED
    created_at: datetime = field(default_factory=datetime.now)
    updated_at: datetime = field(default_factory=datetime.now)

    # Phase 1: Extract outputs
    raw_crawl_data: Optional[Dict] = None
    crawl_errors: List[str] = field(default_factory=list)

    # Phase 2: Transform outputs
    contact_info: Optional[Dict] = None
    brand_analysis: Optional[Dict] = None
    usp_list: Optional[List] = None
    language_detected: Optional[str] = None
    dialect_detected: Optional[str] = None
    terminology_glossary: Optional[List] = None

    # Phase 3: Load outputs
    generated_client_id: Optional[str] = None
    config_files_created: List[str] = field(default_factory=list)
    sheet_id_created: Optional[str] = None
    staging_dir: Optional[str] = None

    # Metadata
    total_duration_seconds: Optional[float] = None
    llm_cost_usd: Optional[float] = None
    error_message: Optional[str] = None

    def update_status(self, new_status: OnboardingStatus):
        """Update status with timestamp."""
        self.status = new_status
        self.updated_at = datetime.now()

    def mark_failed(self, error: str):
        """Mark session as failed with error message."""
        self.status = OnboardingStatus.FAILED
        self.error_message = error
        self.updated_at = datetime.now()

    def get_checkpoint_path(self, base_dir: str = "output/onboarding") -> str:
        """Get the checkpoint file path for this session."""
        return os.path.join(base_dir, self.session_id, "session.json")

    def save_checkpoint(self, base_dir: str = "output/onboarding"):
        """Save session state to checkpoint file."""
        checkpoint_path = self.get_checkpoint_path(base_dir)
        os.makedirs(os.path.dirname(checkpoint_path), exist_ok=True)

        with open(checkpoint_path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2, ensure_ascii=False)

    def to_dict(self) -> Dict:
        """Convert to dictionary for JSON serialization."""
        return {
            "session_id": self.session_id,
            "website_url": self.website_url,
            "status": self.status.value,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
            "raw_crawl_data": self.raw_crawl_data,
            "crawl_errors": self.crawl_errors,
            "contact_info": self.contact_info,
            "brand_analysis": self.brand_analysis,
            "usp_list": self.usp_list,
            "language_detected": self.language_detected,
            "dialect_detected": self.dialect_detected,
            "terminology_glossary": self.terminology_glossary,
            "generated_client_id": self.generated_client_id,
            "config_files_created": self.config_files_created,
            "sheet_id_created": self.sheet_id_created,
            "staging_dir": self.staging_dir,
            "total_duration_seconds": self.total_duration_seconds,
            "llm_cost_usd": self.llm_cost_usd,
            "error_message": self.error_message,
        }

    @classmethod
    def from_dict(cls, data: Dict) -> "OnboardingSession":
        """Reconstruct from dictionary (for checkpoint loading)."""
        session = cls(
            session_id=data["session_id"],
            website_url=data["website_url"],
        )
        session.status = OnboardingStatus(data.get("status", "initiated"))

        # Parse timestamps
        if data.get("created_at"):
            session.created_at = datetime.fromisoformat(data["created_at"])
        if data.get("updated_at"):
            session.updated_at = datetime.fromisoformat(data["updated_at"])

        # Phase 1
        session.raw_crawl_data = data.get("raw_crawl_data")
        session.crawl_errors = data.get("crawl_errors", [])

        # Phase 2
        session.contact_info = data.get("contact_info")
        session.brand_analysis = data.get("brand_analysis")
        session.usp_list = data.get("usp_list")
        session.language_detected = data.get("language_detected")
        session.dialect_detected = data.get("dialect_detected")
        session.terminology_glossary = data.get("terminology_glossary")

        # Phase 3
        session.generated_client_id = data.get("generated_client_id")
        session.config_files_created = data.get("config_files_created", [])
        session.sheet_id_created = data.get("sheet_id_created")
        session.staging_dir = data.get("staging_dir")

        # Metadata
        session.total_duration_seconds = data.get("total_duration_seconds")
        session.llm_cost_usd = data.get("llm_cost_usd")
        session.error_message = data.get("error_message")

        return session

    @classmethod
    def load_checkpoint(cls, session_id: str, base_dir: str = "output/onboarding") -> Optional["OnboardingSession"]:
        """Load session from checkpoint file if it exists."""
        checkpoint_path = os.path.join(base_dir, session_id, "session.json")
        if not os.path.exists(checkpoint_path):
            return None

        with open(checkpoint_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return cls.from_dict(data)
