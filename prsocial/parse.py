from __future__ import annotations
import json, re
from typing import Any, Iterator

CAB_RE = re.compile(r'<script[^>]*id="cab-data"[^>]*>(.*?)</script>', re.S)
DATA_RE = re.compile(r'<script[^>]*type="application/json"[^>]*>(.*?)</script>', re.S)

def cab_data(html: str) -> dict | None:
    m = CAB_RE.search(html)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None

def all_json_blobs(html: str) -> Iterator[Any]:
    for m in DATA_RE.finditer(html):
        try:
            yield json.loads(m.group(1))
        except json.JSONDecodeError:
            continue

def walk(obj: Any) -> Iterator[Any]:
    yield obj
    if isinstance(obj, dict):
        for v in obj.values():
            yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)

def task_rows(html: str) -> list[dict]:
    """Cari semua list-of-dict yang punya kunci 'action' -> baris tugas."""
    found: list[dict] = []
    seen: set[int] = set()
    blobs = [cab_data(html)] + list(all_json_blobs(html))
    for blob in blobs:
        if not blob:
            continue
        for node in walk(blob):
            if not isinstance(node, list) or not node:
                continue
            if not all(isinstance(x, dict) for x in node):
                continue
            if not any("action" in x and ("net" in x or "network" in x) for x in node):
                continue
            if id(node) in seen:
                continue
            seen.add(id(node))
            found.extend(node)
    # dedupe by id
    out, ids = [], set()
    for row in found:
        rid = row.get("id") or row.get("task") or row.get("n")
        if rid is not None:
            if rid in ids:
                continue
            ids.add(rid)
        out.append(row)
    return out

def normalize(row: dict) -> dict:
    return {
        "id": row.get("id") or row.get("task") or row.get("n"),
        "net": row.get("net") or row.get("network"),
        "action": row.get("action"),
        "target": row.get("target") or row.get("acc") or "",
        "url": row.get("url") or "",
        "reward": row.get("reward") or row.get("sum") or row.get("pay"),
        "limit": row.get("limit"),
        "deadline": row.get("deadline") or row.get("ttl") or row.get("when"),
        "raw": row,
    }

def user_stats(html: str) -> dict:
    d = cab_data(html) or {}
    return (d.get("frame") or {}).get("counts") or {}

def site_stats(html: str) -> dict:
    d = cab_data(html) or {}
    return (d.get("page") or {}).get("stats") or {}
