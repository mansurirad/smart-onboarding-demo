"""
Gemini Provider - HTTP REST API Implementation
Google Gemini API integration with 4-key support and token tracking
Uses direct HTTP requests to avoid global state issues with SDK
"""

import requests
import json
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


class GeminiProvider(BaseProvider):
    """
    Google Gemini API Provider (HTTP REST Implementation)

    Supports:
    - All Gemini models (Flash, Pro, Thinking)
    - 4 different API keys (true isolation via HTTP headers)
    - Token usage extraction from JSON responses
    - Safety filter handling
    - Rate limit detection

    Uses direct HTTP requests instead of SDK to avoid global state conflicts.
    Each provider instance uses its own API key in request headers.
    """

    # Gemini pricing (FREE for now, but tracked for visibility)
    PRICING = {
        "gemini-2.0-flash-exp": {"input": 0.0, "output": 0.0},
        "gemini-1.5-flash": {"input": 0.0, "output": 0.0},
        "gemini-1.5-pro": {"input": 0.0, "output": 0.0},
        "gemini-2.0-flash-thinking-exp": {"input": 0.0, "output": 0.0},
        "gemini-2.0-flash-thinking-exp-01-21": {"input": 0.0, "output": 0.0},
    }

    # Safety settings mapping (block only high-risk content)
    SAFETY_SETTINGS = [
        {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_ONLY_HIGH"},
        {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_ONLY_HIGH"},
        {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_ONLY_HIGH"},
        {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_ONLY_HIGH"}
    ]

    def __init__(self, provider_name: str, api_key: str, config: Dict[str, Any]):
        """
        Initialize Gemini provider

        Args:
            provider_name: Provider identifier (e.g., "gemini_primary")
            api_key: Gemini API key (used in HTTP headers, not global config)
            config: Provider configuration
        """
        super().__init__(provider_name, api_key, config)

        # Validate API key
        if not self.validate_api_key():
            raise ValueError(f"Invalid API key for {provider_name}")

        # Base URL for Gemini REST API
        self.base_url = config.get("endpoint", "https://generativelanguage.googleapis.com/v1beta")

        logger.debug(f"Initialized {provider_name} with Gemini HTTP REST API (true key isolation)")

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
        Generate completion using Gemini REST API

        Args:
            model: Gemini model name
            prompt: User prompt
            system_prompt: System prompt (prepended to user prompt)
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
            # Build API endpoint URL with API key as query parameter
            url = f"{self.base_url}/models/{model}:generateContent?key={self.api_key}"

            # Combine system + user prompt if system prompt provided
            full_prompt = prompt
            if system_prompt:
                full_prompt = f"{system_prompt}\n\n{prompt}"

            # Build request payload (Gemini REST API format)
            payload = {
                "contents": [
                    {
                        "parts": [
                            {"text": full_prompt}
                        ]
                    }
                ],
                "generationConfig": {
                    "temperature": temperature,
                    "maxOutputTokens": max_tokens,
                    "topP": kwargs.get("top_p", 0.9),
                },
                "safetySettings": self.SAFETY_SETTINGS
            }

            # Make HTTP POST request
            headers = {
                "Content-Type": "application/json"
            }

            response = requests.post(
                url,
                headers=headers,
                json=payload,
                timeout=30
            )

            # Check HTTP status code
            if response.status_code == 429:
                raise RateLimitError(f"{self.provider_name}: Rate limit exceeded (HTTP 429)")
            elif response.status_code == 403:
                raise QuotaExceededError(f"{self.provider_name}: Quota exceeded (HTTP 403)")
            elif response.status_code >= 400:
                error_detail = response.text[:200]
                raise ProviderError(f"{self.provider_name}: HTTP {response.status_code} - {error_detail}")

            # Parse JSON response
            response_data = response.json()

            # Extract candidates
            candidates = response_data.get("candidates", [])
            if not candidates:
                raise ProviderError(f"{self.provider_name}: No candidates in response")

            candidate = candidates[0]

            # Check for safety blocks
            finish_reason = candidate.get("finishReason", "UNKNOWN")

            # Epic 18: Debug logging to diagnose early termination issues
            logger.debug(f"[{self.provider_name}] finishReason: {finish_reason}, tokens_requested: {max_tokens}")

            if finish_reason == "SAFETY" or "SAFETY" in str(finish_reason):
                safety_ratings = candidate.get("safetyRatings", [])
                raise SafetyError(f"{self.provider_name}: Content blocked by safety filters - {finish_reason}")

            # Warn if model stopped early (potential truncation)
            if finish_reason == "MAX_TOKENS":
                logger.warning(f"[{self.provider_name}] Response truncated at max_tokens={max_tokens}")

            # Extract output text
            content = candidate.get("content", {})
            parts = content.get("parts", [])
            if not parts:
                raise ProviderError(f"{self.provider_name}: No content parts in response")

            output_text = parts[0].get("text", "").strip()

            if not output_text:
                raise ProviderError(f"{self.provider_name}: Empty output text")

            # Extract token usage
            token_usage = self.extract_token_usage(response_data, model, start_time)

            return {
                "output": output_text,
                "token_usage": token_usage,
                "raw_response": {
                    "model": model,
                    "finish_reason": finish_reason,
                    "safety_ratings": candidate.get("safetyRatings", [])
                }
            }

        except RateLimitError:
            raise  # Re-raise as-is
        except SafetyError:
            raise  # Re-raise as-is
        except QuotaExceededError:
            raise  # Re-raise as-is
        except requests.exceptions.Timeout:
            raise NetworkError(f"{self.provider_name}: Request timeout")
        except requests.exceptions.ConnectionError as e:
            raise NetworkError(f"{self.provider_name}: Connection error - {e}")
        except requests.exceptions.RequestException as e:
            raise NetworkError(f"{self.provider_name}: Request failed - {e}")
        except json.JSONDecodeError as e:
            raise ProviderError(f"{self.provider_name}: Failed to parse JSON response - {e}")
        except Exception as e:
            error_msg = str(e)
            if "429" in error_msg or "rate limit" in error_msg.lower():
                raise RateLimitError(f"{self.provider_name}: Rate limit exceeded")
            elif "403" in error_msg or "quota" in error_msg.lower():
                raise QuotaExceededError(f"{self.provider_name}: Quota exceeded")
            else:
                raise ProviderError(f"{self.provider_name}: {error_msg}")

    def extract_token_usage(self, response_data: Dict, model: str, start_time: float) -> TokenUsage:
        """
        Extract token usage from Gemini HTTP response

        Args:
            response_data: Parsed JSON response from Gemini API
            model: Model name used
            start_time: Request start timestamp

        Returns:
            TokenUsage object
        """
        # Calculate latency
        latency_ms = int((time.time() - start_time) * 1000)

        # Extract token counts from response
        usage_metadata = response_data.get("usageMetadata", {})

        input_tokens = usage_metadata.get("promptTokenCount", 0)
        output_tokens = usage_metadata.get("candidatesTokenCount", 0)
        total_tokens = usage_metadata.get("totalTokenCount", input_tokens + output_tokens)

        if not usage_metadata:
            logger.warning(f"{self.provider_name}: No usageMetadata in response, tokens set to 0")

        # Calculate cost (Gemini is currently free)
        cost = self.calculate_cost(input_tokens, output_tokens, model)

        return TokenUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            total_tokens=total_tokens,
            cost_usd=cost,
            provider_used=self.provider_name,
            tier_used=self._extract_tier_from_name(),
            model_used=model,
            latency_ms=latency_ms,
            timestamp=datetime.utcnow().isoformat()
        )

    def calculate_cost(self, input_tokens: int, output_tokens: int, model: str) -> float:
        """
        Calculate cost for Gemini API

        Args:
            input_tokens: Number of input tokens
            output_tokens: Number of output tokens
            model: Model identifier

        Returns:
            Cost in USD (currently $0.00 for all Gemini models)
        """
        # Gemini is currently free, but we track "cost" as $0.00
        # This makes it easy to see which tasks used free vs paid models

        # Get pricing for this model (defaults to free)
        pricing = self.PRICING.get(model, {"input": 0.0, "output": 0.0})

        input_cost = (input_tokens / 1_000_000) * pricing["input"]
        output_cost = (output_tokens / 1_000_000) * pricing["output"]

        return round(input_cost + output_cost, 6)  # Round to 6 decimals

    def _extract_tier_from_name(self) -> int:
        """
        Extract tier number from provider name

        Returns:
            Tier number (1-4 for Gemini providers)
        """
        if "primary" in self.provider_name:
            return 1
        elif "backup_1" in self.provider_name:
            return 2
        elif "backup_2" in self.provider_name:
            return 3
        elif "backup_3" in self.provider_name:
            return 4
        else:
            return 0  # Unknown tier
