"""Thin Google Gemini structured-JSON client (no LangChain/CrewAI/AutoGen)."""

from __future__ import annotations

from typing import TypeVar

from pydantic import BaseModel

from tickmark.config import Settings, get_settings

T = TypeVar("T", bound=BaseModel)


class GeminiStructuredClient:
    """Plain Python + Pydantic structured output wrapper for google-genai."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._api_key = self.settings.effective_gemini_api_key

    @property
    def is_available(self) -> bool:
        return bool(self._api_key)

    def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_model: type[T],
        model: str | None = None,
    ) -> T:
        if not self._api_key:
            raise RuntimeError(
                "GEMINI_API_KEY (or GOOGLE_API_KEY) is not set in /home/luca/uni/bbh/.env. "
                "Set it for automated Gemini adjudication or use CLI-assisted verdict ingestion."
            )
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self._api_key)
        resp = client.models.generate_content(
            model=model or self.settings.gemini_model,
            contents=user_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_prompt,
                response_mime_type="application/json",
                response_schema=response_model,
                temperature=0.0,
            ),
        )
        if resp.parsed is not None:
            return resp.parsed  # type: ignore[return-value]
        return response_model.model_validate_json(resp.text or "{}")
