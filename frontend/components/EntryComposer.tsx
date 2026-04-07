"use client";

import { useState } from "react";
import { api } from "@/lib/api";

interface Props {
  onSaved?: () => void;
}

/** Return a datetime-local string (YYYY-MM-DDTHH:MM) representing the current local time. */
function localNow(): string {
  const now = new Date();
  const offset = now.getTimezoneOffset() * 60_000;
  return new Date(now.getTime() - offset).toISOString().slice(0, 16);
}

export function EntryComposer({ onSaved }: Props) {
  const [text, setText] = useState("");
  const [entryTime, setEntryTime] = useState(localNow);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!text.trim()) return;
    setSaving(true);
    setError(null);
    setSaved(false);
    try {
      // Convert local datetime-local value to UTC ISO string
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

  return (
    <form onSubmit={handleSubmit} className="flex flex-col gap-3">
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        placeholder="What's on your mind? Write a journal entry…"
        rows={6}
        className="w-full resize-none rounded-xl border border-zinc-200 bg-zinc-50 px-4 py-3 text-sm text-zinc-800 placeholder-zinc-400 focus:border-indigo-400 focus:outline-none focus:ring-2 focus:ring-indigo-100 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100 dark:placeholder-zinc-500 dark:focus:ring-indigo-900"
      />
      <div className="flex flex-col gap-2">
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
        <div className="flex items-center justify-between">
          <span className="text-xs text-zinc-400">{text.length} chars</span>
          <div className="flex items-center gap-3">
            {saved && <span className="text-xs text-emerald-600 dark:text-emerald-400">Saved!</span>}
            {error && <span className="text-xs text-red-600 dark:text-red-400">{error}</span>}
            <button
              type="submit"
              disabled={saving || !text.trim()}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
            >
              {saving ? "Saving…" : "Save Entry"}
            </button>
          </div>
        </div>
      </div>
    </form>
  );
}
