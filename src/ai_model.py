"""The one place that sets up a model, so that every call's tokens are recorded."""

from langchain_google_genai import ChatGoogleGenerativeAI

from src.usage.recorder import UsageRecorder


def build_model(feature: str, model_name: str, temperature: float) -> ChatGoogleGenerativeAI:
    """A model whose calls are counted under `feature` on the usage page."""
    return ChatGoogleGenerativeAI(
        model=model_name,
        temperature=temperature,
        callbacks=[UsageRecorder(feature, model_name)],
    )
