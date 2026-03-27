## 🏗️ Updated 5-Layer Storage Model

To accommodate the "Wait-and-See" entity logic, we’ve added a **Shadow Index** layer.

1.  **The Raw Vault (Markdown):** Source of truth.
2.  **The Relational Metadata (SQLite):** Timestamps, paths, and **The Entity Candidate Table** (Names + Path Lists).
3.  **The Semantic Index (LanceDB):** Vector embeddings for fast search.
4.  **The Entity Graph (JSON Dossiers):** Full AI-analyzed profiles for "Promoted" entities.
5.  **User Configuration:** Stores the **Focus Mode** and personalization weights.

---

## 👥 Phase 2.5: The "Shadow Index" (Lazy Entity Loading)
*Goal: Stop the AI from over-analyzing every "Barista" or "Uber Driver" mentioned in a passing chat.*

### 1. The Candidate Table
Instead of calling a heavy LLM to create a JSON profile immediately, the system uses a **Regex/Named Entity Recognition (NER)** pass to find names. It logs them in an SQLite table:

| Entity Name | Mention Count | Linked Vault Paths (JSON List) | Status |
| :--- | :--- | :--- | :--- |
| "Sarah" | 12 | `["vault/chat/2026-01-01.md", ...]` | **Promoted** |
| "Random Guy" | 1 | `["vault/chat/2026-03-27.md"]` | **Candidate** |

### 2. The Promotion Trigger
You set a threshold (e.g., $N = 3$ mentions). 
* **Action:** When a name hits the threshold, the **Dossier Agent** is triggered.
* **Process:** The agent "sweeps" all the paths listed in the candidate table, reads them in one go, and synthesizes the first version of the full JSON dossier.
* **Benefit:** You save significant API tokens by ignoring "one-off" characters in the user's life.

---

## 🕰️ Phase 5: Reminisce & Fuzzy Backfill
*Goal: Allow users to log memories without needing a calendar.*

Since users remember in "vibes" rather than "dates," we introduce **Temporal Anchors.**

* **The Input:** User says, *"I want to record a story from about a year ago. It was during the summer when I was training for the marathon."*
* **The Logic:** * The API accepts a `fuzzy_date` string. 
    * The Agent looks at the existing index for "Marathon" + "Summer 2025."
    * It suggests a date: *"I see several entries about the marathon in July 2025. Should I pin this memory to July 15th, 2025?"*
* **Storage:** We tag these with `is_fuzzy: true` so that in a **Deep Search**, the AI knows this specific entry might be chronologically misplaced.

---

## 🎯 Phase 6: The "Lens" (Onboarding & Focus Modes)
*Goal: Align the AI's "attention" with the user's primary goals.*

During onboarding, the user chooses their **Primary Lens**. This changes the **System Prompt** for the Indexer Agent (Phase 1.2).

### Focus Mode Behaviors
| Mode | Indexing Priority | Search Behavior |
| :--- | :--- | :--- |
| **💼 Career** | Decisions, Feedback, Skills, Network. | Prioritizes professional "Project" entities. |
| **❤️ Life** | Emotions, Relationships, Personal Growth. | Prioritizes "Person" dossiers and sentiment. |
| **⚖️ Auto** | Balanced extraction. | Standard weighting. |

> **PM Note:** If a user is in **Career Mode**, the "Promotion Trigger" for entities might be different. A "Manager" or "Client" might get promoted to a Dossier after only 1 mention, while a "Friend" might still require 3.

---

## 🚀 Updated Project Roadmap

### Phase 2 (Refined)
* **2.2 Shallow Search:** Hybrid vector + metadata search.
* **2.5 Shadow Index:** Implement the SQLite "Candidate" table to manage entity promotion.

### Phase 5 (New)
* **Fuzzy Ingestion:** Update the `/ingest` API to handle `relative_time` (e.g., "last week," "a year ago").
* **Temporal Reconciler:** A logic layer that tries to match fuzzy memories to existing metadata anchors.

### Phase 6 (New)
* **Onboarding Bot:** A "First Interview" flow where the bot asks 3 questions to set the user's **Focus Mode**.
* **Mode-Specific Prompts:** Build the library of System Instructions for the AI to change its "Lens."
