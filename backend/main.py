"""
FastAPI app: upload/YouTube endpoint, status polling, PDF download.

Job state is held in-process. Good enough for a single-worker dev setup.
For multi-worker scaling, swap the JOBS dict for Redis and the BackgroundTasks
for Celery.
"""

from __future__ import annotations

import logging
import threading
import uuid
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, HttpUrl

from pipeline import Job, UPLOADS_DIR, run_pipeline

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(name)s %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)

app = FastAPI(title="Football Scout", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "http://127.0.0.1:5173",
    ],
    allow_methods=["*"],
    allow_headers=["*"],
)

JOBS: dict[str, Job] = {}
JOBS_LOCK = threading.Lock()


def _set_job(job: Job) -> None:
    with JOBS_LOCK:
        JOBS[job.job_id] = job


def _get_job(job_id: str) -> Optional[Job]:
    with JOBS_LOCK:
        return JOBS.get(job_id)


# ---------------------------------------------------------------------------
# Request/response models
# ---------------------------------------------------------------------------

class AnalyzeYouTubeRequest(BaseModel):
    youtube_url: HttpUrl
    prepared_for: Optional[str] = None


class AnalyzeResponse(BaseModel):
    job_id: str


class JobStatusResponse(BaseModel):
    status: str
    progress: int
    pdf_url: Optional[str] = None
    pdf_filename: Optional[str] = None
    error: Optional[str] = None


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/health")
def health():
    return {"ok": True}


@app.post("/api/analyze", response_model=AnalyzeResponse)
async def analyze(
    background_tasks: BackgroundTasks,
    youtube_url: Optional[str] = Form(None),
    prepared_for: Optional[str] = Form(None),
    video: Optional[UploadFile] = File(None),
):
    """
    Start an analysis job.

    Accepts either:
      - Form field `youtube_url` (with optional `prepared_for`)
      - Multipart file upload in `video` field (with optional `prepared_for`)
    """
    if not youtube_url and not video:
        raise HTTPException(400, "Provide either youtube_url or a video file upload.")
    if youtube_url and video:
        raise HTTPException(400, "Provide youtube_url OR a video upload, not both.")

    job_id = uuid.uuid4().hex[:12]
    job = Job(job_id=job_id)
    _set_job(job)

    uploaded_path: Optional[Path] = None
    if video is not None:
        # Persist the upload to disk before the request returns; UploadFile is
        # backed by a temp file that's cleaned up after the request.
        ext = Path(video.filename or "video.mp4").suffix or ".mp4"
        uploaded_path = UPLOADS_DIR / f"{job_id}{ext}"
        with uploaded_path.open("wb") as f:
            while chunk := await video.read(1024 * 1024):
                f.write(chunk)
        logger.info("Saved upload to %s (%d bytes)", uploaded_path, uploaded_path.stat().st_size)

    background_tasks.add_task(
        run_pipeline,
        job=job,
        youtube_url=youtube_url,
        uploaded_path=uploaded_path,
        prepared_for=prepared_for,
        update_job=_set_job,
    )

    return AnalyzeResponse(job_id=job_id)


@app.get("/api/jobs/{job_id}", response_model=JobStatusResponse)
def get_job_status(job_id: str):
    job = _get_job(job_id)
    if job is None:
        raise HTTPException(404, "Job not found.")
    return JobStatusResponse(
        status=job.status,
        progress=job.progress,
        pdf_url=f"/api/reports/{job_id}.pdf" if job.status == "complete" else None,
        pdf_filename=job.pdf_filename,
        error=job.error,
    )


@app.get("/api/reports/{job_id}.pdf")
def get_report(job_id: str):
    job = _get_job(job_id)
    if job is None or job.pdf_path is None or not job.pdf_path.exists():
        raise HTTPException(404, "Report not found.")
    filename = job.pdf_filename or f"scouting-report-{job_id}.pdf"
    return FileResponse(
        path=str(job.pdf_path),
        media_type="application/pdf",
        filename=filename,
    )
