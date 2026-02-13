"""
DirectDrive Content Engine v5 - Configuration Settings
Central configuration management for the application
"""

import os
from pathlib import Path
from typing import Optional
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# ===== Base Paths =====
BASE_DIR = Path(__file__).resolve().parent.parent.parent
SRC_DIR = BASE_DIR / "src"
OUTPUT_DIR = BASE_DIR / "output"
CONFIG_DIR = BASE_DIR / "config"
TESTS_DIR = BASE_DIR / "tests"

# Create output directories if they don't exist
(OUTPUT_DIR / "articles").mkdir(parents=True, exist_ok=True)
(OUTPUT_DIR / "checkpoints").mkdir(parents=True, exist_ok=True)
(OUTPUT_DIR / "logs").mkdir(parents=True, exist_ok=True)

# ===== Google Sheets Configuration =====
# Dual-Sheet Architecture: Keywords Queue + Completed Articles Database

# Authentication
GOOGLE_SHEETS_CREDENTIALS_FILE = os.getenv(
    "GOOGLE_SHEETS_CREDENTIALS_FILE",
    str(BASE_DIR / "google_workspace_token.json")
)

# KEYWORDS SHEET (Source Queue) - Where new keywords come from
GOOGLE_SHEETS_KEYWORDS_ID = os.getenv(
    "GOOGLE_SHEETS_KEYWORDS_ID",
    "1fCqPrSRZW-6VDHDy2TUG4xLy426oLvcGa7Gxnr55ftw"
)
GOOGLE_SHEETS_KEYWORDS_TAB = os.getenv(
    "GOOGLE_SHEETS_KEYWORDS_TAB",
    "ALL_TOPICS "  # Note: Tab name has trailing space
)

# COMPLETED SHEET (Reference Database) - Published articles for internal linking
GOOGLE_SHEETS_COMPLETED_ID = os.getenv(
    "GOOGLE_SHEETS_COMPLETED_ID",
    "1K3ovJrL3DE5CQxutfz682HGfF7CUxip_mkCzJasbgVQ"
)
GOOGLE_SHEETS_COMPLETED_TAB = os.getenv(
    "GOOGLE_SHEETS_COMPLETED_TAB",
    "English"
)

# COMPETITORS SHEET - Competitor domains database
GOOGLE_SHEETS_COMPETITORS_ID = os.getenv(
    "GOOGLE_SHEETS_COMPETITORS_ID",
    "18bsH2QnH6K2kA2MHmNVUVPvvHJHuJ8ZXYZPvXIsaQ9g"
)
GOOGLE_SHEETS_COMPETITORS_TAB = os.getenv(
    "GOOGLE_SHEETS_COMPETITORS_TAB",
    "English"
)

# Legacy support (defaults to COMPLETED sheet for backward compatibility)
GOOGLE_SHEETS_ID = os.getenv(
    "GOOGLE_SHEETS_ID",
    GOOGLE_SHEETS_COMPLETED_ID
)
GOOGLE_SHEET_NAME = os.getenv(
    "GOOGLE_SHEET_NAME",
    GOOGLE_SHEETS_COMPLETED_TAB
)

# ===== AI Model API Keys =====
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")

# Gemini API Keys (3-Tier Failover with separate accounts)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")  # Tier 1 (Primary)
GEMINI_API_KEY_2 = os.getenv("GEMINI_API_KEY_2")  # Tier 2 (Backup 1)
GEMINI_API_KEY_3 = os.getenv("GEMINI_API_KEY_3")  # Tier 3 (Backup 2)
GEMINI_API_KEY_4 = os.getenv("GEMINI_API_KEY_4")  # Reserved
GEMINI_API_KEY_BACKUP = os.getenv("GEMINI_API_KEY_BACKUP")  # Legacy compatibility

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY")
PERPLEXITY_API_KEY = os.getenv("PERPLEXITY_API_KEY")
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")  # Multi-model access

# ===== Google Custom Search API (for SERP Analysis) =====
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")  # Google Cloud API Key
GOOGLE_CSE_ID = os.getenv("GOOGLE_CSE_ID")    # Custom Search Engine ID
SERPAPI_KEY = os.getenv("SERPAPI_KEY")         # SerpAPI fallback (optional)

# ===== WordPress Configuration =====
WORDPRESS_URL = os.getenv("WORDPRESS_URL", "https://directdrivelogistic.com")
WORDPRESS_USERNAME = os.getenv("WORDPRESS_USERNAME")
WORDPRESS_APP_PASSWORD = os.getenv("WORDPRESS_APP_PASSWORD")

# ===== Social Media Configuration =====
LINKEDIN_TOKEN = os.getenv("LINKEDIN_TOKEN")
TWITTER_API_KEY = os.getenv("TWITTER_API_KEY")
TWITTER_API_SECRET = os.getenv("TWITTER_API_SECRET")
TWITTER_ACCESS_TOKEN = os.getenv("TWITTER_ACCESS_TOKEN")
TWITTER_ACCESS_SECRET = os.getenv("TWITTER_ACCESS_SECRET")
FACEBOOK_PAGE_TOKEN = os.getenv("FACEBOOK_PAGE_TOKEN")
FACEBOOK_PAGE_ID = os.getenv("FACEBOOK_PAGE_ID")

# ===== Telegram Notifications =====
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")

# ===== Application Settings =====
MODE = os.getenv("MODE", "development")
IS_PRODUCTION = MODE == "production"
IS_DEVELOPMENT = MODE == "development"

# Logging
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOG_TO_FILE = os.getenv("LOG_TO_FILE", "true").lower() == "true"
LOG_FILE = OUTPUT_DIR / "logs" / "content_engine.log"

# Quality Settings
QUALITY_THRESHOLD = int(os.getenv("QUALITY_THRESHOLD", "85"))
AUTO_PUBLISH_THRESHOLD = int(os.getenv("AUTO_PUBLISH_THRESHOLD", "95"))

# Dev Mode Settings
DEV_MODE_PREVIEW_PORT = int(os.getenv("DEV_MODE_PREVIEW_PORT", "8000"))
DEV_MODE_AUTO_OPEN_BROWSER = os.getenv("DEV_MODE_AUTO_OPEN_BROWSER", "true").lower() == "true"

# ===== Feature Flags =====
ENABLE_PARALLEL_EXECUTION = os.getenv("ENABLE_PARALLEL_EXECUTION", "true").lower() == "true"
ENABLE_CHECKPOINTS = os.getenv("ENABLE_CHECKPOINTS", "true").lower() == "true"
ENABLE_AUTO_PUBLISH = os.getenv("ENABLE_AUTO_PUBLISH", "false").lower() == "true"
ENABLE_SOCIAL_MEDIA_POSTING = os.getenv("ENABLE_SOCIAL_MEDIA_POSTING", "false").lower() == "true"

# Track A: Semantic Embeddings Feature Flag
ENABLE_SEMANTIC_EMBEDDINGS = os.getenv("ENABLE_SEMANTIC_EMBEDDINGS", "true").lower() == "true"

# ===== Execution Settings =====
TIMEOUT_PER_TASK = int(os.getenv("TIMEOUT_PER_TASK", "120"))  # seconds
MAX_RETRIES = int(os.getenv("MAX_RETRIES", "3"))
RETRY_DELAY = int(os.getenv("RETRY_DELAY", "5"))  # seconds

# ===== Performance Targets =====
TARGET_EXECUTION_TIME = int(os.getenv("TARGET_EXECUTION_TIME", "180"))  # 3 minutes
MAX_EXECUTION_TIME = int(os.getenv("MAX_EXECUTION_TIME", "300"))  # 5 minutes

# ===== Model Configuration =====
# Default models for different tasks
DEFAULT_MODELS = {
    "research": "perplexity",  # Perplexity for research
    "content": "claude-3-haiku",  # Claude 3.5 Haiku for content generation
    "outline": "gpt-3.5-turbo",  # GPT-3.5 for outlines
    "metadata": "gemini-pro",  # Gemini for SEO metadata
    "validation": "gpt-3.5-turbo",  # GPT-3.5 for validation
}

# Model-specific settings
MODEL_SETTINGS = {
    "claude-3-haiku": {
        "max_tokens": 4096,
        "temperature": 0.7,
        "cost_per_1k_input": 0.00025,
        "cost_per_1k_output": 0.00125,
    },
    "gpt-3.5-turbo": {
        "max_tokens": 4096,
        "temperature": 0.7,
        "cost_per_1k_input": 0.0005,
        "cost_per_1k_output": 0.0015,
    },
    "gpt-4": {
        "max_tokens": 8192,
        "temperature": 0.7,
        "cost_per_1k_input": 0.03,
        "cost_per_1k_output": 0.06,
    },
    "gemini-pro": {
        "max_tokens": 8192,
        "temperature": 0.7,
        "cost_per_1k_input": 0.00025,
        "cost_per_1k_output": 0.0005,
    },
    "perplexity": {
        "max_tokens": 4096,
        "temperature": 0.7,
        "cost_per_search": 0.50,
    }
}

# ===== Workflow Configuration =====
WORKFLOW_CONFIG_FILE = CONFIG_DIR / "workflow.yaml"
QUALITY_CRITERIA_FILE = CONFIG_DIR / "quality-criteria.yaml"

# ===== Checkpoint Settings =====
CHECKPOINT_DIR = OUTPUT_DIR / "checkpoints"
CHECKPOINT_RETENTION_DAYS = 7  # Keep checkpoints for 7 days

# ===== Cache Settings =====
CACHE_ENABLED = os.getenv("CACHE_ENABLED", "true").lower() == "true"
CACHE_TTL = int(os.getenv("CACHE_TTL", "3600"))  # 1 hour in seconds

# ===== Rate Limiting =====
RATE_LIMIT_CALLS = int(os.getenv("RATE_LIMIT_CALLS", "10"))
RATE_LIMIT_PERIOD = int(os.getenv("RATE_LIMIT_PERIOD", "60"))  # seconds

def get_api_key(service: str) -> Optional[str]:
    """Get API key for a service with validation"""
    keys = {
        "openai": OPENAI_API_KEY,
        "gemini": GEMINI_API_KEY,
        "anthropic": ANTHROPIC_API_KEY,
        "perplexity": PERPLEXITY_API_KEY,
    }

    key = keys.get(service.lower())
    if not key:
        raise ValueError(f"API key for {service} not found in environment variables")
    return key

def is_configured() -> bool:
    """Check if all required configuration is present"""
    required = [
        GOOGLE_SHEETS_CREDENTIALS_FILE,
        GOOGLE_SHEETS_ID,
        # At least one AI model key
        any([OPENAI_API_KEY, GEMINI_API_KEY, ANTHROPIC_API_KEY]),
    ]

    return all(required)

# Export commonly used settings
__all__ = [
    "BASE_DIR",
    "OUTPUT_DIR",
    "CONFIG_DIR",
    "IS_PRODUCTION",
    "IS_DEVELOPMENT",
    "LOG_LEVEL",
    "QUALITY_THRESHOLD",
    "get_api_key",
    "is_configured",
]