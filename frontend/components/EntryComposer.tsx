"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import type { FractureSegment } from "@/lib/types";

interface Props {
  onSaved?: () => void;
}

function localNow(): string {
  const now = new Date();
  const offset = now.getTimezoneOffset() * 60_000;
  return new Date(now.getTime() - offset).toISOString().slice(0, 16);
}

// YYYY-MM-DD → datetime-local string (midnight local)
function dateToLocal(date: string): string {
  const now = new Date();
  const offset = now.getTimezoneOffset() * 60_000;
  return new Date(new Date(date + "T12:00:00Z").getTime() - offset).toISOString().slice(0, 16);
}

function ConfidenceDot({ value }: { value: number }) {
  const color = value >= 0.8 ? "bg-emerald-400" : value >= 0.5 ? "bg-amber-400" : "bg-red-400";
  return (
    <span
      className={`inline-block h-2 w-2 rounded-full ${color} shrink-0`}
      title={`Confidence: ${Math.round(value * 100)}%`}
    />
  );
}

export function EntryComposer({ onSaved }: Props) {
  const [text, setText] = useState("");
  const [entryTime, setEntryTime] = useState(localNow);
  const [retrospective, setRetrospective] = useState(false);

  // Compose-phase state
  const [analyzing, setAnalyzing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  // Fracture-preview state
  const [segments, setSegments] = useState<(FractureSegment & { localTime: string; isFuzzy: boolean })[] | null>(null);
  const [savingAll, setSavingAll] = useState(false);

  // ── Normal submit ─────────────────────────────────────────────────────
  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      const timestamp = new Date(entryTime).toISOString();
      await api.ingest(text.trim(), timestamp);
      setText("");
      setEntryTime(localNow());
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
      onSaved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save");
    } finally {
      setSaving(false);
    }
  }

  // ── Retrospective: analyze ────────────────────────────────────────────
  async function handleAnalyze(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    setAnalyzing(true);
    setError(null);
    try {
      const result = await api.fractureJournal(text.trim());
      setSegments(
        result.segments.map((s) => ({
          ...s,
          localTime: dateToLocal(s.approximate_date),
          isFuzzy: true,
        })),
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Analyzis failed");
    } finally {
      setAnalyzing(false);
    }
  }

  function updateSegmentTime(idx: number, localTime: string) {
    setSegments((prev) => (prev ? prev.map((s, i) => (i === idx ? { ...s, localTime } : s)) : prev));
  }

  function updateSegmentFuzzy(idx: number, isFuzzy: boolean) {
    setSegments((prev) => (prev ? prev.map((s, i) => (i === idx ? { ...s, isFuzzy } : s)) : prev));
  }

  function removeSegment(idx: number) {
    setSegments((prev) => (prev ? prev.filter((_, i) => i !== idx) : prev));
  }

  // ── Retrospective: confirm & save ─────────────────────────────────────
  async function handleSaveAll() {
    if (!segments?.length) return;
    setSavingAll(true);
    setError(null);
    try {
      for (const seg of segments) {
        const timestamp = new Date(seg.localTime).toISOString();
        await api.ingest(seg.text, timestamp, seg.isFuzzy);
      }
      setText("");
      setEntryTime(localNow());
      setSegments(null);
      setSaved(true);
      setTimeout(() => setSaved(false), 3000);
      onSaved?.();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save");
    } finally {
      setSavingAll(false);
    }
  }

  // ── Fracture preview panel ────────────────────────────────────────────
  if (segments) {
    return (
      <div className="flex flex-col gap-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-medium text-zinc-700 dark:text-zinc-300">
            {segments.length} segment{segments.length !== 1 ? "s" : ""} detected
          </h3>
          <button
            type="button"
            onClick={() => setSegments(null)}
            className="text-xs text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200"
          >
            ← Back to edit
          </button>
        </div>

        <div className="flex flex-col gap-3">
          {segments.map((seg, i) => (
            <div
              key={i}
              className="rounded-xl border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-700 dark:bg-zinc-800"
            >
              <div className="flex items-start justify-between gap-2 mb-2">
                <div className="flex items-center gap-1.5 min-w-0">
                  <ConfidenceDot value={seg.confidence} />
                  <span className="text-xs text-zinc-400 truncate" title={seg.reasoning}>
                    {seg.reasoning}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => removeSegment(i)}
                  className="text-zinc-300 hover:text-red-500 dark:text-zinc-600 dark:hover:text-red-400 shrink-0 text-xs"
                  aria-label="Remove segment"
                >
                  ✕
                </button>
              </div>

              <p className="text-xs text-zinc-600 dark:text-zinc-300 line-clamp-3 mb-2">{seg.text}</p>

              <div className="flex items-center gap-2">
                <label className="text-xs text-zinc-500 shrink-0">Date</label>
                <input
                  type="datetime-local"
                  value={seg.localTime}
                  onChange={(e) => updateSegmentTime(i, e.target.value)}
                  className="flex-1 rounded-lg border border-zinc-200 bg-white px-2 py-1 text-xs text-zinc-800 focus:border-indigo-400 focus:outline-none dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-100"
                />
              </div>
              <label className="flex items-center gap-1.5 cursor-pointer mt-1">
                <input
                  type="checkbox"
                  checked={seg.isFuzzy}
                  onChange={(e) => updateSegmentFuzzy(i, e.target.checked)}
                  className="h-3 w-3 rounded border-zinc-300 accent-amber-500"
                />
                <span className="text-xs text-zinc-500">Fuzzy date</span>
              </label>
            </div>
          ))}
        </div>

        <div className="flex items-center justify-between">
          <div className="flex items-center gap-1.5 text-xs text-zinc-400">
            <span className="inline-block h-2 w-2 rounded-full bg-emerald-400" /> high
            <span className="inline-block h-2 w-2 rounded-full bg-amber-400 ml-2" /> medium
            <span className="inline-block h-2 w-2 rounded-full bg-red-400 ml-2" /> low confidence
          </div>
          <div className="flex items-center gap-3">
            {error && <span className="text-xs text-red-600 dark:text-red-400">{error}</span>}
            {saved && <span className="text-xs text-emerald-600 dark:text-emerald-400">Saved!</span>}
            <button
              type="button"
              onClick={handleSaveAll}
              disabled={savingAll || segments.length === 0}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {savingAll ? "Saving…" : `Save ${segments.length} entr${segments.length !== 1 ? "ies" : "y"}`}
            </button>
          </div>
        </div>
      </div>
    );
  }

  // ── Compose panel ─────────────────────────────────────────────────────
  return (
    <form onSubmit={retrospective ? handleAnalyze : handleSubmit} className="flex flex-col gap-3">
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder={
          retrospective
            ? "Describe past events — mention dates like 'In May 2023…' or 'Last summer…'"
            : "What's on your mind? Write a journal entry…"
        }
        rows={6}
        className="w-full resize-none rounded-xl border border-zinc-200 bg-zinc-50 px-4 py-3 text-sm text-zinc-800 placeholder-zinc-400 focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100 dark:placeholder-zinc-500 dark:focus:ring-indigo-900"
      />

      <div className="flex flex-col gap-2">
        {/* Mode toggle */}
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setRetrospective(false)}
            className={`rounded-lg px-3 py-1 text-xs font-medium transition-colors ${
              !retrospective ? "bg-indigo-600 text-white" : "text-zinc-500 hover:text-zinc-700 dark:hover:text-zinc-300"
            }`}
          >
            Now
          </button>
          <button
            type="button"
            onClick={() => setRetrospective(true)}
            className={`rounded-lg px-3 py-1 text-xs font-medium transition-colors ${
              retrospective ? "bg-indigo-600 text-white" : "text-zinc-500 hover:text-zinc-700 dark:hover:text-zinc-300"
            }`}
          >
            Retrospective
          </button>
          {retrospective && (
            <span className="text-xs text-zinc-400">AI will detect dates and split into separate entries</span>
          )}
        </div>

        {/* Entry time — only shown in normal mode */}
        {!retrospective && (
          <div className="flex items-center gap-2">
            <label htmlFor="entry-time" className="text-xs text-zinc-500 dark:text-zinc-400 shrink-0">
              Entry time
            </label>
            <input
              id="entry-time"
              type="datetime-local"
              value={entryTime}
              onChange={(e) => setEntryTime(e.target.value)}
              className="flex-1 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs text-zinc-800 focus:border-indigo-400 focus:outline-none dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100"
            />
            <button
              type="button"
              onClick={() => setEntryTime(localNow())}
              className="text-xs text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200 shrink-0"
            >
              Now
            </button>
          </div>
        )}

        <div className="flex items-center justify-between">
          <span className="text-xs text-zinc-400">{text.length} chars</span>
          <div className="flex items-center gap-3">
            {saved && <span className="text-xs text-emerald-600 dark:text-emerald-400">Saved!</span>}
            {error && <span className="text-xs text-red-600 dark:text-red-400">{error}</span>}
            <button
              type="submit"
              disabled={saving || analyzing || !text.trim()}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {retrospective ? (analyzing ? "Analyzing…" : "Analyze & Preview") : saving ? "Saving…" : "Save Entry"}
            </button>
          </div>
        </div>
      </div>
    </form>
  );
}
