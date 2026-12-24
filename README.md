# hera-dl

CLI client for [hera.dword.xyz](https://hera.dword.xyz) — an anti-cheat file
version tracker. List tracked games, browse per-version file snapshots, and
download files directly. Pure Python 3, stdlib only, no dependencies.

```bash
python hera.py list
python hera.py history "ROB RUN"
python hera.py files "ROB RUN"
python hera.py download "ROB RUN" --file ".sys" --out ./downloads
python hera.py watch
```

## Commands

| Command | Description |
|---|---|
| `list` | All tracked games with AC type and last-update timestamp |
| `history <game>` | Snapshot history (snapshot ID, timestamp, file count) |
| `files <game>` | File list for a snapshot (default: latest) |
| `download <game>` | Download files — `--file` substring filter, `--snapshot` ID or `latest`, `--out` dir |
| `watch` | Live SSE stream of site updates (Ctrl-C to stop) |

Common flags: `--ac EasyAntiCheat` (default), `--system win64`, `--pages N`.

## How it works

The site is server-rendered with htmx fragments — there is no JSON API, so the
client scrapes the HTML it already serves:

| Endpoint | Purpose |
|---|---|
| `GET /dashboard` | Game table (name, AC type, last update) |
| `GET /games/{name}/{ac}/history?page=N&system={sys}` | Version rows + embedded per-file tables |
| `GET /download/{snapshot}?file_name={f}&hash={md5}` | 307 → presigned S3 URL (5 min expiry) |
| `GET /events` | SSE stream (`game-update` events) |

Download URLs redirect to `s3.dword.xyz` (Garage S3) with a presigned
`AWS4-HMAC-SHA256` query. The `hash` parameter is the file's MD5 — verify
integrity locally against it.

## MCP server

`hera_mcp.py` exposes the same functionality over MCP (stdio) for coding agents.
Requires `pip install mcp` (the CLI itself is stdlib-only).

| Tool | Description |
|---|---|
| `list_games` | Tracked games catalog |
| `get_history` | Snapshot history for a game |
| `get_files` | Per-file md5/size/state for a snapshot |
| `download_files` | Fetch files into a dir, md5-verified |
| `check_latest` | Newest snapshot + changed files |

Register (Devin CLI):

```bash
devin mcp add hera -s user -- python /path/to/hera_mcp.py
```

Or in `mcp_config.json` (`mcpServers`):

```json
"hera": {
  "command": "python",
  "args": ["C:\\path\\to\\hera_mcp.py"]
}
```

Works with any MCP client that supports stdio servers.

## Install

No dependencies. Requires Python 3.10+.

```bash
pipx install .        # installs `hera` on PATH
# or just run it
python hera.py list
```

## Example

```console
$ python hera.py history "ROB RUN"
[1605] 2026-12-23T14:34:39+00:00 (14 hours ago) — 4 files
[1538] 2026-12-11T09:33:17+00:00 (12 days ago) — 4 files
[1473] 2026-11-30T17:06:54+00:00 (23 days ago) — 4 files

$ python hera.py files "ROB RUN"
modified     35.9 MB 926022e2260f80a15f0024c29a912f0a EasyAntiCheat.packed.dll
modified     22.7 MB 2ea825bc34488c8aa9c85ce17b86c29d EasyAntiCheat_EOS.dll
modified   1018.4 KB 500bdd6d56a75dab7900f49f5667aab7 EasyAntiCheat_EOS.exe
modified     47.0 MB 3ad0ae1e0190fd51b36a39cf332ea145 EasyAntiCheat_EOS.sys
```

## License

MIT
