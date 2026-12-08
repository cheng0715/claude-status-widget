# -*- coding: utf-8 -*-
"""讀取 Claude session 狀態與對話紀錄（唯讀）。"""
import ctypes
import glob
import json
import os
import re
import time
from datetime import datetime

HOME = os.path.expanduser("~")
CLAUDE_DIR = os.path.join(HOME, ".claude")
SESS_DIR = os.path.join(CLAUDE_DIR, "sessions")
PROJ_DIR = os.path.join(CLAUDE_DIR, "projects")
IS_WIN = os.name == "nt"

CTX_WARN = 400_000
STUCK_SEC = 180
BG_MAX_SEC = 12 * 3600   # 背景工作超過 12 小時沒有結束通知，就當作已經不在了
EDIT_TOOLS = ("Edit", "Write", "NotebookEdit", "MultiEdit")


# ---------------------------------------------------------------- 工具
def lp(p):
    """Windows 長路徑前綴（transcript 路徑常超過 260 字元）。"""
    p = os.path.abspath(p)
    if IS_WIN and not p.startswith("\\\\?\\"):
        return "\\\\?\\" + p
    return p


if IS_WIN:
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)


def pid_alive(pid):
    try:
        pid = int(pid)
    except Exception:
        return False
    if not IS_WIN:
        try:
            os.kill(pid, 0)
            return True
        except OSError:
            return False
    # 注意：Windows 上 os.kill(pid, 0) 會終止程序，所以改用 OpenProcess
    h = _k32.OpenProcess(0x1000, False, pid)
    if not h:
        return ctypes.get_last_error() == 5
    code = ctypes.c_ulong()
    ok = _k32.GetExitCodeProcess(h, ctypes.byref(code))
    _k32.CloseHandle(h)
    return bool(ok) and code.value == 259


_start_cache = {}


def pid_start(pid):
    """程序啟動時間（epoch 秒）；取不到回傳 0。"""
    try:
        pid = int(pid)
    except Exception:
        return 0
    if pid in _start_cache:
        return _start_cache[pid]
    t = 0
    if IS_WIN:
        h = _k32.OpenProcess(0x1000, False, pid)
        if h:
            c, e, k, u = (ctypes.c_ulonglong() for _ in range(4))
            if _k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
                t = c.value / 1e7 - 11644473600
            _k32.CloseHandle(h)
    if len(_start_cache) > 300:
        _start_cache.clear()
    _start_cache[pid] = t
    return t


def fmt_dur(sec):
    sec = max(0, int(sec))
    if sec < 60:
        return f"{sec}秒"
    m = sec // 60
    if m < 60:
        return f"{m}分{sec % 60:02d}秒" if m < 10 else f"{m}分"
    h = m // 60
    if h < 24:
        return f"{h}小時{m % 60}分"
    return f"{h // 24}天{h % 24}小時"


def short_model(m):
    if not m:
        return ""
    mm = re.match(r"claude-([a-z]+)-(\d+)-(\d+)", m)
    if mm:
        return f"{mm.group(1).capitalize()} {mm.group(2)}.{mm.group(3)}"
    return m


def strip_md(s):
    s = str(s or "")
    s = re.sub(r"```.*?```", " ", s, flags=re.S)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"[*`#>|]", "", s)
    return s


def one_line(s, n=90):
    s = re.sub(r"\s+", " ", strip_md(s)).strip()
    return s if len(s) <= n else s[: n - 1] + "…"


def para(s, n=None):
    """保留換行的純文字（拿掉 markdown），用於說明區。"""
    s = strip_md(s)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    out, blank = [], False
    for ln in lines:
        if not ln:
            if not blank and out:
                out.append("")
            blank = True
            continue
        blank = False
        out.append(re.sub(r"^[-•]\s*", "• ", ln))
    s = "\n".join(out).strip()
    if n and len(s) > n:
        s = s[: n - 1] + "…"
    return s


_CJK = re.compile(r"[　-鿿＀-￯]")


def _cjk_line(ln):
    # Tk 只在空白處換行：中文為主的行把空白換成不斷行空白，讓它逐字換行，不會整段跳到下一行
    if len(_CJK.findall(ln)) * 3 >= len(ln.strip()):
        return ln.replace(" ", " ")
    return ln


def safe_text(s):
    """Tk 8.6 無法顯示 BMP 以外字元（多數 emoji）；並修正中英混排的換行。"""
    s = "".join(ch if ord(ch) < 0x10000 else "·" for ch in str(s or ""))
    return "\n".join(_cjk_line(ln) for ln in s.split("\n"))


def iso_to_epoch(ts):
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def tool_desc(name, inp):
    short = name.split("__")[-1]
    inp = inp or {}
    detail = ""
    for k in ("description", "action_summary", "command", "file_path", "pattern",
              "query", "url", "prompt", "skill", "title", "path"):
        v = inp.get(k)
        if isinstance(v, str) and v.strip():
            detail = v
            if k in ("file_path", "path"):
                detail = os.path.basename(v.rstrip("\\/")) or v
            break
    return short, one_line(detail, 70)


# ---------------------------------------------------------------- 讀檔
_path_cache = {}
_analysis_cache = {}
SKIP_PREFIX = (b'{"type":"api-request', b'{"type":"data-flow', b'{"type":"file-history',
               b'{"type":"queue-operation', b'{"type":"tools-used')


def find_transcript(session_id):
    p = _path_cache.get(session_id)
    if p and os.path.exists(p):
        return p
    hits = glob.glob(os.path.join(lp(PROJ_DIR), "*", session_id + ".jsonl"))
    if hits:
        _path_cache[session_id] = hits[0]
        return hits[0]
    return None


def parse_lines(lines):
    out = []
    for ln in lines:
        ln = ln.strip()
        if not ln or ln.startswith(SKIP_PREFIX):
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            pass
    return out


def read_tail_entries(path, nbytes):
    size = os.path.getsize(path)
    start = max(0, size - nbytes)
    with open(path, "rb") as f:
        f.seek(start)
        data = f.read()
    lines = data.split(b"\n")
    if start > 0:
        lines = lines[1:]
    return parse_lines(lines), start == 0


def apply_plan(plan, inp):
    if isinstance(inp.get("items"), list):
        return [[str(i.get("content", "")), str(i.get("status", "pending"))] for i in inp["items"]]
    plan = [list(x) for x in plan]
    if inp.get("advance"):
        cur = next((i for i, x in enumerate(plan) if x[1] == "in_progress"), None)
        if cur is not None:
            plan[cur][1] = "completed"
            nxt = next((i for i in range(cur + 1, len(plan)) if plan[i][1] == "pending"), None)
        else:
            nxt = next((i for i, x in enumerate(plan) if x[1] == "pending"), None)
        if nxt is not None:
            plan[nxt][1] = "in_progress"
    for n in inp.get("done") or []:
        if isinstance(n, int) and 1 <= n <= len(plan):
            plan[n - 1][1] = "completed"
    s = inp.get("start")
    if isinstance(s, int) and 1 <= s <= len(plan):
        for x in plan:
            if x[1] == "in_progress":
                x[1] = "pending"
        plan[s - 1][1] = "in_progress"
    return plan


def is_real_prompt(entry):
    if entry.get("isMeta"):
        return False
    c = (entry.get("message") or {}).get("content")
    if isinstance(c, str):
        return not c.lstrip().startswith("<")
    if isinstance(c, list):
        if any(isinstance(b, dict) and b.get("type") == "tool_result" for b in c):
            return False
        return any(isinstance(b, dict) and b.get("type") == "text"
                   and not str(b.get("text", "")).lstrip().startswith("<") for b in c)
    return False


def _result_text(b):
    c = b.get("content")
    if isinstance(c, list):
        c = " ".join(str(x.get("text", "")) for x in c if isinstance(x, dict))
    return str(c or "")


_TASK_ID_RE = re.compile(r"<task-id>(.*?)</task-id>", re.S)
_OUT_RE = re.compile(r"(?:written to|output[_ ]file)[:\s]+([^\s\"'<>]+?\.output)", re.I)


def _note_bg(bg, block, tur, tool, ts):
    """工具結果若表示「已轉到背景執行」，記下這個背景工作。"""
    if not isinstance(tur, dict):
        return
    tid = tur.get("backgroundTaskId") or tur.get("taskId")
    kind = "cmd"
    if not tid and str(tur.get("status") or "") in ("async_launched", "running_in_background"):
        tid = tur.get("agentId") or tur.get("task_id")
        kind = "agent"
    if not tid:
        return
    short, inp = tool or ("", {})
    inp = inp or {}
    if short in ("Agent", "Task"):
        kind = "agent"
    desc = inp.get("description") or one_line(inp.get("command") or inp.get("prompt") or short or "背景工作", 60)
    out = tur.get("backgroundOutputPath") or tur.get("outputFile") or tur.get("output_file")
    if not out:
        m = _OUT_RE.search(_result_text(block))
        out = m.group(1) if m else None
    bg[str(tid)] = {"desc": str(desc), "since": iso_to_epoch(ts) or time.time(), "out": out, "kind": kind,
                    "timeout": bool(tur.get("timedOutAfterMs"))}


def analyze(path):
    try:
        st = os.stat(path)
    except OSError:
        return {}
    key = (path, st.st_size, st.st_mtime)
    if key in _analysis_cache:
        return _analysis_cache[key]

    entries, whole = read_tail_entries(path, 2_000_000)
    if not whole and not any(e.get("type") == "assistant" for e in entries):
        entries, whole = read_tail_entries(path, 10_000_000)

    r = {"title": None, "last_prompt": None, "model": None, "ctx": None, "plan": [],
         "recap": None, "ask": None, "actions": [], "closing": None, "last": None,
         "pending": None, "last_text": None, "tools_this_turn": 0, "turn_start": None,
         "files": [], "errors": 0, "last_error": None, "err_streak": 0, "mtime": st.st_mtime}
    tool_uses = []
    tool_by_id = {}
    bg = {}          # 背景工作：task_id -> {desc, since, out, kind}
    results = set()
    after_wrap = False
    for e in entries:
        t = e.get("type")
        if t == "last-prompt":
            r["last_prompt"] = e.get("lastPrompt") or r["last_prompt"]
        elif t == "custom-title":
            r["title"] = e.get("customTitle") or r["title"]
        elif t == "user":
            if e.get("isSidechain"):
                continue
            c = (e.get("message") or {}).get("content")
            # 背景工作結束（完成 / 失敗 / 被停止）的通知
            ctext = c if isinstance(c, str) else (
                " ".join(str(b.get("text", "")) for b in c if isinstance(b, dict)) if isinstance(c, list) else "")
            if "<task-notification>" in ctext:
                for tid in _TASK_ID_RE.findall(ctext):
                    bg.pop(tid.strip(), None)
            tur = e.get("toolUseResult")
            if isinstance(c, list):
                for b in c:
                    if isinstance(b, dict) and b.get("type") == "tool_result":
                        _note_bg(bg, b, tur, tool_by_id.get(b.get("tool_use_id")), e.get("timestamp"))
                        results.add(b.get("tool_use_id"))
                        if b.get("is_error"):
                            r["errors"] += 1
                            r["err_streak"] += 1
                            r["last_error"] = one_line(_result_text(b), 120)
                        else:
                            r["err_streak"] = 0
            if is_real_prompt(e):
                r.update(recap=None, ask=None, actions=[], closing=None, plan=[], tools_this_turn=0,
                         files=[], errors=0, last_error=None, err_streak=0, turn_start=e.get("timestamp"))
                after_wrap = False
        elif t == "assistant":
            if e.get("isSidechain"):
                continue
            m = e.get("message") or {}
            r["model"] = m.get("model") or r["model"]
            u = m.get("usage")
            if u:
                r["ctx"] = (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0) \
                    + (u.get("cache_read_input_tokens") or 0)
            ts = e.get("timestamp")
            for b in m.get("content") or []:
                if not isinstance(b, dict):
                    continue
                bt = b.get("type")
                if bt == "tool_use":
                    name = b.get("name", "")
                    inp = b.get("input") or {}
                    short = name.split("__")[-1]
                    tool_uses.append((b.get("id"), name, inp, ts))
                    tool_by_id[b.get("id")] = (short, inp)
                    if short in ("TaskStop", "KillShell", "KillBash"):
                        stop_id = str(inp.get("task_id") or inp.get("shell_id") or "")
                        bg.pop(stop_id, None)
                    r["tools_this_turn"] += 1
                    if short == "update_plan":
                        r["plan"] = apply_plan(r["plan"], inp)
                    elif short == "wrap_up":
                        r["recap"] = inp.get("recap")
                        r["ask"] = inp.get("ask")
                        acts = inp.get("actions") or []
                        if isinstance(acts, str):
                            try:
                                acts = json.loads(acts)
                            except Exception:
                                acts = []
                        r["actions"] = [str(a.get("label") or a.get("action") or "")
                                        for a in acts if isinstance(a, dict)]
                        r["actions"] = [a for a in r["actions"] if a]
                        r["plan"] = [[x[0], "completed"] for x in r["plan"]]
                        r["closing"] = None
                        after_wrap = True
                    else:
                        r["last"] = ("tool", name, inp, ts)
                        if short in EDIT_TOOLS:
                            fp = inp.get("file_path") or inp.get("notebook_path")
                            if fp:
                                bn = os.path.basename(str(fp))
                                if bn in r["files"]:
                                    r["files"].remove(bn)
                                r["files"].append(bn)
                elif bt == "text" and str(b.get("text", "")).strip():
                    r["last"] = ("text", b.get("text"), None, ts)
                    r["last_text"] = b.get("text")
                    if after_wrap:
                        r["closing"] = (r["closing"] + "\n\n" if r["closing"] else "") + b.get("text")
                elif bt == "thinking":
                    r["last"] = ("thinking", None, None, ts)
    if tool_uses:
        tid, name, inp, ts = tool_uses[-1]
        if tid not in results:
            r["pending"] = (name, inp, ts)
    r["bg"] = [dict(v, id=k) for k, v in bg.items()]
    if len(_analysis_cache) > 200:
        _analysis_cache.clear()
    _analysis_cache[key] = r
    return r


# ---------------------------------------------------------------- 等你回覆的內容
def build_question(status, a):
    """回傳 dict(kind, ask, options=[(label, desc)], note) 或 None。"""
    pend = a.get("pending")
    if status == "busy" and pend:
        short = pend[0].split("__")[-1]
        inp = pend[1] or {}
        if short == "AskUserQuestion":
            qs = inp.get("questions") or []
            parts, opts = [], []
            for q in qs:
                if not isinstance(q, dict):
                    continue
                parts.append(str(q.get("question") or ""))
                for o in q.get("options") or []:
                    if isinstance(o, dict) and o.get("label"):
                        opts.append((str(o["label"]), str(o.get("description") or "")))
                if len(qs) > 1:
                    break  # 多題時只放第一題的選項按鈕
            more = f"（共 {len(qs)} 題，其餘請在 app 裡回答）" if len(qs) > 1 else ""
            return {"kind": "ask", "ask": parts[0] if parts else "Claude 有問題要問你",
                    "options": opts, "note": "這題在 Claude app 裡是對話框：點同一個選項，或選「其他」後貼上。" + more}
        if short == "ExitPlanMode":
            plan = str(inp.get("plan") or "")
            if not plan:
                pf = inp.get("planFilePath") or ""
                try:
                    with open(lp(pf), encoding="utf-8") as fh:
                        plan = fh.read()
                except Exception:
                    plan = ""
            return {"kind": "plan", "ask": "要核准這份計畫嗎？", "options": [],
                    "plan": para(plan, 600), "note": "請到 Claude app 按「核准」或提出修改。"}
    if status == "idle" and a.get("ask"):
        return {"kind": "decide", "ask": a["ask"], "options": [(x, "") for x in a.get("actions") or []],
                "note": ""}
    return None


# ---------------------------------------------------------------- 彙整
def collect_sessions():
    sessions = []
    now = time.time()
    for f in glob.glob(os.path.join(SESS_DIR, "*.json")):
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:
            continue
        if not pid_alive(d.get("pid")):
            continue
        sid = d.get("sessionId")
        if not sid:
            continue
        tp = find_transcript(sid)
        a = analyze(tp) if tp else {}
        status = str(d.get("status") or "idle")
        q = build_question(status, a)

        # 還在跑的背景工作（session 重開過的話，之前的背景工作已經不在了）
        pstart = pid_start(d.get("pid"))
        bg = []
        for b in a.get("bg") or []:
            if pstart and b["since"] < pstart - 5:
                continue
            if now - b["since"] > BG_MAX_SEC:
                continue
            out_m = None
            if b.get("out"):
                try:
                    out_m = os.path.getmtime(lp(b["out"]))
                except OSError:
                    pass
            bg.append(dict(b, out_mtime=out_m))

        state = status
        if status == "busy" and q:
            state = "waiting"
        elif status == "idle":
            state = "decide" if q else ("bg" if bg else "idle")

        warnings = []
        stuck_since = None
        activity = ""
        pend = a.get("pending")
        last = a.get("last")
        if status == "busy":
            if pend and pend[0].split("__")[-1] not in ("update_plan", "wrap_up"):
                tool, det = tool_desc(pend[0], pend[1])
                activity = f"⚙ 執行 {tool}" + (f"：{det}" if det else "")
                activity_since = iso_to_epoch(pend[2])
            elif last:
                activity_since = None
                if last[0] == "tool":
                    tool, det = tool_desc(last[1], last[2])
                    activity = f"⚙ {tool}" + (f"：{det}" if det else "")
                elif last[0] == "text":
                    activity = "▸" + one_line(last[1], 110)
                else:
                    activity = "… 思考中"
            else:
                activity_since = None
                activity = "… 思考中"
            if state == "busy" and a.get("mtime") and now - a["mtime"] > STUCK_SEC:
                stuck_since = a["mtime"]
        else:
            activity_since = None
            if not q:
                if a.get("recap"):
                    activity = ("▸" if bg else "✔") + one_line(a["recap"], 160)
                elif a.get("last_text"):
                    activity = "▸" + one_line(a["last_text"], 140)

        if a.get("ctx") and a["ctx"] > CTX_WARN:
            warnings.append(f"上下文 {a['ctx'] // 1000}k 快滿了，回應會變慢、變貴，建議開新 session")

        cwd = d.get("cwd") or ""
        scratch = "scratch-workspaces" in cwd
        folder = "（臨時資料夾）" if scratch else (os.path.basename(cwd.rstrip("\\/")) or cwd)
        sessions.append({
            "id": sid,
            "pid": d.get("pid"),
            "title": d.get("name") or a.get("title") or sid[:8],
            "status": status,
            "state": state,
            "since": (d.get("statusUpdatedAt") or d.get("updatedAt") or 0) / 1000.0,
            "cwd": cwd,
            "folder": folder,
            "model": short_model(a.get("model")),
            "ctx": a.get("ctx"),
            "plan": a.get("plan") or [],
            "activity": activity,
            "activity_since": activity_since,
            "prompt": a.get("last_prompt"),
            "tools": a.get("tools_this_turn", 0),
            "files": a.get("files") or [],
            "errors": a.get("errors", 0),
            "last_error": a.get("last_error"),
            # 出錯：最近的指令連續失敗（工作中要連續 2 次，已停下來的 1 次就算）
            "failing": a.get("err_streak", 0) >= (2 if status == "busy" else 1),
            "warnings": warnings,
            "stuck_since": stuck_since,
            "question": q,
            "bg": bg,
            "recap": a.get("recap"),
            "closing": a.get("closing"),
        })
    order = {"waiting": 0, "decide": 1, "busy": 2, "bg": 3, "idle": 4}
    sessions.sort(key=lambda s: (order.get(s["state"], 2), -s["since"]))
    return sessions
