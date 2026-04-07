from __future__ import annotations

import base64
import logging

from chronos.config import settings
from openai import AsyncOpenAI

logger = logging.getLogger(__name__)

_VISION_PROMPT = (
    "Describe this image in 1-2 sentences, focusing on what is most relevant "
    "for a personal journal entry (who is in it, what is happening, where it was taken)."
)

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


def bytes_to_data_uri(data: bytes, content_type: str = "image/jpeg") -> str:
    """Encode raw image bytes as a base64 data URI suitable for the OpenAI vision API."""
    b64 = base64.b64encode(data).decode()
    return f"data:{content_type};base64,{b64}"


async def describe_image(image_url: str) -> str:
    """Use GPT-4o vision to produce a journal-relevant description of an image URL.

    Accepts either an HTTPS URL or a base64 data URI (from bytes_to_data_uri).
    """
    client = _get_client()
    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _VISION_PROMPT},
                    {"type": "image_url", "image_url": {"url": image_url}},
                ],
            }
        ],
        max_completion_tokens=150,
    )
    return (response.choices[0].message.content or "").strip()
