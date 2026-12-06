# BoardVerse AI — System Architecture

## 1. Architectural Philosophy

BoardVerse AI is designed around **Visual Source Fidelity**. Unlike standard video-to-notes tools that feed Whisper transcripts into an LLM (causing hallucinated solutions, dropped equations, and missing intermediate steps), BoardVerse AI treats the video stream as an evolving visual document:

1. **Local Computer Vision Before Cloud AI**: Adaptive frame sampling, board localization, homography rectification, occlusion segmentation, glare/contrast enhancement, and perceptual/SSIM frame deduplication run locally via FFmpeg + OpenCV before any OCR or VLM call is made.
2. **Region-Scoped Recognition**: Only changed or newly stabilized board regions are routed to OCR (`PaddleOCR`/`RapidOCR`/`Tesseract`) and, when complex math, handwriting, or diagrams are detected, to multimodal vision models.
3. **Stateful Temporal Board Reconstruction**: A deterministic chronological ledger models writing evolution (`TEXT_ADDED`, `EQUATION_ADDED`, `CORRECTION_DETECTED`, `BOARD_CLEARED`, `SLIDE_CHANGED`, etc.) so earlier steps remain intact after board erasures.
4. **Non-Destructive Verification**: Second-pass cross-frame checking + optional SymPy algebra verification surfaces warnings alongside original teacher equations without silently altering them.
5. **Strict Server-Side Security & Entitlements**: All SSRF checks, file validation, signed download URLs, credit ledger deductions, Razorpay webhook signature verification, and PDF page preview slicing happen strictly on the backend.

---

## 2. Monorepo Component Boundaries

| Component | Path | Responsibilities |
| :--- | :--- | :--- |
| **Web Frontend** | `apps/web` | Next.js App Router, Landing Page, 3-Panel Studio Workspace, Live SSE Processing Tracker, TipTap + KaTeX Split-Screen Verification Editor, Authorized PDF Previewer, Pricing/Razorpay Checkout, Admin Console |
| **UI Library** | `packages/ui` | Design tokens (Deep Emerald, Mint, Warm Off-White, Forest Dark Mode), typography (`Inter`, `Noto Sans Devanagari`), accessible components |
| **Contracts** | `packages/contracts` | Canonical extraction JSON schema, job state enums, block types, event types, API DTO definitions |
| **Core API** | `services/api` | FastAPI v1 routes, SQLAlchemy 2.0 ORM, Alembic migrations, Auth/RBAC, Upload/YouTube validation, Credit & Razorpay billing, Signed URLs, SSE stream |
| **Worker Engine** | `services/worker` | Celery tasks across 9 specialized queues + local checkpoint-resumable task runner when Redis is absent |
| **Vision Pipeline** | `services/vision` | FFprobe metadata, chunk manifest, adaptive sampling, multi-board ROI & perspective rectification, CLAHE/normalization, occlusion recovery, 9-factor quality scoring |
| **OCR & VLM Router** | `services/ocr` | Provider registry (PaddleOCR/RapidOCR, Tesseract, Gemini Vision, OpenAI/Local VLM, Whisper ASR), language detection (Hindi/Devanagari/English/Hinglish/Sanskrit), backoff, caching, cost ledger |
| **Reconstruction** | `services/reconstruction` | Stateful board history ledger, SSIM/pHash diffing, spatial matching, LaTeX canonicalizer, SymPy consistency checker, SVG/crop diagram extractor, second-pass verifier |
| **PDF & Export** | `services/pdf` | Playwright Chromium HTML/CSS + KaTeX + Devanagari renderer (with ReportLab fallback), layout templates, page-entitlement slicer, DOCX/MD/TXT/JSON exporters |

---

## 3. End-to-End Processing Dataflow

```text
[Video Input: Local MP4/MKV/WebM/MOV | Authorized YouTube/Cloud URL]
       │
       ▼
[Stage 1: Ingestion & Validation] ──► FFprobe metadata, SHA-256 hash, SSRF check, chunk manifest
       │
       ▼
[Stage 2: Adaptive Frame Extraction] ──► Low FPS on static segments; high FPS on active writing / pre-erase peaks
       │
       ▼
[Stage 3-6: CV Board Engine] ──► Board ROI + Homography ──► Teacher Occlusion Recovery ──► Enhancement (CLAHE/norm) ──► Quality Score
       │
       ▼
[OCR & Multimodal Vision Router] ──► Local OCR first ──► Region crops to Math/Vision AI only on complex/uncertain regions
       │
       ▼
[Temporal Board Reconstruction] ──► Chronological BoardEvents & BoardStates (no lost steps on clear) ──► SymPy Check + Diagram SVG/Crop
       │
       ▼
[Second-Pass Verification] ──► Cross-frame & completeness check ──► Confidence tagging & [UNCLEAR] markers
       │
       ▼
[Document Assembly & Export] ──► Structured Document Blocks ──► TipTap Split-Screen Verification ──► Authorized PDF / DOCX / MD / JSON
```

---

## 4. Database & Accounting Architecture

PostgreSQL (with Alembic migrations and local SQLite support for zero-config single-machine runs) stores 28 normalized tables covering users, profiles, projects, folders, lecture sources, lectures, jobs, chunks, video frames, board regions, board states, board events, extracted blocks, equations, diagrams, documents, document versions, PDF exports, plans, subscriptions, payments, credit transactions, usage records, AI provider requests, support tickets, notifications, and audit logs.

All credit debits and refunds execute inside transactional database blocks (`credit_transactions`), while Razorpay webhooks enforce idempotency via unique provider event/payment IDs and HMAC-SHA256 signature verification.
