import json
from typing import TypeVar

from groq import Groq
from pydantic import BaseModel

from backend.config import get_settings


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
            client = Groq(api_key=api_key)

        self._client = client
        self._model = model or settings.groq_model

    def _generate(
        self,
        *,
        system_prompt: str,
        payload: dict[str, object],
        output_model: type[OutputModel],
    ) -> OutputModel:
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
        )
        content = response.choices[0].message.content
        if not content:
            raise RuntimeError("Groq returned an empty structured response")
        return output_model.model_validate_json(content)
