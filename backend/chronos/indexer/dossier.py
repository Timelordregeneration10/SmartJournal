from __future__ import annotations

import json

from chronos.config import settings
from openai import AsyncOpenAI

DOSSIER_SYSTEM = """You are a personal archivist. Given raw journal excerpts that all mention a
specific person or entity, synthesize a concise JSON profile. Return exactly:
{
  "name": "<name>",
  "category": "<Person|Place|Project|Topic>",
  "facts": ["<concrete fact>", ...]
}
Facts must be concrete and non-redundant (e.g. "works at Google", "met in 2023"). Max 15 facts."""

MAX_SWEEP_CHARS = 60_000

_client: AsyncOpenAI | None = None


def _get_client() -> AsyncOpenAI:
    global _client
    if _client is None:
        _client = AsyncOpenAI(api_key=settings.openai_api_key)
    return _client


def _dossier_path(name: str, category: str) -> tuple[str, str]:
    """Return (absolute_path, relative_path) for a dossier file."""
    slug = name.lower().replace(" ", "_")
    folder = (
        settings.entities_dir / "people"
        if category == "Person"
        else settings.entities_dir / category.lower()
    )
    folder.mkdir(parents=True, exist_ok=True)
    abs_path = folder / f"{slug}.json"
    rel_path = str(abs_path.relative_to(settings.data_dir))
    return str(abs_path), rel_path


async def sweep_and_promote(name: str, category: str, vault_paths: list[str]) -> str:
    """Read vault_paths, call GPT to synthesize a dossier, write JSON file. Returns relative dossier_path."""
    parts: list[str] = []
    for vp in vault_paths:
        full = settings.data_dir / vp
        if full.exists():
            parts.append(full.read_text(encoding="utf-8"))
    content = "\n\n".join(parts)[:MAX_SWEEP_CHARS]

    user_msg = f"Entity: {name} ({category})\n\nJournal excerpts:\n{content}"
    client = _get_client()
    response = await client.chat.completions.create(
        model=settings.openai_model,
        messages=[
            {"role": "system", "content": DOSSIER_SYSTEM},
            {"role": "user", "content": user_msg},
        ],
        temperature=0.2,
        max_completion_tokens=500,
        response_format={"type": "json_object"},
    )
    raw = (response.choices[0].message.content or "{}").strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = {"name": name, "category": category, "facts": []}

    # Ensure required fields are present
    data.setdefault("name", name)
    data.setdefault("category", category)
    data.setdefault("facts", [])

    abs_path, rel_path = _dossier_path(name, category)
    with open(abs_path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

    return rel_path
