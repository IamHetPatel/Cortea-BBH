"""Minimal Cortea Audit Clue client: cached, idempotent PBC requests.

Usage: python3 engine/cortea_client.py --live practice GJ-2025-0000006 [more ids]
One entry per request so each response maps documents to exactly one entry.
Never re-requests an entry already in the cache (each ID costs 1 unit every time).
"""
import hashlib, json, os, pathlib, re, sys, time, urllib.request, urllib.error

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = "https://audit-clue.exe.xyz"


def _token():
    for line in (ROOT / ".env").read_text().splitlines():
        if line.startswith("CORTEA_TOKEN="):
            return line.split("=", 1)[1].strip().strip('"')
    raise SystemExit("CORTEA_TOKEN missing in .env")


def blocked():
    """The shared kill switch: BLOCK_API_REQUESTS in the environment, or "1" in data/.block_api_requests (set by the
    backend's Block All API Requests toggle). Either one stops every call before it leaves this machine."""
    if os.environ.get("BLOCK_API_REQUESTS", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    flag = ROOT / "data" / ".block_api_requests"
    return flag.exists() and flag.read_text().strip() == "1"


# The only paths this client may call: the dataset's own API routes. A download path comes from the API's reply, so
# it is checked too; nothing else (another host, a full URL, "..") can be requested.
_API_PATH = re.compile(r"/api/(practice|final)/(pbc|usage|documents/[A-Za-z0-9_-]{1,128})")


def _inside(folder, name):
    """folder/name, refused unless it stays directly inside folder (no separators or '..' smuggled in the name)."""
    base = os.path.realpath(folder)
    target = os.path.realpath(os.path.join(base, name))
    if os.path.commonpath([base, target]) != base or os.path.dirname(target) != base:
        raise ValueError(f"path leaves its folder: {name!r}")
    return pathlib.Path(target)


def _call(method, path, body=None, headers=None, raw=False):
    if not _API_PATH.fullmatch(path or ""):
        raise ValueError(f"refusing to call a path that is not one of our API routes: {path!r}")
    if blocked():
        raise SystemExit("blocked: Block All API Requests is on (BLOCK_API_REQUESTS or data/.block_api_requests); "
                         "nothing was sent to " + BASE + path)
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Authorization", "Bearer " + _token())
    if body is not None:
        req.add_header("Content-Type", "application/json")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    for _attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                data = r.read()
                return (r.status, data if raw else json.loads(data), dict(r.headers))
        except urllib.error.HTTPError as e:
            if e.code in (429, 503):
                time.sleep(int(e.headers.get("Retry-After", "2")) + 1)
                continue
            return (e.code, json.loads(e.read() or b"{}"), dict(e.headers))
    raise SystemExit("gave up after retries: " + path)


def cache_dir(dataset):
    d = ROOT / "data" / dataset / "pbc"
    (d / "docs").mkdir(parents=True, exist_ok=True)
    return d


def pbc(dataset, entry):
    """Request one entry's documents. Returns the cached response if we hold it."""
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,63}", str(entry)):
        raise ValueError(f"not an entry number: {entry!r}")     # an entry number names the cache file below
    d = cache_dir(dataset)
    f = _inside(d, f"{entry}.json")
    if f.exists():
        return json.loads(f.read_text()), False
    key = hashlib.sha256(f"{dataset}|{entry}".encode()).hexdigest()
    status, resp, _ = _call("POST", f"/api/{dataset}/pbc", {"transaction_ids": [entry]},
                            {"Idempotency-Key": key})
    resp["_http_status"] = status
    f.write_text(json.dumps(resp, indent=1))
    for doc in resp.get("documents", []):
        out = _inside(d / "docs", f"{doc['document_id']}__{doc['filename'].replace('/', '_')}")
        if not out.exists():
            s, data, h = _call("GET", doc["download_path"], raw=True)
            if s == 200:
                out.write_bytes(data)
    return resp, True


def usage(dataset):
    return _call("GET", f"/api/{dataset}/usage")[1]


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[1] != "--live":
        raise SystemExit(__doc__)
    ds = sys.argv[2]
    for e in sys.argv[3:]:
        r, fresh = pbc(ds, e)
        docs = r.get("documents", [])
        print(f"{e} http={r['_http_status']} {'NEW' if fresh else 'cached'} docs={len(docs)} "
              f"unavailable={len(r.get('unavailable', []))} {r.get('code', '')} {r.get('reason', '')}")
        for x in docs:
            print(f"    {x['document_id']}  {x['content_type']:24} {x['filename']}")
        for u in r.get("unavailable", []):
            print(f"    UNAVAILABLE {u['status']}: {u['reference']} | {u['reason']}")
    print("usage:", usage(ds))
