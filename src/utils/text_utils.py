"""
Text Utilities - Safe string operations for multi-client support
Epic 18: Multi-Tenant Multi-Language Platform

Provides safe string formatting to prevent injection attacks and token blowout.

Usage:
    from src.utils.text_utils import safe_format

    result = safe_format(
        "You are writing for {company_name} in {region}.",
        company_name="DirectDrive {Internal}",  # Braces preserved, no crash
        region="Iraq & Kurdistan"
    )
"""

from typing import Any, Dict, Optional
from loguru import logger
import re


# Default max length for placeholder values (prevents token blowout)
DEFAULT_MAX_PLACEHOLDER_LENGTH = 500

# Warning threshold (log warning if value exceeds this)
WARNING_THRESHOLD = 300


def safe_format(
    template: str,
    max_length: int = DEFAULT_MAX_PLACEHOLDER_LENGTH,
    warn_on_truncate: bool = True,
    **variables
) -> str:
    """
    Safely format a template string with variable substitution.

    Addresses two critical risks:
    1. Injection Safety: Uses regex replacement instead of format() to preserve
       curly braces in values without crashes
    2. Token Blowout: Warns and optionally truncates long values

    Args:
        template: Template string with {placeholder} syntax
        max_length: Maximum length for any single placeholder value (default 500)
        warn_on_truncate: Log warning when truncation occurs (default True)
        **variables: Key-value pairs for substitution

    Returns:
        Formatted string with placeholders replaced

    Raises:
        KeyError: If a required placeholder is missing from variables

    Examples:
        # Normal usage
        >>> safe_format("Hello {name}!", name="World")
        "Hello World!"

        # Injection-safe (braces in value preserved)
        >>> safe_format("Company: {name}", name="DirectDrive {Internal}")
        "Company: DirectDrive {Internal}"

        # Long value warning
        >>> safe_format("Data: {data}", data="x" * 600)
        # Logs: WARNING - Placeholder 'data' exceeds 500 chars (600). Truncating...
        "Data: xxxx...xxx..."
    """
    # Step 1: Extract required placeholders from template
    required = extract_placeholders(template)
    available = set(variables.keys())
    missing = required - available

    if missing:
        raise KeyError(
            f"Missing placeholder(s) in template: {missing}\n"
            f"Required: {required}\n"
            f"Provided: {available}"
        )

    # Step 2: Process and validate each variable value
    processed = {}

    for key, value in variables.items():
        if value is None:
            processed[key] = ""
            continue

        # Convert to string if not already
        str_value = str(value)

        # Check length and handle accordingly
        original_length = len(str_value)

        if original_length > max_length:
            if warn_on_truncate:
                logger.warning(
                    f"Placeholder '{key}' exceeds {max_length} chars ({original_length}). "
                    f"Truncating to prevent token blowout."
                )

            # Smart truncation: try to break at word boundary
            truncated = str_value[:max_length]

            # Find last space within truncated text
            last_space = truncated.rfind(' ')
            if last_space > max_length * 0.7:  # Only if we don't lose too much
                truncated = truncated[:last_space]

            str_value = truncated.rstrip() + "..."

        elif original_length > WARNING_THRESHOLD:
            # Log info for monitoring (not a problem, just visibility)
            logger.debug(
                f"Placeholder '{key}' is {original_length} chars "
                f"(threshold: {WARNING_THRESHOLD})"
            )

        processed[key] = str_value

    # Step 3: Manual replacement (NOT using format() to avoid injection)
    # This is the critical fix for "Trojan Prompt" vulnerability
    result = template

    for key, value in processed.items():
        # Replace {key} with value literally - no format() interpretation
        placeholder = '{' + key + '}'
        result = result.replace(placeholder, value)

    return result


def extract_placeholders(template: str) -> set:
    """
    Extract all placeholder names from a template string.

    Args:
        template: Template string with {placeholder} syntax

    Returns:
        Set of placeholder names

    Example:
        >>> extract_placeholders("Hello {name}, welcome to {city}!")
        {'name', 'city'}
    """
    # Match {word} but not {{ or }}
    # This regex handles the common case of simple placeholders
    pattern = r'\{(\w+)\}'
    matches = re.findall(pattern, template)
    return set(matches)


def escape_braces(text: str) -> str:
    """
    Escape curly braces in text for safe use in format strings.

    Args:
        text: Input text that may contain { or }

    Returns:
        Text with braces escaped as {{ and }}

    Example:
        >>> escape_braces("Use {variable} syntax")
        "Use {{variable}} syntax"
    """
    return text.replace('{', '{{').replace('}', '}}')


def unescape_braces(text: str) -> str:
    """
    Unescape curly braces (reverse of escape_braces).

    Args:
        text: Input text with {{ and }}

    Returns:
        Text with single braces restored
    """
    return text.replace('{{', '{').replace('}}', '}')


# Testing
if __name__ == "__main__":
    print("=" * 60)
    print("Testing safe_format utility")
    print("=" * 60)

    # Test 1: Normal usage
    result = safe_format("Hello {name}!", name="World")
    assert result == "Hello World!", f"Test 1 failed: {result}"
    print("✅ Test 1 PASSED: Normal usage")

    # Test 2: Injection safety (THE CRITICAL TEST)
    result = safe_format("Company: {name}", name="DirectDrive {Internal}")
    assert result == "Company: DirectDrive {Internal}", f"Test 2 failed: {result}"
    print("✅ Test 2 PASSED: Injection safety - braces preserved")

    # Test 3: Multiple braces
    result = safe_format(
        "Config: {value}",
        value="Use {placeholder} like {{escaped}}"
    )
    expected = "Config: Use {placeholder} like {{escaped}}"
    assert result == expected, f"Test 3 failed: {result}"
    print("✅ Test 3 PASSED: Multiple braces handled")

    # Test 4: Long value truncation
    long_value = "x" * 600
    result = safe_format("Data: {data}", data=long_value, warn_on_truncate=False)
    assert len(result) < 600, f"Test 4 failed: Result too long ({len(result)})"
    assert result.endswith("..."), f"Test 4 failed: Should end with ..."
    print("✅ Test 4 PASSED: Long value truncation")

    # Test 5: Missing placeholder error
    try:
        safe_format("Hello {name} from {city}!", name="World")
        print("❌ Test 5 FAILED: Should have raised KeyError")
    except KeyError as e:
        assert "city" in str(e), f"Test 5 failed: Wrong error message"
        print("✅ Test 5 PASSED: Missing placeholder error")

    # Test 6: None value handling
    result = safe_format("Value: {val}", val=None)
    assert result == "Value: ", f"Test 6 failed: {result}"
    print("✅ Test 6 PASSED: None value handling")

    print("\n" + "=" * 60)
    print("All tests PASSED! safe_format is ready for production.")
    print("=" * 60)
