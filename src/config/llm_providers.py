"""
LLM Provider Configuration with Fallback Chain
Intelligently switches between providers based on availability and rate limits
"""

import os
from typing import Optional, Dict, Any
from dataclasses import dataclass
from enum import Enum

class LLMProvider(Enum):
    """Available LLM providers"""
    GEMINI = "gemini"
    OPENROUTER = "openrouter"
    OPENAI = "openai"
    PERPLEXITY = "perplexity"

@dataclass
class ProviderConfig:
    """Configuration for each LLM provider"""
    name: str
    api_key: str
    models: Dict[str, str]
    rate_limit: int  # requests per minute
    cost_per_1k: float  # average cost per 1000 tokens
    priority: int  # 1 = highest priority
    enabled: bool

class LLMProviderManager:
    """Manages multiple LLM providers with automatic fallback"""

    def __init__(self):
        """Initialize provider configurations"""
        self.providers = self._load_providers()
        self.current_provider = None
        self.rate_limit_tracker = {}

    def _load_providers(self) -> Dict[str, ProviderConfig]:
        """Load provider configurations from environment"""
        providers = {}

        # Gemini (Primary - Free tier)
        gemini_key = os.getenv("GEMINI_API_KEY")
        if gemini_key:
            providers["gemini"] = ProviderConfig(
                name="Google Gemini",
                api_key=gemini_key,
                models={
                    "default": "gemini-2.0-flash-exp",
                    "advanced": "gemini-1.5-pro"
                },
                rate_limit=10,  # Free tier limit
                cost_per_1k=0.0,  # Free
                priority=1,  # Highest priority (free)
                enabled=True
            )

        # Gemini Backup
        gemini_backup = os.getenv("GEMINI_API_KEY_BACKUP")
        if gemini_backup:
            providers["gemini_backup"] = ProviderConfig(
                name="Google Gemini (Backup)",
                api_key=gemini_backup,
                models={
                    "default": "gemini-2.0-flash-exp",
                    "advanced": "gemini-1.5-pro"
                },
                rate_limit=10,
                cost_per_1k=0.0,
                priority=2,
                enabled=True
            )

        # OpenRouter (Secondary - Paid but versatile)
        openrouter_key = os.getenv("OPENROUTER_API_KEY")
        if openrouter_key:
            providers["openrouter"] = ProviderConfig(
                name="OpenRouter",
                api_key=openrouter_key,
                models={
                    "cheap": "openai/gpt-3.5-turbo",
                    "default": "anthropic/claude-3-haiku",
                    "advanced": "anthropic/claude-3-sonnet",
                    "free_llama": "meta-llama/llama-3.1-8b-instruct:free",
                    "free_gemma": "google/gemma-2-9b-it:free"
                },
                rate_limit=100,  # Much higher limit
                cost_per_1k=0.003,  # Average cost
                priority=3,
                enabled=True
            )

        # OpenAI (Backup - if credits available)
        openai_key = os.getenv("OPENAI_API_KEY")
        if openai_key:
            providers["openai"] = ProviderConfig(
                name="OpenAI",
                api_key=openai_key,
                models={
                    "cheap": "gpt-3.5-turbo",
                    "default": "gpt-4-turbo-preview",
                    "advanced": "gpt-4"
                },
                rate_limit=60,
                cost_per_1k=0.002,
                priority=4,
                enabled=False  # Disabled due to quota issues
            )

        # Perplexity (Research tasks)
        perplexity_key = os.getenv("PERPLEXITY_API_KEY")
        if perplexity_key:
            providers["perplexity"] = ProviderConfig(
                name="Perplexity",
                api_key=perplexity_key,
                models={
                    "default": "sonar",
                    "advanced": "sonar-pro"
                },
                rate_limit=20,
                cost_per_1k=0.001,
                priority=5,
                enabled=False  # Disabled due to 400 errors
            )

        return providers

    def get_active_provider(self) -> Optional[ProviderConfig]:
        """Get the currently active provider based on priority and availability"""
        # Sort providers by priority
        sorted_providers = sorted(
            [p for p in self.providers.values() if p.enabled],
            key=lambda x: x.priority
        )

        for provider in sorted_providers:
            # Check if provider is rate limited
            if not self._is_rate_limited(provider.name):
                return provider

        return None

    def _is_rate_limited(self, provider_name: str) -> bool:
        """Check if provider is currently rate limited"""
        # Implement rate limit tracking logic here
        # For now, return False
        return False

    def get_fallback_chain(self) -> list:
        """Get ordered list of providers for fallback"""
        return sorted(
            [p for p in self.providers.values() if p.enabled],
            key=lambda x: x.priority
        )

    def get_provider_status(self) -> Dict[str, Any]:
        """Get status of all providers"""
        status = {}
        for name, provider in self.providers.items():
            status[name] = {
                "enabled": provider.enabled,
                "priority": provider.priority,
                "rate_limit": provider.rate_limit,
                "cost_per_1k": provider.cost_per_1k,
                "models": list(provider.models.keys())
            }
        return status

# Example usage
if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()

    manager = LLMProviderManager()

    print("LLM Provider Configuration")
    print("=" * 60)

    # Get active provider
    active = manager.get_active_provider()
    if active:
        print(f"Active Provider: {active.name}")
        print(f"Priority: {active.priority}")
        print(f"Rate Limit: {active.rate_limit}/min")
        print(f"Cost: ${active.cost_per_1k}/1k tokens")

    print("\nFallback Chain:")
    print("-" * 40)
    for i, provider in enumerate(manager.get_fallback_chain(), 1):
        print(f"{i}. {provider.name} (Priority: {provider.priority})")

    print("\nAll Providers Status:")
    print("-" * 40)
    for name, status in manager.get_provider_status().items():
        enabled = "✅" if status["enabled"] else "❌"
        print(f"{enabled} {name}: Priority {status['priority']}, "
              f"{status['rate_limit']} req/min, "
              f"${status['cost_per_1k']}/1k tokens")