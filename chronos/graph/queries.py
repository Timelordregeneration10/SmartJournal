"""High-level graph queries — social map, pathfinding, centrality, community."""
from __future__ import annotations

import asyncio
import logging
from typing import Any

from chronos.graph.store import _get_conn, _lock, _slug

logger = logging.getLogger(__name__)


def _result_to_list(result) -> list[list]:
    """Drain a Kuzu QueryResult into a list of rows."""
    rows = []
    while result.has_next():
        rows.append(result.get_next())
    return rows


# ── Social Map ───────────────────────────────────────────────────────────

def _social_map_sync(person_slug: str) -> dict[str, Any]:
    conn = _get_conn()
    connections: list[dict] = []

    # Outgoing from Person
    queries = [
        ("MET_AT", "Event", "MATCH (p:Person {slug: $s})-[r:MET_AT]->(n:Event) RETURN n.id, n.title, n.date, r.date"),
        ("MET_AT_LOC", "Location", "MATCH (p:Person {slug: $s})-[r:MET_AT_LOC]->(n:Location) RETURN n.name, n.type, r.date"),
        ("WORKS_ON", "Concept", "MATCH (p:Person {slug: $s})-[r:WORKS_ON]->(n:Concept) RETURN n.name, n.type, r.since"),
        ("DESCRIBED_AS", "Trait", "MATCH (p:Person {slug: $s})-[r:DESCRIBED_AS]->(n:Trait) RETURN n.name, r.source_entry"),
    ]

    for rel, node_type, query in queries:
        with _lock:
            result = conn.execute(query, parameters={"s": person_slug})
        for row in _result_to_list(result):
            entry: dict[str, Any] = {"relationship": rel, "node_type": node_type}
            if node_type == "Event":
                entry.update({"id": row[0], "title": row[1], "event_date": row[2], "met_date": row[3]})
            elif node_type == "Location":
                entry.update({"name": row[0], "type": row[1], "date": row[2]})
            elif node_type == "Concept":
                entry.update({"name": row[0], "type": row[1], "since": row[2]})
            elif node_type == "Trait":
                entry.update({"name": row[0], "source_entry": row[1]})
            connections.append(entry)

    # Co-connections: other people who share events
    co_query = (
        "MATCH (p:Person {slug: $s})-[:MET_AT]->(e:Event)<-[:MET_AT]-(other:Person) "
        "WHERE other.slug <> $s "
        "RETURN DISTINCT other.slug, other.name, e.title, e.date"
    )
    with _lock:
        result = conn.execute(co_query, parameters={"s": person_slug})
    for row in _result_to_list(result):
        connections.append({
            "relationship": "CO_ATTENDED",
            "node_type": "Person",
            "slug": row[0],
            "name": row[1],
            "event": row[2],
            "event_date": row[3],
        })

    # Get person name
    with _lock:
        name_result = conn.execute(
            "MATCH (p:Person {slug: $s}) RETURN p.name", parameters={"s": person_slug}
        )
    name_rows = _result_to_list(name_result)
    person_name = name_rows[0][0] if name_rows else person_slug

    return {"person": person_slug, "name": person_name, "connections": connections}


async def social_map(person_slug: str) -> dict[str, Any]:
    """Return all connections for a person node."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _social_map_sync, person_slug)


# ── Pathfinding ──────────────────────────────────────────────────────────

def _find_path_sync(node_a: str, node_b: str, max_hops: int = 4) -> list[dict[str, Any]]:
    conn = _get_conn()
    slug_a = _slug(node_a)
    slug_b = _slug(node_b)

    # Try Person→Person path first (most common use case)
    # Kuzu recursive relationship syntax
    query = (
        f"MATCH p = (a:Person {{slug: $a}})-[r* ..{max_hops}]-(b:Person {{slug: $b}}) "
        "RETURN nodes(p), rels(p) LIMIT 5"
    )
    try:
        with _lock:
            result = conn.execute(query, parameters={"a": slug_a, "b": slug_b})
        paths = []
        for row in _result_to_list(result):
            nodes = row[0] if row[0] else []
            rels = row[1] if row[1] else []
            paths.append({
                "nodes": [_node_summary(n) for n in nodes],
                "relationships": [_rel_summary(r) for r in rels],
                "length": len(rels),
            })
        return paths
    except Exception:
        logger.debug("Pathfinding failed for %s → %s", node_a, node_b, exc_info=True)
        return []


def _node_summary(node: dict) -> dict[str, Any]:
    """Extract a summary dict from a Kuzu node result."""
    if isinstance(node, dict):
        return {k: v for k, v in node.items() if k != "_id" and k != "_label"}
    return {"raw": str(node)}


def _rel_summary(rel: dict) -> dict[str, Any]:
    """Extract a summary dict from a Kuzu relationship result."""
    if isinstance(rel, dict):
        return {k: v for k, v in rel.items() if not k.startswith("_")}
    return {"raw": str(rel)}


async def find_path(node_a: str, node_b: str, max_hops: int = 4) -> list[dict[str, Any]]:
    """Find paths between two person nodes."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _find_path_sync, node_a, node_b, max_hops)


# ── Centrality / Influential Nodes ──────────────────────────────────────

def _influential_nodes_sync(limit: int = 10) -> list[dict[str, Any]]:
    conn = _get_conn()
    query = (
        "MATCH (p:Person)-[r]-() "
        "RETURN p.slug, p.name, count(r) AS degree "
        "ORDER BY degree DESC LIMIT $limit"
    )
    with _lock:
        result = conn.execute(query, parameters={"limit": limit})
    return [
        {"slug": row[0], "name": row[1], "degree": row[2]}
        for row in _result_to_list(result)
    ]


async def influential_nodes(limit: int = 10, date_from: str | None = None) -> list[dict[str, Any]]:
    """Return top influential person nodes by degree centrality."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _influential_nodes_sync, limit)


# ── Community (2-hop neighborhood) ───────────────────────────────────────

def _community_for_sync(node_name: str) -> dict[str, Any]:
    conn = _get_conn()
    slug = _slug(node_name)

    # 1-hop neighbors
    query_1 = "MATCH (p:Person {slug: $s})-[r]-(n) RETURN labels(n)[0], n"
    # 2-hop neighbors
    query_2 = (
        "MATCH (p:Person {slug: $s})-[]-()-[]-(n) "
        "WHERE n <> p "
        "RETURN DISTINCT labels(n)[0], n "
        "LIMIT 50"
    )

    nodes: list[dict] = []
    seen: set[str] = set()

    for query in [query_1, query_2]:
        try:
            with _lock:
                result = conn.execute(query, parameters={"s": slug})
            for row in _result_to_list(result):
                label = row[0] if row[0] else "Unknown"
                node = row[1] if isinstance(row[1], dict) else {}
                node_id = str(node.get("slug") or node.get("name") or node.get("id", ""))
                if node_id and node_id not in seen:
                    seen.add(node_id)
                    nodes.append({"label": label, "id": node_id, **_node_summary(node)})
        except Exception:
            logger.debug("Community query failed for %s", node_name, exc_info=True)

    return {"center": node_name, "slug": slug, "neighborhood": nodes}


async def community_for(node_name: str) -> dict[str, Any]:
    """Return the 2-hop neighborhood of a person node."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _community_for_sync, node_name)


# ── Before/After comparison ─────────────────────────────────────────────

def _before_after_sync(node_a: str, node_b: str, pivot_date: str) -> dict[str, Any]:
    conn = _get_conn()
    slug_a = _slug(node_a)
    slug_b = _slug(node_b)

    # Find entries mentioning both, split by date
    query = (
        "MATCH (a:Person {slug: $a})-[:MENTIONED_IN]->(e:Entry)<-[:MENTIONED_IN]-(b:Person {slug: $b}) "
        "RETURN e.id, e.date, e.vault_path ORDER BY e.date"
    )
    with _lock:
        result = conn.execute(query, parameters={"a": slug_a, "b": slug_b})

    before: list[dict] = []
    after: list[dict] = []
    for row in _result_to_list(result):
        entry = {"id": row[0], "date": row[1], "vault_path": row[2]}
        if row[1] and row[1] < pivot_date:
            before.append(entry)
        else:
            after.append(entry)

    return {
        "node_a": node_a,
        "node_b": node_b,
        "pivot_date": pivot_date,
        "before": {"count": len(before), "entries": before},
        "after": {"count": len(after), "entries": after},
    }


async def before_after(node_a: str, node_b: str, pivot_date: str) -> dict[str, Any]:
    """Compare shared entries before and after a pivot date."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(None, _before_after_sync, node_a, node_b, pivot_date)
