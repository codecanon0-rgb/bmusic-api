import os
import requests
from flask import Flask, request, jsonify
from flask_cors import CORS
from ytmusicapi import YTMusic
import yt_dlp

app = Flask(__name__)
CORS(app)

yt = YTMusic()  # Search/charts ke liye login ki zaroorat nahi

# Piped / Invidious public instances (fallback ke liye)
PIPED_INSTANCES = [
    "https://pipedapi.kavin.rocks",
    "https://pipedapi.adminforge.de",
    "https://pipedapi.reallyaweso.me",
    "https://api.piped.private.coffee",
]

INVIDIOUS_INSTANCES = [
    "https://inv.nadeko.net",
    "https://invidious.nerdvpn.de",
    "https://yewtu.be",
    "https://iv.melmac.space",
]

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
}


@app.route("/")
def home():
    return jsonify({"status": "BMusic API running"})


@app.route("/search")
def search():
    q = request.args.get("q", "")
    if not q:
        return jsonify([])
    try:
        results = yt.search(q, filter="songs")
        songs = []
        for r in results[:20]:
            if r.get("videoId"):
                artists = ", ".join([a.get("name", "") for a in r.get("artists", [])])
                thumbs = r.get("thumbnails", [])
                thumb_url = thumbs[-1].get("url", "") if thumbs else ""
                songs.append({
                    "videoId": r["videoId"],
                    "title": r.get("title", "Unknown"),
                    "artist": artists or r.get("album", {}).get("name", "Unknown"),
                    "thumbnail": thumb_url,
                    "duration": r.get("duration", "")
                })
        return jsonify(songs)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def get_stream_from_ytdlp(video_id):
    """Try multiple yt-dlp player clients."""
    client_sets = [
        ["android_vr"],
        ["tv"],
        ["ios"],
        ["web_safari"],
        ["mweb"],
        ["android", "web"],
    ]
    for clients in client_sets:
        try:
            ydl_opts = {
                "format": "bestaudio[ext=m4a]/bestaudio/best",
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "skip_download": True,
                "socket_timeout": 15,
                "http_headers": HEADERS,
                "extractor_args": {
                    "youtube": {
                        "player_client": clients
                    }
                }
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(
                    f"https://www.youtube.com/watch?v={video_id}",
                    download=False
                )
                if info and info.get("url"):
                    return {
                        "streamUrl": info["url"],
                        "title": info.get("title", ""),
                        "artist": info.get("artist", ""),
                        "thumbnail": info.get("thumbnail", "")
                    }
        except Exception as e:
            print(f"yt-dlp client {clients} failed: {e}")
            continue
    return None


def get_stream_from_piped(video_id):
    """Fallback 1: Piped API."""
    for base in PIPED_INSTANCES:
        try:
            r = requests.get(f"{base}/streams/{video_id}", headers=HEADERS, timeout=12)
            if r.status_code != 200:
                continue
            data = r.json()
            audio_streams = data.get("audioStreams") or []
            if not audio_streams:
                continue
            # Prefer m4a/mp4 audio, highest bitrate
            def score(a):
                mime = (a.get("mimeType") or "").lower()
                bitrate = a.get("bitrate") or 0
                return (1 if "mp4" in mime else 0, bitrate)

            audio_streams.sort(key=score, reverse=True)
            url = audio_streams[0].get("url")
            if url:
                return {
                    "streamUrl": url,
                    "title": data.get("title", ""),
                    "artist": data.get("uploader", ""),
                    "thumbnail": data.get("thumbnailUrl", "")
                }
        except Exception as e:
            print(f"Piped {base} failed: {e}")
            continue
    return None


def get_stream_from_invidious(video_id):
    """Fallback 2: Invidious API (with local proxy so audio URL works from phone)."""
    for base in INVIDIOUS_INSTANCES:
        try:
            r = requests.get(f"{base}/api/v1/videos/{video_id}", headers=HEADERS, timeout=12)
            if r.status_code != 200:
                continue
            data = r.json()
            formats = data.get("adaptiveFormats") or []
            audio_formats = [f for f in formats if (f.get("type") or "").startswith("audio/")]
            if not audio_formats:
                continue

            # Prefer audio/mp4 (m4a) highest bitrate
            audio_formats.sort(
                key=lambda f: (
                    1 if "mp4" in (f.get("type") or "").lower() else 0,
                    int(f.get("bitrate") or 0)
                ),
                reverse=True
            )
            url = audio_formats[0].get("url")
            if not url:
                continue
            # Proxy through invidious so IP lock doesn't block phone
            sep = "&" if "?" in url else "?"
            proxied = url + sep + "local=true"
            return {
                "streamUrl": proxied,
                "title": data.get("title", ""),
                "artist": data.get("author", ""),
                "thumbnail": ""
            }
        except Exception as e:
            print(f"Invidious {base} failed: {e}")
            continue
    return None


@app.route("/stream/<video_id>")
def stream(video_id):
    errors = []

    # 1. Try yt-dlp
    res = get_stream_from_ytdlp(video_id)
    if res:
        return jsonify(res)

    # 2. Try Piped
    res = get_stream_from_piped(video_id)
    if res:
        return jsonify(res)

    # 3. Try Invidious
    res = get_stream_from_invidious(video_id)
    if res:
        return jsonify(res)

    return jsonify({
        "error": "Stream nahi mila. YouTube ne block kiya ya fallback servers busy hain. Thodi der baad try karein."
    }), 200


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
