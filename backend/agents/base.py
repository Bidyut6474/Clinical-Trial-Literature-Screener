import json
import logging
from typing import TypeVar

from groq import Groq, RateLimitError
from pydantic import BaseModel

from backend.config import get_settings
from backend.observability.logger import diagnostic
from backend.observability.tracing import redact_observability


OutputModel = TypeVar("OutputModel", bound=BaseModel)


class GroqJSONAgent:
    def __init__(self, *, client: Groq | None = None, model: str | None = None) -> None:
        settings = get_settings()
        if client is None:
            api_key = settings.groq_api_key.get_secret_value()
            if not api_key:
                raise RuntimeError(
                    "Set GROQ_API_KEY in backend/.env before running LLM agents"
                )
            client = Groq(
                api_key=api_key,
                timeout=settings.llm_timeout_seconds,
                max_retries=4,
            )

        self._client = client
        self._model = model or settings.groq_model
        self.last_token_usage: dict[str, int] = {}

    def _generate(
        self,
        *,
        system_prompt: str,
        payload: dict[str, object],
        output_model: type[OutputModel],
        max_tokens: int = 1000,
    ) -> OutputModel:
        try:
            response = self._client.chat.completions.create(
                model=self._model,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {
                        "role": "user",
                        "content": json.dumps(payload, ensure_ascii=False),
                    },
                ],
                response_format={"type": "json_object"},
                temperature=0,
                max_tokens=max_tokens,
            )
        except RateLimitError as error:
            diagnostic(
                run_id="pending",
                stage="llm",
                event="rate_limit_exceeded",
                message=f"Groq rate limit exceeded; model={self._model}",
                level=logging.WARNING,
            )
            raise RuntimeError(
                "The LLM provider rate limit was reached. Wait for the limit "
                "window to reset, then retry the screening."
            ) from error
        usage = getattr(response, "usage", None)
        if usage is not None:
            if isinstance(usage, dict):
                prompt_tokens = usage.get("prompt_tokens")
                completion_tokens = usage.get("completion_tokens")
                total_tokens = usage.get("total_tokens")
            else:
                prompt_tokens = getattr(usage, "prompt_tokens", None)
                completion_tokens = getattr(usage, "completion_tokens", None)
                total_tokens = getattr(usage, "total_tokens", None)
            self.last_token_usage = {
                key: value
                for key, value in (
                    ("input_tokens", prompt_tokens),
                    ("output_tokens", completion_tokens),
                    ("total_tokens", total_tokens),
                )
                if isinstance(value, int)
            }
        content = response.choices[0].message.content
        if not content:
            diagnostic(
                run_id="pending",
                stage="llm",
                event="empty_response",
                message="Groq returned an empty structured response",
                level=logging.ERROR,
            )
            raise RuntimeError("Groq returned an empty structured response")
        try:
            return output_model.model_validate_json(content)
        except Exception as error:
            try:
                parsed = json.loads(content)
                safe_payload = redact_observability(parsed)
            except (json.JSONDecodeError, TypeError):
                safe_payload = "<invalid JSON>"
            diagnostic(
                run_id="pending",
                stage="llm",
                event="structured_output_validation_failed",
                message=(
                    f"{type(error).__name__}; "
                    f"model={self._model}; response={safe_payload}"
                ),
                level=logging.ERROR,
            )
            raise
