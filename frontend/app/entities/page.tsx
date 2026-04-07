"use client";

import { useState } from "react";
import useSWR from "swr";
import { api, fetcher } from "@/lib/api";
import type { EntityCandidate } from "@/lib/types";

type Tab = "candidate" | "promoted";

function formatDate(ts: string) {
  return new Date(ts).toLocaleDateString("en-US", {
    month: "short",
    day: "numeric",
    year: "numeric",
  });
}

export default function EntitiesPage() {
  const [tab, setTab] = useState<Tab>("candidate");

  const { data, error, isLoading, mutate } = useSWR<EntityCandidate[]>(
    `/api/entities/candidates?status=${tab}`,
    fetcher
  );

  return (
    <div className="flex h-full flex-col">
      <header className="border-b border-zinc-200 bg-white px-6 py-4 dark:border-zinc-800 dark:bg-zinc-950">
        <h1 className="text-lg font-semibold text-zinc-900 dark:text-zinc-100">Entities</h1>
      </header>

      <div className="flex-1 overflow-y-auto p-6">
        {/* Tabs */}
        <div className="flex gap-1 rounded-xl bg-zinc-100 p-1 mb-6 w-fit dark:bg-zinc-800">
          {(["candidate", "promoted"] as Tab[]).map((t) => (
            <button
              key={t}
              type="button"
              onClick={() => setTab(t)}
              className={`rounded-lg px-4 py-1.5 text-sm font-medium capitalize transition-colors ${
                tab === t
                  ? "bg-white text-zinc-900 shadow-sm dark:bg-zinc-700 dark:text-zinc-100"
                  : "text-zinc-500 hover:text-zinc-700 dark:text-zinc-400 dark:hover:text-zinc-200"
              }`}
            >
              {t === "candidate" ? "Candidates" : "Promoted"}
            </button>
          ))}
        </div>

        {isLoading && (
          <div className="space-y-2">
            {Array.from({ length: 5 }).map((_, i) => (
              <div key={i} className="h-12 rounded-lg bg-zinc-100 animate-pulse dark:bg-zinc-800" />
            ))}
          </div>
        )}

        {error && (
          <div className="rounded-xl bg-red-50 border border-red-200 p-4 text-sm text-red-700 dark:bg-red-950/30 dark:border-red-800 dark:text-red-400">
            Failed to load entities. Is the backend running?
          </div>
        )}

        {data && data.length === 0 && (
          <div className="rounded-xl border border-dashed border-zinc-300 p-8 text-center dark:border-zinc-700">
            <p className="text-sm text-zinc-500">
              {tab === "candidate"
                ? "No candidates yet. Ingest some entries to start detecting entities."
                : "No promoted entities yet. Promote candidates above the threshold."}
            </p>
          </div>
        )}

        {data && data.length > 0 && (
          <div className="rounded-xl border border-zinc-200 bg-white overflow-hidden dark:border-zinc-700 dark:bg-zinc-900">
            <table className="w-full text-sm">
              <thead className="bg-zinc-50 dark:bg-zinc-800/50">
                <tr>
                  <th className="text-left px-4 py-2.5 text-xs font-medium text-zinc-500">Name</th>
                  <th className="text-left px-4 py-2.5 text-xs font-medium text-zinc-500">
                    Category
                  </th>
                  {tab === "candidate" && (
                    <th className="text-left px-4 py-2.5 text-xs font-medium text-zinc-500">
                      Mentions
                    </th>
                  )}
                  <th className="text-left px-4 py-2.5 text-xs font-medium text-zinc-500">
                    First seen
                  </th>
                  <th className="text-left px-4 py-2.5 text-xs font-medium text-zinc-500">
                    Last seen
                  </th>
                  <th className="px-4 py-2.5" />
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100 dark:divide-zinc-800">
                {data.map((entity) => (
                  <EntityRow
                    key={`${entity.name}-${entity.category}`}
                    entity={entity}
                    showMentions={tab === "candidate"}
                    onPromoted={() => mutate()}
                  />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

function EntityRow({
  entity,
  showMentions,
  onPromoted,
}: {
  entity: EntityCandidate;
  showMentions: boolean;
  onPromoted: () => void;
}) {
  const [promoting, setPromoting] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  async function handlePromote() {
    setPromoting(true);
    try {
      const result = await api.promoteEntity(entity.name, entity.category);
      setToast(result.status === "already_promoted" ? "Already promoted" : "Promoted!");
      setTimeout(() => setToast(null), 3000);
      onPromoted();
    } catch {
      setToast("Failed");
      setTimeout(() => setToast(null), 3000);
    } finally {
      setPromoting(false);
    }
  }

  return (
    <tr className="hover:bg-zinc-50 dark:hover:bg-zinc-800/50 transition-colors">
      <td className="px-4 py-3 font-medium text-zinc-800 dark:text-zinc-200">{entity.name}</td>
      <td className="px-4 py-3">
        <span className="text-xs bg-zinc-100 text-zinc-600 dark:bg-zinc-700 dark:text-zinc-300 rounded-full px-2 py-0.5">
          {entity.category}
        </span>
      </td>
      {showMentions && (
        <td className="px-4 py-3">
          <span className="text-sm tabular-nums font-medium text-indigo-600 dark:text-indigo-400">
            {entity.mention_count}
          </span>
        </td>
      )}
      <td className="px-4 py-3 text-xs text-zinc-400">{formatDate(entity.first_seen)}</td>
      <td className="px-4 py-3 text-xs text-zinc-400">{formatDate(entity.last_seen)}</td>
      <td className="px-4 py-3 text-right">
        {toast ? (
          <span className="text-xs text-emerald-600 dark:text-emerald-400">{toast}</span>
        ) : entity.status === "candidate" ? (
          <button
            type="button"
            onClick={handlePromote}
            disabled={promoting}
            className="text-xs rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1 text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 transition-colors dark:border-indigo-800 dark:bg-indigo-900/30 dark:text-indigo-300 dark:hover:bg-indigo-900/50"
          >
            {promoting ? "…" : "Promote"}
          </button>
        ) : (
          <a
            href={`/graph?person=${entity.name.toLowerCase().replace(/ /g, "_")}`}
            className="text-xs text-indigo-600 hover:underline dark:text-indigo-400"
          >
            View graph →
          </a>
        )}
      </td>
    </tr>
  );
}
