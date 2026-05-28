# State Affairs Technical Challenge

This python project monitors Michigan House and Senate public video archives,
downloads new recordings, and transcribes them into searchable plain text using 
OpenAI Whisper. The system is designed to be idempotent, run on a schedule, and 
be able to handle errors without the system failing completely.

## Data Flow

```
init_db()
- Creates a new database table if it doesn't exist
- Ensure that each video is unique by its source and external_id

discover_step()
- Scrapes House and Senate archives
- Inserts new videos into db 

download_step()
- Queries DB for videos with NEW status
- Marks status as DOWNLOADING, downloads the file, and then marks status as DOWNLOADED
- If it fails, marks status as FAILED logging the error as well

transcribe_step()
- Queries DB for videos with status as DOWNLOADED
- Marks status as TRANSCRIBING, runs whisper, writes to .txt file, and marks status as DONE
- If it fails, marks status as FAILED logging the error as well
```

## Notes

| Source | URL | Scraping method |
|---|---|---|
| Michigan House | house.mi.gov/VideoArchive | `requests` + `BeautifulSoup` — static HTML |
| Michigan Senate | cloud.castus.tv/vod/misenate | `Playwright` headless Chromium — JavaScript-rendered SPA |

The House archive is a static HTML page with direct links to `.mp4` files on `www.house.mi.gov/ArchiveVideoFiles/`. 
The Senate archive is a JavaScript SPA (Castus VOD platform) that requires a real browser to render. 
Playwright intercepts network responses to capture the `.m3u8` HLS stream URL, 
which is then downloaded and switched to MP4 via yt-dlp.

For failure recovery, `reset_in_progress_videos()` runs before the pipeline begins so that 
previous run was killed mid-flight (SIGKILL, power loss, OOM), any video stuck in an 
intermediate state is automatically reset to `NEW` and retried on the next run with no manual intervention needed.
Downloads and transcriptions also each get up to 3 attempts with a small wait, before a video is marked `FAILED`.

## Setup
Requires Python 3.8+ and `ffmpeg` (used by yt-dlp and Whisper).

1. Clone Repo
```bash
git clone <repo-url>
cd state-affairs-technical-challenge
```

2. Create Virtual Environment
```bash
python3 -m venv .venv

# Activate:
source .venv/bin/activate

# Deactivate when finished:
deactivate
```

3. Install Dependencies
```bash
pip install -r requirements.txt
```

4. Install ffmpeg (macOS)
```bash
brew install ffmpeg
```

5. Install Playwright Browser
```bash
playwright install chromium
```

## Running the Pipeline
### Run the full pipeline once (3 videos per source)
```bash
python main.py --limit 3
```

## Schedule/Automation
### Daemon Mode (continuous)
```bash
# Run continuously every 6 hours:
python main.py --daemon --interval 6 --limit 3
```
Preferred to use this when running inside a Docker container or 
on a server where you own the process lifecycle.

### Scheduling with Cron (prod)
For virtual machine deployments, you can hand the schedule 
to the OS instead of managing a long-lived process using cron.

Install with:
```bash
crontab -e
```

To run every 6 hours:
```bash
0 */6 * * * cd /path/to/project && /path/to/.venv/bin/python main.py --limit 5 >> logs/cron.log 2>&1
```

## Cleanup Script
Resets local state for a fresh run:
```bash
python cleanup.py
```

Removes:
- database
- Folders:
    - downloads
    - transcripts
    - logs


