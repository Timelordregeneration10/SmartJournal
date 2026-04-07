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

  // All entities across both statuses — needed to populate merge target dropdown.
  // Load lazily: only fetch when needed (passed down as a thunk).
  const { data: allEntities } = useSWR<EntityCandidate[]>(
    "/api/entities/candidates",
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
                  <th className="text-left px-4 py-2.5 text-xs font-medium text-zinc-500">Category</th>
                  {tab === "candidate" && (
                    <th className="text-left px-4 py-2.5 text-xs font-medium text-zinc-500">Mentions</th>
                  )}
                  <th className="text-left px-4 py-2.5 text-xs font-medium text-zinc-500">First seen</th>
                  <th className="text-left px-4 py-2.5 text-xs font-medium text-zinc-500">Last seen</th>
                  <th className="px-4 py-2.5" />
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-100 dark:divide-zinc-800">
                {data.map((entity) => (
                  <EntityRow
                    key={`${entity.name}-${entity.category}`}
                    entity={entity}
                    showMentions={tab === "candidate"}
                    allEntities={allEntities ?? []}
                    onMutate={() => mutate()}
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
  allEntities,
  onMutate,
}: {
  entity: EntityCandidate;
  showMentions: boolean;
  allEntities: EntityCandidate[];
  onMutate: () => void;
}) {
  const [promoting, setPromoting] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  // Category edit state
  const [editingCategory, setEditingCategory] = useState(false);
  const [newCategory, setNewCategory] = useState(entity.category);
  const [savingCategory, setSavingCategory] = useState(false);

  // Merge state
  const [merging, setMerging] = useState(false);
  const [mergeTarget, setMergeTarget] = useState("");
  const [mergePending, setMergePending] = useState(false);

  // Other entities in the same category that aren't this one
  const mergeOptions = allEntities.filter(
    (e) => e.category === entity.category && e.name !== entity.name
  );

  async function handleCategoryUpdate() {
    if (newCategory === entity.category) { setEditingCategory(false); return; }
    setSavingCategory(true);
    try {
      await api.updateEntityCategory(entity.name, entity.category, newCategory);
      setToast("Category updated");
      setTimeout(() => setToast(null), 3000);
      setEditingCategory(false);
      onMutate();
    } catch {
      setToast("Failed");
      setTimeout(() => setToast(null), 3000);
    } finally {
      setSavingCategory(false);
    }
  }

  async function handlePromote() {
    setPromoting(true);
    try {
      const result = await api.promoteEntity(entity.name, entity.category);
      setToast(result.status === "already_promoted" ? "Already promoted" : "Promoted!");
      setTimeout(() => setToast(null), 3000);
      onMutate();
    } catch {
      setToast("Failed");
      setTimeout(() => setToast(null), 3000);
    } finally {
      setPromoting(false);
    }
  }

  async function handleMerge() {
    if (!mergeTarget) return;
    const target = allEntities.find((e) => e.name === mergeTarget);
    if (!target) return;
    setMergePending(true);
    try {
      const result = await api.mergeEntities(
        entity.name, entity.category,
        target.name, target.category,
      );
      setToast(`Merged into ${result.into}`);
      setTimeout(() => setToast(null), 3000);
      setMerging(false);
      onMutate();
    } catch {
      setToast("Merge failed");
      setTimeout(() => setToast(null), 3000);
    } finally {
      setMergePending(false);
    }
  }

  return (
    <tr className="hover:bg-zinc-50 dark:hover:bg-zinc-800/50 transition-colors">
      <td className="px-4 py-3 font-medium text-zinc-800 dark:text-zinc-200">{entity.name}</td>
      <td className="px-4 py-3">
        {editingCategory ? (
          <div className="flex items-center gap-1">
            <select
              value={newCategory}
              onChange={(e) => setNewCategory(e.target.value)}
              className="rounded border border-zinc-200 bg-white px-1.5 py-0.5 text-xs text-zinc-800 focus:border-indigo-400 focus:outline-none dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100"
            >
              {["Person", "Place", "Project", "Topic"].map((c) => (
                <option key={c} value={c}>{c}</option>
              ))}
            </select>
            <button
              type="button"
              onClick={handleCategoryUpdate}
              disabled={savingCategory}
              className="text-xs text-indigo-600 hover:text-indigo-800 dark:text-indigo-400 disabled:opacity-50"
            >
              {savingCategory ? "…" : "Save"}
            </button>
            <button
              type="button"
              onClick={() => { setEditingCategory(false); setNewCategory(entity.category); }}
              className="text-xs text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200"
            >
              ✕
            </button>
          </div>
        ) : (
          <button
            type="button"
            onClick={() => setEditingCategory(true)}
            title="Click to edit category"
            className="text-xs bg-zinc-100 text-zinc-600 dark:bg-zinc-700 dark:text-zinc-300 rounded-full px-2 py-0.5 hover:bg-zinc-200 dark:hover:bg-zinc-600 transition-colors"
          >
            {entity.category}
          </button>
        )}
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
      <td className="px-4 py-3">
        {toast ? (
          <span className="text-xs text-emerald-600 dark:text-emerald-400">{toast}</span>
        ) : merging ? (
          /* Merge picker */
          <div className="flex items-center gap-2">
            <select
              value={mergeTarget}
              onChange={(e) => setMergeTarget(e.target.value)}
              className="rounded-lg border border-zinc-200 bg-white px-2 py-1 text-xs text-zinc-800 focus:border-indigo-400 focus:outline-none dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-100 max-w-40"
            >
              <option value="">Merge into…</option>
              {mergeOptions.map((o) => (
                <option key={o.name} value={o.name}>
                  {o.name} ({o.mention_count})
                </option>
              ))}
            </select>
            <button
              type="button"
              onClick={handleMerge}
              disabled={!mergeTarget || mergePending}
              className="text-xs rounded-lg border border-indigo-200 bg-indigo-50 px-2 py-1 text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 transition-colors dark:border-indigo-800 dark:bg-indigo-900/30 dark:text-indigo-300"
            >
              {mergePending ? "…" : "Confirm"}
            </button>
            <button
              type="button"
              onClick={() => { setMerging(false); setMergeTarget(""); }}
              className="text-xs text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-200"
            >
              Cancel
            </button>
          </div>
        ) : (
          /* Default actions */
          <div className="flex items-center gap-2 justify-end">
            <button
              type="button"
              onClick={() => setMerging(true)}
              disabled={mergeOptions.length === 0}
              title={mergeOptions.length === 0 ? "No other entities to merge into" : "Merge into another entity"}
              className="text-xs text-zinc-400 hover:text-zinc-600 dark:hover:text-zinc-300 disabled:opacity-30 disabled:cursor-not-allowed transition-colors"
            >
              Merge
            </button>
            {entity.status === "candidate" ? (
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
          </div>
        )}
      </td>
    </tr>
  );
}
