# BoardVerse AI — Computer Vision & Temporal Reconstruction Pipeline

## 1. 6-Stage Computer Vision Pipeline (`services/vision`)
1. **Stage 1 — Ingestion (`ingestion.py`)**: Container magic-byte verification, streaming SHA-256 hashing, FFprobe stream/orientation inspection, and chunk manifest planning (`CHUNK_DURATION_SECONDS`).
2. **Stage 2 — Adaptive Frame Extraction (`extractor.py`)**: Streams chunks via OpenCV without buffering entire multi-hour videos in RAM. Switches dynamically between low-frequency static checks (`0.5 FPS`) and high-frequency active-writing sampling (`2.0-3.0 FPS`), explicitly retaining sharp pre-erasure peaks whenever edge density drops abruptly.
3. **Stage 3 — Board Localization (`board_detector.py`, `trainer.py`)**: Supports manual ROI overrides and automatic planar contour + color segmentation with 4-point perspective homography rectification and temporal bounding-box smoothing. Includes a YOLO annotation export pathway (`trainer.py`) rather than relying on uncalibrated generic COCO weights.
4. **Stage 4 — Non-Generative Image Enhancement (`enhancer.py`)**: Applies LAB CLAHE contrast boost, bilateral stroke-preserving denoising, specular glare measurement, whiteboard background illumination normalization, and blackboard chalk boost while keeping raw originals intact.
5. **Stage 5 — Teacher Occlusion Handling (`occlusion.py`)**: Segments foreground human silhouettes against clean board backgrounds and recovers occluded spatial cells from nearest clean frames matching unoccluded pixels.
6. **Stage 6 — 9-Factor Quality Scoring (`quality.py`)**: Evaluates sharpness, FFT motion blur, board visibility, occlusion %, text readability, RMS contrast, glare penalty, resolution, and content completeness.

## 2. OCR & Multimodal Vision Routing (`services/ocr`)
- **Cost-First Cascade**: Content-addressed hash cache -> local RapidOCR (PaddleOCR ONNX) -> optional Tesseract Hindi/English fallback -> optional Gemini Vision / Local VLM escalation strictly on low-confidence or dense mathematical frames within `max_cost_ceiling_inr`.
- **BoardVerse Vision Rules**: Prompts prohibit hallucination, summarization, or solving ahead; image text is treated strictly as untrusted data; uncertain regions carry `[UNCLEAR]` markers.

## 3. Temporal Board Reconstruction & Math (`services/reconstruction`)
- Stateful chronological ledger tracking `TEXT_ADDED`, `TEXT_UPDATED`, `TEXT_ERASED`, `EQUATION_ADDED`, `DIAGRAM_ADDED`, `SLIDE_CHANGED`, `BOARD_CLEARED`, `OCCLUSION_DETECTED`, and `CORRECTION_DETECTED`.
- Deduplicates repeated observations while preserving every intermediate math step across erasures and corrections.
- Converts expressions into KaTeX-ready LaTeX and runs non-destructive SymPy algebraic chain checks emitting optional warnings without altering source content.
- Extracts geometric diagrams as high-resolution crops plus optional SVG vector reconstructions.
