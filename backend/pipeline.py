"""
Pipeline orchestration: download → frames → analyze → render.

Each stage updates the job status so the frontend can poll progress. The
pipeline runs on a worker thread (FastAPI BackgroundTasks); it must not block
the event loop and must catch exceptions so the job moves to 'failed' instead
of vanishing silently.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable, Literal, Optional

from claude_client import ClaudeAnalyzer, FrameInput
from pdf_renderer import render_report, suggested_filename

logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).parent
UPLOADS_DIR = BACKEND_DIR / "uploads"
FRAMES_DIR = BACKEND_DIR / "frames"
REPORTS_DIR = BACKEND_DIR / "reports"

for _d in (UPLOADS_DIR, FRAMES_DIR, REPORTS_DIR):
    _d.mkdir(exist_ok=True)


Status = Literal[
    "queued",
    "downloading",
    "extracting",
    "analyzing",
    "synthesizing",
    "rendering",
    "complete",
    "failed",
]


@dataclass
class Job:
    job_id: str
    status: Status = "queued"
    progress: int = 0  # 0-100
    pdf_path: Optional[Path] = None
    pdf_filename: Optional[str] = None
    error: Optional[str] = None
    created_at: datetime = field(default_factory=datetime.utcnow)


def _run_subprocess(cmd: list[str], description: str) -> None:
    """Run a subprocess, capture stderr for error messages, raise on failure."""
    logger.info("%s: %s", description, " ".join(cmd))
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        # ffmpeg/yt-dlp can be chatty; keep the last few lines for the error message.
        tail = "\n".join(result.stderr.strip().splitlines()[-10:])
        raise RuntimeError(f"{description} failed (exit {result.returncode}):\n{tail}")


def _download_youtube(url: str, job_id: str, max_seconds: int) -> Path:
    """Download a YouTube video using yt-dlp. Returns the local file path."""
    out_template = str(UPLOADS_DIR / f"{job_id}.%(ext)s")
    fmt = os.environ.get(
        "YT_DLP_FORMAT",
        "bestvideo[height<=720]+bestaudio/best[height<=720]/best",
    )
    cmd = [
        "yt-dlp",
        url,
        "-f", fmt,
        "--merge-output-format", "mp4",
        "--download-sections", f"*0-{max_seconds}",
        "--no-playlist",
        "-o", out_template,
        "--quiet",
        "--no-warnings",
    ]
    _run_subprocess(cmd, "yt-dlp")

    # yt-dlp filled in %(ext)s — find what landed on disk.
    matches = list(UPLOADS_DIR.glob(f"{job_id}.*"))
    if not matches:
        raise RuntimeError("yt-dlp completed but no output file was found.")
    return matches[0]


def _extract_frames(
    video_path: Path,
    job_id: str,
    interval_seconds: float,
) -> list[FrameInput]:
    """
    Extract frames at a fixed interval. Returns FrameInput objects with
    timestamps computed from frame index.
    """
    frame_dir = FRAMES_DIR / job_id
    if frame_dir.exists():
        shutil.rmtree(frame_dir)
    frame_dir.mkdir(parents=True)

    # `-vf fps=1/N` samples one frame per N seconds.
    # `-q:v 4` is reasonable JPEG quality; smaller files keep API cost down.
    cmd = [
        "ffmpeg",
        "-i", str(video_path),
        "-vf", f"fps=1/{interval_seconds}",
        "-q:v", "4",
        "-loglevel", "error",
        str(frame_dir / "frame_%04d.jpg"),
    ]
    _run_subprocess(cmd, "ffmpeg frame extraction")

    frame_files = sorted(frame_dir.glob("frame_*.jpg"))
    if not frame_files:
        raise RuntimeError("ffmpeg produced no frames — is the video valid?")

    frames: list[FrameInput] = []
    for i, path in enumerate(frame_files):
        # Frame i (1-indexed in filename) is sampled at i * interval seconds.
        # Subtract the interval to put frame 1 at t≈0.
        ts_seconds = int(i * interval_seconds)
        h, rem = divmod(ts_seconds, 3600)
        m, s = divmod(rem, 60)
        timestamp = f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
        frames.append(FrameInput(path=path, timestamp=timestamp))

    logger.info("Extracted %d frames from %s", len(frames), video_path.name)
    return frames


def _select_appendix_frames(
    frames: list[FrameInput], count: int = 6
) -> list[dict]:
    """
    Pick a handful of frames spaced evenly across the film for the PDF appendix.
    """
    if not frames:
        return []
    if len(frames) <= count:
        return [
            {"path": str(f.path), "timestamp": f.timestamp, "caption": None}
            for f in frames
        ]
    step = len(frames) / count
    selected = [frames[min(int(i * step), len(frames) - 1)] for i in range(count)]
    return [
        {"path": str(f.path), "timestamp": f.timestamp, "caption": None}
        for f in selected
    ]


def run_pipeline(
    job: Job,
    *,
    youtube_url: Optional[str] = None,
    uploaded_path: Optional[Path] = None,
    prepared_for: Optional[str] = None,
    update_job: Callable[[Job], None] = lambda j: None,
) -> None:
    """
    Run the end-to-end pipeline. Mutates `job` and calls `update_job` at every
    state transition so the API can serve current status.
    """
    interval = float(os.environ.get("FRAME_INTERVAL_SECONDS", "4"))
    max_minutes = int(os.environ.get("MAX_VIDEO_MINUTES", "30"))
    batch_size = int(os.environ.get("FRAMES_PER_BATCH", "18"))
    max_seconds = max_minutes * 60

    def progress_callback(stage: str, pct: int) -> None:
        # claude_client maps "analyzing" / "synthesizing" to the right ranges;
        # accept them verbatim. Validate against the Status type by ignoring
        # anything else.
        if stage in ("analyzing", "synthesizing"):
            job.status = stage  # type: ignore[assignment]
            job.progress = pct
            update_job(job)

    try:
        # --- Stage 1: source video ----------------------------------------
        if youtube_url:
            job.status = "downloading"
            job.progress = 5
            update_job(job)
            video_path = _download_youtube(youtube_url, job.job_id, max_seconds)
            job.progress = 25
            update_job(job)
        elif uploaded_path:
            video_path = uploaded_path
            job.status = "downloading"
            job.progress = 25
            update_job(job)
        else:
            raise ValueError("Either youtube_url or uploaded_path must be provided.")

        # --- Stage 2: frames ----------------------------------------------
        job.status = "extracting"
        job.progress = 30
        update_job(job)
        frames = _extract_frames(video_path, job.job_id, interval)
        job.progress = 45
        update_job(job)

        # --- Stage 3: analyze ---------------------------------------------
        job.status = "analyzing"
        job.progress = 50
        update_job(job)
        analyzer = ClaudeAnalyzer(
            batch_size=batch_size,
            progress_callback=progress_callback,
        )
        report = analyzer.analyze(frames)

        # --- Stage 4: render ----------------------------------------------
        job.status = "rendering"
        job.progress = 95
        update_job(job)

        appendix_frames = _select_appendix_frames(frames)
        filename = suggested_filename(report)
        pdf_path = REPORTS_DIR / f"{job.job_id}.pdf"
        render_report(
            report=report,
            frames=appendix_frames,
            prepared_for=prepared_for,
            output_path=pdf_path,
        )

        # Also persist the raw report JSON for debugging / future re-renders.
        json_path = REPORTS_DIR / f"{job.job_id}.json"
        import json
        json_path.write_text(json.dumps(report, indent=2))

        job.pdf_path = pdf_path
        job.pdf_filename = filename
        job.status = "complete"
        job.progress = 100
        update_job(job)
        logger.info("Job %s complete: %s", job.job_id, pdf_path)

    except Exception as e:  # noqa: BLE001 — pipeline must catch everything
        logger.exception("Job %s failed: %s", job.job_id, e)
        job.status = "failed"
        job.error = str(e)
        update_job(job)
