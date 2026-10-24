# FILE: apps/api/src/fidp_api/providers/base.py
"""Provider-adapter interface: one class per LLM vendor, one registry to look them up."""

from abc import ABC, abstractmethod

from fidp_contracts.common import ApiError
from fidp_contracts.errors import PROVIDER_ERROR_CODE, ProviderErrorKind, make_error
from fidp_contracts.llm import LlmRequest, LlmResponse
from fidp_contracts.settings import LlmProvider, LlmSelection
from pydantic import SecretStr


class ProviderCallError(Exception):
    """Raised by adapters; carries the normalised kind so callers never see SDK exceptions."""

    def __init__(self, kind: ProviderErrorKind, message: str | None = None) -> None:
        super().__init__(message or kind.value)
        self.kind = kind

    def to_api_error(self, trace_id: str | None = None) -> ApiError:
        msg = str(self) if str(self) != self.kind.value else None
        return make_error(PROVIDER_ERROR_CODE[self.kind], message=msg, trace_id=trace_id)


class LlmProviderAdapter(ABC):
    """Synchronous adapter (workers are plain processes)."""

    provider: LlmProvider

    @abstractmethod
    def complete(
        self, request: LlmRequest, selection: LlmSelection, api_key: SecretStr | None
    ) -> LlmResponse:
        """Run one completion. Raise `ProviderCallError` for every provider-side failure."""

    @abstractmethod
    def classify_error(self, exc: Exception) -> ProviderErrorKind:
        """Map an SDK exception to the normalised taxonomy."""


class ProviderRegistry:
    """Adapters by provider; the pipeline resolves the user's `LlmSelection` through it."""

    def __init__(self) -> None:
        self._adapters: dict[LlmProvider, LlmProviderAdapter] = {}

    def register(self, adapter: LlmProviderAdapter) -> None:
        if adapter.provider in self._adapters:
            raise ValueError(f"adapter already registered for {adapter.provider}")
        self._adapters[adapter.provider] = adapter

    def get(self, provider: LlmProvider) -> LlmProviderAdapter:
        try:
            return self._adapters[provider]
        except KeyError:
            raise ProviderCallError(
                ProviderErrorKind.BAD_REQUEST, f"no adapter for provider {provider}"
            ) from None
