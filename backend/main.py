import os
import uuid
import json
import asyncio
import logging
import aiofiles
from pathlib import Path
from typing import Optional
from datetime import datetime, timezone
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from dotenv import load_dotenv

from supabase import create_client, Client

from .downloader import get_video_info, download_video
from .analyzer import analyze_transcript
from .clipper import cut_clip, get_clip_path, clip_exists

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), "..", ".env"))

supabase_url = os.environ.get("SUPABASE_URL", "")
supabase_key = os.environ.get("SUPABASE_KEY", "")
try:
    supabase: Client = create_client(supabase_url, supabase_key)
except Exception:
    supabase = None

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger(__name__)

# ─── Paths ────────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.parent
FRONTEND_DIR = BASE_DIR / "frontend"
CLIPS_DIR = BASE_DIR / "clips"
DOWNLOADS_DIR = BASE_DIR / "downloads"
DATA_DIR = BASE_DIR / "data"
HISTORY_FILE = DATA_DIR / "history.json"

CLIPS_DIR.mkdir(exist_ok=True)
DOWNLOADS_DIR.mkdir(exist_ok=True)
DATA_DIR.mkdir(exist_ok=True)


# ─── History persistence ──────────────────────────────────────────────────────
def load_history() -> list:
    """Load history from disk or Supabase."""
    if supabase:
        try:
            response = supabase.table("history").select("*").order("created_at", desc=True).execute()
            return response.data
        except Exception as e:
            logger.error(f"Error loading history from Supabase: {e}")
            return []
            
    if HISTORY_FILE.exists():
        try:
            return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []
    return []


def save_to_history(job: dict):
    """Append a completed job to history."""
    if supabase:
        try:
            entry = {
                "id": job["id"],
                "created_at": datetime.now(timezone.utc).isoformat(),
                "video_info": job.get("video_info"),
                "clips": job.get("clips", []),
            }
            supabase.table("history").upsert(entry).execute()
            logger.info(f"Saved job {job['id']} to Supabase history.")
            return
        except Exception as e:
            logger.error(f"Error saving history to Supabase: {e}")

    history = load_history()
    # Avoid duplicates by job id
    history = [h for h in history if h.get("id") != job.get("id")]
    entry = {
        "id": job["id"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "video_info": job.get("video_info"),
        "clips": job.get("clips", []),
    }
    history.insert(0, entry)  # newest first
    HISTORY_FILE.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info(f"Saved job {job['id']} to history ({len(history)} total entries).")

# ─── App ──────────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("🎬 YouTube Clipper API starting up...")
    yield
    logger.info("🛑 YouTube Clipper API shutting down...")

app = FastAPI(
    title="P-CON CLIPS API",
    description="AI-powered YouTube video clip extractor",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # Vercel + qualquer frontend
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve clips folder
app.mount("/clips", StaticFiles(directory=str(CLIPS_DIR)), name="clips")

# Serve frontend
if FRONTEND_DIR.exists():
    app.mount("/app", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")


# ─── Models ───────────────────────────────────────────────────────────────────
class ProcessRequest(BaseModel):
    url: str
    max_clips: Optional[int] = 8


class JobStatus:
    """In-memory job tracking."""
    jobs: dict = {}

    @classmethod
    def create(cls, job_id: str):
        cls.jobs[job_id] = {
            "id": job_id,
            "status": "pending",
            "progress": 0,
            "message": "Starting...",
            "video_info": None,
            "clips": [],
            "error": None,
        }
        return cls.jobs[job_id]

    @classmethod
    def update(cls, job_id: str, **kwargs):
        if job_id in cls.jobs:
            cls.jobs[job_id].update(kwargs)

    @classmethod
    def get(cls, job_id: str):
        return cls.jobs.get(job_id)


# Active WebSocket connections per job
active_connections: dict[str, list[WebSocket]] = {}


async def broadcast(job_id: str, data: dict):
    """Send update to all WebSocket clients listening to this job."""
    if job_id in active_connections:
        dead = []
        for ws in active_connections[job_id]:
            try:
                await ws.send_json(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            active_connections[job_id].remove(ws)


async def run_pipeline(job_id: str, url: str):
    """Main processing pipeline: download → analyze → clip."""
    try:
        # ── Pre-check: FFmpeg ───────────────────────────────────────────────
        from .clipper import FFMPEG_AVAILABLE, FFMPEG_BIN
        if not FFMPEG_AVAILABLE:
            raise RuntimeError(
                "FFmpeg não está instalado no sistema. "
                "Instale com: winget install Gyan.FFmpeg\n"
                "Após instalar, REINICIE o servidor."
            )

        # ── Step 1: Get video info ──────────────────────────────────────────
        JobStatus.update(job_id, status="fetching_info", progress=5, message="Fetching video info...")
        await broadcast(job_id, JobStatus.get(job_id))

        loop = asyncio.get_event_loop()
        video_info = await loop.run_in_executor(None, get_video_info, url)
        JobStatus.update(job_id, video_info=video_info, progress=10, message=f"Found: {video_info['title']}")
        await broadcast(job_id, JobStatus.get(job_id))


        # ── Step 2: Get transcript ──────────────────────────────────────────
        JobStatus.update(job_id, status="fetching_transcript", progress=15, message="Fetching transcript/subtitles...")
        await broadcast(job_id, JobStatus.get(job_id))

        from youtube_transcript_api import YouTubeTranscriptApi, TranscriptsDisabled, NoTranscriptFound

        video_id = video_info["id"]
        transcript = None

        try:
            # Try to get transcript in any language
            transcript_list = await loop.run_in_executor(
                None,
                lambda: YouTubeTranscriptApi.list_transcripts(video_id)
            )
            # Prefer manually created; fall back to auto-generated
            try:
                t = transcript_list.find_manually_created_transcript(['pt', 'en', 'es'])
            except Exception:
                t = transcript_list.find_generated_transcript(['pt', 'en', 'es', 'pt-BR'])

            transcript = await loop.run_in_executor(None, t.fetch)
            # transcript is a list of FetchedTranscriptSnippet objects
            transcript = [{"text": s.text, "start": s.start, "duration": s.duration} for s in transcript]
            logger.info(f"Got transcript with {len(transcript)} entries")
        except (TranscriptsDisabled, NoTranscriptFound, Exception) as e:
            logger.warning(f"Could not get transcript: {e}. Will use description fallback.")
            # Fallback: create fake transcript from description to still feed AI something
            transcript = [{"text": video_info.get("description", "No description available"), "start": 0, "duration": video_info["duration"]}]

        # ── Step 3: AI Analysis ─────────────────────────────────────────────
        JobStatus.update(job_id, status="analyzing", progress=30, message="AI analyzing video content...")
        await broadcast(job_id, JobStatus.get(job_id))

        clips_metadata = await loop.run_in_executor(
            None,
            analyze_transcript,
            transcript,
            video_info["title"],
            video_info["duration"]
        )

        if not clips_metadata:
            raise ValueError("AI returned no clips. The video may lack transcripts or be too short.")

        JobStatus.update(job_id, progress=40, message=f"AI identified {len(clips_metadata)} clips. Downloading video...")
        await broadcast(job_id, JobStatus.get(job_id))

        # ── Step 4: Download video ──────────────────────────────────────────
        JobStatus.update(job_id, status="downloading", message="Downloading video...")
        await broadcast(job_id, JobStatus.get(job_id))

        def download_with_progress(pct):
            progress = 40 + int(pct * 0.35)  # 40% → 75%
            JobStatus.update(job_id, progress=progress, message=f"Downloading video... {pct}%")
            asyncio.run_coroutine_threadsafe(broadcast(job_id, JobStatus.get(job_id)), loop)

        video_path = await loop.run_in_executor(None, download_video, url, video_id, download_with_progress)

        # ── Step 5: Cut clips ───────────────────────────────────────────────
        JobStatus.update(job_id, status="cutting", progress=75, message="Cutting clips with FFmpeg...")
        await broadcast(job_id, JobStatus.get(job_id))

        clips_result = []
        total_clips = len(clips_metadata)

        for i, clip_meta in enumerate(clips_metadata):
            clip_id = f"{video_id}_{i}"
            progress = 75 + int(((i + 1) / total_clips) * 20)
            JobStatus.update(
                job_id,
                progress=progress,
                message=f"Cutting clip {i+1}/{total_clips}: {clip_meta['title']}"
            )
            await broadcast(job_id, JobStatus.get(job_id))

            clip_path = await loop.run_in_executor(
                None, cut_clip,
                video_path,
                clip_meta["start"],
                clip_meta["end"],
                clip_id
            )

            clip_url = f"/clips/{clip_id}.mp4"
            if supabase:
                try:
                    def _upload():
                        with open(clip_path, "rb") as f:
                            supabase.storage.from_("clips").upload(
                                file=f,
                                path=f"{clip_id}.mp4",
                                file_options={"content-type": "video/mp4", "x-upsert": "true"}
                            )
                        return supabase.storage.from_("clips").get_public_url(f"{clip_id}.mp4")
                    
                    clip_url = await loop.run_in_executor(None, _upload)
                    # Limpar arquivo local para economizar espaço
                    try:
                        clip_path.unlink()
                    except Exception:
                        pass
                except Exception as e:
                    logger.error(f"Error uploading clip {clip_id} to Supabase: {e}")

            clips_result.append({
                "id": clip_id,
                "title": clip_meta["title"],
                "reason": clip_meta["reason"],
                "start": clip_meta["start"],
                "end": clip_meta["end"],
                "duration": clip_meta["end"] - clip_meta["start"],
                "url": clip_url,
            })

        # ── Done ────────────────────────────────────────────────────────────
        JobStatus.update(job_id, status="done", progress=100, message="All clips ready!", clips=clips_result)
        final_job = JobStatus.get(job_id)
        await broadcast(job_id, final_job)
        logger.info(f"Job {job_id} completed with {len(clips_result)} clips.")
        # Persist to history
        loop.run_in_executor(None, save_to_history, final_job)

    except Exception as e:
        logger.exception(f"Job {job_id} failed: {e}")
        JobStatus.update(job_id, status="error", error=str(e), message=f"Error: {e}")
        await broadcast(job_id, JobStatus.get(job_id))


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.get("/")
async def root():
    return {"message": "YouTube Clipper API", "version": "1.0.0", "docs": "/docs"}


@app.post("/api/process")
async def process_video(req: ProcessRequest):
    """Start processing a YouTube video. Returns a job ID."""
    if not req.url or "youtube" not in req.url and "youtu.be" not in req.url:
        raise HTTPException(status_code=400, detail="Invalid YouTube URL")

    job_id = str(uuid.uuid4())[:8]
    JobStatus.create(job_id)

    # Fire off the pipeline as a background task
    asyncio.create_task(run_pipeline(job_id, req.url))

    return {"job_id": job_id, "status": "started"}


@app.get("/api/jobs/{job_id}")
async def get_job(job_id: str):
    """Get current status of a job."""
    job = JobStatus.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@app.websocket("/ws/{job_id}")
async def websocket_endpoint(websocket: WebSocket, job_id: str):
    """WebSocket endpoint for real-time job progress updates."""
    await websocket.accept()

    if job_id not in active_connections:
        active_connections[job_id] = []
    active_connections[job_id].append(websocket)

    # Send current state immediately on connect
    job = JobStatus.get(job_id)
    if job:
        await websocket.send_json(job)

    try:
        while True:
            # Keep alive by receiving pings from client
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        if job_id in active_connections and websocket in active_connections[job_id]:
            active_connections[job_id].remove(websocket)


@app.get("/api/clips/{clip_id}/download")
async def download_clip(clip_id: str):
    """Download a specific clip."""
    clip_path = get_clip_path(clip_id)
    if not clip_path.exists():
        raise HTTPException(status_code=404, detail="Clip not found")

    return FileResponse(
        path=str(clip_path),
        media_type="video/mp4",
        filename=f"{clip_id}.mp4",
        headers={"Content-Disposition": f'attachment; filename="{clip_id}.mp4"'}
    )


@app.delete("/api/jobs/{job_id}")
async def delete_job(job_id: str):
    """Clean up job data and clip files."""
    job = JobStatus.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    # Delete clip files
    for clip in job.get("clips", []):
        if supabase:
            try:
                supabase.storage.from_("clips").remove([f"{clip['id']}.mp4"])
            except Exception:
                pass
        else:
            clip_path = get_clip_path(clip["id"])
            if clip_path.exists():
                clip_path.unlink()

    del JobStatus.jobs[job_id]
    return {"message": "Job deleted"}


@app.get("/api/history")
async def get_history():
    """Return all completed jobs from history, newest first."""
    history = load_history()
    # Filter out entries whose clip files no longer exist
    if not supabase:
        for entry in history:
            for clip in entry.get("clips", []):
                clip["exists"] = get_clip_path(clip["id"]).exists()
    else:
        for entry in history:
            for clip in entry.get("clips", []):
                clip["exists"] = True
    return history


@app.delete("/api/history/{job_id}")
async def delete_history_entry(job_id: str):
    """Remove a job from history and delete its clip files."""
    if supabase:
        try:
            response = supabase.table("history").select("*").eq("id", job_id).execute()
            if not response.data:
                raise HTTPException(status_code=404, detail="History entry not found")
            entry = response.data[0]
            
            # Delete clips from storage
            clip_files = [f"{clip['id']}.mp4" for clip in entry.get("clips", [])]
            if clip_files:
                supabase.storage.from_("clips").remove(clip_files)
                
            # Delete from history table
            supabase.table("history").delete().eq("id", job_id).execute()
            return {"message": "Deleted"}
        except Exception as e:
            logger.error(f"Error deleting history: {e}")
            raise HTTPException(status_code=500, detail=str(e))

    history = load_history()
    entry = next((h for h in history if h["id"] == job_id), None)
    if not entry:
        raise HTTPException(status_code=404, detail="History entry not found")

    # Delete clip files
    for clip in entry.get("clips", []):
        clip_path = get_clip_path(clip["id"])
        if clip_path.exists():
            clip_path.unlink()

    history = [h for h in history if h["id"] != job_id]
    HISTORY_FILE.write_text(json.dumps(history, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"message": "Deleted"}
