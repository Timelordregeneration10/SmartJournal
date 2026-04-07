"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import type {
  DeepSearchResult,
  FullSearchResult,
  GraphReasonResult,
  SearchResult,
} from "@/lib/types";

type Tab = "quick" | "deep" | "full" | "graph";

export default function SearchPage() {
  const [tab, setTab] = useState<Tab>("quick");
  const [query, setQuery] = useState("");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [quickResult, setQuickResult] = useState<SearchResult | null>(null);
  const [deepResult, setDeepResult] = useState<DeepSearchResult | null>(null);
  const [fullResult, setFullResult] = useState<FullSearchResult | null>(null);
  const [graphResult, setGraphResult] = useState<GraphReasonResult | null>(null);

  async function handleSearch(e: React.FormEvent) {
    e.preventDefault();
    if (!query.trim()) return;
    setLoading(true);
    setError(null);
    try {
      if (tab === "quick") {
        setQuickResult(await api.search(query, dateFrom || undefined, dateTo || undefined));
      } else if (tab === "deep") {
        setDeepResult(await api.deepSearch(query, dateFrom || undefined, dateTo || undefined));
      } else if (tab === "full") {
        setFullResult(await api.fullSearch(query, dateFrom || undefined, dateTo || undefined));
      } else {
        setGraphResult(await api.graphReason(query, dateFrom || undefined, dateTo || undefined));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Search failed");
    } finally {
      setLoading(false);
    }
  }

  const TABS: { id: Tab; label: string; desc: string }[] = [
    { id: "quick", label: "Quick", desc: "Vector search + instant answer" },
    { id: "deep", label: "Deep", desc: "Multi-agent story arc across time" },
    { id: "full", label: "Full", desc: "Life-chapter narrative report" },
    { id: "graph", label: "Graph Reason", desc: "Entity-aware graph + journal synthesis" },
  ];

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-zinc-200 bg-white px-6 py-4 dark:border-zinc-800 dark:bg-zinc-950">
        <h1 className="text-lg font-semibold text-zinc-900 dark:text-zinc-100">Search</h1>
      </header>

      <div className="flex-1 overflow-y-auto p-6 max-w-3xl mx-auto w-full">
        {/* Tabs */}
        <div className="flex gap-1 rounded-xl bg-zinc-100 p-1 mb-6 dark:bg-zinc-800">
          {TABS.map(({ id, label }) => (
            <button
              key={id}
              type="button"
              onClick={() => setTab(id)}
              className={`flex-1 rounded-lg py-1.5 text-sm font-medium transition-colors ${
                tab === id
                  ? "bg-white text-zinc-900 shadow-sm dark:bg-zinc-700 dark:text-zinc-100"
                  : "text-zinc-500 hover:text-zinc-700 dark:text-zinc-400 dark:hover:text-zinc-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        <p className="text-xs text-zinc-400 mb-4">{TABS.find((t) => t.id === tab)?.desc}</p>

        {/* Search form */}
        <form onSubmit={handleSearch} className="space-y-3 mb-6">
          <input
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Ask anything about your journal…"
            className="w-full rounded-xl border border-zinc-200 bg-white px-4 py-3 text-sm focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100 dark:focus:ring-indigo-900"
          />
          <div className="flex gap-3 items-center">
            <div className="flex items-center gap-2 text-xs text-zinc-500">
              <span>From:</span>
              <input
                type="date"
                value={dateFrom}
                onChange={(e) => setDateFrom(e.target.value)}
                className="rounded-lg border border-zinc-200 bg-white px-2 py-1 text-xs dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100"
              />
            </div>
            <div className="flex items-center gap-2 text-xs text-zinc-500">
              <span>To:</span>
              <input
                type="date"
                value={dateTo}
                onChange={(e) => setDateTo(e.target.value)}
                className="rounded-lg border border-zinc-200 bg-white px-2 py-1 text-xs dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100"
              />
            </div>
            <button
              type="submit"
              disabled={loading || !query.trim()}
              className="ml-auto rounded-lg bg-indigo-600 px-5 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50 transition-colors"
            >
              {loading ? "Searching…" : "Search"}
            </button>
          </div>
        </form>

        {error && (
          <div className="rounded-xl bg-red-50 border border-red-200 p-4 text-sm text-red-700 mb-4 dark:bg-red-950/30 dark:border-red-800 dark:text-red-400">
            {error}
          </div>
        )}

        {/* Results */}
        {tab === "quick" && quickResult && <QuickResults result={quickResult} />}
        {tab === "deep" && deepResult && <DeepResults result={deepResult} />}
        {tab === "full" && fullResult && <FullResults result={fullResult} />}
        {tab === "graph" && graphResult && <GraphResults result={graphResult} />}
      </div>
    </div>
  );
}

function QuickResults({ result }: { result: SearchResult }) {
  return (
    <div className="space-y-4">
      <div className="rounded-xl bg-white border border-zinc-200 p-5 dark:bg-zinc-900 dark:border-zinc-700">
        <p className="text-sm font-medium text-zinc-700 dark:text-zinc-300 mb-2">Answer</p>
        <p className="text-sm text-zinc-800 dark:text-zinc-200 leading-relaxed">{result.answer}</p>
      </div>
      {result.sources.length > 0 && (
        <div>
          <p className="text-xs font-medium text-zinc-500 mb-2">
            Sources ({result.sources.length})
          </p>
          <div className="space-y-2">
            {result.sources.map((s) => (
              <div
                key={s.entry_id}
                className="rounded-lg bg-zinc-50 border border-zinc-200 px-3 py-2 dark:bg-zinc-800/50 dark:border-zinc-700"
              >
                <span className="text-xs text-zinc-400">
                  {new Date(s.timestamp).toLocaleDateString()}
                </span>
                {s.summary && (
                  <p className="text-xs text-zinc-600 dark:text-zinc-400 mt-0.5 line-clamp-2">
                    {s.summary}
                  </p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function DeepResults({ result }: { result: DeepSearchResult }) {
  const [openSheet, setOpenSheet] = useState<string | null>(null);

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <span className="text-xs text-zinc-400">Mode: {result.mode}</span>
        {result.entity_name && (
          <span className="text-xs bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300 rounded-full px-2 py-0.5">
            {result.entity_name}
          </span>
        )}
        {result.cached && (
          <span className="text-xs bg-amber-100 text-amber-700 dark:bg-amber-900/40 dark:text-amber-300 rounded-full px-2 py-0.5">
            cached
          </span>
        )}
      </div>

      <div className="rounded-xl bg-white border border-zinc-200 p-5 dark:bg-zinc-900 dark:border-zinc-700">
        <p className="text-sm font-medium text-zinc-700 dark:text-zinc-300 mb-2">Narrative</p>
        <p className="text-sm text-zinc-800 dark:text-zinc-200 leading-relaxed">{result.answer}</p>
      </div>

      {result.connection_trend && (
        <div className="rounded-xl bg-zinc-50 border border-zinc-200 p-4 dark:bg-zinc-800/50 dark:border-zinc-700">
          <p className="text-xs font-medium text-zinc-500 mb-2">Connection Trend</p>
          <div className="flex flex-wrap gap-2">
            {Object.entries(result.connection_trend.buckets).map(([period, count]) => (
              <span
                key={period}
                className="text-xs bg-white border border-zinc-200 rounded px-2 py-1 dark:bg-zinc-700 dark:border-zinc-600"
              >
                {period}: <strong>{count}</strong>
              </span>
            ))}
          </div>
          <p className="text-xs text-zinc-400 mt-2">
            Trend: <strong>{result.connection_trend.trend}</strong> ·{" "}
            {result.connection_trend.active ? "Active" : "Inactive"} ·{" "}
            {result.connection_trend.total_mentions} mentions
          </p>
        </div>
      )}

      {result.fact_sheets.length > 0 && (
        <div>
          <p className="text-xs font-medium text-zinc-500 mb-2">Fact Sheets</p>
          <div className="space-y-2">
            {result.fact_sheets.map((fs) => (
              <div
                key={fs.quarter}
                className="rounded-lg border border-zinc-200 bg-white dark:bg-zinc-900 dark:border-zinc-700"
              >
                <button
                  type="button"
                  className="w-full flex items-center justify-between px-4 py-2.5 text-sm font-medium text-zinc-700 dark:text-zinc-300"
                  onClick={() => setOpenSheet(openSheet === fs.quarter ? null : fs.quarter)}
                >
                  <span>{fs.quarter}</span>
                  <span className="text-xs text-zinc-400">
                    {fs.low_signal ? "low signal" : `${fs.evidence.length} items`}
                  </span>
                </button>
                {openSheet === fs.quarter && fs.evidence.length > 0 && (
                  <ul className="px-4 pb-3 space-y-1 border-t border-zinc-100 dark:border-zinc-800 pt-2">
                    {fs.evidence.map((e, i) => (
                      <li key={i} className="text-xs text-zinc-600 dark:text-zinc-400">
                        • {e}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

function FullResults({ result }: { result: FullSearchResult }) {
  return (
    <div className="space-y-4">
      <div className="flex items-center gap-2">
        <span className="text-xs text-zinc-400">
          Confidence: {Math.round(result.confidence_score * 100)}%
        </span>
        {result.entity_name && (
          <span className="text-xs bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300 rounded-full px-2 py-0.5">
            {result.entity_name}
          </span>
        )}
        {result.cached && (
          <span className="text-xs bg-amber-100 text-amber-700 rounded-full px-2 py-0.5">
            cached
          </span>
        )}
      </div>

      <div className="rounded-xl bg-white border border-zinc-200 p-5 dark:bg-zinc-900 dark:border-zinc-700">
        <p className="text-sm font-medium text-zinc-700 dark:text-zinc-300 mb-2">Narrative</p>
        <p className="text-sm text-zinc-800 dark:text-zinc-200 leading-relaxed">
          {result.narrative}
        </p>
      </div>

      {result.key_dates.length > 0 && (
        <div className="rounded-xl bg-zinc-50 border border-zinc-200 p-4 dark:bg-zinc-800/50 dark:border-zinc-700">
          <p className="text-xs font-medium text-zinc-500 mb-2">Key Dates</p>
          <ul className="space-y-1">
            {result.key_dates.map((d, i) => (
              <li key={i} className="text-xs text-zinc-600 dark:text-zinc-400">
                • {d}
              </li>
            ))}
          </ul>
        </div>
      )}

      {result.entity_connections.length > 0 && (
        <div className="rounded-xl bg-zinc-50 border border-zinc-200 p-4 dark:bg-zinc-800/50 dark:border-zinc-700">
          <p className="text-xs font-medium text-zinc-500 mb-2">Entity Connections</p>
          <div className="space-y-2">
            {result.entity_connections.map((c) => (
              <div key={c.name} className="flex items-start gap-2">
                <span
                  className={`mt-0.5 shrink-0 h-2 w-2 rounded-full ${c.state === "active" ? "bg-emerald-500" : c.state === "fading" ? "bg-red-400" : "bg-zinc-400"}`}
                />
                <div>
                  <span className="text-xs font-medium text-zinc-700 dark:text-zinc-300">
                    {c.name}
                  </span>
                  <span className="text-xs text-zinc-400 ml-1">({c.state})</span>
                  <p className="text-xs text-zinc-500 mt-0.5">{c.note}</p>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {result.drill_down_hint && (
        <div className="rounded-lg bg-amber-50 border border-amber-200 px-4 py-2.5 dark:bg-amber-900/20 dark:border-amber-800">
          <p className="text-xs text-amber-700 dark:text-amber-400">💡 {result.drill_down_hint}</p>
        </div>
      )}
    </div>
  );
}

function GraphResults({ result }: { result: GraphReasonResult }) {
  return (
    <div className="space-y-4">
      <div className="rounded-xl bg-white border border-zinc-200 p-5 dark:bg-zinc-900 dark:border-zinc-700">
        <p className="text-sm font-medium text-zinc-700 dark:text-zinc-300 mb-2">Answer</p>
        <p className="text-sm text-zinc-800 dark:text-zinc-200 leading-relaxed">{result.answer}</p>
      </div>

      <div className="flex flex-wrap gap-2 items-center">
        {result.entities_found.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {result.entities_found.map((e) => (
              <span
                key={e}
                className="text-xs bg-indigo-100 text-indigo-700 dark:bg-indigo-900/40 dark:text-indigo-300 rounded-full px-2 py-0.5"
              >
                {e}
              </span>
            ))}
          </div>
        )}
        <span
          className={`text-xs rounded-full px-2 py-0.5 ${result.graph_context_used ? "bg-emerald-100 text-emerald-700" : "bg-zinc-100 text-zinc-500"}`}
        >
          {result.graph_context_used ? "Graph used" : "No graph context"}
        </span>
        <span className="text-xs text-zinc-400">
          {result.journal_entries_used} journal entries used
        </span>
      </div>
    </div>
  );
}
