import os
import re
import glob
import yt_dlp
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

DOWNLOADS_DIR = Path(__file__).parent.parent / "downloads"
DOWNLOADS_DIR.mkdir(exist_ok=True)


def _find_ffmpeg() -> str:
    """Find ffmpeg executable including WinGet install paths."""
    import shutil
    found = shutil.which("ffmpeg")
    if found:
        return found
    winget_pattern = str(Path.home() / "AppData/Local/Microsoft/WinGet/Packages/Gyan.FFmpeg*/*/bin/ffmpeg.exe")
    matches = glob.glob(winget_pattern)
    if matches:
        return matches[0]
    return "ffmpeg"


def extract_video_id(url: str) -> str:
    """Extract YouTube video ID from URL."""
    patterns = [
        r'(?:v=|\/)([0-9A-Za-z_-]{11}).*',
        r'(?:youtu\.be\/)([0-9A-Za-z_-]{11})',
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    raise ValueError(f"Could not extract video ID from URL: {url}")


def get_video_info(url: str) -> dict:
    """Get video metadata without downloading."""
    ydl_opts = {
        'quiet': True,
        'no_warnings': True,
        'skip_download': True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        return {
            'id': info.get('id'),
            'title': info.get('title'),
            'duration': info.get('duration'),
            'thumbnail': info.get('thumbnail'),
            'description': info.get('description', '')[:500],
            'uploader': info.get('uploader'),
        }


def download_video(url: str, video_id: str, progress_callback=None) -> Path:
    """Download video from YouTube and return the file path."""
    output_path = DOWNLOADS_DIR / f"{video_id}.mp4"

    if output_path.exists():
        logger.info(f"Video {video_id} already downloaded, skipping.")
        return output_path

    def progress_hook(d):
        if d['status'] == 'downloading' and progress_callback:
            total = d.get('total_bytes') or d.get('total_bytes_estimate', 0)
            downloaded = d.get('downloaded_bytes', 0)
            if total > 0:
                pct = int((downloaded / total) * 100)
                progress_callback(pct)

    ffmpeg_bin = _find_ffmpeg()

    ydl_opts = {
        # Best quality up to 1080p — uses FFmpeg to merge video+audio streams
        'format': 'bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best',
        'outtmpl': str(DOWNLOADS_DIR / f'{video_id}.%(ext)s'),
        'merge_output_format': 'mp4',
        'quiet': True,
        'no_warnings': True,
        'progress_hooks': [progress_hook],
        'ffmpeg_location': str(Path(ffmpeg_bin).parent) if ffmpeg_bin != 'ffmpeg' else None,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        ydl.download([url])

    # Find the downloaded file
    for f in DOWNLOADS_DIR.glob(f"{video_id}.*"):
        if f.suffix in ['.mp4', '.mkv', '.webm']:
            if f != output_path:
                f.rename(output_path)
            return output_path

    raise FileNotFoundError(f"Download failed for video {video_id}")
