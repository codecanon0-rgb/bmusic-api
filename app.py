import os
from flask import Flask, request, jsonify
from flask_cors import CORS
from ytmusicapi import YTMusic
import yt_dlp

app = Flask(__name__)
CORS(app)

yt = YTMusic()  # Bina login ke search/charts ke liye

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
        for r in results[:15]:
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

@app.route("/stream/<video_id>")
def stream(video_id):
    try:
        ydl_opts = {
            "format": "bestaudio[ext=m4a]/bestaudio/best",
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "extractor_args": {
                "youtube": {
                    "player_client": ["android", "web_music", "ios"]
                }
            }
        }
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(
                f"https://music.youtube.com/watch?v={video_id}",
                download=False
            )
            return jsonify({
                "streamUrl": info.get("url", ""),
                "title": info.get("title", ""),
                "artist": info.get("artist", ""),
                "thumbnail": info.get("thumbnail", "")
            })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port)
