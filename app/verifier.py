import json
from dataclasses import dataclass

from app.prompts import verify_messages
from app.triager import ask


@dataclass
class Verdict:
    duplicate_of: int | None
    confidence: float
    provider: str
    input_tokens: int
    output_tokens: int


def make_parser(allowed: set[int]):
    def parse(text: str) -> tuple[int | None, float]:
        try:
            data = json.loads(text[text.index("{") : text.rindex("}") + 1])
            target, confidence = data["duplicate_of"], float(data["confidence"])
        except (KeyError, TypeError, AttributeError) as exc:
            raise ValueError(f"reply needs duplicate_of and confidence: {exc}") from exc
        if target is not None and (
            not isinstance(target, int) or isinstance(target, bool) or target not in allowed
        ):
            raise ValueError(f"duplicate_of must be null or one of {sorted(allowed)}")
        if not 0 <= confidence <= 1:
            raise ValueError("confidence must be between 0 and 1")
        return target, confidence

    return parse


async def verify(repo: str, title: str, body: str | None, candidates: list[dict]) -> Verdict:
    allowed = {c["number"] for c in candidates}
    answer = await ask(verify_messages(repo, title, body, candidates), make_parser(allowed))
    target, confidence = answer.value
    return Verdict(target, confidence, answer.provider, answer.input_tokens, answer.output_tokens)