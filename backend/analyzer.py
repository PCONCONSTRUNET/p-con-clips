import os
import json
import logging
from groq import Groq
from dotenv import load_dotenv

load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), "..", ".env"))

logger = logging.getLogger(__name__)

client = Groq(api_key=os.getenv("GROQ_API_KEY"))


def analyze_transcript(transcript: list[dict], video_title: str, video_duration: int) -> list[dict]:
    """
    Use Groq AI to analyze the transcript and identify the best clip moments.
    
    Args:
        transcript: List of {'text': str, 'start': float, 'duration': float}
        video_title: Title of the YouTube video
        video_duration: Total duration in seconds
    
    Returns:
        List of {'title': str, 'start': float, 'end': float, 'reason': str}
    """
    # Build transcript text with timestamps
    transcript_text = ""
    for entry in transcript:
        start_sec = int(entry['start'])
        minutes = start_sec // 60
        seconds = start_sec % 60
        transcript_text += f"[{minutes:02d}:{seconds:02d}] {entry['text']}\n"

    prompt = f"""You are an expert video editor and content analyst. I will give you the transcript of a YouTube video with timestamps.

Your task is to identify the 5 to 8 most interesting, valuable, or viral-worthy moments from this video.

VIDEO TITLE: {video_title}
TOTAL DURATION: {video_duration // 60} minutes {video_duration % 60} seconds

TRANSCRIPT:
{transcript_text[:12000]}

INSTRUCTIONS:
- Each clip must be between 60 and 180 seconds long
- Choose moments that are self-contained and make sense out of context
- Prefer moments with strong insights, emotions, humor, key information, or viral potential
- Make sure start and end times are within the video duration ({video_duration} seconds total)
- Do NOT overlap clips

Return ONLY a valid JSON array (no markdown, no explanation) in this exact format:
[
  {{
    "title": "Short catchy title for the clip",
    "start": 120,
    "end": 240,
    "reason": "Why this clip is interesting/valuable"
  }}
]"""

    logger.info("Sending transcript to Groq for analysis...")

    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {
                "role": "system",
                "content": "You are an expert video editor. Always respond with valid JSON only, no markdown formatting."
            },
            {
                "role": "user",
                "content": prompt
            }
        ],
        temperature=0.3,
        max_tokens=2000,
    )

    raw_response = response.choices[0].message.content.strip()
    logger.info(f"Groq response received, parsing JSON...")

    # Clean up potential markdown code blocks
    if raw_response.startswith("```"):
        raw_response = raw_response.split("```")[1]
        if raw_response.startswith("json"):
            raw_response = raw_response[4:]
    raw_response = raw_response.strip()

    clips = json.loads(raw_response)

    # Validate and sanitize clips
    validated = []
    for clip in clips:
        start = float(clip.get("start", 0))
        end = float(clip.get("end", 0))
        duration = end - start

        if duration < 30:
            logger.warning(f"Clip too short ({duration}s), skipping: {clip.get('title')}")
            continue
        if duration > 200:
            end = start + 180  # cap at 3 minutes

        if end > video_duration:
            end = video_duration
        if start >= end:
            continue

        validated.append({
            "title": clip.get("title", "Interesting Moment"),
            "start": start,
            "end": end,
            "reason": clip.get("reason", ""),
        })

    logger.info(f"Identified {len(validated)} valid clips.")
    return validated
