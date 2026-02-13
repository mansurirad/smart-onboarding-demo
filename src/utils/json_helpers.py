"""
JSON Helpers - Utilities for handling LLM JSON outputs
Handles markdown wrapping, JSON recovery, and validation
"""

import re
import json
from typing import Any, Optional
from loguru import logger


def strip_markdown_wrapper(text: str) -> str:
    """
    Remove markdown code block wrappers from LLM response

    Handles common patterns:
    - ```json\n{...}\n```
    - ```json{...}```
    - ```\n{...}\n```
    - ` ```json {...} ``` ` (inline)

    Args:
        text: Raw LLM response text

    Returns:
        Cleaned JSON text without markdown wrappers

    Examples:
        >>> strip_markdown_wrapper('```json\\n{"key": "value"}\\n```')
        '{"key": "value"}'

        >>> strip_markdown_wrapper('{"key": "value"}')
        '{"key": "value"}'
    """
    if not text:
        return text

    original_len = len(text)
    text = text.strip()

    # ENHANCED: Multiple pattern matching with validation

    # Pattern 1: Standard markdown with closing backticks (```json ... ```)
    pattern1 = r'^```(?:json)?\s*\n?(.*?)\n?```\s*$'
    match = re.match(pattern1, text, re.DOTALL)
    if match:
        cleaned = match.group(1).strip()
        logger.info(f"✂️ Stripped markdown wrapper (Pattern 1): {original_len} → {len(cleaned)} chars")
        return cleaned

    # Pattern 2: Opening backticks only (LLM forgot closing)
    pattern2 = r'^```(?:json)?\s*\n?(.*)$'
    match = re.match(pattern2, text, re.DOTALL)
    if match:
        candidate = match.group(1).strip()
        # Validate it looks like JSON (starts with { or [)
        if candidate.startswith(('{', '[')):
            logger.info(f"✂️ Stripped markdown wrapper (Pattern 2 - no closing backticks): {original_len} → {len(candidate)} chars")
            return candidate

    # Pattern 3: Inline format ```json{...}```
    pattern3 = r'^```json\s*([\{\[].*[\}\]])\s*```$'
    match = re.match(pattern3, text, re.DOTALL)
    if match:
        cleaned = match.group(1).strip()
        logger.info(f"✂️ Stripped markdown wrapper (Pattern 3 - inline): {original_len} → {len(cleaned)} chars")
        return cleaned

    # No markdown found - return as-is
    if original_len == len(text):
        logger.warning(f"⚠️ strip_markdown_wrapper did NOT modify text (len={original_len})")
    logger.debug(f"No markdown wrapper found, returning original text ({len(text)} chars)")
    return text


def validate_json_string(text: str) -> bool:
    """
    Check if text is valid JSON

    Args:
        text: Text to validate

    Returns:
        True if valid JSON, False otherwise
    """
    try:
        json.loads(text)
        return True
    except (json.JSONDecodeError, TypeError):
        return False


def parse_json_with_recovery(
    text: str,
    strip_markdown: bool = True,
    task_name: Optional[str] = None
) -> Any:
    """
    Parse JSON with automatic markdown stripping and recovery

    Args:
        text: Raw text from LLM
        strip_markdown: Whether to strip markdown wrappers first
        task_name: Optional task name for logging

    Returns:
        Parsed JSON object (dict or list)

    Raises:
        json.JSONDecodeError: If all parsing attempts fail
    """
    task_label = f"[{task_name}] " if task_name else ""

    # Step 1: Strip markdown if requested
    if strip_markdown:
        cleaned_text = strip_markdown_wrapper(text)
    else:
        cleaned_text = text

    # Step 2: Try direct JSON parse
    try:
        parsed = json.loads(cleaned_text)
        logger.debug(f"{task_label}✓ Direct JSON parse successful")
        return parsed
    except json.JSONDecodeError as e:
        logger.debug(f"{task_label}Direct JSON parse failed: {e}")

    # Step 3: Try with more aggressive cleaning
    try:
        # Remove any leading/trailing whitespace and control characters
        cleaned_text = re.sub(r'^\s+', '', cleaned_text)
        cleaned_text = re.sub(r'\s+$', '', cleaned_text)

        # ✅ FIX: Handle double curly braces (common with gpt-4o-mini via OpenRouter)
        # LLMs sometimes output {{ and }} instead of { and } (template syntax confusion)
        if '{{' in cleaned_text or '}}' in cleaned_text:
            cleaned_text = cleaned_text.replace('{{', '{').replace('}}', '}')
            logger.debug(f"{task_label}Fixed double curly braces {{ → {{")

        parsed = json.loads(cleaned_text)
        logger.debug(f"{task_label}✓ JSON parse successful after aggressive cleaning")
        return parsed
    except json.JSONDecodeError:
        pass

    # Step 4: If markdown stripping wasn't tried, try it now
    if not strip_markdown:
        try:
            cleaned_text = strip_markdown_wrapper(text)
            parsed = json.loads(cleaned_text)
            logger.debug(f"{task_label}✓ JSON parse successful after markdown stripping")
            return parsed
        except json.JSONDecodeError:
            pass

    # All attempts failed
    logger.error(f"{task_label}All JSON parsing attempts failed")
    raise json.JSONDecodeError(
        f"Could not parse JSON after multiple attempts",
        cleaned_text,
        0
    )


def extract_json_from_text(text: str) -> Optional[str]:
    """
    Extract JSON object or array from mixed text

    Looks for first occurrence of { or [ and attempts to extract valid JSON

    Args:
        text: Text that may contain JSON

    Returns:
        Extracted JSON string or None if not found
    """
    # Find first { or [
    json_start = -1
    for i, char in enumerate(text):
        if char in ('{', '['):
            json_start = i
            break

    if json_start == -1:
        return None

    # Try to find matching closing bracket
    # This is a simple approach - for complex cases, use a proper parser
    open_char = text[json_start]
    close_char = '}' if open_char == '{' else ']'

    depth = 0
    for i in range(json_start, len(text)):
        if text[i] == open_char:
            depth += 1
        elif text[i] == close_char:
            depth -= 1
            if depth == 0:
                # Found matching closing bracket
                json_str = text[json_start:i+1]
                if validate_json_string(json_str):
                    return json_str

    return None


def extract_json_robust(text: str) -> str:
    """
    ENHANCED: Extract JSON from text using multiple robust strategies

    This function tries multiple approaches to extract valid JSON from
    text that may contain markdown wrappers, explanatory text, or other noise.

    Strategies (in order):
    1. Try direct JSON parse (already clean)
    2. Strip markdown wrapper and parse
    3. Extract JSON from first { to last }
    4. Extract JSON from markdown code block
    5. Remove all ``` markers and parse

    Args:
        text: Raw text that contains JSON

    Returns:
        Cleaned JSON string (validated)

    Raises:
        ValueError: If all extraction strategies fail

    Example:
        >>> extract_json_robust('```json\\n{"key": "value"}\\n```')
        '{"key": "value"}'

        >>> extract_json_robust('Here is the JSON: {"key": "value"} that you requested')
        '{"key": "value"}'
    """
    if not text:
        raise ValueError("Empty text provided")

    original_len = len(text)
    logger.debug(f"extract_json_robust: Input length={original_len}")

    # Strategy 1: Try direct parse (already clean JSON)
    try:
        json.loads(text)
        logger.debug("Strategy 1: Direct parse successful")
        return text
    except:
        pass

    # Strategy 2: Strip markdown wrapper
    try:
        cleaned = strip_markdown_wrapper(text)
        json.loads(cleaned)
        logger.info(f"✓ Strategy 2: Markdown stripping successful ({len(cleaned)} chars)")
        return cleaned
    except:
        pass

    # Strategy 3: Extract from first { to last }
    try:
        first_brace = text.find('{')
        last_brace = text.rfind('}')

        if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
            candidate = text[first_brace:last_brace+1]
            json.loads(candidate)
            logger.info(f"✓ Strategy 3: Brace extraction successful ({len(candidate)} chars)")
            return candidate
    except:
        pass

    # Strategy 4: Extract from markdown code block (regex)
    try:
        match = re.search(r'```(?:json)?\s*\n?(.*?)\n?```', text, re.DOTALL)
        if match:
            candidate = match.group(1).strip()
            json.loads(candidate)
            logger.info(f"✓ Strategy 4: Markdown regex extraction successful ({len(candidate)} chars)")
            return candidate
    except:
        pass

    # Strategy 5: Remove all ``` markers
    try:
        cleaned = re.sub(r'```[a-z]*\n?', '', text)
        cleaned = cleaned.strip()
        json.loads(cleaned)
        logger.info(f"✓ Strategy 5: Backtick removal successful ({len(cleaned)} chars)")
        return cleaned
    except:
        pass

    # All strategies failed
    logger.error("❌ All JSON extraction strategies failed")
    logger.error(f"Text preview (first 200 chars): {text[:200]}")
    raise ValueError(
        f"Could not extract valid JSON from text after 5 strategies. "
        f"Text length: {original_len} chars"
    )
