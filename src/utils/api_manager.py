"""
API Manager - 5-Tier Failover Orchestrator
Manages API routing, provider failover, and token tracking across all LLM tasks
"""

import yaml
import os
from typing import Dict, Any, Optional, List
from pathlib import Path
from loguru import logger

from .model_providers import BaseProvider, GeminiProvider, OpenRouterProvider, PerplexityProvider
from .model_providers.base_provider import (
    RateLimitError,
    SafetyError,
    QuotaExceededError,
    NetworkError,
    ProviderError,
    TokenUsage
)
from .model_fallback_manager import ModelFallbackManager
from .rate_limiter import MultiProviderRateLimiter
from src.config.settings import (
    GEMINI_API_KEY,
    GEMINI_API_KEY_2,
    GEMINI_API_KEY_3,
    GEMINI_API_KEY_4,
    GEMINI_API_KEY_BACKUP,
    OPENROUTER_API_KEY,
    PERPLEXITY_API_KEY
)


class APIManager:
    """
    API Manager - Orchestrates 5-tier failover system

    Features:
    - Automatic provider failover (429 → next tier)
    - Token usage tracking for all requests
    - Cost calculation (free + paid models)
    - Provider usage logging
    - Task-specific routing from YAML config
    """

    def __init__(self, config_path: Optional[str] = None):
        """
        Initialize API Manager

        Args:
            config_path: Path to api_routing.yaml (defaults to config/api_routing.yaml)
        """
        # Load routing configuration
        if config_path is None:
            config_path = Path(__file__).parent.parent.parent / "config" / "api_routing.yaml"

        self.config = self._load_config(config_path)

        # Track usage statistics (MUST be initialized BEFORE _initialize_providers)
        # Tier 0 = special research tier (Perplexity), Tiers 1-10 = 10-tier failover chain
        self.usage_stats = {
            "total_requests": 0,
            "successful_requests": 0,
            "failed_requests": 0,
            "provider_usage": {},
            "tier_usage": {0: 0, 1: 0, 2: 0, 3: 0, 4: 0, 5: 0, 6: 0, 7: 0, 8: 0, 9: 0, 10: 0},
        }

        # Initialize rate limiter for all providers
        self.rate_limiter = MultiProviderRateLimiter()

        # Initialize providers
        self.providers: Dict[str, BaseProvider] = {}
        self._initialize_providers()

        logger.info(f"API Manager initialized with {len(self.providers)} providers")

    def _load_config(self, config_path: Path) -> Dict[str, Any]:
        """
        Load routing configuration from YAML

        Args:
            config_path: Path to api_routing.yaml

        Returns:
            Parsed configuration dictionary
        """
        try:
            with open(config_path, 'r') as f:
                config = yaml.safe_load(f)
            logger.debug(f"Loaded routing config from {config_path}")
            return config
        except Exception as e:
            logger.error(f"Failed to load routing config: {e}")
            raise

    def _initialize_providers(self):
        """
        Initialize all provider instances based on configuration

        Creates provider objects for:
        - gemini_primary (Tier 1)
        - gemini_backup_1 (Tier 2)
        - gemini_backup_2 (Tier 3)
        - gemini_backup_3 (Tier 4)
        - openrouter (Tier 5)
        """
        providers_config = self.config.get("providers", {})

        for provider_name, provider_config in providers_config.items():
            provider_type = provider_config.get("type")
            api_key_env = provider_config.get("api_key_env")

            # Get API key from environment
            api_key = self._get_api_key(api_key_env)

            if not api_key:
                logger.warning(f"No API key found for {provider_name} (env: {api_key_env}), skipping")
                continue

            # Create provider instance
            try:
                if provider_type == "gemini":
                    provider = GeminiProvider(provider_name, api_key, provider_config)
                elif provider_type == "openrouter":
                    provider = OpenRouterProvider(provider_name, api_key, provider_config)
                elif provider_type == "perplexity":
                    provider = PerplexityProvider(provider_name, api_key, provider_config)
                else:
                    logger.warning(f"Unknown provider type '{provider_type}' for {provider_name}")
                    continue

                self.providers[provider_name] = provider
                self.usage_stats["provider_usage"][provider_name] = 0
                logger.debug(f"Initialized provider: {provider_name} ({provider_type})")

            except Exception as e:
                logger.error(f"Failed to initialize {provider_name}: {e}")

    def _get_api_key(self, env_var_name: str) -> Optional[str]:
        """
        Get API key from environment variable

        Args:
            env_var_name: Name of environment variable

        Returns:
            API key string or None
        """
        key_mapping = {
            "GEMINI_API_KEY": GEMINI_API_KEY,
            "GEMINI_API_KEY_2": GEMINI_API_KEY_2,
            "GEMINI_API_KEY_3": GEMINI_API_KEY_3,
            "GEMINI_API_KEY_4": GEMINI_API_KEY_4,
            "GEMINI_API_KEY_BACKUP": GEMINI_API_KEY_BACKUP,
            "OPENROUTER_API_KEY": OPENROUTER_API_KEY,
            "PERPLEXITY_API_KEY": PERPLEXITY_API_KEY,
        }
        return key_mapping.get(env_var_name)

    def generate(
        self,
        task_id: str,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Generate completion with automatic failover

        Args:
            task_id: Task identifier (e.g., "task_02_preliminary_planning")
            prompt: User prompt
            system_prompt: Optional system prompt
            temperature: Sampling temperature
            max_tokens: Maximum output tokens
            **kwargs: Additional parameters

        Returns:
            {
                "output": str,  # Generated text
                "token_usage": TokenUsage,  # Token metadata
                "provider_used": str,  # Which provider succeeded
                "tier_used": int,  # Which tier succeeded (1-5)
                "attempts": int,  # Number of attempts before success
                "raw_response": dict  # Raw API response
            }

        Raises:
            ProviderError: All providers failed
        """
        self.usage_stats["total_requests"] += 1

        # Get routing configuration for this task
        task_routing = self._get_task_routing(task_id)

        if not task_routing:
            raise ProviderError(f"No routing configuration found for task: {task_id}")

        # Get primary provider
        primary_config = task_routing.get("primary", {})

        # Get fallback chain: use task-specific if use_default_fallbacks=false, else use shared default
        use_default = task_routing.get("use_default_fallbacks", True)
        if use_default:
            # Use shared default_fallbacks from config (9-tier system)
            fallback_configs = self.config.get("default_fallbacks", [])
        else:
            # Use task-specific fallbacks (for special tasks like image generation)
            fallback_configs = task_routing.get("fallbacks", [])

        # Build attempt chain: [primary] + [fallbacks], skipping duplicates
        primary_provider = primary_config.get("provider")
        primary_model = primary_config.get("model")

        # Filter out fallbacks that match the primary (to avoid wasteful retries)
        deduplicated_fallbacks = [
            fb for fb in fallback_configs
            if fb.get("provider") != primary_provider or fb.get("model") != primary_model
        ]

        attempt_chain = [primary_config] + deduplicated_fallbacks

        # 📊 NEW: Track execution log for dashboard visibility
        execution_log = []

        # Try each provider in sequence
        last_error = None
        for attempt_num, provider_config in enumerate(attempt_chain, 1):
            provider_name = provider_config.get("provider")
            model = provider_config.get("model", kwargs.get("model"))

            # Get provider instance
            provider = self.providers.get(provider_name)
            if not provider:
                logger.warning(f"Provider '{provider_name}' not available, skipping")
                continue

            # Skip if rate limited
            if self.rate_limiter.should_skip_provider(provider_name):
                logger.debug(f"Provider '{provider_name}' temporarily rate limited, skipping to next")
                continue

            # ✅ Translate model name for provider compatibility
            provider_type = provider_config.get("provider", "").split("_")[0]  # e.g., "gemini_primary" → "gemini"
            if "openrouter" in provider_name:
                provider_type = "openrouter"

            compatible_model = ModelFallbackManager.get_compatible_model(provider_type, model)

            logger.info(f"Attempt {attempt_num}: Trying {provider_name} with {compatible_model}")

            # Rate limiting: Check and wait if necessary (synchronous)
            wait_time = self.rate_limiter.acquire(provider_name)
            if wait_time > 0:
                logger.debug(f"Rate limiter delayed {provider_name} by {wait_time:.2f}s")

            try:
                # Call provider with compatible model name
                result = provider.generate(
                    model=compatible_model,
                    prompt=prompt,
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    **kwargs
                )

                # Success! Update stats
                self.usage_stats["successful_requests"] += 1
                self.usage_stats["provider_usage"][provider_name] += 1

                # ✅ FIX: Use attempt_num as tier (position in fallback chain)
                # Previously, tier came from provider which was hardcoded (OpenRouter always returned 5)
                tier = attempt_num  # attempt_num is 1-indexed, matches tier numbering
                result["token_usage"].tier_used = tier  # Update the token_usage object
                self.usage_stats["tier_usage"][tier] += 1

                logger.success(f"✓ Success with {provider_name} (tier {tier}) on attempt {attempt_num}")

                # Record success for circuit breaker
                self.rate_limiter.record_provider_success(provider_name)

                # 📊 Log successful attempt
                execution_log.append({
                    "tier": tier,
                    "provider": provider_name,
                    "model": compatible_model,
                    "status": "success",
                    "error": None
                })

                # Add metadata to response
                result["provider_used"] = provider_name
                result["tier_used"] = tier
                result["attempts"] = attempt_num
                result["execution_log"] = execution_log  # 📊 Include full execution log

                return result

            except (RateLimitError, SafetyError, QuotaExceededError, NetworkError) as e:
                # Retriable error - try next provider
                error_type = type(e).__name__
                logger.warning(f"✗ {provider_name} failed with {error_type}: {e}")
                last_error = e

                # 📊 Log failed attempt
                execution_log.append({
                    "tier": attempt_num,
                    "provider": provider_name,
                    "model": compatible_model,
                    "status": "failed",
                    "error": error_type
                })

                # Record failure for circuit breaker (especially for RateLimitError)
                if isinstance(e, RateLimitError):
                    self.rate_limiter.record_provider_failure(provider_name)

                # Continue to next provider in chain
                continue

            except ProviderError as e:
                # Check if this is a model compatibility error (404, unsupported)
                error_msg = str(e)
                fallback_model = ModelFallbackManager.handle_model_error(
                    error_msg, provider_type, compatible_model, attempt_number=1
                )

                if fallback_model:
                    # Try fallback model on same provider
                    logger.info(f"✅ Trying fallback model: {fallback_model} on {provider_name}")
                    try:
                        result = provider.generate(
                            model=fallback_model,
                            prompt=prompt,
                            system_prompt=system_prompt,
                            temperature=temperature,
                            max_tokens=max_tokens,
                            **kwargs
                        )

                        # Success with fallback model!
                        self.usage_stats["successful_requests"] += 1
                        self.usage_stats["provider_usage"][provider_name] += 1

                        # ✅ FIX: Use attempt_num as tier (position in fallback chain)
                        tier = attempt_num
                        result["token_usage"].tier_used = tier
                        self.usage_stats["tier_usage"][tier] += 1

                        logger.success(f"✓ Success with {provider_name} (tier {tier}) using fallback model {fallback_model}")

                        # 📊 Log successful attempt with fallback model
                        execution_log.append({
                            "tier": tier,
                            "provider": provider_name,
                            "model": fallback_model,
                            "status": "success",
                            "error": None,
                            "fallback_model": True
                        })

                        result["provider_used"] = provider_name
                        result["tier_used"] = tier
                        result["attempts"] = attempt_num
                        result["fallback_model_used"] = True
                        result["execution_log"] = execution_log  # 📊 Include full execution log

                        return result

                    except Exception as fallback_error:
                        logger.warning(f"Fallback model {fallback_model} also failed: {fallback_error}")
                        # 📊 Log fallback model failure
                        execution_log.append({
                            "tier": attempt_num,
                            "provider": provider_name,
                            "model": fallback_model,
                            "status": "failed",
                            "error": type(fallback_error).__name__,
                            "fallback_model": True
                        })

                # Generic provider error - try next provider
                logger.error(f"✗ {provider_name} failed: {e}")
                last_error = e

                # 📊 Log provider error (if not already logged as fallback failure)
                if not fallback_model:
                    execution_log.append({
                        "tier": attempt_num,
                        "provider": provider_name,
                        "model": compatible_model,
                        "status": "failed",
                        "error": "ProviderError"
                    })

                continue

        # All providers failed
        self.usage_stats["failed_requests"] += 1
        error_msg = f"All providers failed for {task_id}. Last error: {last_error}"
        logger.error(error_msg)
        raise ProviderError(error_msg)

    def _get_task_routing(self, task_id: str) -> Optional[Dict[str, Any]]:
        """
        Get routing configuration for a specific task

        Args:
            task_id: Task identifier

        Returns:
            Task routing configuration or None
        """
        task_routing = self.config.get("task_routing", {})
        return task_routing.get(task_id)

    def get_usage_stats(self) -> Dict[str, Any]:
        """
        Get usage statistics

        Returns:
            Dictionary with usage statistics
        """
        return {
            **self.usage_stats,
            "success_rate": (
                self.usage_stats["successful_requests"] / self.usage_stats["total_requests"]
                if self.usage_stats["total_requests"] > 0
                else 0.0
            )
        }

    def __repr__(self) -> str:
        return (
            f"APIManager("
            f"providers={len(self.providers)}, "
            f"requests={self.usage_stats['total_requests']}, "
            f"success_rate={self.get_usage_stats()['success_rate']:.2%}"
            f")"
        )


# Singleton instance for global access
_api_manager_instance: Optional[APIManager] = None


def get_api_manager(config_path: Optional[str] = None) -> APIManager:
    """
    Get or create API Manager singleton instance

    Args:
        config_path: Optional path to api_routing.yaml

    Returns:
        APIManager instance
    """
    global _api_manager_instance

    if _api_manager_instance is None:
        _api_manager_instance = APIManager(config_path)

    return _api_manager_instance
