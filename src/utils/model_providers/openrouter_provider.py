"""
OpenRouter Provider
Multi-model API access (Gemini, Claude, GPT, etc.) with token tracking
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


class OpenRouterProvider(BaseProvider):
    """
    OpenRouter API Provider

    Supports:
    - Multiple model families (Gemini, Claude, GPT)
    - OpenAI-compatible API format
    - Token usage extraction
    - Rate limit handling
    - Cost calculation (paid models)
    """

    # OpenRouter pricing (varies by model)
    # Prices in USD per 1M tokens
    PRICING = {
        "google/gemini-2.0-flash-exp": {"input": 0.0, "output": 0.0},  # Free
        "google/gemini-1.5-flash": {"input": 0.0, "output": 0.0},  # Free
        "google/gemini-1.5-pro": {"input": 0.0, "output": 0.0},  # Free
        "anthropic/claude-3.5-haiku": {"input": 1.0, "output": 5.0},  # Paid
        "anthropic/claude-3.5-sonnet": {"input": 3.0, "output": 15.0},  # Paid
        "openai/gpt-4o-mini": {"input": 0.15, "output": 0.6},  # Paid
        "openai/gpt-4o": {"input": 2.5, "output": 10.0},  # Paid
    }

    def __init__(self, provider_name: str, api_key: str, config: Dict[str, Any]):
        """
        Initialize OpenRouter provider

        Args:
            provider_name: Provider identifier (e.g., "openrouter")
            api_key: OpenRouter API key
            config: Provider configuration
        """
        super().__init__(provider_name, api_key, config)

        # Validate API key
        if not self.validate_api_key():
            raise ValueError(f"Invalid API key for {provider_name}")

        # OpenRouter endpoint (OpenAI-compatible)
        self.endpoint = config.get("endpoint", "https://openrouter.ai/api/v1")
        self.chat_endpoint = f"{self.endpoint}/chat/completions"

        logger.debug(f"Initialized {provider_name} with OpenRouter API")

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
        Generate completion using OpenRouter API

        Args:
            model: Model identifier (e.g., "google/gemini-2.0-flash-exp")
            prompt: User prompt
            system_prompt: System prompt (separate message)
            temperature: Sampling temperature
            max_tokens: Maximum output tokens
            **kwargs: Additional parameters

        Returns:
            {
                "output": str,
                "token_usage": TokenUsage,
                "raw_response": dict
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
                "top_p": kwargs.get("top_p", 0.9),
            }

            # Headers
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": kwargs.get("referer", "https://directdrive.ai"),
                "X-Title": kwargs.get("app_name", "DirectDrive Content Engine")
            }

            # Call OpenRouter API
            response = requests.post(
                self.chat_endpoint,
                json=payload,
                headers=headers,
                timeout=kwargs.get("timeout", 60)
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

            # Check for finish reason issues
            finish_reason = response_data["choices"][0].get("finish_reason", "stop")
            if finish_reason == "content_filter":
                raise SafetyError(f"Content blocked by safety filters: {finish_reason}")

            # Extract token usage
            token_usage = self.extract_token_usage(response_data, start_time)

            return {
                "output": output_text,
                "token_usage": token_usage,
                "raw_response": {
                    "model": response_data.get("model", model),
                    "finish_reason": finish_reason,
                    "id": response_data.get("id"),
                }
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
            elif "content_filter" in error_msg or "safety" in error_msg.lower():
                raise SafetyError(f"{self.provider_name}: {error_msg}")
            elif "network" in error_msg.lower() or "connection" in error_msg.lower():
                raise NetworkError(f"{self.provider_name}: {error_msg}")
            else:
                raise ProviderError(f"{self.provider_name}: {error_msg}")

    def _handle_error_response(self, response: requests.Response):
        """
        Handle HTTP error responses from OpenRouter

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
        Extract token usage from OpenRouter response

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
            tier_used=5,  # OpenRouter is always Tier 5
            model_used=model_used,
            latency_ms=latency_ms,
            timestamp=datetime.utcnow().isoformat()
        )

    def calculate_cost(self, input_tokens: int, output_tokens: int, model: str) -> float:
        """
        Calculate cost for OpenRouter API

        Args:
            input_tokens: Number of input tokens
            output_tokens: Number of output tokens
            model: Model identifier

        Returns:
            Cost in USD (varies by model - some free, some paid)
        """
        # Get pricing for this model (defaults to free)
        pricing = self.PRICING.get(model, {"input": 0.0, "output": 0.0})

        # Calculate cost (pricing is per 1M tokens)
        input_cost = (input_tokens / 1_000_000) * pricing["input"]
        output_cost = (output_tokens / 1_000_000) * pricing["output"]

        return round(input_cost + output_cost, 6)  # Round to 6 decimals
