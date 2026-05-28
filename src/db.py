import os
import sqlite3

# Local SQLite Database file
DB_PATH = "data/videos.db"

def get_connection():
    # Ensures data folder exists:
    os.makedirs("data", exist_ok=True)
    
    return sqlite3.connect(DB_PATH)

def init_db():
    # Create the database table if it doesn't exist
    connection = get_connection()
    cursor = connection.cursor()
    # Ensure that each video is unique by its source and external_id (idempotency)
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            
            source TEXT NOT NULL,
            external_id TEXT NOT NULL,
            
            title TEXT,
            video_url TEXT NOT NULL,
            
            status TEXT NOT NULL DEFAULT 'NEW',
            
            download_path TEXT,
            transcript_path TEXT,
            error_message TEXT,
            
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            
            UNIQUE(source, external_id)
        )
    """)
    connection.commit()
    connection.close()
    
def reset_in_progress_videos():
    # New function to reset videos stuck in intermediate states back to NEW for retrying
    connection = get_connection()
    cursor = connection.cursor()
    
    # Makes pipeline safe to rerun
    cursor.execute("""
        UPDATE videos
        SET status = 'NEW', 
            error_message = NULL, 
            updated_at = CURRENT_TIMESTAMP
        WHERE status IN ('DOWNLOADING', 'TRANSCRIBING')
    """)
    
    connection.commit()
    connection.close()
    
def insert_video(video):
    # Insert a new video into the database unless if it already exists then catch IntegrityError
    connection = get_connection()
    cursor = connection.cursor()
    
    try:
        cursor.execute("""
            INSERT INTO videos (
                source,
                external_id,
                title,
                video_url,
                status
            )
            VALUES (?, ?, ?, ?, 'NEW')
        """, (
            video['source'],
            video['external_id'],
            video['title'],
            video['video_url']  
        ))
        
        connection.commit()
        return True
    
    except sqlite3.IntegrityError as error:
        # Skipping duplicate video
        if "UNIQUE constraint failed" in str(error):
            return False
        
        # Otherwise raise unexpected database errors specifically
        raise error
        
    finally:
        connection.close()
        
def get_videos_by_status(status, limit=5, source=None):
    # Get videos currently in a specific processing state
    connection = get_connection()
    
    # Allows rows to behave like dictionaries
    connection.row_factory = sqlite3.Row
    
    cursor = connection.cursor()
    
    if source:
        cursor.execute("""
            SELECT *
            FROM videos
            WHERE status = ? 
                AND source = ?
            ORDER BY created_at ASC
            LIMIT ?
        """, (status, source, limit))
    else:
        cursor.execute("""
            SELECT *
            FROM videos
            WHERE status = ?
            ORDER BY created_at ASC
            LIMIT ?
        """, (status, limit))
    
    rows = cursor.fetchall()
    connection.close()
    
    # Convert the rows to dictionaries
    return [dict(row) for row in rows]

def update_video(video_id, status, download_path=None, transcript_path=None, error_message=None):
    # Update status and related paths after each pipeline step
    connection = get_connection()
    cursor = connection.cursor()
    
    # COALESCE is used to only update the field if the value is not None
    cursor.execute("""
        UPDATE videos
        SET status = ?,
            download_path = COALESCE(?, download_path),
            transcript_path = COALESCE(?, transcript_path),
            error_message = ?,
            updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    """, (
        status, 
        download_path, 
        transcript_path, 
        error_message, 
        video_id
    ))
    
    connection.commit()
    connection.close()
    