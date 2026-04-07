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
  onDeleted?: (id: string) => void;
  onUpdated?: (updated: Entry) => void;
}

export function EntryCard({ entry, onDeleted, onUpdated }: Props) {
  const [expanded, setExpanded] = useState(false);
  const [detail, setDetail] = useState<EntryDetail | null>(null);
  const [loading, setLoading] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [editing, setEditing] = useState(false);
  const [editContent, setEditContent] = useState("");
  const [saving, setSaving] = useState(false);
  const [reindexing, setReindexing] = useState(false);
  const [togglingFuzzy, setTogglingFuzzy] = useState(false);

  async function handleRemoveFuzzy() {
    setTogglingFuzzy(true);
    try {
      const updated = await api.setEntryFuzzy(entry.id, false);
      onUpdated?.(updated);
    } finally {
      setTogglingFuzzy(false);
    }
  }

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

  async function handleDelete() {
    setDeleting(true);
    try {
      await api.deleteEntry(entry.id);
      onDeleted?.(entry.id);
    } catch {
      setDeleting(false);
      setConfirmDelete(false);
    }
  }

  async function startEdit() {
    // Ensure raw content is loaded before opening the editor
    let content = detail?.raw_content ?? null;
    if (content === null) {
      setLoading(true);
      try {
        const d = await api.getEntry(entry.id);
        setDetail(d);
        content = d.raw_content ?? "";
      } finally {
        setLoading(false);
      }
    }
    setEditContent(content ?? "");
    setEditing(true);
    setExpanded(true);
  }

  async function handleSave() {
    setSaving(true);
    try {
      const updated = await api.updateEntry(entry.id, editContent);
      setDetail((prev) => prev ? { ...prev, raw_content: editContent } : prev);
      onUpdated?.(updated);
      setEditing(false);
    } finally {
      setSaving(false);
    }
  }

  async function handleReindex() {
    if (!detail?.raw_content) return;
    setReindexing(true);
    try {
      const updated = await api.updateEntry(entry.id, detail.raw_content);
      onUpdated?.(updated);
    } finally {
      setReindexing(false);
    }
  }

  return (
    <div className="rounded-xl border border-zinc-200 bg-white p-4 shadow-sm transition-shadow hover:shadow-md dark:border-zinc-700 dark:bg-zinc-900">
      <div className="flex items-start justify-between gap-3">
        <div className="flex-1 min-w-0">
          <div className="flex items-center gap-2 mb-1">
            <span className="text-xs text-zinc-400 tabular-nums">{formatTs(entry.timestamp)}</span>
            <SentimentBadge value={entry.sentiment} />
            {entry.is_fuzzy === 1 && (
              <button
                type="button"
                onClick={handleRemoveFuzzy}
                disabled={togglingFuzzy}
                title="Fuzzy date — click to remove"
                className="text-xs text-amber-600 dark:text-amber-400 hover:text-amber-800 dark:hover:text-amber-300 disabled:opacity-50 transition-colors"
              >
                {togglingFuzzy ? "…" : "fuzzy ✕"}
              </button>
            )}
            {!entry.indexed_at && <span className="text-xs text-zinc-400 italic">not indexed</span>}
          </div>
          {entry.summary ? (
            <p className="text-sm text-zinc-700 dark:text-zinc-300 line-clamp-3">{entry.summary}</p>
          ) : (
            <p className="text-sm text-zinc-400 italic">No summary yet — indexing pending</p>
          )}
        </div>

        <div className="flex items-center gap-1 shrink-0">
          {/* Delete controls */}
          {confirmDelete ? (
            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={handleDelete}
                disabled={deleting}
                className="rounded px-2 py-1 text-xs font-medium text-white bg-red-600 hover:bg-red-700 disabled:opacity-50 transition-colors"
              >
                {deleting ? "…" : "Delete"}
              </button>
              <button
                type="button"
                onClick={() => setConfirmDelete(false)}
                className="rounded px-2 py-1 text-xs text-zinc-500 hover:text-zinc-700 dark:hover:text-zinc-300 transition-colors"
              >
                Cancel
              </button>
            </div>
          ) : (
            <>
              {/* Re-index button — only when expanded with content and not editing */}
              {expanded && detail?.raw_content && !editing && (
                <button
                  type="button"
                  onClick={handleReindex}
                  disabled={reindexing}
                  className="text-xs text-zinc-400 hover:text-indigo-500 dark:hover:text-indigo-400 disabled:opacity-50 transition-colors"
                  title="Re-index with AI"
                >
                  {reindexing ? "…" : "Re-index"}
                </button>
              )}

              {/* Edit button */}
              <button
                type="button"
                onClick={startEdit}
                disabled={editing}
                className="text-zinc-300 hover:text-indigo-500 dark:text-zinc-600 dark:hover:text-indigo-400 transition-colors"
                aria-label="Edit entry"
              >
                <svg aria-hidden="true" className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M16.862 4.487a2.25 2.25 0 113.182 3.182L7.5 20.213l-4.5 1 1-4.5L16.862 4.487z" />
                </svg>
              </button>

              {/* Delete button */}
              <button
                type="button"
                onClick={() => setConfirmDelete(true)}
                className="text-zinc-300 hover:text-red-500 dark:text-zinc-600 dark:hover:text-red-400 transition-colors"
                aria-label="Delete entry"
              >
                <svg aria-hidden="true" className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={1.5}>
                  <path strokeLinecap="round" strokeLinejoin="round" d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                </svg>
              </button>
            </>
          )}

          {/* Expand/collapse */}
          <button
            type="button"
            onClick={toggle}
            className="text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200 transition-colors"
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
      </div>

      {expanded && (
        <div className="mt-3 border-t border-zinc-100 dark:border-zinc-800 pt-3">
          {loading ? (
            <p className="text-xs text-zinc-400">Loading…</p>
          ) : editing ? (
            <div className="space-y-2">
              <textarea
                value={editContent}
                onChange={(e) => setEditContent(e.target.value)}
                rows={6}
                className="w-full rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2 text-xs text-zinc-700 font-mono focus:border-indigo-400 focus:outline-none dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-300 resize-y"
              />
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleSave}
                  disabled={saving}
                  className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50 transition-colors"
                >
                  {saving ? "Saving…" : "Save & Re-index"}
                </button>
                <button
                  type="button"
                  onClick={() => setEditing(false)}
                  className="text-xs text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200 transition-colors"
                >
                  Cancel
                </button>
              </div>
            </div>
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
