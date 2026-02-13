"""
Perplexity Provider
Specialized research API with real-time web search and citations
"""

import requests
from typing import Dict, Any, Optional
import time
from datetime import datetime
from loguru import logger

from .base_provider import (
    BaseProvider,
    TokenUsage,
    RateLimitError,
    SafetyError,
    QuotaExceededError,
    NetworkError,
    ProviderError
)


class PerplexityProvider(BaseProvider):
    """
    Perplexity API Provider

    Supports:
    - Sonar models (research-optimized)
    - Real-time web search
    - Citation extraction
    - Token usage tracking
    """

    # Perplexity pricing (per 1M tokens + per search)
    PRICING = {
        "sonar": {"input": 0.0, "output": 0.0, "per_search": 0.0},  # Free tier
        "sonar-pro": {"input": 3.0, "output": 15.0, "per_search": 0.005},  # Pro: $5/1000 searches
    }

    def __init__(self, provider_name: str, api_key: str, config: Dict[str, Any]):
        """
        Initialize Perplexity provider

        Args:
            provider_name: Provider identifier (e.g., "perplexity")
            api_key: Perplexity API key
            config: Provider configuration
        """
        super().__init__(provider_name, api_key, config)

        # Validate API key
        if not self.validate_api_key():
            raise ValueError(f"Invalid API key for {provider_name}")

        # Perplexity endpoint (OpenAI-compatible)
        self.endpoint = config.get("endpoint", "https://api.perplexity.ai")
        self.chat_endpoint = f"{self.endpoint}/chat/completions"

        logger.debug(f"Initialized {provider_name} with Perplexity API")

    def generate(
        self,
        model: str,
        prompt: str,
        system_prompt: Optional[str] = None,
        temperature: float = 0.3,
        max_tokens: int = 1024,
        **kwargs
    ) -> Dict[str, Any]:
        """
        Generate completion using Perplexity API

        Args:
            model: Model identifier (e.g., "sonar", "sonar-pro")
            prompt: User prompt
            system_prompt: System prompt (separate message)
            temperature: Sampling temperature
            max_tokens: Maximum output tokens
            **kwargs: Additional parameters

        Returns:
            {
                "output": str,
                "token_usage": TokenUsage,
                "raw_response": dict,
                "citations": list  # Perplexity-specific
            }
        """
        start_time = time.time()

        try:
            # Prepare messages (OpenAI format)
            messages = []
            if system_prompt:
                messages.append({"role": "system", "content": system_prompt})
            messages.append({"role": "user", "content": prompt})

            # Prepare request payload
            payload = {
                "model": model,
                "messages": messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "return_citations": kwargs.get("return_citations", True),
                "return_images": kwargs.get("return_images", False),
            }

            # Headers
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }

            # Call Perplexity API
            response = requests.post(
                self.chat_endpoint,
                json=payload,
                headers=headers,
                timeout=kwargs.get("timeout", 90)  # Research takes longer
            )

            # Handle HTTP errors
            if response.status_code != 200:
                self._handle_error_response(response)

            # Parse response
            response_data = response.json()

            # Extract output text
            if not response_data.get("choices"):
                raise ProviderError("No choices in response")

            output_text = response_data["choices"][0]["message"]["content"].strip()

            # Extract citations (Perplexity-specific)
            # PRIORITY: Use search_results (has title, url, date, snippet) over citations (URLs only)
            search_results = response_data.get("search_results", [])
            if search_results:
                # search_results format: [{title, url, date, snippet, source}, ...]
                # This provides richer metadata for E-E-A-T
                citations = search_results
                logger.debug(f"Using search_results: {len(citations)} citations with metadata")
            else:
                # Fallback to citations (URL strings only)
                citations = response_data.get("citations", [])
                logger.debug(f"Fallback to citations: {len(citations)} URLs (no metadata)")

            # Extract token usage
            token_usage = self.extract_token_usage(response_data, start_time)

            return {
                "output": output_text,
                "token_usage": token_usage,
                "raw_response": {
                    "model": response_data.get("model", model),
                    "id": response_data.get("id"),
                    "citations_count": len(citations)
                },
                "citations": citations  # Perplexity-specific
            }

        except requests.exceptions.RequestException as e:
            error_msg = str(e)
            if "429" in error_msg or "rate limit" in error_msg.lower():
                raise RateLimitError(f"{self.provider_name}: Rate limit exceeded")
            elif "network" in error_msg.lower() or "connection" in error_msg.lower():
                raise NetworkError(f"{self.provider_name}: {error_msg}")
            else:
                raise ProviderError(f"{self.provider_name}: {error_msg}")

        except Exception as e:
            error_msg = str(e)

            # Classify error type
            if "429" in error_msg or "rate limit" in error_msg.lower():
                raise RateLimitError(f"{self.provider_name}: Rate limit exceeded")
            elif "403" in error_msg or "quota" in error_msg.lower():
                raise QuotaExceededError(f"{self.provider_name}: Quota exceeded")
            elif "network" in error_msg.lower() or "connection" in error_msg.lower():
                raise NetworkError(f"{self.provider_name}: {error_msg}")
            else:
                raise ProviderError(f"{self.provider_name}: {error_msg}")

    def _handle_error_response(self, response: requests.Response):
        """
        Handle HTTP error responses from Perplexity

        Args:
            response: Failed HTTP response

        Raises:
            Appropriate exception based on status code
        """
        status_code = response.status_code
        error_msg = response.text

        if status_code == 429:
            raise RateLimitError(f"{self.provider_name}: Rate limit exceeded")
        elif status_code == 403:
            raise QuotaExceededError(f"{self.provider_name}: Quota exceeded or invalid API key")
        elif status_code == 400:
            raise ProviderError(f"{self.provider_name}: Bad request - {error_msg}")
        elif status_code == 500:
            raise NetworkError(f"{self.provider_name}: Server error - {error_msg}")
        else:
            raise ProviderError(f"{self.provider_name}: HTTP {status_code} - {error_msg}")

    def extract_token_usage(self, response_data: Dict[str, Any], start_time: float) -> TokenUsage:
        """
        Extract token usage from Perplexity response

        Args:
            response_data: Parsed JSON response
            start_time: Request start timestamp

        Returns:
            TokenUsage object
        """
        # Calculate latency
        latency_ms = int((time.time() - start_time) * 1000)

        # Extract token counts from usage field
        usage = response_data.get("usage", {})

        input_tokens = usage.get("prompt_tokens", 0)
        output_tokens = usage.get("completion_tokens", 0)
        total_tokens = usage.get("total_tokens", input_tokens + output_tokens)

        # Get model used
        model_used = response_data.get("model", "unknown")

        # Calculate cost
        cost = self.calculate_cost(input_tokens, output_tokens, model_used)

        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            cost_usd=cost,
            provider_used=self.provider_name,
            tier_used=self._extract_tier_from_name(),
            model_used=model_used,
            latency_ms=latency_ms,
            timestamp=datetime.utcnow().isoformat()
        )

    def calculate_cost(self, input_tokens: int, output_tokens: int, model: str) -> float:
        """
        Calculate cost for Perplexity API

        Args:
            input_tokens: Number of input tokens
            output_tokens: Number of output tokens
            model: Model identifier

        Returns:
            Cost in USD (free for sonar, paid for sonar-pro)
        """
        # Get pricing for this model (defaults to free)
        pricing = self.PRICING.get(model, {"input": 0.0, "output": 0.0, "per_search": 0.0})

        # Calculate cost (pricing is per 1M tokens)
        input_cost = (input_tokens / 1_000_000) * pricing["input"]
        output_cost = (output_tokens / 1_000_000) * pricing["output"]
        search_cost = pricing.get("per_search", 0.0)  # $0.005 per search for sonar-pro

        total_cost = input_cost + output_cost + search_cost
        return round(total_cost, 6)  # Round to 6 decimals

    def _extract_tier_from_name(self) -> int:
        """
        Extract tier number from provider name

        Returns:
            Tier number (1 = primary provider)
        """
        # Perplexity is the primary provider for research tasks
        return 1  # Primary tier (was 0, but confusing in dashboard)
