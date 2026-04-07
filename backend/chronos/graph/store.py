"""Kuzu graph database — schema initialization, node/relationship upserts."""
from __future__ import annotations

import asyncio
import logging
import threading
from dataclasses import dataclass

import kuzu

from chronos.config import settings

logger = logging.getLogger(__name__)

_db: kuzu.Database | None = None
_conn: kuzu.Connection | None = None
_lock = threading.Lock()

# ── Schema DDL ───────────────────────────────────────────────────────────

_NODE_TABLES = [
    "CREATE NODE TABLE IF NOT EXISTS Person(slug STRING, name STRING, sentiment_avg DOUBLE DEFAULT 0.0, focus_score DOUBLE DEFAULT 0.0, PRIMARY KEY(slug))",
    "CREATE NODE TABLE IF NOT EXISTS Event(id STRING, title STRING, date STRING, importance INT64 DEFAULT 0, PRIMARY KEY(id))",
    "CREATE NODE TABLE IF NOT EXISTS Location(name STRING, type STRING DEFAULT 'city', PRIMARY KEY(name))",
    "CREATE NODE TABLE IF NOT EXISTS Concept(name STRING, type STRING DEFAULT 'topic', PRIMARY KEY(name))",
    "CREATE NODE TABLE IF NOT EXISTS Entry(id STRING, date STRING, vault_path STRING, PRIMARY KEY(id))",
    "CREATE NODE TABLE IF NOT EXISTS Trait(name STRING, PRIMARY KEY(name))",
]

_REL_TABLES = [
    # Core relationship types from PRD
    "CREATE REL TABLE IF NOT EXISTS MET_AT(FROM Person TO Event, date STRING)",
    "CREATE REL TABLE IF NOT EXISTS MET_AT_LOC(FROM Person TO Location, date STRING)",
    "CREATE REL TABLE IF NOT EXISTS WORKS_ON(FROM Person TO Concept, since STRING)",
    "CREATE REL TABLE IF NOT EXISTS HAPPENED_IN(FROM Event TO Location)",
    "CREATE REL TABLE IF NOT EXISTS DESCRIBED_AS(FROM Person TO Trait, source_entry STRING)",
    "CREATE REL TABLE IF NOT EXISTS EVOLVED_FROM(FROM Concept TO Concept, date STRING)",
    # Bridge relationships to Entry nodes
    "CREATE REL TABLE IF NOT EXISTS MENTIONED_IN(FROM Person TO Entry)",
    "CREATE REL TABLE IF NOT EXISTS PART_OF(FROM Event TO Entry)",
    "CREATE REL TABLE IF NOT EXISTS LOCATED_IN(FROM Location TO Entry)",
    "CREATE REL TABLE IF NOT EXISTS ABOUT(FROM Concept TO Entry)",
]


# ── Connection management ────────────────────────────────────────────────

def _get_conn() -> kuzu.Connection:
    """Lazy-init Kuzu database and return a connection (thread-safe)."""
    global _db, _conn
    if _conn is not None:
        return _conn

    with _lock:
        if _conn is not None:
            return _conn
        settings.kuzu_dir.parent.mkdir(parents=True, exist_ok=True)
        _db = kuzu.Database(str(settings.kuzu_dir))
        _conn = kuzu.Connection(_db)
        _init_schema(_conn)
    return _conn


def _init_schema(conn: kuzu.Connection) -> None:
    """Create node and relationship tables (idempotent)."""
    for stmt in _NODE_TABLES + _REL_TABLES:
        try:
            conn.execute(stmt)
        except Exception:
            logger.debug("Schema statement skipped: %s", stmt[:80])


def close() -> None:
    """Close the Kuzu connection and database (for testing/cleanup)."""
    global _db, _conn
    with _lock:
        _conn = None
        _db = None


# ── Data model ───────────────────────────────────────────────────────────

@dataclass
class Triplet:
    subject: str
    subject_type: str  # Person | Event | Location | Concept
    relation: str      # MET_AT | WORKS_ON | HAPPENED_IN | DESCRIBED_AS | EVOLVED_FROM
    object: str
    object_type: str   # Person | Event | Location | Concept | Trait
    date: str | None = None


VALID_RELATIONS = {"MET_AT", "WORKS_ON", "HAPPENED_IN", "DESCRIBED_AS", "EVOLVED_FROM"}

# Maps (subject_type, relation, object_type) → Kuzu rel table name
_REL_TABLE_MAP: dict[tuple[str, str, str], str] = {
    ("Person", "MET_AT", "Event"): "MET_AT",
    ("Person", "MET_AT", "Location"): "MET_AT_LOC",
    ("Person", "WORKS_ON", "Concept"): "WORKS_ON",
    ("Event", "HAPPENED_IN", "Location"): "HAPPENED_IN",
    ("Person", "DESCRIBED_AS", "Trait"): "DESCRIBED_AS",
    ("Concept", "EVOLVED_FROM", "Concept"): "EVOLVED_FROM",
}

# Maps node type → (table_name, pk_field)
_NODE_INFO: dict[str, tuple[str, str]] = {
    "Person": ("Person", "slug"),
    "Event": ("Event", "id"),
    "Location": ("Location", "name"),
    "Concept": ("Concept", "name"),
    "Entry": ("Entry", "id"),
    "Trait": ("Trait", "name"),
}

# Maps node type → bridge rel table to Entry
_BRIDGE_REL: dict[str, str] = {
    "Person": "MENTIONED_IN",
    "Event": "PART_OF",
    "Location": "LOCATED_IN",
    "Concept": "ABOUT",
}


# ── Node helpers ─────────────────────────────────────────────────────────

def _slug(name: str) -> str:
    return name.lower().replace(" ", "_")


def _merge_node(conn: kuzu.Connection, node_type: str, name: str, **extra: str) -> str:
    """MERGE a node by its primary key. Returns the PK value used."""
    table, pk = _NODE_INFO[node_type]
    pk_val = _slug(name) if node_type == "Person" else name

    set_clause = ""
    params: dict = {pk: pk_val}
    if node_type == "Person":
        params["name"] = name
        set_clause = " SET n.name = $name"
    for k, v in extra.items():
        params[k] = v
        set_clause += f" SET n.{k} = ${k}"

    query = f"MERGE (n:{table} {{{pk}: ${pk}}}){set_clause}"
    with _lock:
        conn.execute(query, parameters=params)
    return pk_val


def _merge_relationship(conn: kuzu.Connection, triplet: Triplet) -> None:
    """Create a relationship between two existing nodes."""
    key = (triplet.subject_type, triplet.relation, triplet.object_type)
    rel_table = _REL_TABLE_MAP.get(key)
    if rel_table is None:
        logger.debug("No rel table for %s, skipping", key)
        return

    s_table, s_pk = _NODE_INFO[triplet.subject_type]
    o_table, o_pk = _NODE_INFO[triplet.object_type]
    s_val = _slug(triplet.subject) if triplet.subject_type == "Person" else triplet.subject
    o_val = _slug(triplet.object) if triplet.object_type == "Person" else triplet.object

    # Build optional property clause
    props = ""
    params: dict = {"s": s_val, "o": o_val}
    if triplet.date and rel_table in ("MET_AT", "MET_AT_LOC", "EVOLVED_FROM"):
        props = " {date: $date}"
        params["date"] = triplet.date
    elif triplet.date and rel_table == "WORKS_ON":
        props = " {since: $since}"
        params["since"] = triplet.date

    query = (
        f"MATCH (a:{s_table} {{{s_pk}: $s}}), (b:{o_table} {{{o_pk}: $o}}) "
        f"MERGE (a)-[:{rel_table}{props}]->(b)"
    )
    with _lock:
        conn.execute(query, parameters=params)


def _link_to_entry(conn: kuzu.Connection, node_type: str, name: str, entry_id: str) -> None:
    """Create a bridge relationship from a node to an Entry."""
    rel = _BRIDGE_REL.get(node_type)
    if rel is None:
        return
    table, pk = _NODE_INFO[node_type]
    pk_val = _slug(name) if node_type == "Person" else name

    query = (
        f"MATCH (a:{table} {{{pk}: $pk}}), (e:Entry {{id: $eid}}) "
        f"MERGE (a)-[:{rel}]->(e)"
    )
    with _lock:
        conn.execute(query, parameters={"pk": pk_val, "eid": entry_id})


# ── Public API ───────────────────────────────────────────────────────────

def _upsert_triplets_sync(
    triplets: list[Triplet],
    entry_id: str,
    entry_date: str,
    vault_path: str,
) -> None:
    conn = _get_conn()

    # Ensure the Entry node exists
    _merge_node(conn, "Entry", entry_id, date=entry_date, vault_path=vault_path)

    for t in triplets:
        if t.relation not in VALID_RELATIONS:
            logger.debug("Invalid relation %s, skipping", t.relation)
            continue
        if t.subject_type not in _NODE_INFO or t.object_type not in _NODE_INFO:
            logger.debug("Unknown node type in triplet, skipping")
            continue

        _merge_node(conn, t.subject_type, t.subject)
        _merge_node(conn, t.object_type, t.object)
        try:
            _merge_relationship(conn, t)
        except Exception:
            logger.debug("Relationship merge failed for %s", t, exc_info=True)
        _link_to_entry(conn, t.subject_type, t.subject, entry_id)
        _link_to_entry(conn, t.object_type, t.object, entry_id)


async def upsert_triplets(
    triplets: list[Triplet],
    entry_id: str,
    entry_date: str,
    vault_path: str,
) -> None:
    """Upsert triplets into the Kuzu graph (async wrapper)."""
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(
        None, _upsert_triplets_sync, triplets, entry_id, entry_date, vault_path
    )


def _delete_entry_sync(entry_id: str) -> None:
    """Delete an Entry node and all its bridge relationships (DETACH DELETE)."""
    conn = _get_conn()
    with _lock:
        try:
            conn.execute(
                "MATCH (e:Entry {id: $eid}) DETACH DELETE e",
                parameters={"eid": entry_id},
            )
        except Exception:
            logger.debug("Graph entry delete skipped for %s (may not exist)", entry_id)


async def delete_entry(entry_id: str) -> None:
    """Remove an Entry node and its bridge edges from the graph (async wrapper)."""
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, _delete_entry_sync, entry_id)
