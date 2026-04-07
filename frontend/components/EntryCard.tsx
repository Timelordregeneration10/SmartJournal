"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import type { Entry, EntryDetail } from "@/lib/types";
import { SentimentBadge } from "./SentimentBadge";

function formatTs(ts: string) {
  const d = new Date(ts);
  return d.toLocaleString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

interface Props {
  entry: Entry;
}

export function EntryCard({ entry }: Props) {
  const [expanded, setExpanded] = useState(false);
  const [detail, setDetail] = useState<EntryDetail | null>(null);
  const [loading, setLoading] = useState(false);

  async function toggle() {
    if (!expanded && !detail) {
      setLoading(true);
      try {
        const d = await api.getEntry(entry.id);
        setDetail(d);
      } finally {
        setLoading(false);
      }
    }
    setExpanded((v) => !v);
  }

  return (
    <div className="rounded-xl border border-zinc-200 bg-white p-4 shadow-sm transition-shadow hover:shadow-md dark:border-zinc-700 dark:bg-zinc-900">
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-1">
            <span className="text-xs text-zinc-400 tabular-nums">{formatTs(entry.timestamp)}</span>
            <SentimentBadge value={entry.sentiment} />
            {entry.is_fuzzy === 1 && (
              <span className="text-xs text-amber-600 dark:text-amber-400">fuzzy</span>
            )}
            {!entry.indexed_at && <span className="text-xs text-zinc-400 italic">not indexed</span>}
          </div>
          {entry.summary ? (
            <p className="text-sm text-zinc-700 dark:text-zinc-300 line-clamp-3">{entry.summary}</p>
          ) : (
            <p className="text-sm text-zinc-400 italic">No summary yet — indexing pending</p>
          )}
        </div>
        <button
          type="button"
          onClick={toggle}
          className="shrink-0 text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200 transition-colors"
          aria-label={expanded ? "Collapse" : "Expand"}
        >
          <svg
            aria-hidden="true"
            className={`h-4 w-4 transition-transform ${expanded ? "rotate-180" : ""}`}
            fill="none"
            viewBox="0 0 24 24"
            stroke="currentColor"
            strokeWidth={2}
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
          </svg>
        </button>
      </div>

      {expanded && (
        <div className="mt-3 border-t border-zinc-100 dark:border-zinc-800 pt-3">
          {loading ? (
            <p className="text-xs text-zinc-400">Loading…</p>
          ) : (
            <pre className="whitespace-pre-wrap text-xs text-zinc-600 dark:text-zinc-400 font-mono bg-zinc-50 dark:bg-zinc-800 rounded-lg p-3 overflow-auto max-h-64">
              {detail?.raw_content ?? "No content"}
            </pre>
          )}
        </div>
      )}
    </div>
  );
}
