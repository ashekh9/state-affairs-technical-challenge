import requests
from bs4 import BeautifulSoup

# I created a small temporary debugging script to inspect the House player page and identify 
# where the actual media file URL was being loaded from. Once I understood the pattern, 
# I moved that logic into the scraper itself and no longer needed the standalone script.

url = "https://house.mi.gov/VideoArchivePlayer?video=HAGRI-022626.mp4"

response = requests.get(url, timeout=30, verify=False)
print(response.status_code)
print(response.text[:2000])