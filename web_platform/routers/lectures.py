"""Chapter-based YouTube lecture discovery."""
import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import urlopen

from fastapi import APIRouter, HTTPException, Request
from database import db_cursor

router = APIRouter(prefix="/api/lectures", tags=["lectures"])
_cache = {}
_CACHE_SECONDS = 6 * 60 * 60


@router.get("/{subject}/{chapter}")
def chapter_lectures(request: Request, subject: str, chapter: str):
    if not request.session.get("user"):
        raise HTTPException(status_code=401, detail="Please sign in")
    if subject not in {"physics", "chemistry", "biology"}:
        raise HTTPException(status_code=404, detail="Unknown subject")
    with db_cursor() as cur:
        cur.execute("SELECT 1 FROM neet_pyqs WHERE lower(subject) = %s AND chapter = %s LIMIT 1", (subject, chapter))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Unknown chapter")
    key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not key:
        return {"status": "not_configured", "videos": []}
    cache_key = (subject, chapter)
    cached = _cache.get(cache_key)
    if cached and time.monotonic() - cached[0] < _CACHE_SECONDS:
        return {"status": "ok", "videos": cached[1]}
    params = urlencode({
        "part": "snippet", "type": "video", "q": f"{chapter} {subject} NEET one shot",
        "order": "viewCount", "videoEmbeddable": "true", "videoDuration": "long",
        "maxResults": 8, "regionCode": "IN", "key": key,
    })
    try:
        with urlopen("https://www.googleapis.com/youtube/v3/search?" + params, timeout=8) as response:
            data = json.load(response)
        videos = [{"id": item["id"]["videoId"], "title": item["snippet"]["title"],
                   "teacher": item["snippet"]["channelTitle"]}
                  for item in data.get("items", []) if item.get("id", {}).get("videoId") and item.get("snippet")]
    except (HTTPError, URLError, TimeoutError, ValueError, KeyError):
        return {"status": "unavailable", "videos": []}
    _cache[cache_key] = (time.monotonic(), videos)
    return {"status": "ok", "videos": videos}
