import asyncio

import httpx
from google import genai
from google.genai import types
from groq import AsyncGroq

from app.config import get_settings

LLM_CANDIDATES = [
    "gemini-3.5-flash",
    "gemini-2.5-flash",
    "gemini-3.7-flash",
    "gemini-3.1-flash-lite",
]
EMBED_CANDIDATES = ["gemini-embedding-001", "gemini-embedding-2-preview"]
PROMPT = "Reply with the single word: ready"
TIMEOUT = 25 


async def check_github(s) -> bool:
    headers = {
        "Authorization": f"Bearer {s.github_token}",
        "Accept": "application/vnd.github+json",
    }
    async with httpx.AsyncClient(base_url=s.github_api_url, headers=headers, timeout=15) as client:
        rate = await client.get("/rate_limit")
        if rate.status_code != 200:
            print(f"GitHub  FAIL  rate_limit returned {rate.status_code}: {rate.text[:120]}")
            return False
        limit = rate.json()["resources"]["core"]["limit"]
        issue = await client.get("/repos/microsoft/vscode-cpptools/issues/14601")
        if issue.status_code != 200:
            print(f"GitHub  FAIL  issue fetch returned {issue.status_code}")
            return False
        print(f"GitHub  OK    {limit} requests/hour. Fetched issue: {issue.json()['title']}")
        return True


async def check_groq(s) -> bool:
    try:
        client = AsyncGroq(api_key=s.groq_api_key)
        reply = await asyncio.wait_for(
            client.chat.completions.create(
                model=s.groq_model,
                messages=[{"role": "user", "content": PROMPT}],
                max_tokens=300,
            ),
            timeout=TIMEOUT,
        )
        text = (reply.choices[0].message.content or "").strip()
        print(f"Groq    OK    model {s.groq_model} replied: {text[:40]!r}")
        return True
    except Exception as exc:
        print(f"Groq    FAIL  {type(exc).__name__}: {str(exc)[:150]}")
        return False


async def check_gemini(s) -> bool:
    client = genai.Client(api_key=s.gemini_api_key)
    llm_ok = embed_ok = False
    for model in LLM_CANDIDATES:
        try:
            reply = await asyncio.wait_for(
                client.aio.models.generate_content(model=model, contents=PROMPT),
                timeout=TIMEOUT,
            )
            print(f"Gemini  OK    chat model {model} replied: {(reply.text or '').strip()[:40]!r}")
            llm_ok = True
            break
        except Exception as exc:
            print(f"Gemini  --    chat model {model} failed: {type(exc).__name__} {str(exc)[:70]}")
    for model in EMBED_CANDIDATES:
        try:
            reply = await asyncio.wait_for(
                client.aio.models.embed_content(
                    model=model,
                    contents="App crashes when I upload an image",
                    config=types.EmbedContentConfig(output_dimensionality=s.embedding_dim),
                ),
                timeout=TIMEOUT,
            )
            size = len(reply.embeddings[0].values)
            print(f"Gemini  OK    embedding model {model} returned {size} numbers")
            embed_ok = True
            break
        except Exception as exc:
            print(f"Gemini  --    embedding model {model} failed: {type(exc).__name__} {str(exc)[:70]}")
    return llm_ok and embed_ok


async def main() -> None:
    s = get_settings()
    results = [await check_github(s), await check_groq(s), await check_gemini(s)]
    print("ALL KEYS OK" if all(results) else "SOMETHING FAILED: send me the lines above")


if __name__ == "__main__":
    asyncio.run(main())