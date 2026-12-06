"""Full-stack Playwright E2E test for BoardVerse AI (Next.js Web + FastAPI Backend).

Starts the FastAPI backend and Next.js production server on localhost, registers a user,
uploads a real synthetic lecture video, watches real-time job completion, inspects
Split-Screen Verification, TipTap Editor, and PDF Preview in headless Chrome/Edge.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest
from playwright.sync_api import sync_playwright

from tests.fixtures.synthetic_lectures import render_board_frame, write_frames_to_mp4

ROOT = Path(__file__).resolve().parents[2]


def _find_browser() -> str | None:
    for cand in [
        shutil.which("chrome"),
        shutil.which("msedge"),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    ]:
        if cand and os.path.exists(cand):
            return cand
    return None


@pytest.mark.e2e
def test_live_web_and_api_end_to_end(tmp_path: Path):
    browser_exe = _find_browser()
    if not browser_exe:
        pytest.skip("No Chrome/Edge executable found for Playwright E2E")

    # Create synthetic lecture MP4
    f1 = render_board_frame([(80, 100, "2x + 5 = 15"), (80, 180, "2x = 10"), (80, 260, "x = 5")])
    video_path = write_frames_to_mp4([(f1, 6)], tmp_path / "e2e_ui_lecture.mp4", fps=4.0)

    env = dict(os.environ)
    env["CORS_ORIGINS"] = "http://localhost:3000,http://127.0.0.1:3000,http://localhost:3100,http://127.0.0.1:3100"

    api_proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "services.api.app.main:app", "--host", "127.0.0.1", "--port", "8000"],
        cwd=str(ROOT),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    web_proc = subprocess.Popen(
        ["cmd", "/c", "npx next start -p 3100"],
        cwd=str(ROOT.parent / "frontend"),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )

    try:
        # Wait for API & Web servers
        for _ in range(40):
            try:
                r1 = httpx.get("http://127.0.0.1:8000/health", timeout=2.0)
                r2 = httpx.get("http://127.0.0.1:3100", timeout=2.0)
                if r1.status_code == 200 and r2.status_code == 200:
                    break
            except Exception:
                time.sleep(0.75)

        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=browser_exe, headless=True, args=["--no-sandbox"])
            page = browser.new_page(viewport={"width": 1400, "height": 900})
            http_errors: list[str] = []
            page.on("console", lambda msg: print(f"[BROWSER {msg.type}] {msg.text}"))
            page.on(
                "response",
                lambda res: (
                    http_errors.append(f"{res.status} {res.url}") if res.status >= 400 else None,
                    print(f"[HTTP {res.status}] {res.url}") if res.status >= 400 or "/api/" in res.url else None,
                ),
            )

            # 1. Landing Page check
            page.goto("http://127.0.0.1:3100/", wait_until="networkidle")
            assert "Every Lecture. Every Step. Perfectly Preserved." in page.content()

            # 2. Register user on /auth
            page.goto("http://127.0.0.1:3100/auth", wait_until="networkidle")
            page.get_by_role("button", name="Create a free account").click()
            email = f"pw_{int(time.time())}@example.com"
            page.get_by_placeholder("e.g. Aarav Sharma").fill("Playwright Student")
            page.get_by_placeholder("you@example.com").fill(email)
            page.get_by_placeholder("Minimum 8 characters").fill("BoardVerse123")
            page.get_by_role("button", name="Create Account").click()

            page.wait_for_url("**/workspace", timeout=15000)

            # 3. Upload real MP4 and trigger Generate Notes
            file_input = page.locator('input[type="file"]')
            file_input.set_input_files(str(video_path))
            page.get_by_text("Ready").wait_for(timeout=20000)

            page.get_by_role("button", name="Generate Notes").click()
            page.get_by_role("link", name="Open Notes & PDF Verification").wait_for(timeout=60000)
            page.get_by_role("link", name="Open Notes & PDF Verification").click()

            page.wait_for_url("**/documents/*", timeout=15000)
            page.get_by_text("Chronological Extracted Blocks").wait_for(timeout=15000)

            # 4. Verify Split-Screen, TipTap Editor & PDF Preview tabs
            page.get_by_role("button", name="TipTap Notes Editor").click()
            page.locator(".ProseMirror").wait_for(timeout=10000)

            page.get_by_role("button", name="PDF Preview & Export").click()
            page.locator('iframe[title="PDF Preview"]').wait_for(timeout=30000)
            assert not http_errors, f"Unexpected HTTP errors during E2E flow: {http_errors}"

            browser.close()
    finally:
        for proc in (api_proc, web_proc):
            if os.name == "nt":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True, check=False)
            else:
                proc.terminate()
