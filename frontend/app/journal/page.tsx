"use client";

import { useCallback, useState } from "react";
import useSWR from "swr";
import { EntryCard } from "@/components/EntryCard";
import { EntryComposer } from "@/components/EntryComposer";
import { fetcher } from "@/lib/api";
import type { Entry } from "@/lib/types";

export default function JournalPage() {
  const [dateFilter, setDateFilter] = useState("");
  const [limit] = useState(50);

  const swrKey = `/api/entries?limit=${limit}&offset=0${dateFilter ? `&date=${dateFilter}` : ""}`;
  const { data: entries, error, isLoading, mutate } = useSWR<Entry[]>(swrKey, fetcher);

  const handleSaved = useCallback(() => {
    mutate();
  }, [mutate]);

  const handleDeleted = useCallback((id: string) => {
    mutate((prev) => prev?.filter((e) => e.id !== id), { revalidate: false });
  }, [mutate]);

  const handleUpdated = useCallback((updated: Entry) => {
    mutate((prev) => prev?.map((e) => e.id === updated.id ? updated : e), { revalidate: false });
  }, [mutate]);

  return (
    <div className="flex h-full flex-col">
      {/* Header */}
      <header className="border-b border-zinc-200 bg-white px-6 py-4 dark:border-zinc-800 dark:bg-zinc-950">
        <h1 className="text-lg font-semibold text-zinc-900 dark:text-zinc-100">Journal</h1>
      </header>

      <div className="flex flex-1 gap-0 overflow-hidden">
        {/* Composer panel */}
        <div className="w-96 shrink-0 border-r border-zinc-200 bg-white p-6 dark:border-zinc-800 dark:bg-zinc-950">
          <h2 className="mb-4 text-sm font-medium text-zinc-700 dark:text-zinc-300">New Entry</h2>
          <EntryComposer onSaved={handleSaved} />
        </div>

        {/* Entry list */}
        <div className="flex-1 overflow-y-auto p-6">
          {/* Date filter */}
          <div className="mb-4 flex items-center gap-3">
            <label htmlFor="date-filter" className="text-sm text-zinc-600 dark:text-zinc-400">
              Filter by date:
            </label>
            <input
              id="date-filter"
              type="date"
              value={dateFilter}
              onChange={(e) => setDateFilter(e.target.value)}
              className="rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-sm text-zinc-800 focus:border-indigo-400 focus:outline-none dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100"
            />
            {dateFilter && (
              <button
                type="button"
                onClick={() => setDateFilter("")}
                className="text-xs text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200"
              >
                Clear
              </button>
            )}
            <span className="ml-auto text-xs text-zinc-400">
              {entries ? `${entries.length} entries` : ""}
            </span>
          </div>

          {isLoading && (
            <div className="space-y-3">
              {Array.from({ length: 4 }).map((_, i) => (
                <div
                  key={i}
                  className="h-20 rounded-xl bg-zinc-100 animate-pulse dark:bg-zinc-800"
                />
              ))}
            </div>
          )}

          {error && (
            <div className="rounded-xl bg-red-50 border border-red-200 p-4 text-sm text-red-700 dark:bg-red-950/30 dark:border-red-800 dark:text-red-400">
              Failed to load entries. Is the backend running at localhost:8000?
            </div>
          )}

          {entries && entries.length === 0 && (
            <div className="rounded-xl border border-dashed border-zinc-300 p-8 text-center dark:border-zinc-700">
              <p className="text-sm text-zinc-500">No entries yet. Write your first entry!</p>
            </div>
          )}

          {entries && entries.length > 0 && (
            <div className="space-y-3">
              {entries.map((entry) => (
                <EntryCard key={entry.id} entry={entry} onDeleted={handleDeleted} onUpdated={handleUpdated} />
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
