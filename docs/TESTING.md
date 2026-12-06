# BoardVerse AI — Testing & Benchmark Evaluation Guide

## Test Suite Architecture (`tests/`)
- **Benchmark Video Generator (`tests/fixtures/synthetic_lectures.py`)**: Synthesizes real MP4/MKV lecture videos using OpenCV + Pillow + FFmpeg covering all 14 mandatory evaluation scenarios:
  1. Five-step algebra derivation (`2x + 5 = 15` down to `x = 5`)
  2. Board erasure mid-solution preserving pre-erasure equations
  3. Temporary teacher occlusion over the board with nearby clean frame recovery
  4. Mixed Hindi (Devanagari) + English content
  5. Fractions, square roots, and superscripts (`LaTeX` + `SymPy`)
  6. Geometry diagram extraction (crop + SVG)
  7. Multi-slide transitions (`SLIDE_CHANGED`)
  8. Equation correction event (`CORRECTION_DETECTED`)
  9. Repeated unchanged frames deduplication
  10. Blurry / unreadable region `[UNCLEAR]` detection
  11. Lecture containing no board (`no_board_detected`)
  12. Interrupted multi-chunk job checkpoint resumption
  13. Idempotent duplicate Razorpay payment webhook delivery
  14. Unauthorized user access rejection & locked PDF preview slicing
- **Measured Quality Metrics (`tests/test_benchmark_pipeline.py`)**: Computes and prints real Character Error Rate (CER), Word Error Rate (WER), visible step recall, duplicate block rate, chronological ordering accuracy, diagram preservation, processing time per video minute, cost per lecture, and real PDF Hindi/math text extraction verification.
- **Playwright End-to-End Tests (`tests/e2e/test_boardverse_e2e.py`)**: Exercises live Next.js + FastAPI flows in headless browser.

## Commands
```bash
# Backend unit, CV, OCR, Temporal Reconstruction, PDF & Security tests
.venv/Scripts/python.exe -m pytest tests -v -s --ignore=tests/e2e

# Frontend build verification
cd apps/web && npm run build

# Full-stack Playwright E2E test
.venv/Scripts/python.exe -m pytest tests/e2e -v -s
```
