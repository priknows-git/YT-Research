import http.cookiejar
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests
import yt_dlp
from youtube_transcript_api import YouTubeTranscriptApi

SEARCH_TIMEOUT = 18
TRANSCRIPT_SESSION = requests.Session()
TRANSCRIPT_SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
})
YOUTUBE_COOKIES_FILE = os.environ.get("YOUTUBE_COOKIES_FILE", "").strip()
if YOUTUBE_COOKIES_FILE and os.path.exists(YOUTUBE_COOKIES_FILE):
    try:
        jar = http.cookiejar.MozillaCookieJar(YOUTUBE_COOKIES_FILE)
        jar.load(ignore_discard=True, ignore_expires=True)
        TRANSCRIPT_SESSION.cookies.update(jar)
    except Exception:
        pass


def clean_text(text):
    if not text:
        return ""
    return re.sub(r"\s+", " ", str(text)).strip()


def normalize_video(entry, query):
    video_id = entry.get("id") or entry.get("url") or ""
    if video_id and "youtube" in str(video_id) and "v=" in str(video_id):
        video_id = str(video_id).split("v=", 1)[1].split("&", 1)[0]
    video_id = re.sub(r"[^A-Za-z0-9_-]", "", str(video_id))[:20]
    if not video_id:
        return None
    title = clean_text(entry.get("title") or "Untitled video")
    return {
        "video_id": video_id,
        "title": title,
        "url": entry.get("webpage_url") or "https://www.youtube.com/watch?v=" + video_id,
        "channel": clean_text(entry.get("channel") or entry.get("uploader") or "Unknown channel"),
        "duration": entry.get("duration"),
        "view_count": entry.get("view_count"),
        "published": entry.get("upload_date") or entry.get("release_date") or entry.get("timestamp"),
        "description": clean_text(entry.get("description") or ""),
        "query": query,
    }


def _search_one(query, limit):
    started = time.time()
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "extract_flat": True,
        "ignoreerrors": True,
        "socket_timeout": SEARCH_TIMEOUT,
        "noplaylist": True,
    }
    if YOUTUBE_COOKIES_FILE and os.path.exists(YOUTUBE_COOKIES_FILE):
        opts["cookiefile"] = YOUTUBE_COOKIES_FILE
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info("ytsearch%d:%s" % (limit, query), download=False)
        entries = info.get("entries") or []
        videos = []
        for entry in entries:
            if not entry:
                continue
            video = normalize_video(entry, query)
            if video:
                videos.append(video)
        return {"query": query, "videos": videos, "elapsed": round(time.time() - started, 2)}
    except Exception as exc:
        return {"query": query, "videos": [], "error": str(exc)[:240], "elapsed": round(time.time() - started, 2)}


def search_youtube(queries, limit=4):
    results = []
    with ThreadPoolExecutor(max_workers=min(2, max(1, len(queries)))) as pool:
        futures = [pool.submit(_search_one, query, limit) for query in queries]
        for future in as_completed(futures):
            results.append(future.result())
    return results



def fetch_transcript_entries(video_id):
    api = YouTubeTranscriptApi(http_client=TRANSCRIPT_SESSION)
    try:
        raw = api.fetch(video_id, languages=["en", "en-US", "en-GB"])
        return normalize_entries(raw), "transcript"
    except Exception as exc:
        return [], str(exc)[:240] or "unavailable"


def normalize_entries(raw):
    entries = []
    for item in raw or []:
        try:
            if isinstance(item, dict):
                raw_text = item.get("text", "")
                raw_start = item.get("start", 0)
                raw_duration = item.get("duration", 0)
            else:
                raw_text = getattr(item, "text", "")
                raw_start = getattr(item, "start", 0)
                raw_duration = getattr(item, "duration", 0)
            text = clean_text(raw_text)
            if not text:
                continue
            entries.append(
                {
                    "text": text,
                    "start": float(raw_start or 0),
                    "duration": float(raw_duration or 0),
                }
            )
        except Exception:
            continue
    return entries


def player_info(video):
    opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
        "socket_timeout": 12,
        "noplaylist": True,
        "extractor_args": {"youtube": {"player_client": ["android"]}},
    }
    if YOUTUBE_COOKIES_FILE and os.path.exists(YOUTUBE_COOKIES_FILE):
        opts["cookiefile"] = YOUTUBE_COOKIES_FILE
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(video["url"], download=False, process=False) or None
    except Exception:
        return None


def merge_player_metadata(video, info):
    if not info:
        return dict(video)
    enriched = dict(video)
    enriched.update(
        {
            "title": clean_text(info.get("title") or video.get("title")),
            "channel": clean_text(info.get("channel") or info.get("uploader") or video.get("channel")),
            "duration": info.get("duration") or video.get("duration"),
            "view_count": info.get("view_count") or video.get("view_count"),
            "published": info.get("upload_date") or video.get("published"),
            "description": clean_text(info.get("description") or video.get("description") or ""),
        }
    )
    return enriched


def choose_english_track(caption_map):
    if not caption_map:
        return None
    languages = [key for key in ("en", "en-US", "en-GB") if key in caption_map]
    languages.extend(key for key in caption_map if key.startswith("en") and key not in languages)
    for language in languages:
        tracks = caption_map.get(language) or []
        for track in tracks:
            if track.get("ext") == "json3" and track.get("url"):
                return track
    return None


def parse_json3_captions(data):
    entries = []
    for event in data.get("events") or []:
        segments = event.get("segs") or []
        text = clean_text("".join(segment.get("utf8", "") for segment in segments))
        if not text:
            continue
        entries.append(
            {
                "text": text,
                "start": float(event.get("tStartMs", 0) or 0) / 1000.0,
                "duration": float(event.get("dDurationMs", 0) or 0) / 1000.0,
            }
        )
    return entries


def fetch_signed_captions(info):
    if not info:
        return [], "player metadata unavailable"
    errors = []
    for caption_map in (info.get("subtitles") or {}, info.get("automatic_captions") or {}):
        track = choose_english_track(caption_map)
        if not track:
            continue
        try:
            response = TRANSCRIPT_SESSION.get(track["url"], timeout=15)
            if response.status_code != 200:
                errors.append("caption endpoint returned HTTP %s" % response.status_code)
                continue
            entries = parse_json3_captions(response.json())
            if entries:
                return entries, "transcript"
            errors.append("caption payload was empty")
        except Exception as exc:
            errors.append(str(exc)[:140])
    return [], "; ".join(errors[:2]) or "no English captions found"


def collect_video_evidence(video):
    enriched = dict(video)
    entries, status = fetch_transcript_entries(enriched["video_id"])
    if status == "transcript":
        compact_status = "transcript"
    elif "No transcripts" in status or "no transcripts" in status:
        compact_status = "no captions"
    else:
        compact_status = "metadata fallback"
    if compact_status != "transcript":
        info = player_info(enriched)
        enriched = merge_player_metadata(enriched, info)
        fallback_entries, fallback_status = fetch_signed_captions(info)
        if fallback_entries:
            entries = fallback_entries
            compact_status = "transcript"
            status = "transcript"
        elif fallback_status and compact_status == "metadata fallback":
            status = status + "; " + fallback_status
    enriched["transcript_entries"] = entries
    enriched["transcript_text"] = " ".join(entry["text"] for entry in entries)
    enriched["transcript_status"] = compact_status
    enriched["transcript_error"] = status if compact_status != "transcript" else ""
    enriched["transcript_chars"] = len(enriched["transcript_text"])
    return enriched
