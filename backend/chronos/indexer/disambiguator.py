from __future__ import annotations

from chronos.db import queries


async def find_similar_entities(name: str) -> list[str]:
    """Return existing entity names that are similar to `name` (substring match, case-insensitive).

    A name is considered ambiguous when at least one existing candidate or promoted entity
    is a strict substring of `name`, or contains `name` as a strict substring — and is not
    an exact match (same entity being re-mentioned).
    """
    return await queries.find_similar_entity_names(name)
