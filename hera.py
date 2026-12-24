"""hera.dword.xyz anti-cheat tracker client (stdlib only).

Site is server-rendered + htmx; downloads 307 to presigned S3 URLs.
Endpoints:
  GET /dashboard                                     game table
  GET /games/{name}/{ac}/history?page=N&system={sys} version rows + file lists
  GET /download/{snap}?file_name={f}&hash={md5}      -> 307 -> s3.dword.xyz
  GET /events                                        SSE update stream

Usage:
  hera.py list                          dashboard games + last update
  hera.py history <game> [--ac AC] [--system SYS] [--pages N]
  hera.py files <game> [--snapshot ID]  file list for a snapshot
  hera.py download <game> [--snapshot ID|latest] [--file SUBSTR] --out DIR
  hera.py watch                         SSE stream (Ctrl-C to stop)
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

BASE = "https://hera.dword.xyz"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

RE_ROW = re.compile(
    r'class="update-row"[^>]*>.*?title="(?P<ts>[^"]+)"[^>]*>(?P<ago>[^<]+)</td>'
    r'.*?</tr>\s*<tr class="expand-row"[^>]*>'
    r'(?P<rest>.*?)(?=<tr class="update-row"|</tbody>)', re.S)
RE_FILE = re.compile(
    r'<span class="diff-glyph diff-(?P<state>\w+)"[^>]*>[^<]*</span>(?P<name>[^<]+)</td>'
    r'.*?title="(?P<hash>[0-9a-f]{32})"'
    r'.*?class="file-size">(?P<size>[^<]+)<'
    r'.*?href="/download/(?P<snap>\d+)\?file_name=(?P<fq>[^&"]+)&(?:amp|#38|#x26);hash=', re.S)
RE_GAME = re.compile(
    r'<a href="/games/(?P<path>[^"]+)"[^>]*>(?P<name>[^<]+)</a>.*?'
    r'title="(?P<ts>[^"]+)"[^>]*>(?P<ago>[^<]+)<', re.S)


def _get(url: str, redirect: bool = True) -> tuple[bytes, int, dict]:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    if not redirect:
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, *a, **k):
                return None
        opener = urllib.request.build_opener(NoRedirect)
        try:
            r = opener.open(req, timeout=60)
        except urllib.error.HTTPError as e:
            return b"", e.code, dict(e.headers)
        return r.read(), r.status, dict(r.headers)
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read(), r.status, dict(r.headers)


def _get_stream(url: str, out: Path) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=300) as r:
        total = int(r.headers.get("Content-Length") or 0)
        with out.open("wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
    return total


def history_url(game: str, ac: str, page: int, system: str | None) -> str:
    q = urllib.parse.quote(game, safe="")
    url = f"{BASE}/games/{q}/{urllib.parse.quote(ac, safe='')}/history?page={page}"
    if system:
        url += f"&system={system}"
    return url


def parse_history(page_html: str) -> list[dict]:
    snaps = []
    for m in RE_ROW.finditer(page_html):
        files = []
        for fm in RE_FILE.finditer(m.group("rest")):
            files.append({
                "name": html.unescape(fm.group("name")).strip(),
                "state": fm.group("state"),
                "md5": fm.group("hash"),
                "size": fm.group("size").strip(),
                "snapshot": int(fm.group("snap")),
                "file_name": urllib.parse.unquote(fm.group("fq")),
            })
        snaps.append({
            "timestamp": m.group("ts"),
            "ago": m.group("ago").strip(),
            "snapshot": files[0]["snapshot"] if files else None,
            "files": files,
        })
    return snaps


def cmd_list(_a) -> int:
    body, code, _ = _get(f"{BASE}/dashboard")
    if code != 200:
        print(f"dashboard HTTP {code}", file=sys.stderr)
        return 1
    games = [{"game": html.unescape(g.group("name")).strip(),
              "path": g.group("path"),
              "timestamp": g.group("ts"), "ago": g.group("ago").strip()}
             for g in RE_GAME.finditer(body.decode("utf-8", "replace"))]
    print(json.dumps(games, indent=1))
    return 0


def _history(game: str, ac: str, system: str | None, pages: int) -> list[dict]:
    out = []
    for p in range(pages):
        body, code, _ = _get(history_url(game, ac, p, system))
        if code != 200:
            break
        snaps = parse_history(body.decode("utf-8", "replace"))
        if not snaps:
            break
        out.extend(snaps)
    return out


def cmd_history(a) -> int:
    snaps = _history(a.game, a.ac, a.system, a.pages)
    for s in snaps:
        print(f"[{s['snapshot']}] {s['timestamp']} ({s['ago']}) — {len(s['files'])} files")
    return 0


def _resolve_snapshot(a) -> dict | None:
    snaps = _history(a.game, a.ac, a.system, a.pages)
    if not snaps:
        print("no snapshots found", file=sys.stderr)
        return None
    if a.snapshot in (None, "latest"):
        return snaps[0]
    for s in snaps:
        if s["snapshot"] == int(a.snapshot):
            return s
    print(f"snapshot {a.snapshot} not on fetched pages", file=sys.stderr)
    return None


def cmd_files(a) -> int:
    s = _resolve_snapshot(a)
    if not s:
        return 1
    for f in s["files"]:
        print(f"{f['state']:9s} {f['size']:>10s} {f['md5']} {f['name']}")
    return 0


def cmd_download(a) -> int:
    s = _resolve_snapshot(a)
    if not s:
        return 1
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = s["files"]
    if a.file:
        needle = a.file.lower()
        files = [f for f in files if needle in f["name"].lower()]
    if not files:
        print("no files matched", file=sys.stderr)
        return 1
    rc = 0
    for f in files:
        url = (f"{BASE}/download/{f['snapshot']}?file_name="
               f"{urllib.parse.quote(f['file_name'], safe='')}&hash={f['md5']}")
        dest = out_dir / f["name"]
        try:
            total = _get_stream(url, dest)
            print(f"OK {f['name']} -> {dest} ({total or dest.stat().st_size} bytes)")
        except Exception as e:  # noqa: BLE001
            print(f"FAIL {f['name']}: {e}", file=sys.stderr)
            rc = 1
    return rc


def cmd_watch(_a) -> int:
    req = urllib.request.Request(f"{BASE}/events", headers={
        "User-Agent": UA, "Accept": "text/event-stream"})
    with urllib.request.urlopen(req, timeout=None) as r:
        for line in r:
            sys.stdout.write(line.decode("utf-8", "replace"))
            sys.stdout.flush()
    return 0


def main() -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")

    def g(name):
        p = sub.add_parser(name)
        p.add_argument("game")
        p.add_argument("--ac", default="EasyAntiCheat")
        p.add_argument("--system", default="win64")
        p.add_argument("--pages", type=int, default=3)
        p.add_argument("--snapshot", default="latest")
        return p
    g("history")
    g("files")
    p = g("download")
    p.add_argument("--file", default=None, help="substring filter")
    p.add_argument("--out", default="incoming")
    sub.add_parser("watch")

    a = ap.parse_args()
    return {"list": cmd_list, "history": cmd_history, "files": cmd_files,
            "download": cmd_download, "watch": cmd_watch}[a.cmd](a)


if __name__ == "__main__":
    raise SystemExit(main())
