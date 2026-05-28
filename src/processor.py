import os
import re
import time
import logging

import requests
import urllib3
import whisper
import yt_dlp

# Suppress insecure request warnings since some sources may have self-signed certs
# Issue with local builds due to Mac/Python certificate issues (should be enabled in PROD)
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Create required folders
os.makedirs("logs", exist_ok=True)
os.makedirs("downloads", exist_ok=True)
os.makedirs("transcripts", exist_ok=True)

# Writing logs
logging.basicConfig(
    filename="logs/pipeline.log",
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)

# Just need base whisper model for transcription
WHISPER_MODEL = "base"

# Retry count for network or transcription failures
MAX_RETRIES = 3

# Cache the whisper model so it only loads once
_model = None

def safe_filename(text):
    # Converts title into a local filename
    text = text.lower()
    
    # Replace non-letter/non-number characters with underscores
    text = re.sub(r"[^a-z0-9]+", "_", text)
    
    # Remove leading/trailing underscores
    return text.strip("_")[:80]

def retry (task_name, function):
    # Generic retry wrapper used for download and transcriptions
    last_error = None
    
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            logger.info(f"{task_name} | attempt {attempt}")
            return function()
        
        except Exception as error:
            last_error = error
            logger.error(f"{task_name} failed on attempt {attempt}: {error}")
            
            # Wait before retrying
            if attempt < MAX_RETRIES:
                time.sleep(2 * attempt)
                
    raise last_error

def download_video(video):
    # Unique filename using source, ID, and a sanitized title
    file_name = (
        f"{video['source']}_"
        f"{video['external_id'][:12]}_"
        f"{safe_filename(video['title'])}.mp4"
    )
    
    download_path = os.path.join("downloads", file_name)
    logger.info(f"Downloading video {video['id']}: {video['title']}")
    
    lower_url = video["video_url"].lower()

    # Stream the video download instead of loading it all in memory
    # since videos are multi gb files
    if ".mp4" in lower_url:
        with requests.get(
            video["video_url"], 
            stream=True, 
            timeout=120, 
            verify=False
        ) as response:
            
            response.raise_for_status()

            with open(download_path, "wb") as file:
                # Write file in chunks to keep memory usage low and handle large files
                for chunk in response.iter_content(chunk_size=8192):
                    if chunk:
                        file.write(chunk)

        return download_path
    
    if ".m3u8" in lower_url:
        # Use yt-dlp for m3u8 streaming downloads
        options = {
            "outtmpl": download_path,
            "quiet": True,
            "noplaylist": True,
            "nocheckcertificate": True,
            
            # Force yt-dlp/ffmpeg to merge the stream into MP4 format for consistency
            "merge_output_format": "mp4",
        }
        
        with yt_dlp.YoutubeDL(options) as ydl:
            ydl.download([video['video_url']])
        
        return download_path
    
    raise ValueError(
        f"Unsupported video URL format for {video['source']} video: {video['title']}"
    )

def get_whisper_model():
    global _model
    
    # Load whisper once, then reuse it
    if _model is None:
        logger.info(f"Loading Whisper model: {WHISPER_MODEL}")
        _model = whisper.load_model(WHISPER_MODEL)
        
    return _model

def clean_transcript(segments):
    cleaned = []
    
    for segment in segments:
        # For some reason whisper can return non-dictionary segments in rare cases
        if not isinstance(segment, dict):
            continue
        
        text = segment.get("text", "").strip()
        lower_text = text.lower()
        start = segment.get("start", 0)
        end = segment.get("end", 0)
        duration = end - start
        
        # Whisper sometimes adds short filler words during silence,
        # intros, or dead zones at the beginning of recordings
        # Removing them to make transcript cleaner and reduce confusion during manual review
        if len(text) < 3:
            continue
        
        if lower_text == "you" and duration <= 3 and start < 480:
            continue
        
        cleaned.append(segment)
        
    return cleaned

def format_timestamp(seconds):
    # Convert raw seconds into HH:MM:SS or MM:SS format
    seconds = int(seconds)

    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60

    if hours > 0:
        return f"{hours:02}:{minutes:02}:{secs:02}"

    return f"{minutes:02}:{secs:02}"

def transcribe_video(video):
    # Load or reuse whisper model
    model = get_whisper_model()
    
    logger.info(
        f"Transcribing video {video['id']}: {video['title']}"
    )
    
    # Transcribe the downloaded video file
    result = model.transcribe(
        video["download_path"],
        language="en",
        task="transcribe"
    )
    
    
    # Build transcript filename
    transcript_file = (
        f"{video['source']}_"
        f"{video['external_id'][:12]}.txt"
    )
    
    transcript_path = os.path.join("transcripts", transcript_file)
    
    # Save transcript as readable plain text file
    with open(transcript_path, "w", encoding="utf-8") as file:
        segments = clean_transcript(result.get("segments", []))
        
        # Avoiding one giant block of text by writing it into segments
        for segment in segments:
            start = segment.get("start", 0)
            end = segment.get("end", 0)
            text = segment.get("text", "").strip()
            
            # Write each segment with timestamps for better readability
            if text:
                formatted_start = format_timestamp(start)
                formatted_end = format_timestamp(end)
                file.write(
                    f"[{formatted_start} - {formatted_end}] {text}\n"
                )
        
        # If no segments, just write the full transcript
        if not result.get("segments"):
            file.write(result.get("text", ""))
        
    return transcript_path