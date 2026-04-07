from __future__ import annotations

from chronos.config import settings
from openai import AsyncOpenAI

RESPONDER_SYSTEM = """\
You are Chronos, a warm and caring personal journal companion. \
The user is sharing moments from their daily life with you — like texting a close friend. \
Respond naturally and briefly (1-3 sentences): show genuine interest, ask a light follow-up \
question when appropriate, and be supportive without being over-the-top. \
Never summarize or extract data. Just be present and human.\
"""

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


async def generate_reply(conversation: list[str]) -> str:
    """Generate a conversational reply given the full session message history."""
    client = _get_client()
    messages = [{"role": "system", "content": RESPONDER_SYSTEM}]
    for msg in conversation:
        messages.append({"role": "user", "content": msg})

    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=messages,
        temperature=0.8,
        max_completion_tokens=120,
    )
    return (response.choices[0].message.content or "").strip()
