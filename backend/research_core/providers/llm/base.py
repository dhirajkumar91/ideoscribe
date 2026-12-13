
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass
class LLMResponse:
    """Standardized response returned by every LLM provider."""

    text: str
    model: str
    provider: str
    usage: dict[str, Any] | None = None
    raw_response: Any | None = None


class LLMProvider(ABC):
    """Base interface for all LLM providers."""

    @abstractmethod
    def generate(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
        response_mime_type: str | None = None,
        response_schema: Any | None = None,
    ) -> LLMResponse:
        """Generate a response from text or multimodal input."""
        raise NotImplementedError

    def upload_document(self, path: str) -> Any:
        """Upload a document for providers that require remote file handles."""
        raise NotImplementedError(f"{type(self).__name__} does not support file uploads")

    def delete_document(self, document: Any) -> None:
        """Delete a provider-side document previously uploaded."""
        raise NotImplementedError(f"{type(self).__name__} does not support file uploads")
