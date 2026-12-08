# -*- coding: utf-8 -*-
"""今日統計：今天完成了哪些工作、各 session 花了多久、輸出多少 token。"""
import glob
import os
import re
import time
from datetime import datetime

from cw_data import PROJ_DIR, lp, parse_lines, iso_to_epoch, is_real_prompt

CHUNK = 4 * 1024 * 1024
_TS = re.compile(rb'"timestamp":"([^"]+)"')
_cache = {}


def today_start():
    n = datetime.now()
    return datetime(n.year, n.month, n.day).timestamp()


def _read_today_region(path, t0):
    """從檔尾往回讀，直到讀到今天以前的時間戳或檔頭。"""
    size = os.path.getsize(path)
    pos = size
    chunks = []
    while pos > 0:
        start = max(0, pos - CHUNK)
        with open(path, "rb") as f:
            f.seek(start)
            data = f.read(pos - start)
        chunks.append(data)
        pos = start
        m = _TS.search(data)
        if m:
            ts = iso_to_epoch(m.group(1).decode("ascii", "ignore"))
            if ts is not None and ts < t0:
                break
    blob = b"".join(reversed(chunks))
    lines = blob.split(b"\n")
    if pos > 0:
        lines = lines[1:]
    return parse_lines(lines)


def _file_stats(path, t0):
    st = os.stat(path)
    key = (path, st.st_size, st.st_mtime, t0)
    if key in _cache:
        return _cache[key]
    entries = _read_today_region(path, t0)
    title = None
    done = []
    out_tokens = 0
    seen_msgs = set()
    work = 0.0
    turn_start = None
    turn_end = None
    prompts = 0
    for e in entries:
        t = e.get("type")
        if t == "custom-title":
            title = e.get("customTitle") or title
            continue
        if e.get("isSidechain"):
            continue
        ts = iso_to_epoch(e.get("timestamp"))
        if t == "user" and is_real_prompt(e):
            if turn_start is not None and turn_end is not None:
                work += max(0.0, turn_end - max(turn_start, t0))
            turn_start, turn_end = ts, None
            if ts and ts >= t0:
                prompts += 1
        elif t == "assistant":
            if ts is None or ts < t0:
                continue
            turn_end = ts
            m = e.get("message") or {}
            mid = m.get("id") or e.get("requestId")
            u = m.get("usage") or {}
            if mid not in seen_msgs and u:
                seen_msgs.add(mid)
                out_tokens += u.get("output_tokens") or 0
            for b in m.get("content") or []:
                if isinstance(b, dict) and b.get("type") == "tool_use" \
                        and b.get("name", "").split("__")[-1] == "wrap_up":
                    rc = (b.get("input") or {}).get("recap")
                    if rc:
                        done.append((ts, rc))
    if turn_start is not None and turn_end is not None:
        work += max(0.0, turn_end - max(turn_start, t0))
    r = {"title": title, "done": done, "out_tokens": out_tokens, "work": work, "prompts": prompts}
    if len(_cache) > 300:
        _cache.clear()
    _cache[key] = r
    return r


def collect_today(names=None):
    """names: {sessionId: 標題}，用來補上 transcript 中沒有的標題。"""
    names = names or {}
    t0 = today_start()
    per = []
    for path in glob.glob(os.path.join(lp(PROJ_DIR), "*", "*.jsonl")):
        try:
            if os.path.getmtime(path) < t0:
                continue
            s = _file_stats(path, t0)
        except Exception:
            continue
        if not s["prompts"] and not s["done"] and not s["out_tokens"]:
            continue
        sid = os.path.basename(path)[:-6]
        per.append({"id": sid, "title": names.get(sid) or s["title"] or sid[:8],
                    "done": s["done"], "work": s["work"], "out_tokens": s["out_tokens"],
                    "prompts": s["prompts"]})
    per.sort(key=lambda x: -x["work"])
    return {
        "date": time.strftime("%Y/%m/%d"),
        "done": sum(len(p["done"]) for p in per),
        "work": sum(p["work"] for p in per),
        "out_tokens": sum(p["out_tokens"] for p in per),
        "prompts": sum(p["prompts"] for p in per),
        "sessions": per,
    }
