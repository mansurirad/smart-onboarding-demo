"""
JSON Recovery Utility
Handles malformed JSON responses with intelligent fallback strategies

Features:
- Multiple parsing strategies (direct, markdown extraction, cleaning)
- Automatic retry with stricter prompt
- Validation against expected structure
- Graceful degradation to empty structures
"""

import json
import re
from typing import Dict, Any, Optional, List, Callable
from loguru import logger


class JSONRecovery:
    """
    Multi-strategy JSON recovery system:
    1. Direct parse
    2. Extract JSON from markdown code blocks
    3. Clean common JSON issues (trailing commas, comments)
    4. Retry with stricter prompt
    5. Fallback to empty structure with expected keys
    """

    @classmethod
    def parse_with_recovery(
        cls,
        response_text: str,
        expected_keys: Optional[List[str]] = None,
        retry_callback: Optional[Callable[[], str]] = None,
        task_name: str = "unknown"
    ) -> Dict[str, Any]:
        """
        Parse JSON with multiple recovery strategies

        Args:
            response_text: Raw LLM response (may contain JSON)
            expected_keys: Expected top-level keys for validation
            retry_callback: Function to retry LLM call with stricter prompt
            task_name: Name of task (for logging)

        Returns:
            Parsed JSON dict (or fallback structure if all strategies fail)

        Example:
            >>> data = JSONRecovery.parse_with_recovery(
            ...     response_text='{"competitors": ["example.com"]}',
            ...     expected_keys=["competitors"],
            ...     task_name="competitor_identification"
            ... )
            >>> data["competitors"]
            ['example.com']
        """
        logger.debug(f"[{task_name}] Attempting JSON parse with recovery")

        # Strategy 1: Direct parse
        try:
            data = json.loads(response_text)
            if cls._validate_json(data, expected_keys):
                logger.success(f"[{task_name}] ✓ Direct JSON parse successful")
                return data
            else:
                logger.warning(f"[{task_name}] Direct parse succeeded but validation failed")
        except json.JSONDecodeError as e:
            logger.debug(f"[{task_name}] Direct parse failed: {e}")

        # Strategy 2: Extract from markdown code blocks
        json_match = re.search(r'```(?:json)?\s*\n(.*?)\n```', response_text, re.DOTALL)
        if json_match:
            try:
                data = json.loads(json_match.group(1))
                if cls._validate_json(data, expected_keys):
                    logger.success(f"[{task_name}] ✓ Markdown extraction successful")
                    return data
            except json.JSONDecodeError as e:
                logger.debug(f"[{task_name}] Markdown extraction failed: {e}")

        # Strategy 3: Clean common JSON issues and retry
        cleaned = cls._clean_json(response_text)
        if cleaned != response_text:  # Only try if something was cleaned
            try:
                data = json.loads(cleaned)
                if cls._validate_json(data, expected_keys):
                    logger.success(f"[{task_name}] ✓ JSON cleaning successful")
                    return data
            except json.JSONDecodeError as e:
                logger.debug(f"[{task_name}] Cleaned parse failed: {e}")

        # Strategy 4: Retry with stricter prompt (if callback provided)
        if retry_callback:
            logger.warning(f"[{task_name}] All parse strategies failed, retrying with stricter prompt")
            try:
                new_response = retry_callback()
                # Recursive call but WITHOUT retry_callback to prevent infinite loop
                return cls.parse_with_recovery(
                    response_text=new_response,
                    expected_keys=expected_keys,
                    retry_callback=None,  # ❌ Don't retry again
                    task_name=f"{task_name}_retry"
                )
            except Exception as e:
                logger.error(f"[{task_name}] Retry failed: {e}")

        # Strategy 5: Fallback to empty structure
        logger.error(
            f"[{task_name}] All JSON recovery strategies failed. "
            f"Response preview: {response_text[:200]}..."
        )
        fallback = cls._get_fallback_structure(expected_keys)
        logger.warning(f"[{task_name}] Using fallback structure: {fallback}")
        return fallback

    @classmethod
    def _clean_json(cls, text: str) -> str:
        """
        Clean common JSON formatting issues

        Fixes:
        - Double curly braces {{ → { (common LLM issue with gpt-4o-mini)
        - Trailing commas before } or ]
        - Single-line // comments
        - Unquoted keys (simple cases)

        Args:
            text: Potentially malformed JSON string

        Returns:
            Cleaned JSON string
        """
        # ✅ FIX: Handle double curly braces (common with gpt-4o-mini via OpenRouter)
        # LLMs sometimes output {{ and }} instead of { and } (template syntax confusion)
        if '{{' in text or '}}' in text:
            text = text.replace('{{', '{').replace('}}', '}')
            logger.debug("Fixed double curly braces {{ → {")

        # Remove trailing commas before closing braces/brackets
        text = re.sub(r',\s*([}\]])', r'\1', text)

        # Remove single-line comments (// ...)
        text = re.sub(r'//.*?\n', '\n', text)

        # Remove multi-line comments (/* ... */)
        text = re.sub(r'/\*.*?\*/', '', text, flags=re.DOTALL)

        # Try to fix unquoted keys (simple alphanumeric keys only)
        # This is aggressive and may not work for complex cases
        text = re.sub(r'(\{|,)\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*:', r'\1 "\2":', text)

        return text

    @classmethod
    def _validate_json(cls, data: Any, expected_keys: Optional[List[str]]) -> bool:
        """
        Validate JSON structure

        Args:
            data: Parsed JSON data
            expected_keys: Expected top-level keys (if dict)

        Returns:
            True if valid, False otherwise
        """
        # Must be a dict (not list or primitive)
        if not isinstance(data, dict):
            logger.debug(f"Validation failed: data is {type(data)}, not dict")
            return False

        # If expected keys provided, check they exist
        if expected_keys:
            missing_keys = [key for key in expected_keys if key not in data]
            if missing_keys:
                logger.debug(f"Validation failed: missing keys {missing_keys}")
                return False

        return True

    @classmethod
    def _get_fallback_structure(cls, expected_keys: Optional[List[str]]) -> Dict[str, Any]:
        """
        Generate fallback structure with expected keys

        Args:
            expected_keys: Expected keys to include

        Returns:
            Dict with expected keys set to empty/null values
        """
        if not expected_keys:
            return {}

        fallback = {}
        for key in expected_keys:
            # Infer type from key name
            if any(hint in key.lower() for hint in ["list", "array", "items", "results"]):
                fallback[key] = []  # Empty list
            elif any(hint in key.lower() for hint in ["count", "total", "num"]):
                fallback[key] = 0  # Zero
            elif any(hint in key.lower() for hint in ["flag", "is_", "has_"]):
                fallback[key] = False  # Boolean false
            else:
                fallback[key] = None  # Null

        return fallback

    @classmethod
    def extract_json_array(cls, text: str, array_key: str) -> List[Any]:
        """
        Extract a JSON array by key from response text

        Useful when response is like: "Here are the competitors: {"competitors": [...]}"

        Args:
            text: Response text
            array_key: Key name for the array

        Returns:
            Extracted array or empty list

        Example:
            >>> extract_json_array('{"competitors": ["a.com", "b.com"]}', "competitors")
            ['a.com', 'b.com']
        """
        try:
            data = cls.parse_with_recovery(text, expected_keys=[array_key])
            return data.get(array_key, [])
        except Exception as e:
            logger.error(f"Failed to extract array '{array_key}': {e}")
            return []
