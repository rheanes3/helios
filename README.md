# Helios

Helios is a **local-first AI assistant platform** designed to run entirely on your machine.

Helios explores a different model of AI systems:
- local-first instead of cloud-dependent
- modular instead of monolithic
- orchestrated systems instead of single black-box models

It combines:
- a GTK desktop client
- a FastAPI system agent
- a retrieval indexer

into a modular, extensible architecture.

The default assistant identity is **Aster**, which runs within the Helios system.

---

## 🚀 Quick Start

> Assumes a model (e.g. llama3) has already been pulled via Ollama

```bash
git clone <your-repo-url>
cd helios

python -m venv venv
source venv/bin/activate
pip install -r requirements.txt

ollama serve
make run-agent
make run-ui
```

---

## 🧱 Architecture Overview

Client → Agent → Indexer

### Components

**Client (GTK)**
- UI rendering
- user input
- streaming responses

**System Agent (FastAPI)**
- session management
- prompt construction
- routing (chat, RAG, commands)
- model interaction (Ollama)
- streaming orchestration

**Indexer (Retrieval Subsystem)**
- document ingestion
- chunking and embeddings
- semantic retrieval
- metadata and citation return

> The agent orchestrates everything.  
> The client displays.  
> The indexer retrieves.

---

## 🧠 Current Architecture (Code Path)

The active server path is:

- `app.py` → `aster.app_factory.create_app()`
- `aster/app_factory.py`
- `aster/runtime_service.py`
- `aster/intent_router.py`
- `aster/prompt_builder.py`
- `aster/chat_stream_runtime.py`

---

## ⚙️ Runtime Capabilities

Helios v1 supports:

- session-based chat
- human and AI participants
- deterministic slash commands
- retrieval through the indexer API
- model generation via Ollama
- config-driven prompts via `config_manager.py`

---

## 🌐 HTTP Endpoints

- `POST /assistant/connect`
- `POST /chat_stream`
- `POST /state/flush`
- `POST /admin/reload-config`
- `GET /health`

---

## 💬 Supported Commands

- `/help`
- `/whoami`
- `/session`
- `/participants`
- `/join <session_id>`
- `/leave`
- `/role accept <role>`
- `/role transfer <role> <participant_id>`
- `/kick <participant_id>`
- `/files`
- `/policy`

---

## 🧪 Development

Run the test suite:

```bash
pytest
```

Run services:

```bash
make run-indexer
make run-agent
make run-ui
```

---

## 📚 Retrieval (RAG)

If the indexer is running:

- the agent retrieves relevant document context
- context is injected into prompts

If the indexer is not running:

- chat continues normally
- no system failure occurs

By default, the indexer runs locally and indexes configured directories.
See docs/CONFIGURATION.md to define indexed paths.

---

## ⚠️ Current Limitations (v1)

- single-user + single AI interaction model
- limited tool ecosystem
- no background indexing
- no incremental indexing
- no long-term memory system
- no multi-agent coordination

---

## 🧠 Design Philosophy

Helios v1 is built around:

- local-first AI
- clear separation of concerns
- deterministic behavior
- extensible architecture without premature complexity

---

## 🗂 Project Structure (Simplified)

```
/aster            # system agent
/docs             # documentation
/tests            # test suite
/indexer.py       # retrieval service
/main.py          # GTK client
```

---

## 📖 Documentation

See `/docs` for:

- architecture details
- install guide
- troubleshooting
- testing and validation
- v1 design reviews

---

## 📌 Status

Helios v1.0.0 is:

> Feature-complete and ready for initial public release

---

## 🚀 Roadmap (High-Level)

### v2
- role system (user / moderator / host)
- multi-agent sessions
- improved retrieval

### v3
- distributed orchestration
- agent specialization
- advanced memory systems

---

## 🤝 Contributing

Before contributing:

- review architecture docs
- run tests
- maintain separation between client, agent, and indexer

---

## 📜 License

MIT License (recommended)
