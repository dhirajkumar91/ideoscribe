"""Transport-neutral exceptions raised by research-core services."""


class ResearchCoreError(Exception):
    """Base class for expected domain and integration errors."""


class DocumentValidationError(ResearchCoreError):
    """A supplied document is missing, unsafe, or not a valid PDF."""


class ProviderConfigurationError(ResearchCoreError):
    """A provider cannot be constructed with the available configuration."""


class ProviderGenerationError(ResearchCoreError):
    """The configured provider could not produce a usable response."""

    def __init__(self, message: str, *, diagnostics=None):
        super().__init__(message)
        self.diagnostics = diagnostics or {}
        self.correlation_id = self.diagnostics.get("correlation_id")


class AnalysisParsingError(ResearchCoreError):
    """Provider output was not valid JSON or did not match its schema."""

    def __init__(self, message: str, *, validation_errors=None, retry_attempted: bool = False, error_category: str | None = None):
        super().__init__(message)
        self.validation_errors = validation_errors or []
        self.retry_attempted = retry_attempted
        self.error_category = error_category


class ResearchInputValidationError(ResearchCoreError):
    """A core input schema rejected a caller-supplied value."""

    def __init__(self, message: str, *, validation_errors=None):
        super().__init__(message)
        self.validation_errors = validation_errors or []


class AnalysisRepositoryError(ResearchCoreError):
    """A configured repository did not return a usable canonical identifier."""


class RepositoryStorageError(ResearchCoreError):
    """Persistent repository storage could not be read or safely updated."""


def validation_issues(error) -> list[dict[str, str]]:
    """Extract safe field diagnostics without echoing potentially sensitive input values."""
    issues = []
    for item in error.errors():
        location = item.get("loc", ())
        issues.append({
            "field_path": ".".join(str(part) for part in location) or "$",
            "error_type": str(item.get("type", "validation_error")),
            "expected": str(item.get("msg", "Value did not match the required schema")),
        })
    return issues


class AnalysisNotFoundError(ResearchCoreError):
    """A requested persisted analysis does not exist."""


class InsufficientAnalysisInputError(ResearchCoreError):
    """There are not enough valid analyses for the requested operation."""


class RevisionConflictError(ResearchCoreError):
    """An artifact was modified concurrently since the revision proposal was created."""
