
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