
from types import SimpleNamespace

from research_core.providers.llm.gemini import GeminiProvider


class FakeModels:
    def __init__(self):
        self.called = False

    def generate_content_stream(self, **kwargs):
        self.called = True
        assert kwargs["model"] == "test-model"

        yield SimpleNamespace(text="Hello ")
        yield SimpleNamespace(text="from ")
        yield SimpleNamespace(text="Gemini.")


class FakeClient:
    def __init__(self):
        self.models = FakeModels()


def test_gemini_uses_native_streaming():
    client = FakeClient()

    provider = GeminiProvider(
        api_key="test-key",
        model="test-model",
        request_interval=0,
        client=client,
        sleep=lambda _: None,
    )

    chunks = list(
        provider.generate_stream("Say hello")
    )

    assert chunks == ["Hello ", "from ", "Gemini."]
    assert client.models.called
