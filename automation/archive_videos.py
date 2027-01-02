#!/usr/bin/env python3
"""Make old videos private (reversible), or public again. Manual use only.

  list     write every upload to archive-list.json; changes nothing
  archive  make private exactly the videos in automation/archived_videos.json
  restore  put those same videos back to the privacy they had

Working from a committed list means a video published later can never be hidden
by accident. Each change costs 50 of the day's 10,000 API units, which uploads
share, so a run stops after LIMIT changes; run again to continue.
"""
import json
import os
import sys
from pathlib import Path

LIST = Path(__file__).resolve().parent / "archived_videos.json"


def uploads(yt):
    ch = yt.channels().list(part="contentDetails,snippet", mine=True).execute()["items"][0]
    print("channel:", ch["snippet"]["title"])
    pid, ids, page = ch["contentDetails"]["relatedPlaylists"]["uploads"], [], None
    while True:
        r = yt.playlistItems().list(part="contentDetails", playlistId=pid, maxResults=50, pageToken=page).execute()
        ids += [i["contentDetails"]["videoId"] for i in r["items"]]
        page = r.get("nextPageToken")
        if not page:
            return ids


def details(yt, ids, part):
    for i in range(0, len(ids), 50):
        yield from yt.videos().list(part=part, id=",".join(ids[i:i + 50]), maxResults=50).execute()["items"]


def change(yt, rows, mode, limit):
    """Returns (changed, left). Sends the whole status back: omitted fields reset."""
    want = {r["id"]: "private" if mode == "archive" else r["privacy"] for r in rows}
    todo = [v for v in details(yt, list(want), "status") if v["status"]["privacyStatus"] != want[v["id"]]]
    for v in todo[:limit]:
        keep = ("license", "embeddable", "publicStatsViewable", "selfDeclaredMadeForKids", "containsSyntheticMedia")
        status = {k: v["status"][k] for k in keep if k in v["status"]}
        status["privacyStatus"] = want[v["id"]]
        yt.videos().update(part="status", body={"id": v["id"], "status": status}).execute()
        print(mode, v["id"], flush=True)
    return min(len(todo), limit), max(0, len(todo) - limit)


def main(mode):
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    e = os.environ
    yt = build("youtube", "v3", cache_discovery=False, credentials=Credentials(
        None, refresh_token=e["YT_REFRESH_TOKEN"], client_id=e["YT_CLIENT_ID"],
        client_secret=e["YT_CLIENT_SECRET"], token_uri="https://oauth2.googleapis.com/token"))
    if mode == "list":
        rows = [{"id": v["id"], "privacy": v["status"]["privacyStatus"], "published": v["snippet"]["publishedAt"][:10],
                 "views": int(v.get("statistics", {}).get("viewCount", 0)), "title": v["snippet"]["title"]}
                for v in details(yt, uploads(yt), "snippet,status,statistics")]
        Path("archive-list.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(len(rows), "videos")
    elif mode in ("archive", "restore"):
        print("changed %d, left %d" % change(yt, json.loads(LIST.read_text(encoding="utf-8")), mode, int(e.get("LIMIT") or 60)))
    else:
        sys.exit("mode must be list, archive or restore")


if __name__ == "__main__":
    main(sys.argv[1])
