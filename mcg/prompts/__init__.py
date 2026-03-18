"""Prompts package."""

import re

from mcg.prompts.templates import (
    DOCUMENT_AGENT, SCHEMA_AGENT, EXTRACTION_AGENT,
    RESOLUTION_AGENT, VALIDATION_AGENT, FEEDBACK_AGENT, QUERY_AGENT,
)


def render(template: str, **kwargs: str) -> str:
    """Safe template rendering — only replaces {named_keys}, ignores all other { }.

    Using Python's str.format() on templates that contain literal JSON examples
    (which have their own { }) raises KeyError.  This helper replaces only the
    explicitly provided placeholder names.
    """
    for key, value in kwargs.items():
        template = template.replace(f"{{{key}}}", str(value))
    return template


__all__ = [
    "DOCUMENT_AGENT", "SCHEMA_AGENT", "EXTRACTION_AGENT",
    "RESOLUTION_AGENT", "VALIDATION_AGENT", "FEEDBACK_AGENT", "QUERY_AGENT",
    "render",
]

