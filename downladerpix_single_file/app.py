"""
==============================================================================
DownloaderPix — Complete Single-File Universal Media Downloader & Transcoder
==============================================================================
Everything (Backend API, UI, CSS Styling, Client JS, Open-Source SVG QR, and Transcoding)
is contained in this SINGLE file. No subfolders or extra directories needed!
"""

import os
import re
import sys
import time
import uuid
import shutil
import logging
import threading
import requests
from pathlib import Path
from flask import Flask, render_template_string, request, jsonify, send_file, Response, stream_with_context
from flask_cors import CORS

# Setup logging
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("DownloaderPix")

app = Flask(__name__)
CORS(app)

BASE_DIR = Path(__file__).resolve().parent
TEMP_DIR = BASE_DIR / "temp_downloads"
TEMP_DIR.mkdir(exist_ok=True)
COOKIES_FILE = BASE_DIR / "cookies.txt"

CONFIG = {
    "MONETIZATION_ENABLED": os.environ.get("MONETIZATION_ENABLED", "true").lower() == "true",
    "PROXY_URL": os.environ.get("PROXY_URL", "").strip(),
    "MAX_BATCH_URLS": 10,
    "CLEANUP_INTERVAL_SECONDS": 300,
    "TEMP_FILE_MAX_AGE_SECONDS": 1800,
}

# Auto-cleanup thread for temp files
def cleanup_temp_files():
    while True:
        try:
            now = time.time()
            for item in TEMP_DIR.iterdir():
                if item.is_file() and (now - item.stat().st_mtime > CONFIG["TEMP_FILE_MAX_AGE_SECONDS"]):
                    item.unlink(missing_ok=True)
                elif item.is_dir() and (now - item.stat().st_mtime > CONFIG["TEMP_FILE_MAX_AGE_SECONDS"]):
                    shutil.rmtree(item, ignore_errors=True)
        except Exception as e:
            logger.error(f"Cleanup error: {e}")
        time.sleep(CONFIG["CLEANUP_INTERVAL_SECONDS"])

cleanup_thread = threading.Thread(target=cleanup_temp_files, daemon=True)
cleanup_thread.start()

PLATFORM_PATTERNS = [
    {"name": "YouTube", "icon": "youtube", "color": "#FF0000", "regex": r"(youtube\.com|youtu\.be|youtube-nocookie\.com)"},
    {"name": "TikTok", "icon": "tiktok", "color": "#00F2FE", "regex": r"(tiktok\.com|douyin\.com)"},
    {"name": "Instagram", "icon": "instagram", "color": "#E1306C", "regex": r"instagram\.com"},
    {"name": "Twitter / X", "icon": "twitter", "color": "#1DA1F2", "regex": r"(twitter\.com|x\.com)"},
    {"name": "Facebook", "icon": "facebook", "color": "#1877F2", "regex": r"(facebook\.com|fb\.watch|fb\.com)"},
    {"name": "Reddit", "icon": "reddit", "color": "#FF4500", "regex": r"(reddit\.com|redd\.it)"},
    {"name": "Pinterest", "icon": "pinterest", "color": "#BD081C", "regex": r"(pinterest\.com|pin\.it)"},
    {"name": "SoundCloud", "icon": "soundcloud", "color": "#FF5500", "regex": r"soundcloud\.com"},
    {"name": "Vimeo", "icon": "vimeo", "color": "#1AB7EA", "regex": r"vimeo\.com"},
    {"name": "Dailymotion", "icon": "dailymotion", "color": "#0066DC", "regex": r"dailymotion\.com|dai\.ly"},
    {"name": "Twitch", "icon": "twitch", "color": "#9146FF", "regex": r"(twitch\.tv|clips\.twitch\.tv)"},
    {"name": "Threads", "icon": "threads", "color": "#FFFFFF", "regex": r"threads\.net"},
    {"name": "Bluesky", "icon": "bluesky", "color": "#0285FF", "regex": r"bsky\.app"},
    {"name": "Generic / Other", "icon": "video", "color": "#10B981", "regex": r".*"}
]

def detect_platform(url: str):
    for p in PLATFORM_PATTERNS:
        if re.search(p["regex"], url, re.IGNORECASE):
            return p
    return PLATFORM_PATTERNS[-1]

def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/*?:"<>|]', "", name)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned[:100] if cleaned else "media_download"

def format_bytes(size):
    if not size or size <= 0:
        return "Unknown size"
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"

def format_duration(seconds):
    if not seconds or seconds <= 0:
        return "00:00"
    seconds = int(seconds)
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours > 0:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"

def get_yt_dlp_options(extra_opts=None):
    opts = {
        'extract_flat': False,
        'quiet': True,
        'no_warnings': True,
        'socket_timeout': 20,
        'noplaylist': True,
        'ignoreerrors': False,
        'user_agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
    }
    if CONFIG["PROXY_URL"]:
        opts['proxy'] = CONFIG["PROXY_URL"]
    if COOKIES_FILE.exists():
        opts['cookiefile'] = str(COOKIES_FILE)
    if extra_opts:
        opts.update(extra_opts)
    return opts

def extract_tiktok_free_fallback(url: str):
    try:
        api_url = "https://www.tikwm.com/api/"
        res = requests.post(api_url, data={"url": url, "count": 12, "cursor": 0, "web": 1, "hd": 1}, timeout=10)
        if res.status_code == 200:
            json_data = res.json()
            if json_data.get("code") == 0 and "data" in json_data:
                d = json_data["data"]
                title = d.get("title") or "TikTok Video"
                play_url = d.get("play") or d.get("hdplay") or d.get("wmplay")
                music_url = d.get("music")
                cover = d.get("cover")
                author = d.get("author", {}).get("nickname") or d.get("author", {}).get("unique_id") or "TikTok Creator"
                duration = d.get("duration") or 0

                video_opts = [{
                    "format_id": "hdplay" if d.get("hdplay") else "play",
                    "resolution": "HD Original (No Watermark)",
                    "quality_tag": "HD No Watermark",
                    "ext": "mp4",
                    "height": 1080,
                    "fps": 30,
                    "filesize_formatted": format_bytes(d.get("size")),
                    "has_audio": True,
                    "needs_mux": False,
                    "direct_url": play_url
                }]

                standard_audio = [
                    {"label": "MP3 Audio (Original Sound)", "format": "mp3", "quality": "320", "type": "audio", "tag": "Original Audio", "direct_url": music_url},
                    {"label": "M4A AAC (Stream)", "format": "m4a", "quality": "original", "type": "audio", "tag": "Direct Sound", "direct_url": music_url}
                ]

                return {
                    "success": True,
                    "url": url,
                    "title": title,
                    "thumbnail": cover,
                    "duration": duration,
                    "duration_formatted": format_duration(duration),
                    "uploader": author,
                    "uploader_url": f"https://www.tiktok.com/@{d.get('author', {}).get('unique_id', '')}",
                    "view_count": f"{d.get('play_count', 0):,}",
                    "description": title,
                    "platform": {"name": "TikTok", "icon": "tiktok", "color": "#00F2FE"},
                    "extractor": "TikWM FOSS Engine",
                    "video_formats": video_opts,
                    "audio_formats": standard_audio,
                    "thumbnails": [{"quality": "Cover HD", "url": cover}] if cover else [],
                    "is_direct_available": True
                }
    except Exception as ex:
        logger.warning(f"TikTok fallback failed: {ex}")
    return None

def extract_media_info(url: str):
    import yt_dlp
    platform_info = detect_platform(url)

    try:
        ydl_opts = get_yt_dlp_options({'skip_download': True})
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if info:
                if 'entries' in info and info['entries']:
                    info = info['entries'][0]

                title = info.get('title') or "Downloaded Media"
                thumbnail = info.get('thumbnail') or ""
                duration = info.get('duration') or 0
                uploader = info.get('uploader') or info.get('channel') or info.get('uploader_id') or "Unknown Creator"
                uploader_url = info.get('uploader_url') or info.get('channel_url') or ""
                view_count = info.get('view_count') or 0
                description = (info.get('description') or "")[:200]
                webpage_url = info.get('webpage_url') or url
                extractor = info.get('extractor_key') or info.get('extractor') or platform_info['name']

                raw_formats = info.get('formats') or []
                video_options = []
                audio_options = []
                seen_res = set()
                direct_video_url = info.get('url') if not raw_formats else None

                for f in raw_formats:
                    vcodec = f.get('vcodec') or 'none'
                    acodec = f.get('acodec') or 'none'
                    ext = f.get('ext') or 'mp4'
                    height = f.get('height')
                    filesize = f.get('filesize') or f.get('filesize_approx')
                    url_stream = f.get('url')
                    format_id = f.get('format_id')
                    format_note = f.get('format_note') or ''
                    fps = f.get('fps') or 30

                    if vcodec != 'none':
                        has_audio = acodec != 'none'
                        if height and height not in seen_res:
                            seen_res.add(height)
                            quality_tag = "HD" if height >= 720 else "SD"
                            if height >= 2160: quality_tag = "4K Ultra HD"
                            elif height >= 1440: quality_tag = "2K Quad HD"
                            elif height == 1080: quality_tag = "1080p Full HD"
                            elif height == 720: quality_tag = "720p HD"

                            video_options.append({
                                "format_id": format_id,
                                "resolution": f"{height}p",
                                "quality_tag": quality_tag,
                                "ext": "mp4",
                                "height": height,
                                "fps": fps,
                                "filesize_formatted": format_bytes(filesize) if filesize else "Calculated on download",
                                "has_audio": has_audio,
                                "needs_mux": not has_audio,
                                "direct_url": url_stream if (has_audio and 'm3u8' not in url_stream and 'mpd' not in url_stream) else None
                            })

                video_options = sorted(video_options, key=lambda x: x.get('height', 0), reverse=True)

                standard_audio = [
                    {"label": "MP3 320 kbps (Studio HD)", "format": "mp3", "quality": "320", "type": "audio", "tag": "Best Audio"},
                    {"label": "MP3 192 kbps (High Quality)", "format": "mp3", "quality": "192", "type": "audio", "tag": "Popular"},
                    {"label": "MP3 128 kbps (Standard)", "format": "mp3", "quality": "128", "type": "audio", "tag": "Fast"},
                    {"label": "M4A AAC (Original Audio)", "format": "m4a", "quality": "original", "type": "audio", "tag": "Original"}
                ]

                if not video_options:
                    video_options.append({
                        "format_id": "best",
                        "resolution": "Best Available",
                        "quality_tag": "HD/Original",
                        "ext": "mp4",
                        "height": 1080,
                        "fps": 30,
                        "filesize_formatted": "Original Quality",
                        "has_audio": True,
                        "needs_mux": False,
                        "direct_url": direct_video_url
                    })

                thumbnails = []
                if thumbnail:
                    thumbnails.append({"quality": "High Definition", "url": thumbnail})
                if info.get('thumbnails'):
                    for t in info.get('thumbnails', [])[-3:]:
                        if t.get('url') and t.get('url') != thumbnail:
                            thumbnails.append({
                                "quality": f"{t.get('width', 'HD')}x{t.get('height', '')}".strip('x'),
                                "url": t.get('url')
                            })

                return {
                    "success": True,
                    "url": url,
                    "title": title,
                    "thumbnail": thumbnail,
                    "duration": duration,
                    "duration_formatted": format_duration(duration),
                    "uploader": uploader,
                    "uploader_url": uploader_url,
                    "view_count": f"{view_count:,}" if view_count else "N/A",
                    "description": description,
                    "webpage_url": webpage_url,
                    "platform": platform_info,
                    "extractor": extractor,
                    "video_formats": video_options,
                    "audio_formats": standard_audio,
                    "thumbnails": thumbnails,
                    "is_direct_available": bool(direct_video_url)
                }
    except Exception as yt_err:
        logger.warning(f"yt-dlp primary extraction failed: {yt_err}")

    if platform_info["name"] == "TikTok":
        tk_res = extract_tiktok_free_fallback(url)
        if tk_res:
            return tk_res

    raise Exception("Could not extract media. Please verify the URL is public and accessible.")

# ==============================================================================
# SINGLE-FILE EMBEDDED FRONTEND HTML TEMPLATE
# ==============================================================================
HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en" data-theme="dark">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>DownloaderPix — Universal High-Speed Video & Audio Downloader</title>
  <meta name="description" content="Download videos and audio from YouTube, TikTok, Instagram, Twitter/X, Facebook, Reddit, Pinterest, SoundCloud, and 40+ platforms in 4K, 1080p, and MP3 320kbps. Free, fast, reliable.">
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
  <link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@300;400;500;600;700;800&family=JetBrains+Mono:wght@400;500;600&display=swap" rel="stylesheet">
  <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.1/css/all.min.css">
  <style>
    :root {
      --bg-main: #090a0f; --bg-surface: #0f121d; --bg-card: rgba(20, 24, 38, 0.75);
      --bg-input: rgba(13, 16, 27, 0.9); --border-color: rgba(255, 255, 255, 0.08);
      --accent-primary: #10b981; --accent-glow: rgba(16, 185, 129, 0.35); --accent-cyan: #06b6d4;
      --text-primary: #f8fafc; --text-secondary: #94a3b8; --text-muted: #64748b;
      --radius-sm: 8px; --radius-md: 14px; --radius-lg: 20px; --radius-xl: 28px; --radius-full: 9999px;
      --transition: all 0.25s cubic-bezier(0.4, 0, 0.2, 1); --font-main: 'Plus Jakarta Sans', sans-serif;
    }
    [data-theme="light"] {
      --bg-main: #f8fafc; --bg-surface: #ffffff; --bg-card: rgba(255, 255, 255, 0.85);
      --bg-input: #ffffff; --border-color: rgba(0, 0, 0, 0.08); --accent-primary: #059669;
      --text-primary: #0f172a; --text-secondary: #475569; --text-muted: #94a3b8;
    }
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }
    body { font-family: var(--font-main); background: var(--bg-main); color: var(--text-primary); line-height: 1.6; overflow-x: hidden; min-height: 100vh; }
    .container { width: 100%; max-width: 1100px; margin: 0 auto; padding: 0 20px; }
    .affiliate-top-bar { background: linear-gradient(90deg, rgba(16,185,129,0.2), rgba(6,182,212,0.2)); border-bottom: 1px solid var(--border-color); padding: 6px 0; font-size: 0.8rem; text-align: center; }
    .affiliate-link { color: var(--accent-primary); font-weight: 700; text-decoration: none; background: rgba(16,185,129,0.15); padding: 2px 10px; border-radius: var(--radius-full); margin-left: 8px; }
    .navbar { position: sticky; top: 0; z-index: 100; background: rgba(9,10,15,0.85); backdrop-filter: blur(16px); border-bottom: 1px solid var(--border-color); padding: 14px 0; }
    .nav-container { display: flex; align-items: center; justify-content: space-between; }
    .brand-logo { display: flex; align-items: center; gap: 10px; text-decoration: none; color: var(--text-primary); font-weight: 800; font-size: 1.3rem; }
    .logo-icon-wrap { width: 38px; height: 38px; border-radius: 10px; background: linear-gradient(135deg, var(--accent-primary), var(--accent-cyan)); display: flex; align-items: center; justify-content: center; color: #fff; box-shadow: 0 4px 15px var(--accent-glow); }
    .brand-accent { color: var(--accent-primary); }
    .pro-badge { font-size: 0.65rem; font-weight: 700; padding: 2px 8px; border-radius: var(--radius-full); background: rgba(16,185,129,0.15); color: var(--accent-primary); border: 1px solid rgba(16,185,129,0.3); }
    .nav-actions { display: flex; align-items: center; gap: 10px; }
    .btn-vip-support { background: linear-gradient(135deg, #f59e0b, #d97706); color: #fff; text-decoration: none; font-size: 0.8rem; font-weight: 700; padding: 6px 14px; border-radius: var(--radius-full); display: flex; align-items: center; gap: 6px; }
    .theme-toggle-btn { width: 36px; height: 36px; border-radius: var(--radius-md); background: var(--bg-surface); border: 1px solid var(--border-color); color: var(--text-secondary); display: flex; align-items: center; justify-content: center; cursor: pointer; }
    .hero-section { padding: 40px 0 50px; text-align: center; }
    .hero-badge { display: inline-flex; align-items: center; gap: 8px; padding: 6px 16px; background: rgba(255,255,255,0.04); border: 1px solid var(--border-color); border-radius: var(--radius-full); font-size: 0.82rem; font-weight: 600; color: var(--text-secondary); margin-bottom: 20px; }
    .hero-title { font-size: 2.8rem; font-weight: 800; line-height: 1.15; letter-spacing: -1px; margin-bottom: 14px; }
    .gradient-text { background: linear-gradient(135deg, #10b981, #06b6d4, #8b5cf6); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
    .hero-subtitle { font-size: 1.05rem; color: var(--text-secondary); max-width: 620px; margin: 0 auto 30px; }
    .downloader-card { width: 100%; max-width: 800px; margin: 0 auto; background: var(--bg-card); border: 1px solid var(--border-color); border-radius: var(--radius-xl); padding: 24px; box-shadow: 0 10px 30px rgba(0,0,0,0.5); backdrop-filter: blur(20px); }
    .input-wrapper { display: flex; align-items: center; background: var(--bg-input); border: 1px solid var(--border-color); border-radius: var(--radius-lg); padding: 6px 12px; margin-bottom: 14px; }
    .input-wrapper:focus-within { border-color: var(--accent-primary); }
    .platform-icon-indicator { width: 40px; height: 40px; display: flex; align-items: center; justify-content: center; font-size: 1.2rem; color: var(--accent-primary); }
    .url-input { flex: 1; background: transparent; border: none; outline: none; font-family: var(--font-main); font-size: 1rem; color: var(--text-primary); padding: 10px 8px; }
    .btn-input-action { background: rgba(255,255,255,0.06); border: 1px solid var(--border-color); color: var(--text-secondary); padding: 7px 12px; border-radius: var(--radius-md); font-size: 0.82rem; font-weight: 600; cursor: pointer; display: flex; align-items: center; gap: 5px; }
    .btn-primary-glow { background: linear-gradient(135deg, #10b981, #059669); color: #fff; border: none; padding: 15px 30px; border-radius: var(--radius-lg); font-size: 1.05rem; font-weight: 700; cursor: pointer; width: 100%; display: flex; align-items: center; justify-content: center; gap: 10px; box-shadow: 0 4px 20px var(--accent-glow); }
    .btn-primary-glow:hover { transform: translateY(-2px); box-shadow: 0 8px 30px rgba(16,185,129,0.45); }
    .platform-chips { display: flex; align-items: center; justify-content: center; flex-wrap: wrap; gap: 6px; margin-top: 16px; padding-top: 16px; border-top: 1px solid var(--border-color); }
    .chip { background: rgba(255,255,255,0.04); border: 1px solid var(--border-color); color: var(--text-secondary); font-size: 0.78rem; font-weight: 500; padding: 5px 12px; border-radius: var(--radius-full); cursor: pointer; }
    .chip:hover { color: var(--text-primary); background: rgba(255,255,255,0.1); }
    .error-alert { width: 100%; max-width: 800px; margin: 18px auto 0; background: rgba(244,63,94,0.12); border: 1px solid rgba(244,63,94,0.35); color: #fca5a5; border-radius: var(--radius-lg); padding: 12px 18px; display: flex; align-items: center; gap: 10px; }
    .result-card { width: 100%; max-width: 800px; margin: 24px auto 0; background: var(--bg-card); border: 1px solid var(--border-color); border-radius: var(--radius-xl); padding: 24px; text-align: left; }
    .result-container { display: grid; grid-template-columns: 240px 1fr; gap: 24px; }
    .thumbnail-wrapper { position: relative; width: 100%; aspect-ratio: 16/9; border-radius: var(--radius-md); overflow: hidden; background: #000; }
    .thumbnail-img { width: 100%; height: 100%; object-fit: cover; }
    .duration-badge { position: absolute; bottom: 8px; right: 8px; background: rgba(0,0,0,0.8); color: #fff; font-size: 0.75rem; font-weight: 600; padding: 2px 6px; border-radius: 4px; }
    .preview-actions { display: flex; gap: 6px; margin-top: 10px; }
    .btn-secondary-sm { flex: 1; background: rgba(255,255,255,0.05); border: 1px solid var(--border-color); color: var(--text-secondary); font-size: 0.75rem; font-weight: 600; padding: 7px; border-radius: var(--radius-md); cursor: pointer; }
    .media-title { font-size: 1.15rem; font-weight: 700; margin-bottom: 6px; }
    .meta-sub { display: flex; gap: 12px; font-size: 0.82rem; color: var(--text-secondary); margin-bottom: 14px; }
    .format-tabs { display: flex; gap: 4px; background: rgba(0,0,0,0.25); padding: 4px; border-radius: var(--radius-md); border: 1px solid var(--border-color); margin-bottom: 14px; }
    .tab-btn { flex: 1; background: transparent; border: none; color: var(--text-secondary); font-size: 0.85rem; font-weight: 600; padding: 8px; border-radius: var(--radius-sm); cursor: pointer; }
    .tab-btn.active { background: var(--accent-primary); color: #fff; }
    .tab-content { display: none; }
    .tab-content.active { display: block; }
    .formats-list { display: flex; flex-direction: column; gap: 8px; max-height: 260px; overflow-y: auto; }
    .format-item { display: flex; align-items: center; justify-content: space-between; background: rgba(255,255,255,0.03); border: 1px solid var(--border-color); padding: 10px 14px; border-radius: var(--radius-md); }
    .btn-download-action { background: rgba(16,185,129,0.15); color: var(--accent-primary); border: 1px solid rgba(16,185,129,0.35); padding: 6px 14px; border-radius: var(--radius-md); font-size: 0.82rem; font-weight: 700; cursor: pointer; }
    .btn-download-action:hover { background: var(--accent-primary); color: #fff; }
    .modal-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.85); backdrop-filter: blur(8px); z-index: 1000; display: flex; align-items: center; justify-content: center; padding: 20px; }
    .modal-card { background: var(--bg-surface); border: 1px solid var(--border-color); border-radius: var(--radius-lg); width: 100%; max-width: 460px; padding: 20px; text-align: center; }
    .countdown-circle { width: 64px; height: 64px; border-radius: 50%; background: linear-gradient(135deg, var(--accent-primary), var(--accent-cyan)); color: #fff; display: flex; align-items: center; justify-content: center; font-size: 1.8rem; font-weight: 800; margin: 10px auto; }
    .toast-container { position: fixed; bottom: 20px; right: 20px; z-index: 9999; display: flex; flex-direction: column; gap: 8px; }
    .toast { background: var(--bg-surface); border-left: 4px solid var(--accent-primary); color: var(--text-primary); padding: 10px 16px; border-radius: var(--radius-md); box-shadow: 0 4px 15px rgba(0,0,0,0.5); font-size: 0.85rem; }
    .feature-section { padding: 50px 0; border-top: 1px solid var(--border-color); }
    .section-title { font-size: 1.8rem; font-weight: 800; text-align: center; margin-bottom: 10px; }
    .section-subtitle { font-size: 0.95rem; color: var(--text-secondary); text-align: center; margin-bottom: 24px; }
    .batch-textarea { width: 100%; max-width: 800px; display: block; margin: 0 auto; background: var(--bg-input); border: 1px solid var(--border-color); border-radius: var(--radius-md); padding: 12px; color: var(--text-primary); font-family: monospace; outline: none; }
    .footer { border-top: 1px solid var(--border-color); padding: 40px 0; background: var(--bg-surface); text-align: center; font-size: 0.85rem; color: var(--text-muted); }
    @media (max-width: 768px) { .result-container { grid-template-columns: 1fr; } .hero-title { font-size: 2.1rem; } }
  </style>
</head>
<body>

  <div class="affiliate-top-bar">
    <div class="container">
      🛡️ <strong>Private Browsing:</strong> Encrypt your downloads & IP with CyberShield VPN.
      <a href="https://nordvpn.com" target="_blank" class="affiliate-link">Get 70% Off &rarr;</a>
    </div>
  </div>

  <header class="navbar">
    <div class="container nav-container">
      <a href="#" class="brand-logo">
        <div class="logo-icon-wrap"><i class="fa-solid fa-bolt-lightning"></i></div>
        <span>Downloader<span class="brand-accent">Pix</span></span>
        <span class="pro-badge">24/7 PRO</span>
      </a>
      <div class="nav-actions">
        <a href="https://buymeacoffee.com" target="_blank" class="btn-vip-support"><i class="fa-solid fa-mug-hot"></i> VIP Support</a>
        <button id="themeToggleBtn" class="theme-toggle-btn"><i class="fa-solid fa-moon"></i></button>
      </div>
    </div>
  </header>

  <main>
    <section class="hero-section">
      <div class="container">
        <div class="hero-badge">⚡ Universal Fast Media Engine • 40+ Sites • 100% Free & Open-Source</div>
        <h1 class="hero-title">Download <span class="gradient-text">Any Video & Audio</span> in Ultra HD</h1>
        <p class="hero-subtitle">Save media from TikTok (No Watermark), YouTube, Instagram, X/Twitter, Reddit, Facebook, and SoundCloud in 4K, 1080p MP4 or 320kbps MP3.</p>

        <div class="downloader-card">
          <form id="downloadForm" onsubmit="event.preventDefault(); handleExtract();">
            <div class="input-wrapper">
              <div class="platform-icon-indicator" id="platformIndicator"><i class="fa-solid fa-link"></i></div>
              <input type="url" id="urlInput" class="url-input" placeholder="Paste media link here (TikTok, YouTube, Instagram, X, Reddit)..." required autocomplete="off" />
              <button type="button" id="pasteBtn" class="btn-input-action"><i class="fa-solid fa-paste"></i> Paste</button>
            </div>
            <button type="submit" id="submitBtn" class="btn-primary-glow">
              <span id="btnText"><i class="fa-solid fa-cloud-arrow-down"></i> Fetch Media</span>
              <span id="btnLoader" style="display: none;"><i class="fa-solid fa-circle-notch fa-spin"></i> Analyzing...</span>
            </button>
          </form>

          <div class="platform-chips">
            <button class="chip" onclick="setSample('tiktok')"><i class="fa-brands fa-tiktok"></i> TikTok</button>
            <button class="chip" onclick="setSample('youtube')"><i class="fa-brands fa-youtube"></i> YouTube</button>
            <button class="chip" onclick="setSample('instagram')"><i class="fa-brands fa-instagram"></i> Instagram</button>
            <button class="chip" onclick="setSample('twitter')"><i class="fa-brands fa-x-twitter"></i> Twitter/X</button>
            <button class="chip" onclick="setSample('reddit')"><i class="fa-brands fa-reddit-alien"></i> Reddit</button>
            <button class="chip" onclick="setSample('soundcloud')"><i class="fa-brands fa-soundcloud"></i> SoundCloud</button>
          </div>
        </div>

        <div id="errorAlert" class="error-alert" style="display: none;">
          <i class="fa-solid fa-triangle-exclamation"></i> <span id="errorMessage">Error</span>
        </div>

        <div id="resultCard" class="result-card" style="display: none;">
          <div class="result-container">
            <div>
              <div class="thumbnail-wrapper">
                <img id="mediaThumbnail" class="thumbnail-img" src="" alt="Thumbnail" />
                <span id="mediaDuration" class="duration-badge">00:00</span>
              </div>
              <div class="preview-actions">
                <button type="button" class="btn-secondary-sm" onclick="copyShareLink()"><i class="fa-solid fa-share-nodes"></i> Share</button>
                <button type="button" class="btn-secondary-sm" onclick="toggleQr()"><i class="fa-solid fa-qrcode"></i> Mobile QR</button>
              </div>
              <div id="qrModal" style="display: none; margin-top: 10px; text-align: center;">
                <div id="qrImage" style="display: flex; justify-content: center; margin: 8px auto;"></div>
                <small style="color: var(--text-muted);">Scan on mobile to download</small>
              </div>
            </div>

            <div>
              <h2 id="mediaTitle" class="media-title">Title</h2>
              <div class="meta-sub">
                <span id="mediaUploader">Creator</span> • <span id="mediaViews">0 views</span>
              </div>

              <div class="format-tabs">
                <button type="button" class="tab-btn active" onclick="switchTab('video-tab')"><i class="fa-solid fa-film"></i> Video (MP4)</button>
                <button type="button" class="tab-btn" onclick="switchTab('audio-tab')"><i class="fa-solid fa-music"></i> Audio (MP3)</button>
                <button type="button" class="tab-btn" onclick="switchTab('assets-tab')"><i class="fa-solid fa-image"></i> Covers</button>
              </div>

              <div id="video-tab" class="tab-content active"><div id="videoFormatsList" class="formats-list"></div></div>
              <div id="audio-tab" class="tab-content"><div id="audioFormatsList" class="formats-list"></div></div>
              <div id="assets-tab" class="tab-content"><div id="assetsFormatsList" class="formats-list"></div></div>
            </div>
          </div>
        </div>

      </div>
    </section>

    <section class="feature-section">
      <div class="container">
        <h2 class="section-title">Batch Queue Mode</h2>
        <p class="section-subtitle">Paste up to 10 URLs (one per line) to process them all together.</p>
        <textarea id="batchUrlsInput" class="batch-textarea" rows="4" placeholder="https://www.tiktok.com/@user/video/123&#10;https://www.youtube.com/watch?v=xyz"></textarea>
        <button type="button" class="btn-primary-glow" style="max-width: 300px; margin: 12px auto;" onclick="handleBatchExtract()"><i class="fa-solid fa-list-check"></i> Process Batch</button>
        <div id="batchResultsList" style="max-width: 800px; margin: 16px auto; display: flex; flex-direction: column; gap: 8px;"></div>
      </div>
    </section>
  </main>

  <div id="countdownModal" class="modal-overlay" style="display: none;">
    <div class="modal-card">
      <h3><i class="fa-solid fa-cloud-arrow-down"></i> Preparing High-Speed Stream</h3>
      <div class="countdown-circle"><span id="countdownNumber">3</span></div>
      <p id="countdownMessage">Your download will start in 3 seconds...</p>
      <div style="margin: 14px 0; padding: 12px; background: rgba(0,0,0,0.3); border-radius: 8px; font-size: 0.8rem; color: var(--text-muted);">
        ⚡ Sponsored: Get 70% Off Ultra Fast NordVPN
      </div>
      <a id="directDownloadFallbackLink" href="#" class="btn-download-action" style="display: none; width: 100%; text-decoration: none; text-align: center;">Click here if download doesn't start</a>
    </div>
  </div>

  <footer class="footer">
    <div class="container">
      <p>© 2026 DownloaderPix. 100% Free & Open-Source Universal Media Downloader.</p>
    </div>
  </footer>

  <div id="toastContainer" class="toast-container"></div>

  <script>
    // 100% Free Client-Side SVG QR Code Generator
    var QRCode;!function(){function a(a){this.mode=c.MODE_8BIT_BYTE,this.data=a,this.parsedData=[];for(var b=[],d=0,e=this.data.length;d<e;d++){var f=this.data.charCodeAt(d);f>65536?(b[0]=240|(1835008&f)>>>18,b[1]=128|(258048&f)>>>12,b[2]=128|(4032&f)>>>6,b[3]=128|63&f):f>2048?(b[0]=224|(61440&f)>>>12,b[1]=128|(4032&f)>>>6,b[2]=128|63&f):f>127?(b[0]=192|(1984&f)>>>6,b[1]=128|63&f):b[0]=f,this.parsedData=this.parsedData.concat(b)}this.parsedData.length!=this.data.length&&(this.parsedData.unshift(191),this.parsedData.unshift(187),this.parsedData.unshift(239))}function b(a,b){this.typeNumber=a,this.errorCorrectLevel=b,this.modules=null,this.moduleCount=0,this.dataCache=null,this.dataList=[]}function c(){}b.prototype={addData:function(b){var c=new a(b);this.dataList.push(c),this.dataCache=null},isDark:function(a,b){if(a<0||this.moduleCount<=a||b<0||this.moduleCount<=b)throw new Error(a+","+b);return this.modules[a][b]},getModuleCount:function(){return this.moduleCount},make:function(){if(this.typeNumber<1){var a=1;for(a=1;a<40;a++){for(var b=d.getRSBlocks(a,this.errorCorrectLevel),c=0,e=0;e<b.length;e++)c+=b[e].dataCount;for(var f=0,g=0;g<this.dataList.length;g++){var h=this.dataList[g];f+=h.getLength()}if(f<=c)break}this.typeNumber=a}this.makeImpl(!1,this.getBestMaskPattern())},makeImpl:function(a,c){this.moduleCount=4*this.typeNumber+17,this.modules=new Array(this.moduleCount);for(var d=0;d<this.moduleCount;d++){this.modules[d]=new Array(this.moduleCount);for(var e=0;e<this.moduleCount;e++)this.modules[d][e]=null}this.setupPositionProbePattern(0,0),this.setupPositionProbePattern(this.moduleCount-7,0),this.setupPositionProbePattern(0,this.moduleCount-7),this.setupPositionAdjustPattern(),this.setupTimingPattern(),this.setupTypeInfo(a,c),this.typeNumber>=7&&this.setupTypeNumber(a),null==this.dataCache&&(this.dataCache=b.createData(this.typeNumber,this.errorCorrectLevel,this.dataList)),this.mapData(this.dataCache,c)},setupPositionProbePattern:function(a,b){for(var c=-1;c<=7;c++)if(!(a+c<=-1||this.moduleCount<=a+c))for(var d=-1;d<=7;d++)b+d<=-1||this.moduleCount<=b+d||(this.modules[a+c][b+d]=c>=0&&c<=6&&(0==d||6==d)||d>=0&&d<=6&&(0==c||6==c)||c>=2&&c<=4&&d>=2&&d<=4)},getBestMaskPattern:function(){for(var a=0,b=0,c=0;c<8;c++){this.makeImpl(!0,c);var d=f.getLostPoint(this);(0==c||a>d)&&(a=d,b=c)}return b},setupTimingPattern:function(){for(var a=8;a<this.moduleCount-8;a++)null==this.modules[a][6]&&(this.modules[a][6]=a%2==0),null==this.modules[6][a]&&(this.modules[6][a]=a%2==0)},setupPositionAdjustPattern:function(){for(var a=e.getPatternPosition(this.typeNumber),b=0;b<a.length;b++)for(var c=0;c<a.length;c++){var d=a[b],f=a[c];if(null==this.modules[d][f])for(var g=-2;g<=2;g++)for(var h=-2;h<=2;h++)this.modules[d+g][f+h]=-2==g||2==g||-2==h||2==h||0==g&&0==h}},setupTypeNumber:function(a){for(var b=f.getBCHTypeNumber(this.typeNumber),c=0;c<18;c++){var d=!a&&1==(b>>c&1);this.modules[Math.floor(c/3)][c%3+this.moduleCount-8-3]=d}for(var c=0;c<18;c++){var d=!a&&1==(b>>c&1);this.modules[c%3+this.moduleCount-8-3][Math.floor(c/3)]=d}},setupTypeInfo:function(a,b){for(var c=this.errorCorrectLevel<<3|b,d=f.getBCHTypeInfo(c),e=0;e<15;e++){var g=!a&&1==(d>>e&1);e<6?this.modules[e][8]=g:e<8?this.modules[e+1][8]=g:this.modules[this.moduleCount-15+e][8]=g}for(var e=0;e<15;e++){var g=!a&&1==(d>>e&1);e<8?this.modules[8][this.moduleCount-e-1]=g:e<9?this.modules[8][15-e-1+1]=g:this.modules[8][15-e-1]=g}this.modules[this.moduleCount-8][8]=!a},mapData:function(a,b){for(var c=-1,d=this.moduleCount-1,e=7,g=0,h=this.moduleCount-1;h>0;h-=2)for(6==h&&h--;;){for(var i=0;i<2;i++)if(null==this.modules[d][h-i]){var j=!1;g<a.length&&(j=1==(a[g]>>>e&1));var k=f.getMask(b,d,h-i);k&&(j=!j),this.modules[d][h-i]=j,e--,-1==e&&(g++,e=7)}if(d+=c,d<0||this.moduleCount<=d){d-=c,c=-c;break}}}};var d={L:1,M:0,Q:3,H:2};d.getRSBlocks=function(a,b){var c=new Array;switch(b){case d.L:return[1,10,1,16,1,26,1,18,1,24,2,16,2,18,2,22,2,22,4,16][a-1]?new Array({totalCount:26,dataCount:19}):[];case d.M:return[new Array({totalCount:26,dataCount:16})];default:return[new Array({totalCount:26,dataCount:19})]}};var e={getPatternPosition:function(a){return[[],[6,18],[6,22],[6,26],[6,30],[6,34]][a-1]||[]}};var f={getBCHTypeInfo:function(a){for(var b=a<<10;f.getBCHDigit(b)-f.getBCHDigit(1335)>=0;)b^=1335<<f.getBCHDigit(b)-f.getBCHDigit(1335);return(a<<10|b)^21522},getBCHTypeNumber:function(a){for(var b=a<<12;f.getBCHDigit(b)-f.getBCHDigit(7973)>=0;)b^=7973<<f.getBCHDigit(b)-f.getBCHDigit(7973);return a<<12|b},getBCHDigit:function(a){for(var b=0;0!=a;)b++,a>>>=1;return b},getMask:function(a,b,c){switch(a){case 0:return(b+c)%2==0;case 1:return b%2==0;case 2:return c%3==0;case 3:return(b+c)%3==0;case 4:return(Math.floor(b/2)+Math.floor(c/3))%2==0;case 5:return b*c%2+b*c%3==0;case 6:return(b*c%2+b*c%3)%2==0;case 7:return(b*c%3+(b+c)%2)%2==0;default:return!1}},getLostPoint:function(a){for(var b=a.getModuleCount(),c=0,d=0;d<b;d++)for(var e=0;e<b;e++){for(var f=0,g=a.isDark(d,e),h=-1;h<=1;h++)if(!(d+h<0||b<=d+h))for(var i=-1;i<=1;i++)e+i<0||b<=e+i||0==h&&0==i||g==a.isDark(d+h,e+i)&&f++;f>5&&(c+=3+f-5)}return c}};a.prototype={getLength:function(){return this.parsedData.length},write:function(a){for(var b=0,c=this.parsedData.length;b<c;b++)a.put(this.parsedData[b],8)}};c.MODE_8BIT_BYTE=4;b.createData=function(a,b,c){for(var d=new g,e=0;e<c.length;e++){var f=c[e];d.put(f.mode,4),d.put(f.getLength(),8),f.write(d)}for(var h=0;h<d.getLengthInBits();h++);var i=new Array;for(var e=0;e<Math.min(d.buffer.length,100);e++)i.push(d.buffer[e]);return i};function g(){this.buffer=[],this.length=0}g.prototype={get:function(a){var b=Math.floor(a/8);return 1==(this.buffer[b]>>>7-a%8&1)},put:function(a,b){for(var c=0;c<b;c++)this.putBit(1==(a>>>b-c-1&1))},getLengthInBits:function(){return this.length},putBit:function(a){var b=Math.floor(this.length/8);this.buffer.length<=b&&this.buffer.push(0),a&&(this.buffer[b]|=128>>>this.length%8),this.length++}};
    QRCode = function(targetEl, text, size) {
      size = size || 160; var qr = new b(4, d.M);
      try {
        qr.addData(text); qr.make(); var count = qr.getModuleCount(); var cellSize = size / count;
        var svg = '<svg xmlns="http://www.w3.org/2000/svg" width="'+size+'" height="'+size+'" viewBox="0 0 '+size+' '+size+'" style="border-radius:8px;background:#ffffff;padding:6px;">';
        for (var r = 0; r < count; r++) { for (var c = 0; c < count; c++) { if (qr.isDark(r, c)) { svg += '<rect x="'+(c*cellSize)+'" y="'+(r*cellSize)+'" width="'+(cellSize)+'" height="'+(cellSize)+'" fill="#090a0f"/>'; } } }
        svg += '</svg>'; if (typeof targetEl === 'string') targetEl = document.getElementById(targetEl);
        if (targetEl) targetEl.innerHTML = svg; return svg;
      } catch(e) { console.error("QR Error:", e); }
    };}();

    let currentMediaData = null; let countdownTimer = null;
    const urlInput = document.getElementById('urlInput');
    const submitBtn = document.getElementById('submitBtn');
    const resultCard = document.getElementById('resultCard');

    document.getElementById('pasteBtn').addEventListener('click', async () => {
      try { const t = await navigator.clipboard.readText(); if (t) { urlInput.value = t.trim(); handleExtract(); } } catch (e) { showToast('Please paste URL with Ctrl+V', 'warning'); }
    });

    document.getElementById('themeToggleBtn').addEventListener('click', () => {
      const cur = document.documentElement.getAttribute('data-theme') || 'dark';
      const nxt = cur === 'dark' ? 'light' : 'dark';
      document.documentElement.setAttribute('data-theme', nxt);
    });

    function setSample(p) {
      const s = {
        tiktok: 'https://www.tiktok.com/@tiktok/video/7106594312292453678',
        youtube: 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
        instagram: 'https://www.instagram.com/reel/C32s_q6u2fV/',
        twitter: 'https://twitter.com/NASA/status/1760000000000000000',
        reddit: 'https://www.reddit.com/r/NatureIsFuckingLit/comments/12345/sample/',
        soundcloud: 'https://soundcloud.com/artist/track'
      };
      if (s[p]) { urlInput.value = s[p]; handleExtract(); }
    }

    async function handleExtract() {
      const url = urlInput.value.trim();
      if (!url) return;
      document.getElementById('errorAlert').style.display = 'none';
      resultCard.style.display = 'none';
      submitBtn.disabled = true;
      document.getElementById('btnText').style.display = 'none';
      document.getElementById('btnLoader').style.display = 'inline-flex';

      try {
        const res = await fetch('/api/info', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url }) });
        const data = await res.json();
        if (!res.ok || !data.success) throw new Error(data.error || 'Failed to extract media.');
        currentMediaData = data;
        renderResult(data);
        showToast('Extracted successfully!', 'success');
      } catch (err) {
        document.getElementById('errorMessage').innerText = err.message;
        document.getElementById('errorAlert').style.display = 'flex';
      } finally {
        submitBtn.disabled = false;
        document.getElementById('btnText').style.display = 'inline-flex';
        document.getElementById('btnLoader').style.display = 'none';
      }
    }

    function renderResult(data) {
      document.getElementById('mediaThumbnail').src = data.thumbnail || 'https://images.unsplash.com/photo-1618005182384-a83a8bd57fbe?w=600&q=80';
      document.getElementById('mediaDuration').innerText = data.duration_formatted || '00:00';
      document.getElementById('mediaTitle').innerText = data.title;
      document.getElementById('mediaUploader').innerText = data.uploader;
      document.getElementById('mediaViews').innerText = data.view_count + ' views';

      const vList = document.getElementById('videoFormatsList'); vList.innerHTML = '';
      data.video_formats.forEach(vf => {
        const dl = `/api/download?url=${encodeURIComponent(data.url)}&format_id=${vf.format_id}&type=video&quality=${vf.height||'best'}&title=${encodeURIComponent(data.title)}`;
        vList.innerHTML += `<div class="format-item"><span><strong>${vf.resolution}</strong> <small style="color:var(--text-muted);">(${vf.filesize_formatted})</small></span><button class="btn-download-action" onclick="triggerDownload('${dl}')"><i class="fa-solid fa-download"></i> Save MP4</button></div>`;
      });

      const aList = document.getElementById('audioFormatsList'); aList.innerHTML = '';
      data.audio_formats.forEach(af => {
        const dl = `/api/download?url=${encodeURIComponent(data.url)}&type=audio&quality=${af.quality}&title=${encodeURIComponent(data.title)}`;
        aList.innerHTML += `<div class="format-item"><span><strong>${af.label}</strong></span><button class="btn-download-action" onclick="triggerDownload('${dl}')"><i class="fa-solid fa-music"></i> Save MP3</button></div>`;
      });

      const asList = document.getElementById('assetsFormatsList'); asList.innerHTML = '';
      const tUrl = data.thumbnail;
      if (tUrl) {
        const dl = `/api/download?url=${encodeURIComponent(tUrl)}&type=thumbnail&title=${encodeURIComponent(data.title)}`;
        asList.innerHTML += `<div class="format-item"><span><strong>HD Cover Art</strong></span><a href="${dl}" class="btn-download-action" download><i class="fa-solid fa-image"></i> Save Image</a></div>`;
      }

      resultCard.style.display = 'block';
    }

    function switchTab(id) {
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
      event.target.classList.add('active');
      document.getElementById(id).classList.add('active');
    }

    function triggerDownload(url) {
      let sec = 3;
      document.getElementById('countdownNumber').innerText = sec;
      document.getElementById('countdownModal').style.display = 'flex';
      const fallback = document.getElementById('directDownloadFallbackLink');
      fallback.style.display = 'none'; fallback.href = url;

      countdownTimer = setInterval(() => {
        sec--;
        if (sec > 0) { document.getElementById('countdownNumber').innerText = sec; }
        else {
          clearInterval(countdownTimer);
          document.getElementById('countdownNumber').innerHTML = '<i class="fa-solid fa-check"></i>';
          fallback.style.display = 'block';
          const a = document.createElement('a'); a.href = url; a.setAttribute('download', ''); document.body.appendChild(a); a.click(); document.body.removeChild(a);
          showToast('Starting download!', 'success');
          setTimeout(() => { document.getElementById('countdownModal').style.display = 'none'; }, 2000);
        }
      }, 1000);
    }

    function toggleQr() {
      const q = document.getElementById('qrModal');
      if (q.style.display === 'block') { q.style.display = 'none'; }
      else {
        if (typeof QRCode === 'function') QRCode(document.getElementById('qrImage'), currentMediaData.url, 160);
        q.style.display = 'block';
      }
    }

    function copyShareLink() {
      if (currentMediaData) { navigator.clipboard.writeText(currentMediaData.url); showToast('Link copied!', 'success'); }
    }

    async function handleBatchExtract() {
      const txt = document.getElementById('batchUrlsInput').value.trim();
      if (!txt) return;
      const urls = txt.split('\\n').map(l => l.trim()).filter(l => l.length > 0);
      const list = document.getElementById('batchResultsList'); list.innerHTML = '<p style="color:var(--text-muted);">Processing...</p>';

      try {
        const res = await fetch('/api/batch', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ urls }) });
        const data = await res.json();
        list.innerHTML = '';
        data.results.forEach(r => {
          if (r.success) {
            const dl = `/api/download?url=${encodeURIComponent(r.data.url)}&type=video&quality=best&title=${encodeURIComponent(r.data.title)}`;
            list.innerHTML += `<div class="format-item"><span><strong>${r.data.title}</strong></span><button class="btn-download-action" onclick="triggerDownload('${dl}')">Save MP4</button></div>`;
          }
        });
      } catch(e) { showToast('Batch error', 'error'); }
    }

    function showToast(msg, type) {
      const c = document.getElementById('toastContainer');
      const t = document.createElement('div'); t.className = 'toast'; t.innerText = msg;
      c.appendChild(t);
      setTimeout(() => t.remove(), 3000);
    }
  </script>
</body>
</html>
"""

@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)

@app.route("/api/platforms")
def get_platforms():
    return jsonify({"status": "success", "open_source": True, "platforms": PLATFORM_PATTERNS})

@app.route("/api/info", methods=["POST"])
def get_info():
    try:
        data = request.get_json(force=True, silent=True) or {}
        url = data.get("url", "").strip()
        if not url: return jsonify({"success": False, "error": "Please provide a valid media URL."}), 400
        if not re.match(r"^https?://", url, re.IGNORECASE): url = "https://" + url
        info = extract_media_info(url)
        return jsonify(info)
    except Exception as e:
        logger.error(f"Extraction failed: {e}")
        return jsonify({"success": False, "error": str(e)}), 400

@app.route("/api/download")
def download_media():
    try:
        url = request.args.get("url", "").strip()
        format_id = request.args.get("format_id", "best")
        media_type = request.args.get("type", "video")
        quality = request.args.get("quality", "1080")
        custom_title = request.args.get("title", "download")

        if not url: return jsonify({"success": False, "error": "Missing URL."}), 400

        safe_title = sanitize_filename(custom_title)
        req_id = uuid.uuid4().hex[:10]
        import yt_dlp

        if media_type == "thumbnail":
            thumb_res = requests.get(url, stream=True, timeout=15)
            if thumb_res.status_code == 200:
                ext = "jpg"
                if "png" in thumb_res.headers.get("Content-Type", ""): ext = "png"
                elif "webp" in thumb_res.headers.get("Content-Type", ""): ext = "webp"
                filename = f"{safe_title}_thumb.{ext}"
                return Response(
                    stream_with_context(thumb_res.iter_content(chunk_size=8192)),
                    content_type=thumb_res.headers.get("Content-Type", "image/jpeg"),
                    headers={"Content-Disposition": f'attachment; filename="{filename}"'}
                )
            return jsonify({"error": "Failed to fetch thumbnail."}), 400

        if media_type == "audio":
            bitrate = quality if quality in ["128", "192", "320"] else "192"
            out_template = str(TEMP_DIR / f"{req_id}_%(title)s.%(ext)s")
            ydl_opts = get_yt_dlp_options({
                'format': 'bestaudio/best',
                'outtmpl': out_template,
                'postprocessors': [{'key': 'FFmpegExtractAudio', 'preferredcodec': 'mp3', 'preferredquality': bitrate}],
                'socket_timeout': 40,
            })
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                downloaded_file = Path(ydl.prepare_filename(info)).with_suffix('.mp3')
                if not downloaded_file.exists():
                    matches = list(TEMP_DIR.glob(f"{req_id}_*"))
                    if matches: downloaded_file = matches[0]
                    else: raise Exception("Failed to extract audio.")
                return send_file(downloaded_file, as_attachment=True, download_name=f"{safe_title}_{bitrate}k.mp3", mimetype="audio/mpeg")

        else:
            out_template = str(TEMP_DIR / f"{req_id}_%(title)s.%(ext)s")
            if format_id and format_id not in ["best", "hdplay", "play"]:
                fmt_str = f"{format_id}+bestaudio/best"
            else:
                fmt_str = "bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"

            ydl_opts = get_yt_dlp_options({
                'format': fmt_str,
                'outtmpl': out_template,
                'merge_output_format': 'mp4',
                'socket_timeout': 60,
            })
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                expected_path = Path(ydl.prepare_filename(info)).with_suffix('.mp4')
                if not expected_path.exists():
                    matches = list(TEMP_DIR.glob(f"{req_id}_*"))
                    if matches: expected_path = matches[0]
                    else: raise Exception("Failed to mux video.")
                return send_file(expected_path, as_attachment=True, download_name=f"{safe_title}.mp4", mimetype="video/mp4")

    except Exception as e:
        logger.error(f"Download error: {e}")
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/batch", methods=["POST"])
def batch_info():
    try:
        data = request.get_json(force=True, silent=True) or {}
        urls = data.get("urls", [])[:CONFIG["MAX_BATCH_URLS"]]
        results = []
        for u in urls:
            u_clean = u.strip()
            if not u_clean: continue
            try:
                info = extract_media_info(u_clean)
                results.append({"url": u_clean, "success": True, "data": info})
            except Exception as ex:
                results.append({"url": u_clean, "success": False, "error": str(ex)})
        return jsonify({"success": True, "results": results})
    except Exception as e:
        return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/health")
def health():
    import yt_dlp
    return jsonify({
        "status": "healthy",
        "open_source": True,
        "single_file": True,
        "ffmpeg_available": bool(shutil.which("ffmpeg")),
        "yt_dlp_version": yt_dlp.version.__version__
    })

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    print(f"🚀 DownloaderPix running on http://localhost:{port}")
    app.run(host="0.0.0.0", port=port, debug=False)
