# BoardVerse AI

**Every Lecture. Every Step. Perfectly Preserved.**

BoardVerse AI is a production-oriented visual lecture extraction SaaS platform that converts educational lecture videos (digital smart boards, interactive flat panels, blackboards, whiteboards, tablet handwriting, screen recordings, and slide-based lectures) into structured, verifiable, searchable PDF notes and editable documents.

Unlike audio-first transcript summarizers, **BoardVerse AI** treats the **teaching board as the primary source of truth**: every visible mathematical step, derivation, Hindi/English/Devanagari annotation, diagram, table, correction, and chronological state across board erasures is preserved faithfully.

---

## Key Capabilities

- **Four Independent Extraction Modes**
  - **Mode A — Board Exact (Default Flagship):** Pure visible board extraction preserving exact step-by-step solving methods, original language, symbols, diagrams, and corrections without hallucinating or summarizing.
  - **Mode B — Smart Board Notes:** Cleanly formatted headings, structured sections, and mathematical typesetting while preserving every step.
  - **Mode C — Complete Lecture:** Board-derived blocks clearly separated from spoken audio explanations (Whisper / configured ASR).
  - **Mode D — Original Board Snapshots (with Hybrid Option):** Chronological, deduplicated high-resolution board captures with source timestamps and optional side-by-side reconstructed text.
- **6-Stage Computer Vision Pipeline (`services/vision`)**: FFprobe/FFmpeg ingestion, adaptive scene/writing-delta frame extraction, multi-board ROI & homography rectification, glare/CLAHE/contrast enhancement, teacher occlusion recovery, and 9-metric frame quality scoring.
- **Temporal Board Reconstruction Engine (`services/reconstruction`)**: Stateful ledger tracking `TEXT_ADDED`, `TEXT_UPDATED`, `TEXT_ERASED`, `EQUATION_ADDED`, `DIAGRAM_ADDED`, `SLIDE_CHANGED`, `BOARD_CLEARED`, `OCCLUSION_DETECTED`, and `CORRECTION_DETECTED` events across erasures and overwrites.
- **Multilingual OCR + Math + Diagram Extraction (`services/ocr`, `services/reconstruction`)**: Provider-routed PaddleOCR/RapidOCR, Tesseract baseline, Gemini Vision API, math-to-LaTeX extraction with optional non-destructive SymPy consistency checks, and SVG/crop diagram extraction.
- **Second-Pass Verification & TipTap Notes Editor (`apps/web`)**: Split-screen source frame/video verification alongside KaTeX-rendered editable blocks, block-level timestamp navigation, and selective region re-extraction.
- **Production PDF & Multi-Format Export (`services/pdf`)**: Playwright HTML/CSS + KaTeX + Noto Sans Devanagari rendering (plus ReportLab fallback) across A4/Letter, single/two-column, math-focused, academic, compact revision, and hybrid layouts; DOCX, Markdown, plain text, and structured JSON exports.
- **Full SaaS Backend (`services/api`, `services/worker`)**: FastAPI versioned REST + SSE progress streaming, SQLAlchemy 2.0 + Alembic migrations, Celery + Redis queues (with local async worker fallback for single-host development), RBAC auth (Email/Password, Google OAuth, Phone OTP, Firebase token verification), Razorpay server-side payments & idempotent webhooks, credit ledger accounting, and Admin Console.

---

## Monorepo Layout

```text
.
├── frontend/                 # Next.js 15 TypeScript App Router UI (Deploy on Vercel)
├── backend/                  # FastAPI + Worker + CV + OCR + Reconstruction + PDF (Deploy on Render)
│   ├── services/api          # FastAPI REST/SSE API, Auth, RBAC, Billing, Entitlements
│   ├── services/worker       # Celery distributed worker queues + local job runner
│   ├── services/vision       # Video ingestion, adaptive sampling, board detection, enhancement
│   ├── services/ocr          # Provider-routed OCR, VLM vision, Whisper ASR, caching & cost tracking
│   ├── services/reconstruction # Temporal board state ledger, LaTeX/SymPy math, diagram & verification
│   ├── services/pdf          # Playwright/Chromium + KaTeX + Devanagari PDF, DOCX, MD, TXT, JSON renderer
│   ├── tests                 # Pytest backend/CV/AI benchmark suite + Playwright E2E suite
│   ├── Dockerfile            # Render-ready Docker image (FFmpeg, Tesseract, Noto fonts, Chromium)
│   ├── alembic.ini
│   └── requirements.txt
├── packages/                 # Shared reference design tokens & contract types
├── infrastructure/           # Web Dockerfile & Nginx config
├── docs/                     # Architecture, Implementation Plan, API, AI Pipeline, Security, Testing
├── render.yaml               # Render Blueprint pointing to backend/
├── docker-compose.yml
└── README.md
```

---

## Documentation

- [Architecture Overview](docs/ARCHITECTURE.md)
- [Implementation Plan & Phase Progress](docs/IMPLEMENTATION_PLAN.md)
- [API Documentation](docs/API_DOCUMENTATION.md)
- [AI & Computer Vision Pipeline](docs/AI_PIPELINE.md)
- [Security & Compliance](docs/SECURITY.md)
- [Testing & Benchmark Suite](docs/TESTING.md)
- [Deployment Guide](docs/DEPLOYMENT.md)

---

## Quick Start (Local Development)

### 1. Prerequisites
- Python 3.11+
- Node.js 20+ and npm
- FFmpeg & FFprobe available on `PATH`
- Optional for full containerized stack: Docker & Docker Compose (PostgreSQL 16 + Redis 7)

### 2. Configure Environment
```bash
cp backend/.env.example backend/.env
# Fill in GEMINI_API_KEY, YOUTUBE_API_KEY, RAZORPAY_KEY_ID/SECRET, FIREBASE_* if using live external services.
# By default, BoardVerse AI runs in local SQLite + local-worker mode when DATABASE_URL/REDIS_URL are omitted or set to local defaults.
```

### 3. Backend Setup & Run
```bash
cd backend
python -m venv ../.venv
# Windows: ..\.venv\Scripts\activate
# Linux/macOS: source ../.venv/bin/activate
pip install -r requirements.txt
uvicorn services.api.app.main:app --reload --port 8000
```

### 4. Frontend Setup & Run
```bash
cd frontend
npm install
npm run dev
```

---

## Separate Cloud Deployment (Backend on Render + Frontend on Vercel)

### 1. Deploy Backend on Render (`backend/`)
- **Option A (Render Blueprint):** Connect this GitHub repository in Render (`New -> Blueprint`). Root `render.yaml` automatically deploys `backend/` via `backend/Dockerfile` with PostgreSQL.
- **Option B (Manual Web Service):**
  - **Root Directory:** `backend`
  - **Runtime:** `Docker` (uses `backend/Dockerfile`, which installs FFmpeg, Tesseract, Noto Devanagari fonts, Chromium, and runs `alembic upgrade head && uvicorn ... --port ${PORT:-8000}`)
  - **Health Check Path:** `/health`
  - **Key Environment Variables:**
    - `APP_ENV=production`
    - `SECRET_KEY=<random-64-char-secret>`
    - `USE_LOCAL_TASK_RUNNER=true`
    - `PUBLIC_BASE_URL=https://<your-app>.vercel.app`
    - `CORS_ORIGINS=https://<your-app>.vercel.app`
    - `CORS_ORIGIN_REGEX=https://.*\.vercel\.app`
    - `DATABASE_URL=<Render PostgreSQL connection string>` (optional; falls back to SQLite if omitted)

### 2. Deploy Frontend on Vercel (`frontend/`)
- Import this GitHub repository in Vercel:
  - **Framework Preset:** `Next.js`
  - **Root Directory:** `frontend`
  - **Environment Variable:**
    - `NEXT_PUBLIC_API_BASE_URL=https://<your-render-backend>.onrender.com`
- Deploy. Setting `NEXT_PUBLIC_API_BASE_URL` routes API requests, large video uploads, SSE job progress streams, and PDF downloads directly to Render (avoiding Vercel serverless payload/timeout limits).

### 5. Docker Compose (Full Stack with PostgreSQL, Redis, Celery Worker, API, Web)
```bash
docker compose up --build
```
