# ML Download Organizer 🚀
> **Tired of manually saving & organizing files?**  
> An autonomous background daemon that silently reads, understands, and auto-routes your downloaded documents to the exact right folders in milliseconds using neural sentence embeddings (`all-MiniLM-L6-v2`) and FAISS vector search.

---

## 🏛️ System Architecture

```mermaid
flowchart TD
    subgraph Ingestion["1. Ingestion & File Watcher"]
        A[Browser / Download Folder] -->|New Download Event| B[Watchdog Listener]
        B -->|Filter .crdownload, .tmp, .part| C{File Stable & Unlocked?}
        C -->|Polling retry loop| D[Thread-Safe Task Queue]
    end

    subgraph FeatureExtraction["2. Semantic Extraction & Embedding"]
        D --> E[Text Feature Extractor]
        E -->|Filename Normalization & Acronym Expansion| F[Query Synthesizer]
        E -->|First-page Text Extraction via pypdf| F
        F --> G[Sentence-Transformers: all-MiniLM-L6-v2]
        G -->|384-dimensional dense vector| H[Query Vector q]
    end

    subgraph VectorSearch["3. FAISS Vector Search & Hierarchy Routing"]
        H --> I[FAISS IndexFlatIP Cosine Matcher]
        J[(Folder Centroids Index: 600+ Dirs)] --> I
        I --> K[Top-1 Match & Cosine Score]
        K --> L{Hierarchy Descent & Keyword Boost}
    end

    subgraph Execution["4. Safe Execution Engine & Fallbacks"]
        L --> M{Score >= Threshold?}
        M -->|Yes: e.g. >= 0.50| N[Safe Mover: shutil.move]
        N -->|Handle collision via timestamp| O[Target Destination Folder]
        M -->|No: Low Confidence| P[Leave in Downloads / Flag Review]
        N --> Q[(SQLite Audit Database: organizer.db)]
        P --> Q
    end

    subgraph Feedback["5. Continuous Learning & Control Center"]
        Q --> R[Windows Native WinRT Action Toasts]
        Q --> S[Web Dashboard & Control Center]
        R -->|Click 'Undo' or 'Wrong folder'| T[Active Learning Centroid Update]
        S -->|Accept guess or pick folder| T
        U[Real-time Roots Watcher] -->|New folder or file moved| T
        T -->|Nudge centroid vector| J
    end

    style Ingestion fill:#f0f9ff,stroke:#0284c7,stroke-width:2px
    style FeatureExtraction fill:#f5f3ff,stroke:#7c3aed,stroke-width:2px
    style VectorSearch fill:#fdf4ff,stroke:#c026d3,stroke-width:2px
    style Execution fill:#f0fdf4,stroke:#16a34a,stroke-width:2px
    style Feedback fill:#fffbeb,stroke:#d97706,stroke-width:2px
```

---

## ⚡ Performance Benchmarks & SLA Metrics

Measured on **50 sample downloads** (named like papers, notes, code, statements and edge cases; written as text files) routed against **419 indexed folders**, on CPU:

| Metric | Target | Measured | Status |
|---|---|---|---|
| **End-to-End Routing Latency** | $< 500\text{ ms}$ | **$33.34\text{ ms}$** (Mean) / **$33.75\text{ ms}$** (Median) | **PASS** |
| **P95 Latency** | $< 500\text{ ms}$ | **$51.52\text{ ms}$** | **PASS** |
| **Max Worst-Case Latency** | $< 500\text{ ms}$ | **$62.91\text{ ms}$** | **PASS** |
| **Neural Embedding Time** | $< 100\text{ ms}$ | **$24.99\text{ ms}$** | **PASS** |
| **FAISS Search + Hierarchical Descent (419 folders)** | $< 50\text{ ms}$ | **$0.69\text{ ms}$** | **PASS** |
| **Text Extraction Time** | $< 50\text{ ms}$ | **$7.65\text{ ms}$** | **PASS** |
| **External API Dependencies** | $0$ | **$0$** (100% Local CPU Execution) | **PASS** |

Each stage is timed once and the total is their sum. At the 0.50 threshold, 9 of the 50 samples (18%) would be filed automatically; the rest would wait for review.

> **What this does not measure:** routing *accuracy*. The samples have no expected folder, because the right folder depends on each user's own tree. PDF parsing isn't timed either, since the samples are plain text. Accuracy in real use is shown on the dashboard's Insights tab: how often a file stays where it was moved, versus being undone or corrected.

> Run the benchmark suite locally anytime with:
> ```bash
> python scripts/benchmark_routing.py
> ```

---

## 🎨 Interactive Dashboard & Control Center

A sleek, local web interface and live management dashboard:
- **Live Activity Feed:** Real-time log of routed files, confidence scores, and statuses.
- **Single-Click Actions:** Undo file movements or correct target folders on the fly with active learning centroid nudging.
- **Fallback Review Queue:** Easily approve or re-route files flagged with low confidence.
- **Analytics & Index Explorer:** Cosine similarity histogram, top destination distributions, and searchable indexed folder explorer.
- **Live Configuration:** Dynamically tweak confidence thresholds, dry-run mode, and notification toggles without daemon restarts.

### Launching the Dashboard
```bash
python launch_ui.py
```
This runs a local server and opens **[http://localhost:8080/dashboard.html](http://localhost:8080/dashboard.html)** in your browser. (The interactive project guide is also available at **[http://localhost:8080/index.html](http://localhost:8080/index.html)**).

---

## ⚡ Quickstart

### 1. Install Dependencies
```powershell
python -m venv venv
.\venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure Your Folders (`config.json`)
`config.json` is personal and gitignored. Create it from the template:
```powershell
copy config.example.json config.json
```
The template starts with `"dry_run": true` (log predictions without moving anything); set it to `false` once you're satisfied with predictions.

Edit `config.json` to define:
- `downloads_dir`: The folder your browser downloads files into (e.g., `A:/GATE27` or `~/Downloads`).
- `roots`: Folders you want indexed as target destinations (e.g., `~/Documents`, `A:/ML Projects`).
- `aliases`: Acronym mappings (e.g. `"flat": "formal languages and automata theory"`, `"pyq": "previous year question paper"`).
- `confidence_threshold`: Minimum similarity score (default `0.50`) required to automatically move files.

### 3. Build Vector Index
Scan your configured destination folders and build the initial FAISS index:
```bash
python app/indexer.py
```

### 4. Run Watcher Daemon
Start watching for incoming downloads:
```bash
python app/run.py
```
To run silently in the background (headless mode):
```bash
pythonw app/run.py
```

### 5. Start Automatically at Login (Windows, optional)
Registers a Task Scheduler task that runs the daemon with `pythonw` (no console window) 30 seconds after you log in. It expects the venv at `venv\`.
```powershell
powershell -ExecutionPolicy Bypass -File scripts\install_autostart.ps1
```
Remove it with:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\uninstall_autostart.ps1
```
Logs go to `data/organizer.log`.

---

## ⚙️ Configuration Reference

All keys live in `config.json` (see `config.example.json` for defaults).

| Key | Default | Purpose |
|---|---|---|
| `roots` | `~/Documents`, `~/Desktop` | Folder trees indexed as possible destinations |
| `downloads_dir` | `~/Downloads` | Folder the watcher monitors |
| `ignore_dirs` | system & dev folders | Directory names skipped while indexing |
| `max_files_per_folder` | `20` | Filenames sampled per folder when building its centroid |
| `name_weight` | `0.3` | Weight of the folder's own name vs. its sampled contents |
| `context_depth` | `2` | Reserved; not read by the current code |
| `model_name` | `all-MiniLM-L6-v2` | Sentence-transformers embedding model |
| `aliases` | `{}` | Acronym expansions applied to filenames and folder names |
| `temp_extensions` | `.crdownload`, `.part`, … | In-progress download extensions to ignore |
| `poll_interval` / `stable_checks` / `max_wait_seconds` | `0.25` / `2` / `600` | How the watcher waits for a file to finish writing |
| `pdf_chars` | `1500` | Characters of PDF text used for routing |
| `filename_weight` | `0.7` | Weight of the filename vs. extracted file text in the query |
| `confidence_threshold` | `0.50` | Minimum score to move a file automatically |
| `descend_margin` / `tie_margin` | `0.05` / `0.02` | Controls how far routing descends into subfolders |
| `keyword_boosts` | see example | Score bonuses when query and folder terms match |
| `reindex_hours` | `24` | Periodic full re-index interval |
| `dry_run` | `true` | Log predictions without moving files |
| `notifications` | `true` | Show Windows toast notifications |

---

## 🛠️ CLI Operations & Active Learning

Every action is logged to SQLite at `data/organizer.db`.

| Command | Action |
|---|---|
| `python app/mover.py list` | Display the 10 most recent automated movements and confidence scores |
| `python app/mover.py undo` | Instantly restore the last moved file back to Downloads |
| `python app/mover.py correct <id> <folder>` | Move a file to the correct folder and nudge cluster centroids so the model learns from its mistake |
| `python app/mover.py <file>` | Route and move a single file by hand (respects `dry_run`) |
| `python app/router.py <file>` | Print the predicted folder and score without moving anything |
| `python app/indexer.py` | Full manual rebuild of directory vector centroids |
| `python scripts/benchmark_routing.py` | Run the 50-document routing accuracy and latency benchmark suite |

---

## 🧪 Experimental Notebooks

Located in `notebooks/`:
- **`01_indexing_evaluation.ipynb`**: Mathematical formulation of folder centroids, comparative evaluation of folder naming vs. content sampling strategies, and category separation heatmaps.
- **`02_routing_benchmarks.ipynb`**: Sub-component latency profiling, similarity distribution histograms, and threshold tuning curves.

---

## ✅ Tests

The tests are plain scripts. Each copies the app into a temporary sandbox with its own config, so your real index, database and files are never touched.
```powershell
venv\Scripts\python.exe tests\test_fixes.py
venv\Scripts\python.exe tests\test_phase5.py
```

---

## 📁 Project Structure

```
app/
  run.py         Daemon entry point (watcher + background re-indexing)
  watcher.py     Watchdog listener and file-stability checks
  indexer.py     Builds folder centroids and the FAISS index
  router.py      Embeds a file and picks the destination folder
  mover.py       Safe moves, undo, corrections and centroid updates
  database.py    SQLite audit log (data/organizer.db)
  notifier.py    Windows toast notifications
  actions.py     Handles toast button clicks (mldo: links)
  api.py         Functions behind the dashboard's HTTP API
  config.py      Loads config.json
ui/              Dashboard and project guide (static HTML/JS/CSS)
launch_ui.py     Local server for the dashboard
scripts/         Benchmark and autostart scripts
notebooks/       Evaluation and benchmark notebooks
tests/           Sandboxed test scripts
data/            Index, manifest, database and logs (generated, mostly gitignored)
```

---

## 🔒 Privacy & Local Execution Guarantee
- **Zero Cloud API Calls:** All embeddings are computed locally using Hugging Face `sentence-transformers` on CPU.
- **Zero Data Ingestion by Third Parties:** File contents, folder trees, and personal filenames never leave your physical machine.
