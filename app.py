import os
import re
import html
import time
import requests
from flask import Flask, request, jsonify
from flask_cors import CORS

app = Flask(__name__)
CORS(app)

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.jiosaavn.com/",
    "Origin": "https://www.jiosaavn.com"
}

CACHE = {}
CACHE_TTL = 1800  # 30 min


def clean_text(s):
    if not s:
        return ""
    s = html.unescape(s)
    s = re.sub(r"<[^>]+>", "", s)
    return s.strip()


def format_duration(sec):
    try:
        sec = int(float(sec))
        m = sec // 60
        s = sec % 60
        return f"{m}:{s:02d}"
    except Exception:
        return "0:00"


def hi_res_image(url):
    if not url:
        return ""
    return url.replace("50x50", "500x500").replace("150x150", "500x500")


def saavn_search(query, limit=20):
    url = "https://www.jiosaavn.com/api.php"
    params = {
        "__call": "search.getResults",
        "_format": "json",
        "_marker": "0",
        "api_version": "4",
        "ctx": "web6dot0",
        "q": query,
        "n": limit,
        "p": "1"
    }
    r = requests.get(url, params=params, headers=HEADERS, timeout=15)
    r.raise_for_status()
    data = r.json()
    results = data.get("results") or []
    songs = []
    for item in results:
        vid = str(item.get("id") or "")
        if not vid:
            continue
        title = clean_text(item.get("title") or item.get("song") or "Unknown")
        subtitle = clean_text(item.get("subtitle") or item.get("primary_artists") or "")
        if not subtitle:
            # fallback from more_info
            mi = item.get("more_info") or {}
            amap = mi.get("artistMap") or {}
            artists = amap.get("primary_artists") or []
            if artists:
                subtitle = ", ".join([clean_text(a.get("name")) for a in artists if a.get("name")])
        image = hi_res_image(item.get("image") or "")
        mi = item.get("more_info") or {}
        dur = format_duration(mi.get("duration") or item.get("duration") or 0)
        songs.append({
            "videoId": vid,
            "title": title,
            "artist": subtitle or "Unknown Artist",
            "thumbnail": image,
            "duration": dur
        })
    return songs


def saavn_get_stream(song_id):
    now = time.time()
    if song_id in CACHE and CACHE[song_id][1] > now:
        return CACHE[song_id][0]

    # 1) Direct JioSaavn song.getDetails
    try:
        url = "https://www.jiosaavn.com/api.php"
        params = {
            "__call": "song.getDetails",
            "_format": "json",
            "_marker": "0",
            "api_version": "4",
            "ctx": "web6dot0",
            "pids": song_id
        }
        r = requests.get(url, params=params, headers=HEADERS, timeout=15)
        r.raise_for_status()
        data = r.json()
        songs_map = data.get("songs") or {}
        info = songs_map.get(song_id) or (list(songs_map.values())[0] if songs_map else None)
        if info:
            dl = info.get("downloadUrl") or []
            # downloadUrl is usually list of URLs [96, 160, 320]
            stream_url = ""
            if isinstance(dl, list) and dl:
                stream_url = dl[-1]
            elif isinstance(dl, str):
                stream_url = dl

            if not stream_url:
                # sometimes inside more_info or download_urls
                mi = info.get("more_info") or {}
                dl2 = mi.get("download_url") or mi.get("downloadUrl")
                if isinstance(dl2, list) and dl2:
                    stream_url = dl2[-1]

            if stream_url:
                res = {
                    "streamUrl": stream_url,
                    "title": clean_text(info.get("title") or ""),
                    "artist": clean_text(info.get("subtitle") or "JioSaavn"),
                    "thumbnail": hi_res_image(info.get("image") or "")
                }
                CACHE[song_id] = (res, now + CACHE_TTL)
                return res
    except Exception as e:
        print("JioSaavn direct failed:", e)

    # 2) Fallback: saavn.dev public API
    try:
        r = requests.get(f"https://saavn.dev/api/songs/{song_id}", headers=HEADERS, timeout=15)
        if r.status_code == 200:
            j = r.json()
            arr = j.get("data") or []
            if arr:
                info = arr[0]
                downloads = info.get("downloadUrl") or []
                stream_url = ""
                # Prefer 320kbps
                for d in downloads:
                    q = (d.get("quality") or "").lower()
                    if "320" in q:
                        stream_url = d.get("url") or d.get("link") or ""
                        break
                if not stream_url and downloads:
                    stream_url = downloads[-1].get("url") or downloads[-1].get("link") or ""
                if stream_url:
                    res = {
                        "streamUrl": stream_url,
                        "title": clean_text(info.get("name") or ""),
                        "artist": clean_text(info.get("artists", {}).get("primary", [{}])[0].get("name") or "JioSaavn"),
                        "thumbnail": hi_res_image((info.get("image") or [{}])[-1].get("url") or "")
                    }
                    CACHE[song_id] = (res, now + CACHE_TTL)
                    return res
    except Exception as e:
        print("saavn.dev fallback failed:", e)

    return None


@app.route("/")
def home():
    return jsonify({"status": "BinduMusic API (JioSaavn) running"})


@app.route("/search")
def search():
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify([])
    try:
        songs = saavn_search(q, 20)
        return jsonify(songs)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/stream/<song_id>")
def stream(song_id):
    res = saavn_get_stream(song_id)
    if not res:
        return jsonify({"error": "Audio stream nahi mila, dusra song try karein."}), 200
    return jsonify(res)


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
