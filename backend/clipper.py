import subprocess
import shutil
import glob
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

CLIPS_DIR = Path(__file__).parent.parent / "clips"
CLIPS_DIR.mkdir(exist_ok=True)


def _find_ffmpeg() -> str:
    """Find the ffmpeg executable, checking PATH and common WinGet install locations."""
    # 1. Try PATH first
    found = shutil.which("ffmpeg")
    if found:
        return found

    # 2. Check WinGet install location (Gyan.FFmpeg)
    winget_pattern = str(Path.home() / "AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg*/*/bin/ffmpeg.exe")
    matches = glob.glob(winget_pattern)
    if matches:
        logger.info(f"Found FFmpeg via WinGet: {matches[0]}")
        return matches[0]

    # 3. Check common manual install locations
    candidates = [
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files (x86)\ffmpeg\bin\ffmpeg.exe",
    ]
    for path in candidates:
        if Path(path).exists():
            return path

    return "ffmpeg"  # Return bare name; will fail gracefully at runtime


FFMPEG_BIN = _find_ffmpeg()
FFMPEG_AVAILABLE = Path(FFMPEG_BIN).exists() if FFMPEG_BIN != "ffmpeg" else bool(shutil.which("ffmpeg"))

if FFMPEG_AVAILABLE:
    logger.info(f"✅ FFmpeg found: {FFMPEG_BIN}")
else:
    logger.warning("⚠️  FFmpeg not found! Clip cutting will fail. Install via: winget install Gyan.FFmpeg")


def cut_clip(video_path: Path, start: float, end: float, clip_id: str) -> Path:
    """
    Cut a clip from a video file using FFmpeg.

    Args:
        video_path: Path to the source video file
        start: Start time in seconds
        end: End time in seconds
        clip_id: Unique identifier for this clip

    Returns:
        Path to the generated clip file
    """
    output_path = CLIPS_DIR / f"{clip_id}.mp4"

    if output_path.exists():
        logger.info(f"Clip {clip_id} already exists, skipping.")
        return output_path

    duration = end - start

    cmd = [
        FFMPEG_BIN,
        "-y",                        # overwrite without asking
        "-ss", str(start),           # seek to start (fast seek before input)
        "-i", str(video_path),       # input file
        "-t", str(duration),         # duration to cut
        "-c:v", "libx264",           # re-encode video for clean cuts
        "-c:a", "aac",               # re-encode audio
        "-preset", "fast",           # encoding speed
        "-crf", "18",                # quality (lower = better, 18 = excellent/near-lossless)
        "-movflags", "+faststart",   # web-optimized MP4 (moov atom at start)
        "-avoid_negative_ts", "make_zero",
        str(output_path)
    ]

    logger.info(f"Cutting clip {clip_id}: {start:.1f}s → {end:.1f}s using {FFMPEG_BIN}")

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        timeout=300  # 5 min max per clip
    )

    if result.returncode != 0:
        logger.error(f"FFmpeg error for clip {clip_id}:\n{result.stderr}")
        raise RuntimeError(f"FFmpeg failed for clip {clip_id}: {result.stderr[-500:]}")

    logger.info(f"Clip {clip_id} created successfully: {output_path}")
    return output_path


def get_clip_path(clip_id: str) -> Path:
    """Return path to a clip by its ID."""
    return CLIPS_DIR / f"{clip_id}.mp4"


def clip_exists(clip_id: str) -> bool:
    """Check if a clip file already exists."""
    return get_clip_path(clip_id).exists()
