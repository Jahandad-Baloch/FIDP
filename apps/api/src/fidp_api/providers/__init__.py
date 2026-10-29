# FILE: apps/api/src/fidp_api/providers/__init__.py
"""LLM provider adapters and execution routines.
Each adapter normalises its SDK's errors into `ProviderCallError`."""

from .base import LlmProviderAdapter, ProviderCallError, ProviderRegistry
from .fake import FakeProvider
from .openai_compatible import OpenAICompatibleAdapter
from .retry import extract_with_schema_retry

__all__ = [
    "FakeProvider",
    "LlmProviderAdapter",
    "OpenAICompatibleAdapter",
    "ProviderCallError",
    "ProviderRegistry",
    "extract_with_schema_retry",
]
