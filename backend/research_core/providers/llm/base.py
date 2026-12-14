
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Iterator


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
        """Generate a complete response."""
        raise NotImplementedError

    def generate_stream(
        self,
        prompt: str | list[Any],
        *,
        model: str | None = None,
        temperature: float = 0.2,
    ) -> Iterator[str]:
        """
        Generate a response incrementally.

        Providers that support native streaming should override this method.
        This method deliberately does not simulate streaming by splitting
        a completed response.
        """
        raise NotImplementedError(
            f"{type(self).__name__} does not support native streaming"
        )

    def upload_document(self, path: str) -> Any:
        """Upload a document for providers that require remote file handles."""
        raise NotImplementedError(
            f"{type(self).__name__} does not support file uploads"
        )

    def delete_document(self, document: Any) -> None:
        """Delete a provider-side document previously uploaded."""
        raise NotImplementedError(
            f"{type(self).__name__} does not support file uploads"
        )
