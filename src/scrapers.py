import hashlib
from urllib.parse import urlparse, parse_qs

import requests
import urllib3
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright

# Suppress insecure request warnings since some sources may have self-signed certs
# Issue with local builds due to Mac/Python certificate issues (should be enabled in PROD)
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# Public archive URLs for House & Senate
HOUSE_URL = "https://house.mi.gov/VideoArchive"
SENATE_URL = "https://cloud.castus.tv/vod/misenate"

def make_external_id(source, video_url):
    # Build a stable unique ID from source + video_url for idempotency support
    raw_id = f"{source}:{video_url}"
    
    # Ensures repeated runs without creating duplicate rows
    return hashlib.sha256(raw_id.encode("utf-8")).hexdigest()

def build_house_video_file_url(player_url):
    # The House archive gives a player URL like:
    # https://house.mi.gov/VideoArchivePlayer?video=HAGRI-022626.mp4
    #
    # The player page loads the actual video from:
    # https://www.house.mi.gov/ArchiveVideoFiles/HAGRI-022626.mp4

    # So this normalizes the player URL to the direct video file URL for easier downloading and deduplication
    parsed_url = urlparse(player_url)
    query_params = parse_qs(parsed_url.query)

    video_file = query_params.get("video", [None])[0]

    if not video_file:
        raise ValueError(f"No video parameter found in URL: {player_url}")

    return f"https://www.house.mi.gov/ArchiveVideoFiles/{video_file}"

def discover_house_videos(limit=3):
    # Discover videos from the Michigan House archive
    videos = []
    
    response = requests.get(HOUSE_URL, timeout=30, verify=False)
    response.raise_for_status()
    
    soup = BeautifulSoup(response.text, "html.parser")
    
    for link in soup.find_all("a", href=True):
        href = link["href"]
        title = link.get_text(strip=True) or "Michigan House Video"
        
        # Skip generic archive/navigation links.
        if title.lower() == "video archive":
            continue
        
        # Basic filtering for likely video/archive links
        if "videoarchiveplayer?video=" not in href.lower():
            continue
        
        # Convert relative links to full URLs
        if href.startswith("/"):
            video_url = "https://house.mi.gov" + href
        else:
            video_url = href
            
        video_url = build_house_video_file_url(video_url)
            
        videos.append({
            "source": "michigan_house",
            "external_id": make_external_id("michigan_house", video_url),
            "title": title,
            "video_url": video_url
        })
        
        # Stop if we've reached the limit
        if len(videos) >= limit:
            break
        
    return videos
    
def extract_senate_media_url(page, title):
    captured_urls = []

    def capture_response(response):
        url = response.url.lower()

        # These are the common media formats we care about
        # mp4 is a direct video file
        # m3u8 is an HLS streaming playlist
        if ".mp4" in url or ".m3u8" in url:
            captured_urls.append(response.url)

    page.on("response", capture_response)

    # Click the visible Senate card by title
    page.get_by_text(title, exact=False).first.click(timeout=15000)

    # Give the video player time to request the actual media file
    page.wait_for_timeout(8000)
    
    page.remove_listener("response", capture_response)

    if not captured_urls:
        raise ValueError(f"No media URL captured for Senate video: {title}")

    # Prefer mp4 if available because requests can download it directly
    for url in captured_urls:
        if ".mp4" in url.lower():
            return url

    # Otherwise return m3u8 and let processor.py handle it with yt-dlp
    return captured_urls[0]

def discover_senate_videos(limit=3):
    videos = []
    seen_titles = set()

    # Since the Senate archive is a JavaScript app, we are going to 
    # use Playwright to render the page and extract video links since Playwright
    # lets Chromium render the page first, which is necessary to get the dynamically loaded content
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()

        page.goto(SENATE_URL, wait_until="load", timeout=60000)
        page.wait_for_timeout(5000)

        # The Senate archive page has a lot of dynamic content and doesn't have a simple static structure we can scrape
        body_text = page.locator("body").inner_text()
        lines = [line.strip() for line in body_text.splitlines() if line.strip()]

        skip_lines = {
            "Michigan Senate",
            "Small",
            "Medium",
            "Large",
            "Sign In",
            "Home",
            "Playlists",
            "Live",
            "Recent",
            "All Videos",
        }

        candidate_titles = []

        for line in lines:
            if len(candidate_titles) >= limit:
                break

            if line in skip_lines:
                continue

            lower_line = line.lower()

            # Skip lines that look like UI elements or non-video content
            if "view" in lower_line:
                continue

            if "watching now" in lower_line:
                continue

            if "hours ago" in lower_line or "days ago" in lower_line or "weeks ago" in lower_line:
                continue

            # Keep lines that look like real Senate video titles.
            looks_like_video = (
                "senate session" in lower_line
                or "memorial day" in lower_line
                or "economic and community" in lower_line
                or "energy and environment" in lower_line
                or "civil rights" in lower_line
                or "elections and ethics" in lower_line
                or "regulatory affairs" in lower_line
                or "transportation" in lower_line
                or "natural resources" in lower_line
                or "housing and human services" in lower_line
            )

            if looks_like_video and line not in seen_titles:
                seen_titles.add(line)
                candidate_titles.append(line)

        # Extract media URLs for each candidate title by clicking and monitoring network requests
        for title in candidate_titles:
            try:
                page.goto(SENATE_URL, wait_until="load", timeout=60000)
                page.wait_for_timeout(5000)
                
                media_url = extract_senate_media_url(page, title)

                videos.append({
                    "source": "michigan_senate",
                    "external_id": make_external_id("michigan_senate", media_url),
                    "title": title,
                    "video_url": media_url
                })
            except Exception as error:
                print(f"Failed to extract media URL for Senate video '{title}': {error}")

        browser.close()

    return videos

def discover_all_videos(limit=3):
    # Run both scrapers and combine the results
    all_videos = []
    
    # Allows each source to work if one fails
    try:
        all_videos.extend(discover_house_videos(limit))
    except Exception as error:
        print(f"House scraper failed: {error}")
        
    try:
        all_videos.extend(discover_senate_videos(limit))
    except Exception as error:
        print(f"Senate scraper failed: {error}")
    
    return all_videos