"""
JSON Repair Utilities
Fixes common JSON parsing issues from LLM outputs
"""

import json
import re
from typing import Any, Dict, Optional
from loguru import logger


def repair_truncated_json(text: str) -> str:
    """
    Repair common JSON truncation and formatting issues

    Args:
        text: Potentially malformed JSON string

    Returns:
        Repaired JSON string
    """
    if not text:
        return "{}"

    # Remove markdown wrappers
    text = remove_markdown_wrapper(text)

    # Fix incomplete strings (odd number of quotes)
    if text.count('"') % 2 != 0:
        # Find the last quote and check if it's closing a string
        last_quote = text.rfind('"')
        # Check if there's an unclosed string
        if last_quote > 0:
            # Look for pattern like: "key": "value
            before_quote = text[:last_quote]
            if re.search(r':\s*"[^"]*$', before_quote):
                text += '"'

    # Balance brackets
    text = balance_brackets(text)

    # Fix trailing commas
    text = fix_trailing_commas(text)

    # Fix incomplete arrays/objects
    text = fix_incomplete_structures(text)

    return text


def remove_markdown_wrapper(text: str) -> str:
    """Remove markdown code block wrapper"""
    # Pattern 1: ```json ... ```
    text = re.sub(r'^```json\s*\n?', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\n?```\s*$', '', text)

    # Pattern 2: ``` ... ```
    text = re.sub(r'^```\s*\n?', '', text)
    text = re.sub(r'\n?```\s*$', '', text)

    return text.strip()


def balance_brackets(text: str) -> str:
    """Balance JSON brackets and braces"""
    # Count brackets
    open_braces = text.count('{')
    close_braces = text.count('}')
    open_brackets = text.count('[')
    close_brackets = text.count(']')

    # Add missing closing braces
    if open_braces > close_braces:
        text += '}' * (open_braces - close_braces)

    # Add missing closing brackets
    if open_brackets > close_brackets:
        text += ']' * (open_brackets - close_brackets)

    return text


def fix_trailing_commas(text: str) -> str:
    """Remove trailing commas before closing brackets/braces"""
    # Remove comma before }
    text = re.sub(r',\s*}', '}', text)
    # Remove comma before ]
    text = re.sub(r',\s*]', ']', text)
    return text


def fix_incomplete_structures(text: str) -> str:
    """Fix incomplete JSON structures"""
    # Check if text ends with incomplete object entry
    # Pattern: "key": "value  or  "key": "val
    if re.search(r'"[^"]+"\s*:\s*"[^"]*$', text):
        # Add closing quote and brace
        text += '"}'

    # Check if text ends with incomplete array entry
    # Pattern: ["item1", "item2", "incomp
    if re.search(r'\[\s*("[^"]+",\s*)*"[^"]*$', text):
        text += '"]'

    return text


def extract_sections_fallback(text: str) -> list:
    """
    Extract sections using regex patterns when JSON parsing fails

    Args:
        text: Text containing section definitions

    Returns:
        List of section dictionaries
    """
    sections = []

    # Try to find section patterns
    # Pattern 1: "title": "...", "description": "..."
    pattern1 = r'"title"\s*:\s*"([^"]+)"\s*,\s*"description"\s*:\s*"([^"]+)"'
    matches = re.findall(pattern1, text, re.IGNORECASE)

    for title, description in matches:
        sections.append({
            "title": title,
            "description": description
        })

    # Pattern 2: Numbered sections (fallback)
    if not sections:
        pattern2 = r'(\d+\..*?):\s*(.+?)(?=\d+\.|$)'
        matches = re.findall(pattern2, text, re.MULTILINE)

        for title, description in matches:
            title = re.sub(r'^\d+\.\s*', '', title).strip()
            sections.append({
                "title": title,
                "description": description.strip()
            })

    return sections


def parse_json_with_repair(text: str, fallback_value: Any = None) -> Any:
    """
    Parse JSON with automatic repair attempts

    Args:
        text: JSON string to parse
        fallback_value: Value to return if all parsing attempts fail

    Returns:
        Parsed JSON object or fallback value
    """
    if not text:
        return fallback_value or {}

    # Attempt 1: Direct parsing
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    # Attempt 2: Remove markdown and try again
    try:
        cleaned = remove_markdown_wrapper(text)
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Attempt 3: Full repair
    try:
        repaired = repair_truncated_json(text)
        return json.loads(repaired)
    except json.JSONDecodeError as e:
        logger.warning(f"JSON repair failed: {e}")

    # Attempt 4: Extract sections manually
    sections = extract_sections_fallback(text)
    if sections:
        return {"sections": sections}

    return fallback_value or {}