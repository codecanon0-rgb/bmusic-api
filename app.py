import os
import re
import html
import time
import base64
import requests
from flask import Flask, request, jsonify
from flask_cors import CORS
from Crypto.Cipher import DES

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
CACHE_TTL = 1800
DES_KEY = b"38346591"


def clean_text(s):
    if not s:
        return ""
    s = html.unescape(str(s))
    s = re.sub(r"<[^>]+>", "", s)
    return s.strip()


def format_duration(sec):
    try:
        sec = int(float(sec))
        return f"{sec // 60}:{sec % 60:02d}"
    except Exception:
        return "0:00"


def hi_res_image(url):
    if not url:
        return ""
    return url.replace("50x50", "500x500").replace("150x150", "500x500")


def decrypt_jiosaavn_url(enc_url):
    if not enc_url:
        return ""
    try:
        enc_bytes = base64.b64decode(enc_url)
        cipher = DES.new(DES_KEY, DES.MODE_ECB)
        dec = cipher.decrypt(enc_bytes)

        pad = dec[-1]
        if 1 <= pad <= 8:
            dec = dec[:-pad]

        text = dec.decode("utf-8", errors="ignore")
        m = re.search(r"https?://[^\x00-\x1f\s\"']+", text)
        if m:
            url = m.group(0)
            if "?" not in url:
                url = url.replace("_96.mp4", "_320.mp4")
                url = url.replace("_48.mp4", "_320.mp4")
            return url
    except Exception as e:
        print("DES error:", e)
    return ""


def extract_artists(item):
    sub = clean_text(item.get("subtitle") or item.get("primary_artists"))
    if sub:
        return sub
    mi = item.get("more_info") or {}
    amap = mi.get("artistMap") or {}
    arts = amap.get("primary_artists") or amap.get("artists") or []
    return ", ".join([clean_text(a.get("name")) for a in arts if a.get("name")])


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
        vid = str(item.get("id") or item.get("songid") or "")
        if not vid:
            continue
        title = clean_text(item.get("title") or item.get("song") or "Unknown")
        artist = extract_artists(item) or "Unknown Artist"
        image = hi_res_image(item.get("image") or "")
        mi = item.get("more_info") or {}
        dur = format_duration(mi.get("duration") or item.get("duration") or 0)
        songs.append({
            "videoId": vid,
            "title": title,
            "artist": artist,
            "thumbnail": image,
            "duration": dur
        })
    return songs


def pick_download_url(downloads):
    if not downloads:
        return ""
    if isinstance(downloads, str):
        return downloads if downloads.startswith("http") else ""
    if isinstance(downloads, list):
        url_320 = ""
        last_url = ""
        for d in downloads:
            if isinstance(d, dict):
                q = str(d.get("quality") or "").lower()
                u = d.get("url") or d.get("link") or ""
            else:
                u = str(d)
                q = ""
            if u.startswith("http"):
                last_url = u
                if "320" in q:
                    url_320 = u
        return url_320 or last_url
    return ""


def extract_song_obj(info):
    if not isinstance(info, dict):
        return None
    mi = info.get("more_info") or {}

    url = pick_download_url(info.get("downloadUrl") or info.get("download_url"))
    if not url:
        enc = mi.get("encrypted_media_url") or info.get("encrypted_media_url") or ""
        url = decrypt_jiosaavn_url(enc)
    if not url:
        enc2 = mi.get("encrypted_drm_media_url") or info.get("encrypted_drm_media_url") or ""
        url = decrypt_jiosaavn_url(enc2)

    if url:
        return {
            "streamUrl": url,
            "title": clean_text(info.get("title") or info.get("name") or ""),
            "artist": extract_artists(info) or "JioSaavn",
            "thumbnail": hi_res_image(info.get("image") or "")
        }
    return None


def try_webapi_get(song_id):
    try:
        r = requests.get(
            "https://www.jiosaavn.com/api.php",
            params={
                "__call": "webapi.get",
                "token": song_id,
                "type": "song",
                "includeMetaTags": "0",
                "ctx": "web6dot0",
                "api_version": "4",
                "_format": "json",
                "_marker": "0"
            },
            headers=HEADERS, timeout=15
        )
        if r.status_code == 200:
            data = r.json()
            songs = data.get("songs") or []
            if isinstance(songs, dict):
                songs = list(songs.values())
            for s in songs:
                res = extract_song_obj(s)
                if res:
                    return res
    except Exception as e:
        print("webapi.get failed:", e)
    return None


def try_saavndev(song_id):
    try:
        r = requests.get(f"https://saavn.dev/api/songs/{song_id}", headers=HEADERS, timeout=15)
        if r.status_code == 200:
            j = r.json()
            arr = j.get("data") or []
            if arr:
                info = arr[0]
                url = pick_download_url(info.get("downloadUrl"))
                if not url:
                    enc = (info.get("moreInfo") or {}).get("encryptedMediaUrl") or ""
                    url = decrypt_jiosaavn_url(enc)
                if url:
                    artists = (info.get("artists") or {}).get("primary") or []
                    artist_name = clean_text(artists[0].get("name")) if artists else "JioSaavn"
                    images = info.get("image") or []
                    thumb = hi_res_image(images[-1].get("url")) if images else ""
                    return {
                        "streamUrl": url,
                        "title": clean_text(info.get("name") or ""),
                        "artist": artist_name,
                        "thumbnail": thumb
                    }
    except Exception as e:
        print("saavn.dev failed:", e)
    return None


def try_mirrors(song_id):
    urls = [
        f"https://jiosaavn-api-privatecvc2.vercel.app/song?id={song_id}",
        f"https://jiosaavn-api-privatecvc2.vercel.app/songs?id={song_id}",
        f"https://jiosaavn-api-2.vercel.app/song?id={song_id}",
    ]
    for u in urls:
        try:
            r = requests.get(u, headers=HEADERS, timeout=12)
            if r.status_code == 200:
                j = r.json()
                d = j.get("data") or j.get("songs") or j
                if isinstance(d, list) and d:
                    d = d[0]
                if isinstance(d, dict):
                    url = pick_download_url(d.get("downloadUrl") or d.get("download_url"))
                    if url:
                        return {
                            "streamUrl": url,
                            "title": clean_text(d.get("name") or d.get("title") or ""),
                            "artist": clean_text(d.get("primaryArtists") or d.get("subtitle") or "JioSaavn"),
                            "thumbnail": hi_res_image(d.get("image") or "")
                        }
        except Exception as e:
            print("mirror failed:", e)
    return None


def try_song_details(song_id):
    try:
        r = requests.get(
            "https://www.jiosaavn.com/api.php",
            params={
                "__call": "song.getDetails",
                "_format": "json",
                "_marker": "0",
                "api_version": "4",
                "ctx": "web6dot0",
                "pids": song_id
            },
            headers=HEADERS, timeout=15
        )
        if r.status_code == 200:
            data = r.json()
            songs_map = data.get("songs") or {}
            items = songs_map.values() if isinstance(songs_map, dict) else songs_map
            for s in items:
                res = extract_song_obj(s)
                if res:
                    return res
    except Exception as e:
        print("song.getDetails failed:", e)
    return None


def saavn_get_stream(song_id):
    now = time.time()
    if song_id in CACHE and CACHE[song_id][1] > now:
        return CACHE[song_id][0]

    for fn in (try_webapi_get, try_saavndev, try_mirrors, try_song_details):
        res = fn(song_id)
        if res:
            CACHE[song_id] = (res, now + CACHE_TTL)
            return res
    return None


@app.route("/")
def home():
    return jsonify({"status": "BinduMusic JioSaavn Fixed v5"})


@app.route("/search")
def search():
    q = request.args.get("q", "").strip()
    if not q:
        return jsonify([])
    try:
        return jsonify(saavn_search(q, 20))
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
