"""Async HTTP client for interacting with a local Ollama server."""

from dataclasses import dataclass
import logging
import time

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class OllamaError(Exception):
    """Base error raised when calling the local Ollama server fails."""


class OllamaConnectionError(OllamaError):
    """Raised when the Ollama daemon cannot be reached."""


class OllamaTimeoutError(OllamaError):
    """Raised when an Ollama generation request exceeds the configured timeout."""


class OllamaModelNotFoundError(OllamaError):
    """Raised when the requested model has not been pulled into Ollama."""


@dataclass(slots=True)
class OllamaAnswer:
    """Result returned from a successful Ollama chat completion."""

    answer: str
    model: str
    latency_ms: int


def _model_matches(configured: str, available: list[str]) -> bool:
    """Return True if configured model name matches any tag returned by Ollama."""
    if configured in available:
        return True
    if ":" not in configured:
        return any(name == f"{configured}:latest" for name in available)
    return False


class OllamaClient:
    """Thin async wrapper around Ollama's local REST API."""

    def __init__(self, settings: Settings) -> None:
        self.base_url = settings.ollama_base_url
        self.default_model = settings.ollama_model
        self.default_system_prompt = settings.ollama_system_prompt
        self.timeout_seconds = settings.ollama_timeout_seconds

    async def ask(
        self,
        question: str,
        *,
        model: str | None = None,
        system_prompt: str | None = None,
    ) -> OllamaAnswer:
        """Send a question to Ollama's /api/chat endpoint and return the answer."""
        target_model = model or self.default_model
        prompt = (
            self.default_system_prompt if system_prompt is None else system_prompt
        )

        messages: list[dict[str, str]] = []
        if prompt.strip():
            messages.append({"role": "system", "content": prompt.strip()})
        messages.append({"role": "user", "content": question})

        payload = {
            "model": target_model,
            "messages": messages,
            "stream": False,
        }

        url = f"{self.base_url}/api/chat"
        started = time.perf_counter()

        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(url, json=payload)
        except httpx.TimeoutException as exc:
            logger.warning("Ollama request timed out after %ss", self.timeout_seconds)
            raise OllamaTimeoutError(
                f"Ollama timed out after {self.timeout_seconds:.0f}s while running '{target_model}'."
            ) from exc
        except httpx.RequestError as exc:
            logger.warning("Could not connect to Ollama at %s: %s", self.base_url, exc)
            raise OllamaConnectionError(
                f"Could not reach Ollama at {self.base_url}. "
                "Ensure Ollama is running (`ollama serve`)."
            ) from exc

        latency_ms = int((time.perf_counter() - started) * 1000)

        if response.status_code == 404:
            raise OllamaModelNotFoundError(
                f"Model '{target_model}' is not available in Ollama. "
                f"Pull it with: `ollama pull {target_model}`."
            )

        if response.status_code >= 400:
            detail = _extract_error_detail(response)
            raise OllamaError(f"Ollama returned HTTP {response.status_code}: {detail}")

        try:
            data = response.json()
        except ValueError as exc:
            raise OllamaError("Ollama returned invalid JSON.") from exc

        message = data.get("message") or {}
        answer = (message.get("content") or data.get("response") or "").strip()
        if not answer:
            raise OllamaError("Ollama returned an empty response.")

        returned_model = str(data.get("model") or target_model)
        return OllamaAnswer(
            answer=answer,
            model=returned_model,
            latency_ms=latency_ms,
        )

    async def check_health(self) -> dict:
        """Inspect Ollama availability and verify whether the configured model is pulled."""
        url = f"{self.base_url}/api/tags"
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(url)
                response.raise_for_status()
                payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return {
                "status": "unreachable",
                "base_url": self.base_url,
                "configured_model": self.default_model,
                "available_models": [],
                "detail": f"Unable to reach Ollama: {exc}",
            }

        models = [
            str(item.get("name"))
            for item in payload.get("models", [])
            if isinstance(item, dict) and item.get("name")
        ]

        if _model_matches(self.default_model, models):
            return {
                "status": "ok",
                "base_url": self.base_url,
                "configured_model": self.default_model,
                "available_models": models,
                "detail": None,
            }

        return {
            "status": "model_missing",
            "base_url": self.base_url,
            "configured_model": self.default_model,
            "available_models": models,
            "detail": (
                f"Ollama is running, but '{self.default_model}' is not pulled. "
                f"Run: `ollama pull {self.default_model}`."
            ),
        }


def _extract_error_detail(response: httpx.Response) -> str:
    try:
        body = response.json()
        if isinstance(body, dict) and body.get("error"):
            return str(body["error"])
    except ValueError:
        pass
    return response.text.strip() or "unknown error"


def get_ollama_client() -> OllamaClient:
    """FastAPI dependency returning an OllamaClient using current settings."""
    from app.config import get_settings

    return OllamaClient(get_settings())
