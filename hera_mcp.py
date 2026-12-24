"""MCP server for hera.dword.xyz — anti-cheat file tracker.

Exposes the same scraping surface as hera.py over MCP (stdio):
  list_games, get_history, get_files, download_files, check_latest

Run:  python hera_mcp.py
Register in Devin CLI:  devin mcp add hera -- python /path/to/hera_mcp.py
Requires: pip install mcp   (hera.py itself is stdlib-only)
"""
from __future__ import annotations

import hashlib
import json
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hera  # noqa: E402

try:
    from mcp.server.mcpserver import MCPServer  # mcp >= 2.x
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as MCPServer  # noqa: E402

mcp = MCPServer(
    "hera",
    instructions=(
        "Client for hera.dword.xyz, an anti-cheat file version tracker. "
        "Use list_games for the catalog, get_history for a game's snapshots, "
        "get_files for per-file md5/size, and download_files to fetch files "
        "(verified against the site's advertised md5)."
    ),
)


def _pick_snapshot(game: str, ac: str, system: str | None,
                   snapshot: str | int | None, pages: int) -> dict | None:
    snaps = hera._history(game, ac, system, pages)
    if not snaps:
        return None
    if snapshot in (None, "latest"):
        return snaps[0]
    want = int(snapshot)
    for s in snaps:
        if s["snapshot"] == want:
            return s
    return None


@mcp.tool()
def list_games() -> str:
    """List every tracked game with its AC type, path, and last-update timestamp."""
    body, code, _ = hera._get(f"{hera.BASE}/dashboard")
    if code != 200:
        return json.dumps({"error": f"dashboard HTTP {code}"})
    import html as _html
    games = [{"game": _html.unescape(g.group("name")).strip(),
              "path": g.group("path"),
              "timestamp": g.group("ts"), "ago": g.group("ago").strip()}
             for g in hera.RE_GAME.finditer(body.decode("utf-8", "replace"))]
    return json.dumps(games, indent=1)


@mcp.tool()
def get_history(game: str, ac: str = "EasyAntiCheat",
                system: str = "win64", pages: int = 3) -> str:
    """Snapshot history for a game: snapshot ID, timestamp, file count.

    game: name as shown on the dashboard (e.g. "ROB RUN", "Rust").
    pages: history pages to fetch (5 snapshots per page).
    """
    snaps = hera._history(game, ac, system, pages)
    return json.dumps([
        {"snapshot": s["snapshot"], "timestamp": s["timestamp"],
         "ago": s["ago"], "file_count": len(s["files"]),
         "files": s["files"]}
        for s in snaps], indent=1)


@mcp.tool()
def get_files(game: str, snapshot: str = "latest", ac: str = "EasyAntiCheat",
              system: str = "win64", pages: int = 3) -> str:
    """File list for one snapshot (default: latest). Returns name, md5, size,
    and per-file change state (modified/added/unchanged)."""
    s = _pick_snapshot(game, ac, system, snapshot, pages)
    if not s:
        return json.dumps({"error": "snapshot not found", "game": game,
                           "snapshot": snapshot})
    return json.dumps({"snapshot": s["snapshot"], "timestamp": s["timestamp"],
                       "files": s["files"]}, indent=1)


@mcp.tool()
def download_files(game: str, out_dir: str, file_filter: str | None = None,
                   snapshot: str = "latest", ac: str = "EasyAntiCheat",
                   system: str = "win64", pages: int = 3) -> str:
    """Download files from a snapshot into out_dir; verifies md5 after write.

    file_filter: case-insensitive substring (e.g. ".sys", "EOS.dll"); omit for all.
    Returns per-file path, bytes, md5, and verified flag.
    """
    s = _pick_snapshot(game, ac, system, snapshot, pages)
    if not s:
        return json.dumps({"error": "snapshot not found"})
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    files = s["files"]
    if file_filter:
        needle = file_filter.lower()
        files = [f for f in files if needle in f["name"].lower()]
    results = []
    for f in files:
        url = (f"{hera.BASE}/download/{f['snapshot']}?file_name="
               f"{urllib.parse.quote(f['file_name'], safe='')}&hash={f['md5']}")
        dest = out / f["name"]
        try:
            hera._get_stream(url, dest)
            data = dest.read_bytes()
            digest = hashlib.md5(data).hexdigest()
            results.append({"file": f["name"], "path": str(dest),
                            "bytes": len(data), "md5": digest,
                            "verified": digest == f["md5"]})
        except Exception as e:  # noqa: BLE001
            results.append({"file": f["name"], "error": str(e)})
    return json.dumps({"snapshot": s["snapshot"], "timestamp": s["timestamp"],
                       "results": results}, indent=1)


@mcp.tool()
def check_latest(game: str, ac: str = "EasyAntiCheat",
                 system: str = "win64") -> str:
    """Quick check: newest snapshot ID + timestamp + which files changed."""
    s = _pick_snapshot(game, ac, system, None, 1)
    if not s:
        return json.dumps({"error": "no snapshots", "game": game})
    return json.dumps({
        "snapshot": s["snapshot"], "timestamp": s["timestamp"], "ago": s["ago"],
        "changed": [f["name"] for f in s["files"] if f["state"] != "unchanged"],
        "files": s["files"]}, indent=1)


if __name__ == "__main__":
    mcp.run()
