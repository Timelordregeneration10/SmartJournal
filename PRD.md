# 📑 PRD: Phase 4.0 — GraphRAG Integration (The Knowledge Web)

## 1. Executive Summary
The goal of **GraphRAG** is to enable "Global Reasoning" across the user's history. While Vector RAG (LanceDB) finds *relevant snippets*, GraphRAG finds *relevant connections*. By extracting entities and their relationships (Triplets) and storing them in **Kùzu**, Chronos can answer high-level questions about social circles, career arcs, and life themes that span years.

---

## 2. Why Kùzu?
* **Local-First:** Like SQLite and LanceDB, Kùzu is an embedded database (no server needed).
* **Performance:** Built for high-speed graph analytics and complex joins.
* **Cypher Support:** Uses the industry-standard query language for graphs.
* **Scalability:** Handles millions of nodes/edges on a laptop—perfect for a lifetime of journaling.

---

## 3. Data Schema (The Graph Model)

We will implement a **Heterogeneous Graph** to represent the "World of the User."

### 3.1 Node Types
* **`Person`**: (slug, name, sentiment_avg, focus_score)
* **`Event`**: (id, title, date, importance)
* **`Location`**: (name, type: "city"|"country"|"venue")
* **`Concept`**: (name, type: "project"|"topic"|"hobby")
* **`Entry`**: (id, date, vault_path) — *The bridge to the Raw Vault.*

### 3.2 Edge Types (Relationships)
* `(Person)-[:MET_AT]->(Event/Location)`
* `(Person)-[:WORKS_ON]->(Concept)`
* `(Event)-[:HAPPENED_IN]->(Location)`
* `(Person)-[:DESCRIBED_AS]->(Trait)` — *Feeds the Character Synthesis.*
* `(Concept)-[:EVOLVED_FROM]->(Concept)` — *Tracks project pivots.*

---

## 4. The Extraction Pipeline

### 4.1 Triplet Extraction (The "Brain")
The **Indexer Agent** (Phase 1.2) is updated to return a `triplets` array alongside the summary and entities.
* **Instruction:** "Extract relationships in the format `(Subject) - [Relationship] -> (Object)`. Focus on how people are connected to events, places, and each other."

### 4.2 Deduplication & Entity Resolution
Before inserting into Kùzu, the **Shadow Index** logic is applied:
* If "Iris" and "Iris Wang" appear, the system checks the `entity_candidates` table to ensure they map to the same node in Kùzu.

---

## 5. Graph-Augmented Retrieval Logic

When a user asks: *"How did my move to the US change my friendship with Yuki?"*

1.  **Traversal:** The system finds the `Location(US)` node and the `Person(Yuki)` node.
2.  **Pathfinding:** It looks for paths connecting these two nodes through `Event` or `Concept` nodes.
3.  **Community Detection:** It identifies the "US Chapter" cluster and the "Yuki Relationship" cluster.
4.  **Synthesis:** It compares the "Before" state (pre-US edges) and "After" state (post-US edges) to describe the change.



---

## 6. Functional Requirements

### 4.1 Relationship Navigation (The "Memory Walk")
* **Requirement:** In the UI (Phase 4), users must be able to click a person and see a "Social Map"—who else they are connected to and through which events.

### 4.2 Global Reasoning
* **Requirement:** Support queries like "Who are my most influential mentors in the last 2 years?"
* **Logic:** Use PageRank or Centrality algorithms in Kùzu to find nodes with the most significant "Impact" edges in the career focus.

---

## 7. Technical Integration (The "Hook")

```python
# Kuzu ingestion logic to be added to ingestion/pipeline.py
import kuzu

db = kuzu.Database("data/kuzu")
conn = kuzu.Connection(db)

def ingest_to_graph(triplets):
    for sub, rel, obj in triplets:
        conn.execute(f"MERGE (a:Entity {{name: '{sub}'}}) "
                     f"MERGE (b:Entity {{name: '{obj}'}}) "
                     f"MERGE (a)-[r:{rel}]->(b)")
```

---

## 8. Success Metrics
* **Connectivity:** % of entries successfully linked to at least 2 other nodes.
* **Search Depth:** Ability to answer "3-hop" questions (e.g., "Find the person I met through John at the London conference").
* **Insight Quality:** User rating on the "Relational Coach" advice (Phase 3.5).

---

## 9. Next Steps
1.  **Schema Definition:** Create the `kuzu_schema.cypher` file to initialize tables.
2.  **Prompt Update:** Update GPT-4o-mini system instructions to include Triplet Extraction.
3.  **Backfill:** Run a "Graph Rebuild" on existing entries to populate the initial network.


## 🎯 Phase 6: The Personalization Lens (The Last "Mind" Feature)
Since the architecture is already in place, Phase 6 is mostly about **Instruction Tuning** and **Prompt Engineering.**

### 6.1 Mode-Based System Prompts
You need to create a `prompts/modes/` directory with specific system instructions for:
* **Career:** Focuses on "impact," "blockers," "skills acquired," and "professional network."
* **Life:** Focuses on "vibe," "relationship quality," "health/habits," and "inner monologue."
* **Auto (Default):** The current balanced mode.

### 6.2 The Onboarding "Interview"
Instead of a settings menu, implement a **One-Time Onboarding Flow** via the Telegram Bot:
1. When a user starts the bot for the first time, it triggers a `SpecialSession`.
2. It asks: *"What are we tracking? Career growth, personal life, or a mix?"*
3. It asks: *"Tell me a bit about your current situation."* (This becomes the "Foundational Context" for all future indexing).

---

## 🏁 Beyond Phase 6: The "Final Polish" Roadmap

Once Phase 6 is done, the "Brain" is finished. Now we need to focus on the **Body** and the **Safety.**

### Phase 7: The "Memory Map" (Visualization UI)
Currently, you have a great API, but a user can't "see" their progress.
* **The Dashboard:** A simple local **Streamlit** or **Next.js** app that hits your `GET /entries` and `GET /entities` endpoints.
* **The Relationship Graph:** A visual map of your Entities. Nodes are people/projects; the lines between them show how often they appear together in the same journal entries.
* **The Timeline:** A visual "Calendar" view showing your sentiment scores over time.

### Phase 8: Proactive Intelligence (The "Push" Factor)
Right now, the system is **Reactive** (it waits for the user to search). Let's make it **Proactive.**
* **The Morning Brief:** "Hey! You have a meeting with Sarah today. Last time you spoke (Feb 12), she mentioned she was stressed about the budget. Good luck!"
* **The Weekly Reflection:** A summary sent every Sunday night synthesizing your week through your chosen **Focus Mode**.
* **The "Wait, What?" Trigger:** If the system detects a major contradiction (e.g., "I love my job" on Monday and "I want to quit" on Friday), it flags it for your review.

### Phase 9: The "Local-First" Hardening
To truly live up to the "local-first" promise and avoid high OpenAI bills for heavy users:
* **Ollama/Local LLM Fallback:** Allow users to toggle `USE_LOCAL_LLM=true` in `.env`.
* **Private Cloud Sync:** A way to sync the `data/` folder across devices via E2EE (End-to-End Encryption) like Syncthing or iCloud, ensuring you don't lose your life's history if your laptop dies.

---

## 🚦 Summary of Remaining Work

| Phase | Feature | Complexity | Value |
| :--- | :--- | :--- | :--- |
| **Phase 6** | Onboarding & Focus Modes | Low | **High** (Personalization) |
| **Phase 7** | Visualization UI (Dashboard) | Medium | **High** (Engagement) |
| **Phase 8** | Proactive Notifications | Medium | Medium (Utility) |
| **Phase 9** | Local LLM Support & E2EE | High | **Critical** (Privacy) |

---

## 💡 A Small Technical Recommendation
Since you already have the `Deep Search Cache`, you might want to add a **"Continuous Summarization"** task to the `scheduler.py`. 

Instead of generating quarterly reports *only* when the user asks, have the scheduler generate "Month-at-a-glance" summaries in the background. This will make your `POST /deep-search` feel instant because the Worker Agents will be reading pre-digested months instead of raw logs.