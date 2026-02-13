"""
Intelligent Model Fallback Manager
Handles API changes, unsupported models, and automatic fallback

Features:
- Provider-specific model translation (e.g., OpenRouter model names)
- Automatic detection of 404/unsupported model errors
- Intelligent fallback suggestions based on error type
- Prevents hard failures due to API updates
"""

from typing import Optional, Dict
from loguru import logger


class ModelFallbackManager:
    """
    Automatically handles:
    - Unsupported models (404 errors)
    - Deprecated models
    - Provider-specific model name mapping
    - Intelligent fallback suggestions
    """

    # Provider-specific model name translation
    PROVIDER_MODEL_MAP = {
        "openrouter": {
            # ✅ FREE Gemini models on OpenRouter (use :free suffix for 100% savings!)
            "gemini-2.0-flash-exp": "google/gemini-2.0-flash-exp:free",  # FREE! Best for long content (1M context)
            "gemini-2.0-flash-thinking-exp": "google/gemini-2.0-flash-thinking-exp:free",  # FREE! Best for planning
            "gemini-2.0-flash-thinking-exp-01-21": "google/gemini-2.0-flash-thinking-exp:free",  # FREE!
            "gemini-1.5-flash": "google/gemini-2.0-flash-exp:free",  # FREE! Redirect to latest free model
            "gemini-1.5-pro": "google/gemini-2.0-flash-exp:free",  # FREE! Redirect to latest free model
            "gemini-flash-1.5": "google/gemini-2.0-flash-exp:free",  # FREE! Task 2 fallback compatibility

            # Claude models (keep as fallback)
            "claude-3.5-haiku": "anthropic/claude-3.5-haiku",
            "claude-3.5-sonnet": "anthropic/claude-3.5-sonnet",
            "claude-3-opus": "anthropic/claude-3-opus",

            # OpenAI models (keep as fallback)
            "gpt-4o-mini": "openai/gpt-4o-mini",
            "gpt-4o": "openai/gpt-4o",
            "gpt-3.5-turbo": "openai/gpt-3.5-turbo",
        },
        "gemini": {
            # Direct Gemini API supports all models (pass-through)
            "*": "*"  # Wildcard: return model as-is
        },
        "perplexity": {
            # Perplexity models
            "sonar": "sonar",
            "sonar-pro": "sonar-pro",
        }
    }

    # Fallback chains by model family (when original model fails)
    # ✅ PRIORITIZE FREE MODELS FIRST, paid models as last resort
    FALLBACK_CHAINS = {
        "gemini": [
            "google/gemini-2.0-flash-exp:free",        # FREE! Try free Gemini first
            "meta-llama/llama-3.2-90b-vision-instruct:free",  # FREE! Alternative
            "qwen/qwen-2.5-72b-instruct:free",         # FREE! Another option
            "anthropic/claude-3.5-haiku",              # PAID fallback (proven to work)
            "anthropic/claude-3.5-sonnet",             # PAID fallback
            "openai/gpt-4o-mini",                      # PAID fallback
        ],
        "claude": [
            "google/gemini-2.0-flash-exp:free",        # FREE! Try free model first
            "anthropic/claude-3.5-haiku",              # PAID fallback
            "anthropic/claude-3.5-sonnet",             # PAID fallback
            "openai/gpt-4o-mini",                      # PAID fallback
        ],
        "gpt": [
            "google/gemini-2.0-flash-exp:free",        # FREE! Try free model first
            "openai/gpt-4o-mini",                      # PAID fallback
            "openai/gpt-4o",                           # PAID fallback
            "anthropic/claude-3.5-haiku",              # PAID fallback
        ]
    }

    @classmethod
    def get_compatible_model(cls, provider_type: str, requested_model: str) -> str:
        """
        Get provider-compatible model name

        Args:
            provider_type: "openrouter", "gemini", "perplexity"
            requested_model: Model requested in config

        Returns:
            Compatible model name for that provider

        Example:
            >>> get_compatible_model("openrouter", "gemini-2.0-flash-exp")
            "google/gemini-flash-1.5"
        """
        mapping = cls.PROVIDER_MODEL_MAP.get(provider_type, {})

        # Check if model needs translation
        if requested_model in mapping:
            translated = mapping[requested_model]
            if translated != requested_model:
                logger.info(f"Model translation: {requested_model} → {translated} (for {provider_type})")
            return translated

        # Check if wildcard pass-through exists
        if "*" in mapping:
            return requested_model

        # Default: return as-is and let provider fail gracefully
        logger.warning(f"No translation found for {requested_model} on {provider_type}, using as-is")
        return requested_model

    @classmethod
    def handle_model_error(
        cls,
        error_msg: str,
        provider_type: str,
        model: str,
        attempt_number: int = 1
    ) -> Optional[str]:
        """
        Analyze error and suggest alternative model

        Args:
            error_msg: Error message from provider
            provider_type: Provider that failed ("openrouter", "gemini", etc.)
            model: Model that failed
            attempt_number: Which fallback attempt this is (1-based)

        Returns:
            Alternative model to try, or None if no fallback available

        Example:
            >>> handle_model_error("404: Model not found", "openrouter", "gemini-2.0-flash-exp")
            "google/gemini-flash-1.5"
        """
        # Detect error type
        is_404 = "404" in error_msg or "not found" in error_msg.lower()
        is_unsupported = "unsupported" in error_msg.lower() or "invalid model" in error_msg.lower()

        if not (is_404 or is_unsupported):
            return None  # Not a model compatibility error

        logger.warning(f"Model {model} not supported on {provider_type}, trying fallback #{attempt_number}")

        # Detect model family
        model_family = cls._detect_model_family(model)

        if model_family and model_family in cls.FALLBACK_CHAINS:
            fallback_chain = cls.FALLBACK_CHAINS[model_family]

            # Try next fallback in chain (attempt_number is 1-based)
            if attempt_number <= len(fallback_chain):
                fallback_model = fallback_chain[attempt_number - 1]
                logger.info(f"Fallback #{attempt_number}: Trying {fallback_model}")
                return fallback_model

        # Generic fallback for OpenRouter - ✅ USE FREE MODELS FIRST!
        if provider_type == "openrouter":
            if attempt_number == 1:
                return "google/gemini-2.0-flash-exp:free"  # FREE! Try free Gemini first
            elif attempt_number == 2:
                return "meta-llama/llama-3.2-90b-vision-instruct:free"  # FREE! Alternative
            elif attempt_number == 3:
                return "anthropic/claude-3.5-haiku"  # PAID fallback (cheap and reliable)
            elif attempt_number == 4:
                return "openai/gpt-4o-mini"  # PAID fallback

        logger.error(f"No more fallback models available for {model} on {provider_type}")
        return None

    @classmethod
    def _detect_model_family(cls, model: str) -> Optional[str]:
        """
        Detect model family from model name

        Args:
            model: Model name

        Returns:
            Model family ("gemini", "claude", "gpt") or None
        """
        model_lower = model.lower()

        if "gemini" in model_lower or "google" in model_lower:
            return "gemini"
        elif "claude" in model_lower or "anthropic" in model_lower:
            return "claude"
        elif "gpt" in model_lower or "openai" in model_lower:
            return "gpt"

        return None

    @classmethod
    def get_fallback_chain(cls, model: str) -> list:
        """
        Get complete fallback chain for a model

        Args:
            model: Model name

        Returns:
            List of fallback models to try in order

        Example:
            >>> get_fallback_chain("gemini-2.0-flash-exp")
            ["google/gemini-flash-1.5", "google/gemini-pro-1.5", "anthropic/claude-3.5-haiku"]
        """
        family = cls._detect_model_family(model)
        if family and family in cls.FALLBACK_CHAINS:
            return cls.FALLBACK_CHAINS[family]
        return []
