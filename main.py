import argparse
from collections import Counter
import time
import schedule

from src.db import (
    init_db, 
    reset_in_progress_videos,
    insert_video, 
    get_videos_by_status, 
    update_video
)
from src.scrapers import discover_all_videos
from src.processor import download_video, transcribe_video, retry, logger

SOURCES = ["michigan_house", "michigan_senate"]

def discover_step(limit):
    # Step 1: Discover videos from House and Senate archives
    logger.info("Starting discovery step")
    
    videos = discover_all_videos(limit)
    
    source_counts = Counter(video["source"] for video in videos)
    
    print(f"Discovered {len(videos)} total videos")
    print(f"Discovery by source: {dict(source_counts)}")
    
    inserted = 0
    skipped = 0
    
    for video in videos:
        # Insert only if not already in database
        if insert_video(video):
            inserted += 1
            logger.info(f"Video inserted: {video['source']} | {video['title']}")
        else:
            skipped += 1
            logger.info(f"Video skipped (duplicate): {video['source']} | {video['title']}")
            
    print(f"Discovery complete: {inserted} inserted, {skipped} skipped")
    
def get_balanced_videos(status, limit):
    videos = []
    
    # Ensures {limit} videos from each source if available to keep pipeline balanced
    for source in SOURCES:
        videos.extend(
            get_videos_by_status(status, limit, source)
        )
        
    return videos
    
def download_step(limit):
    # Step 2: Download videos with NEW status
    logger.info("Starting download step")
    
    videos = get_balanced_videos("NEW", limit)
    
    for video in videos:
        try:
            print(f"Downloading video: {video['source']} | {video['title']}")
            
            # Mark video as actively downloading
            update_video(video_id=video["id"], status="DOWNLOADING")
            
            # Download with retry protection
            download_path = retry(
                f"Download video {video['id']}",
                lambda: download_video(video)
            )
            
            # Mark video as downloaded and store path
            update_video(video_id=video["id"], status="DOWNLOADED", download_path=download_path)
            
            print(f"Downloaded to: {download_path}")
            
        except Exception as error:
            # Mark failure instead of crashing silently
            update_video(video_id=video["id"], status="FAILED", error_message=str(error))
            
            print(f"Failed to download video {video['id']}: {error}")
            
def transcribe_step(limit):
    # Step 3: Transcribe downloaded videos
    logger.info("Starting transcribe step")
    
    videos = get_balanced_videos("DOWNLOADED", limit)
    
    for video in videos:
        try:
            print(f"Transcribing video: {video['source']} | {video['title']}")
            
            # Mark video as actively transcribing
            update_video(video_id=video["id"], status="TRANSCRIBING")
            
            # Transcribe with retry protection
            transcript_path = retry(
                f"Transcribe video {video['id']}",
                lambda: transcribe_video(video)
            )
            
            # Mark video as done and store transcript path
            update_video(video_id=video["id"], status="DONE", transcript_path=transcript_path)
            
            print(f"Transcript saved to: {transcript_path}")
            
        except Exception as error:
            # Mark failure instead store error
            update_video(video_id=video["id"], status="FAILED", error_message=str(error))
            
            print(f"Failed to transcribe video {video['id']}: {error}")
            
def run_pipeline(limit):
    # Initialize DB first
    init_db()
    
    # For long running local jobs reset any videos that were 
    # in progress to allow retries without manual cleanup
    reset_in_progress_videos()
    
    # Run pipeline in order
    discover_step(limit)
    download_step(limit)
    transcribe_step(limit)
    
def main():
    # Allow user to control number of videos processed
    parser = argparse.ArgumentParser(
        description="Michigan Legislature video monitoring pipeline"
    )
    
    parser.add_argument(
        "--limit",
        type=int,
        default=3,
        help="Number of videos to process per source"
    )
    
    parser.add_argument(
        "--daemon",
        action="store_true",
        help="Run continuously on a schedule instead of once and exiting"
    )
    
    parser.add_argument(
        "--interval",
        type=int,
        default=6,
        help="How often to run the pipeline in daemon mode, in hours (default: 6)"
    )
    
    args = parser.parse_args()
    
    if args.daemon:
        print(f"Running pipeline every {args.interval} hours. Press Ctrl+C to stop.")
        logger.info(f"Starting daemon mode with interval: {args.interval} hours")
        
        # Run once immediately on startup before scheduling to ensure it runs right away
        run_pipeline(args.limit)

        # Schedule to run every {interval} hours after that
        schedule.every(args.interval).hours.do(run_pipeline, args.limit)

        while True:
            schedule.run_pending()
            time.sleep(60)
    else:
        run_pipeline(args.limit)
        
if __name__ == "__main__":
    main()