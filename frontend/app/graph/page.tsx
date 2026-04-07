"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import useSWR from "swr";
import { api, fetcher } from "@/lib/api";
import type { InfluentialNode, PathResult, SocialMap } from "@/lib/types";

export default function GraphPage() {
  return (
    <Suspense>
      <GraphPageInner />
    </Suspense>
  );
}

function GraphPageInner() {
  const searchParams = useSearchParams();
  const personParam = searchParams.get("person") ?? "";

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-zinc-200 bg-white px-6 py-4 dark:border-zinc-800 dark:bg-zinc-950">
        <h1 className="text-lg font-semibold text-zinc-900 dark:text-zinc-100">Knowledge Graph</h1>
      </header>

      <div className="flex-1 overflow-y-auto p-6 space-y-8 max-w-4xl mx-auto w-full">
        <SocialMapSection initialSlug={personParam} />
        <InfluentialSection />
        <PathFinderSection />
      </div>
    </div>
  );
}

// ── Social Map ─────────────────────────────────────────────────────────────

function SocialMapSection({ initialSlug }: { initialSlug: string }) {
  const [input, setInput] = useState(initialSlug);
  const [slug, setSlug] = useState(initialSlug);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<SocialMap | null>(null);
  const [error, setError] = useState<string | null>(null);

  // biome-ignore lint/correctness/useExhaustiveDependencies: run only on mount
  useEffect(() => {
    if (initialSlug) search(initialSlug);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function search(s: string) {
    if (!s.trim()) return;
    setLoading(true);
    setError(null);
    try {
      setResult(await api.socialMap(s.toLowerCase().replace(/ /g, "_")));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Not found");
    } finally {
      setLoading(false);
    }
  }

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const s = input.toLowerCase().replace(/ /g, "_");
    setSlug(s);
    search(s);
  }

  // Group connections by relationship type
  const grouped =
    result?.connections.reduce<Record<string, typeof result.connections>>((acc, c) => {
      const key = c.relationship;
      acc[key] = acc[key] ?? [];
      acc[key].push(c);
      return acc;
    }, {}) ?? {};

  const REL_LABELS: Record<string, string> = {
    MET_AT: "Met at events",
    MET_AT_LOC: "Met at locations",
    WORKS_ON: "Works on",
    DESCRIBED_AS: "Described as",
    CO_ATTENDED: "Co-attendees",
    EVOLVED_FROM: "Evolved from",
  };

  return (
    <section>
      <h2 className="text-sm font-semibold text-zinc-700 dark:text-zinc-300 mb-3">Social Map</h2>
      <form onSubmit={handleSubmit} className="flex gap-2 mb-4">
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Enter person name or slug…"
          className="flex-1 rounded-xl border border-zinc-200 bg-white px-4 py-2 text-sm focus:border-indigo-400 focus:outline-none dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100"
        />
        <button
          type="submit"
          disabled={loading || !input.trim()}
          className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50 transition-colors"
        >
          {loading ? "…" : "View"}
        </button>
      </form>

      {error && <p className="text-sm text-red-600 dark:text-red-400 mb-3">{error}</p>}

      {result && (
        <div className="rounded-xl border border-zinc-200 bg-white p-5 dark:border-zinc-700 dark:bg-zinc-900">
          <h3 className="text-base font-semibold text-zinc-900 dark:text-zinc-100 mb-4">
            {result.name}
            <span className="ml-2 text-xs font-normal text-zinc-400">({slug})</span>
          </h3>

          {Object.keys(grouped).length === 0 ? (
            <p className="text-sm text-zinc-400">No connections found in the graph yet.</p>
          ) : (
            <div className="space-y-4">
              {Object.entries(grouped).map(([rel, conns]) => (
                <div key={rel}>
                  <p className="text-xs font-medium text-zinc-500 mb-2">{REL_LABELS[rel] ?? rel}</p>
                  <div className="flex flex-wrap gap-2">
                    {conns.map((c, i) => {
                      const label = c.name ?? c.title ?? c.id ?? "?";
                      return (
                        <span
                          key={i}
                          className="inline-flex items-center gap-1 rounded-full bg-zinc-100 px-3 py-1 text-xs text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300"
                        >
                          {rel === "DESCRIBED_AS" ? "🏷 " : ""}
                          {label}
                          {c.met_date && <span className="text-zinc-400">{c.met_date}</span>}
                          {c.since && <span className="text-zinc-400">since {c.since}</span>}
                        </span>
                      );
                    })}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}

// ── Influential Nodes ──────────────────────────────────────────────────────

function InfluentialSection() {
  const { data, error, isLoading } = useSWR<InfluentialNode[]>(
    "/api/graph/influential?limit=15",
    fetcher
  );

  const maxDegree = data ? Math.max(...data.map((n) => n.degree), 1) : 1;

  return (
    <section>
      <h2 className="text-sm font-semibold text-zinc-700 dark:text-zinc-300 mb-3">
        Most Influential People
      </h2>
      <div className="rounded-xl border border-zinc-200 bg-white overflow-hidden dark:border-zinc-700 dark:bg-zinc-900">
        {isLoading && (
          <div className="p-4 space-y-2">
            {Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="h-8 rounded bg-zinc-100 animate-pulse dark:bg-zinc-800" />
            ))}
          </div>
        )}
        {error && <p className="p-4 text-sm text-zinc-400">No graph data yet.</p>}
        {data && data.length === 0 && (
          <p className="p-4 text-sm text-zinc-400">
            No people in the graph yet. Ingest entries with people.
          </p>
        )}
        {data && data.length > 0 && (
          <ul className="divide-y divide-zinc-100 dark:divide-zinc-800">
            {data.map((node, i) => (
              <li key={node.slug} className="flex items-center gap-3 px-4 py-2.5">
                <span className="text-xs text-zinc-400 w-5 tabular-nums">{i + 1}</span>
                <span className="text-sm text-zinc-800 dark:text-zinc-200 w-32 truncate">
                  {node.name}
                </span>
                <div className="flex-1 flex items-center gap-2">
                  <div className="flex-1 rounded-full bg-zinc-100 dark:bg-zinc-800 h-2">
                    <div
                      className="h-2 rounded-full bg-indigo-500"
                      style={{ width: `${(node.degree / maxDegree) * 100}%` }}
                    />
                  </div>
                  <span className="text-xs text-zinc-400 tabular-nums w-6">{node.degree}</span>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}

// ── Path Finder ────────────────────────────────────────────────────────────

function PathFinderSection() {
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [hops, setHops] = useState(4);
  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState<PathResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!from.trim() || !to.trim()) return;
    setLoading(true);
    setError(null);
    try {
      setResult(await api.findPath(from.trim(), to.trim(), hops));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed");
      setResult(null);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section>
      <h2 className="text-sm font-semibold text-zinc-700 dark:text-zinc-300 mb-3">Path Finder</h2>
      <form onSubmit={handleSubmit} className="flex flex-wrap gap-2 mb-4 items-end">
        <div className="flex flex-col gap-1">
          <label htmlFor="path-from" className="text-xs text-zinc-500">
            From
          </label>
          <input
            id="path-from"
            value={from}
            onChange={(e) => setFrom(e.target.value)}
            placeholder="alice"
            className="rounded-xl border border-zinc-200 bg-white px-3 py-2 text-sm w-36 focus:border-indigo-400 focus:outline-none dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="path-to" className="text-xs text-zinc-500">
            To
          </label>
          <input
            id="path-to"
            value={to}
            onChange={(e) => setTo(e.target.value)}
            placeholder="bob"
            className="rounded-xl border border-zinc-200 bg-white px-3 py-2 text-sm w-36 focus:border-indigo-400 focus:outline-none dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100"
          />
        </div>
        <div className="flex flex-col gap-1">
          <label htmlFor="path-hops" className="text-xs text-zinc-500">
            Max hops: {hops}
          </label>
          <input
            id="path-hops"
            type="range"
            min={2}
            max={8}
            value={hops}
            onChange={(e) => setHops(Number(e.target.value))}
            className="w-24 accent-indigo-600"
          />
        </div>
        <button
          type="submit"
          disabled={loading || !from.trim() || !to.trim()}
          className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50 transition-colors"
        >
          {loading ? "…" : "Find Path"}
        </button>
      </form>

      {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}

      {result && (
        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-700 dark:bg-zinc-900">
          {result.paths.length === 0 ? (
            <p className="text-sm text-zinc-400">
              No path found between "{result.from}" and "{result.to}".
            </p>
          ) : (
            <div className="space-y-3">
              <p className="text-xs text-zinc-500">{result.paths.length} path(s) found</p>
              {result.paths.map((path, i) => (
                <div key={i} className="flex flex-wrap items-center gap-1 text-sm">
                  {path.nodes.map((node, j) => {
                    const n = node as Record<string, unknown>;
                    const label = n.name ?? n.title ?? n.id ?? "?";
                    return (
                      <span key={j} className="flex items-center gap-1">
                        <span className="rounded-lg bg-indigo-50 px-2 py-0.5 text-xs text-indigo-700 dark:bg-indigo-900/30 dark:text-indigo-300">
                          {String(label)}
                        </span>
                        {j < path.nodes.length - 1 && (
                          <span className="text-zinc-400 text-xs">→</span>
                        )}
                      </span>
                    );
                  })}
                  <span className="text-xs text-zinc-400 ml-1">({path.length} hops)</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </section>
  );
}
