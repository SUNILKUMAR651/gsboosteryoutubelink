# BoardVerse AI — Deployment Guide

## Option 1: Docker Compose (Recommended Production-Like Topology)
1. Copy `.env.example` to `.env` and populate production secrets:
   - `SECRET_KEY` (64+ random characters)
   - `GEMINI_API_KEY`, `GEMINI_VISION_MODEL`, `YOUTUBE_API_KEY`
   - `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`, `RAZORPAY_MODE=live`
2. Launch all services:
   ```bash
   docker compose up --build -d
   ```
   This starts PostgreSQL 16, Redis 7, FastAPI (`:8000` with Alembic migrations), Celery worker across all 9 specialized queues, and Next.js (`:3000`).

## Option 2: Single-Host Local Development
1. Backend API + Local Worker:
   ```bash
   python -m venv .venv
   .venv/Scripts/pip install -r requirements.txt
   uvicorn services.api.app.main:app --host 127.0.0.1 --port 8000
   ```
2. Frontend Web UI:
   ```bash
   cd apps/web
   npm install
   npm run dev
   ```
