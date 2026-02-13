"""
Base Provider Abstract Class
Defines interface for all LLM providers with token tracking
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, Optional
from dataclasses import dataclass
import time


@dataclass
class TokenUsage:
    """Token usage metadata from API response"""
    input_tokens: int
    output_tokens: int
    total_tokens: int
    cost_usd: float
    provider_used: str
    tier_used: int
    model_used: str
    latency_ms: int
    timestamp: str

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for checkpoint storage"""
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.total_tokens,
            "cost_usd": self.cost_usd,
            "provider_used": self.provider_used,
            "tier_used": self.tier_used,
            "model_used": self.model_used,
            "latency_ms": self.latency_ms,
            "timestamp": self.timestamp
        }


class BaseProvider(ABC):
    """
    Abstract base class for all LLM providers

    Ensures consistent interface across Gemini, OpenRouter, Perplexity, etc.
    All providers MUST extract token usage and calculate costs.
    """

    def __init__(self, provider_name: str, api_key: str, config: Dict[str, Any]):
        """
        Initialize provider

        Args:
            provider_name: Identifier (e.g., "gemini_primary", "openrouter")
            api_key: API key for this provider
            config: Provider configuration from api_routing.yaml
        """
        self.provider_name = provider_name
        self.api_key = api_key
        self.config = config
        self.endpoint = config.get("endpoint")
        self.rate_limit_rpm = config.get("rate_limit_rpm", 60)

    @abstractmethod
    def generate(
        self,
        model: str,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Generate completion from LLM

        Args:
            model: Model identifier (e.g., "gemini-2.0-flash-exp")
            prompt: User prompt
            system_prompt: Optional system prompt
            temperature: Sampling temperature
            max_tokens: Maximum tokens to generate
            **kwargs: Additional provider-specific parameters

        Returns:
            {
                "output": str,  # Generated text
                "token_usage": TokenUsage,  # Token metadata
                "raw_response": Dict  # Raw API response (for debugging)
            }

        Raises:
            RateLimitError: 429 rate limit exceeded
            SafetyError: Content blocked by safety filters
            QuotaExceededError: API quota exhausted
            ProviderError: Other API errors
        """
        pass

    @abstractmethod
    def extract_token_usage(self, response: Any, start_time: float) -> TokenUsage:
        """
        Extract token usage metadata from API response

        Args:
            response: Raw API response object
            start_time: Request start timestamp (for latency calculation)

        Returns:
            TokenUsage object with all metadata
        """
        pass

    @abstractmethod
    def calculate_cost(self, input_tokens: int, output_tokens: int, model: str) -> float:
        """
        Calculate cost in USD based on model pricing

        Args:
            input_tokens: Number of input tokens
            output_tokens: Number of output tokens
            model: Model identifier

        Returns:
            Cost in USD (e.g., 0.0015 for $0.0015)
        """
        pass

    def validate_api_key(self) -> bool:
        """
        Validate API key is present and properly formatted

        Returns:
            True if valid, False otherwise
        """
        if not self.api_key:
            return False
        if len(self.api_key) < 10:  # Basic sanity check
            return False
        return True

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(name='{self.provider_name}', endpoint='{self.endpoint}')"


# Custom Exceptions
class ProviderError(Exception):
    """Base exception for provider errors"""
    pass


class RateLimitError(ProviderError):
    """429 Rate limit exceeded"""
    pass


class SafetyError(ProviderError):
    """Content blocked by safety filters (finish_reason: 2)"""
    pass


class QuotaExceededError(ProviderError):
    """API quota exhausted"""
    pass


class NetworkError(ProviderError):
    """Network or connectivity issue"""
    pass
