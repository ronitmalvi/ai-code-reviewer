"""Sends the review prompt to an LLM and turns its reply into validated objects.

Supports Anthropic and OpenAI through their plain HTTP APIs (no SDK lock-in).
LLMs sometimes wrap JSON in prose or code fences, or return bad fields, so we
extract the JSON object and validate every comment with Pydantic. Anything
invalid is dropped instead of crashing the review.
"""

from __future__ import annotations

import json
import logging
from typing import Literal

import httpx
from pydantic import BaseModel, Field, ValidationError

from app.config import Settings
from app.prompts import SYSTEM_PROMPT

log = logging.getLogger(__name__)


class ReviewComment(BaseModel):
    path: str
    line: int
    severity: Literal["critical", "major", "minor"] = "minor"
    category: Literal["bug", "security", "performance", "maintainability"] = "maintainability"
    comment: str
    suggestion: str | None = None
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)


class ReviewResult(BaseModel):
    summary: str = ""
    comments: list[ReviewComment] = Field(default_factory=list)


def parse_review_json(text: str) -> ReviewResult:
    """Pull the first {...} block out of the reply and validate it."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return ReviewResult(summary="The model did not return a parsable review.")
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return ReviewResult(summary="The model did not return valid JSON.")

    comments = []
    for raw in data.get("comments") or []:
        try:
            comments.append(ReviewComment.model_validate(raw))
        except ValidationError as exc:
            log.warning("Dropping invalid comment %s: %s", raw, exc)
    return ReviewResult(summary=str(data.get("summary", "")), comments=comments)


class LLMReviewer:
    def __init__(self, settings: Settings, http: httpx.Client | None = None):
        self.settings = settings
        self.http = http or httpx.Client(timeout=settings.llm_timeout_seconds)

    def review(self, user_prompt: str) -> ReviewResult:
        return parse_review_json(self._complete(user_prompt))

    def _complete(self, user_prompt: str) -> str:
        s = self.settings
        if not s.llm_api_key or not s.llm_model:
            raise RuntimeError("Set LLM_API_KEY and LLM_MODEL in your .env")

        if s.llm_provider == "anthropic":
            resp = self.http.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": s.llm_api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": s.llm_model,
                    "max_tokens": 4096,
                    "system": SYSTEM_PROMPT,
                    "messages": [{"role": "user", "content": user_prompt}],
                },
            )
            resp.raise_for_status()
            return "".join(b.get("text", "") for b in resp.json().get("content", []))

        if s.llm_provider == "openai":
            resp = self.http.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {s.llm_api_key}"},
                json={
                    "model": s.llm_model,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                },
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]

        raise ValueError(f"Unknown LLM_PROVIDER: {s.llm_provider}")
