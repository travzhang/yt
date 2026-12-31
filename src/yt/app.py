import logging
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, HttpUrl, field_validator
from yt_dlp.utils import DownloadCancelled

from yt.downloader import SUPPORTED_DOMAINS, Mode, download, is_supported_host

logger = logging.getLogger("uvicorn.error")

DOWNLOAD_DIR = Path(os.getenv("YT_DOWNLOAD_DIR", "downloads")).expanduser().resolve()
MAX_CONCURRENT_DOWNLOADS = 3


class DownloadRequest(BaseModel):
    url: HttpUrl
    mode: Mode = "video"

    @field_validator("url")
    @classmethod
    def check_host(cls, url: HttpUrl) -> HttpUrl:
        if not is_supported_host(url.host or ""):
            raise ValueError(f"只支持这些站点: {', '.join(SUPPORTED_DOMAINS)}")
        return url


class Job(BaseModel):
    id: str
    url: str
    mode: Mode
    status: Literal["queued", "downloading", "done", "failed"] = "queued"
    # 当前流的百分比；视频流和音频流分开下载，所以会从 0 到 100 走两遍
    progress: float = 0
    title: str | None = None
    file: str | None = None
    subtitles: list[str] = []
    error: str | None = None


jobs: dict[str, Job] = {}
executor = ThreadPoolExecutor(MAX_CONCURRENT_DOWNLOADS, thread_name_prefix="download")
stopping = threading.Event()


@asynccontextmanager
async def lifespan(_: FastAPI):
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    yield
    # 不中断的话，进程会等所有下载跑完才退出
    stopping.set()
    executor.shutdown(cancel_futures=True)


app = FastAPI(title="yt", lifespan=lifespan)


def run_job(job: Job) -> None:
    def on_progress(event: dict[str, Any]) -> None:
        if stopping.is_set():
            raise DownloadCancelled("服务正在关闭")
        total = event.get("total_bytes") or event.get("total_bytes_estimate")
        if total:
            job.progress = round(event.get("downloaded_bytes", 0) / total * 100, 1)

    job.status = "downloading"
    try:
        title, file, subtitles = download(
            job.url, job.mode, DOWNLOAD_DIR, DOWNLOAD_DIR / ".tmp" / job.id, on_progress
        )
    except Exception as e:
        logger.exception("下载失败: %s", job.url)
        job.error = str(e)
        job.status = "failed"
    else:
        job.title = title
        job.file = str(file)
        job.subtitles = [str(path) for path in subtitles]
        job.progress = 100
        job.status = "done"


@app.post("/downloads", status_code=202)
def create_download(request: DownloadRequest) -> Job:
    job = Job(id=uuid4().hex, url=str(request.url), mode=request.mode)
    jobs[job.id] = job
    executor.submit(run_job, job)
    return job


@app.get("/downloads/{job_id}")
def get_download(job_id: str) -> Job:
    if job_id not in jobs:
        raise HTTPException(404, "任务不存在")
    return jobs[job_id]
