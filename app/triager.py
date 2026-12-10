import asyncio
import json
import time
from dataclasses import dataclass
from functools import lru_cache

from google import genai
from google.genai import types
from groq import AsyncGroq

from app.config import get_settings
from app.prompts import ALLOWED_MISSING, build_messages, repair_messages
from app.schemas import LLMTriage


class TriageError(Exception):
    pass


@dataclass
class Answer:
    value: object
    provider: str
    input_tokens: int
    output_tokens: int
    latency_ms: int

    @property
    def triage(self) -> LLMTriage:
        return self.value


@lru_cache
def _groq_client() -> AsyncGroq:
    return AsyncGroq(api_key=get_settings().groq_api_key)


@lru_cache
def _gemini_client() -> genai.Client:
    return genai.Client(api_key=get_settings().gemini_api_key)


def parse_reply(text: str) -> LLMTriage:
    data = json.loads(text[text.index("{") : text.rindex("}") + 1])
    triage = LLMTriage.model_validate(data)
    triage.missing_info = [m for m in triage.missing_info if m in ALLOWED_MISSING]
    return triage


async def _groq(messages: list[dict]) -> tuple[str, int, int]:
    resp = await _groq_client().chat.completions.create(
        model=get_settings().groq_model, messages=messages, temperature=0, max_tokens=1500,
    )
    used = resp.usage
    text = resp.choices[0].message.content or ""
    tokens_in = getattr(used, "prompt_tokens", 0) or 0
    return text, tokens_in, getattr(used, "completion_tokens", 0) or 0


async def _gemini(messages: list[dict]) -> tuple[str, int, int]:
    contents = [
        types.Content(
            role="user" if m["role"] == "user" else "model",
            parts=[types.Part(text=m["content"])],
        )
        for m in messages[1:]
    ]
    config = types.GenerateContentConfig(
        system_instruction=messages[0]["content"], temperature=0,
        max_output_tokens=1500, response_mime_type="application/json",
    )
    resp = await _gemini_client().aio.models.generate_content(
        model=get_settings().gemini_llm_model, contents=contents, config=config
    )
    used = resp.usage_metadata
    tokens_in = getattr(used, "prompt_token_count", 0) or 0
    return resp.text or "", tokens_in, getattr(used, "candidates_token_count", 0) or 0


async def _attempt(call, messages: list[dict], parse) -> tuple[object, int, int]:
    limit = get_settings().llm_timeout_seconds
    reply, tokens_in, tokens_out = await asyncio.wait_for(call(messages), limit)
    try:
        return parse(reply), tokens_in, tokens_out
    except ValueError as exc:
        retry = repair_messages(messages, reply, str(exc))
        reply, more_in, more_out = await asyncio.wait_for(call(retry), limit)
        return parse(reply), tokens_in + more_in, tokens_out + more_out


def _is_transient(exc: Exception) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return isinstance(exc, asyncio.TimeoutError) or code in (429, 500, 502, 503, 504)


async def ask(messages: list[dict], parse) -> Answer:
    started = time.monotonic()
    problems = []
    for name, call in (("groq", _groq), ("gemini", _gemini)):
        for _ in range(2):
            try:
                value, tokens_in, tokens_out = await _attempt(call, messages, parse)
            except Exception as exc:
                problems.append(f"{name}: {type(exc).__name__} {str(exc)[:120]}")
                if not _is_transient(exc):
                    break
                await asyncio.sleep(3)
                continue
            ms = int((time.monotonic() - started) * 1000)
            return Answer(value, name, tokens_in, tokens_out, ms)
    raise TriageError("; ".join(problems))


async def triage_issue(repo: str, title: str, body: str | None) -> Answer:
    return await ask(build_messages(repo, title, body), parse_reply)