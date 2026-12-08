# -*- coding: utf-8 -*-
"""小圖案 + 狀態面板（差異更新，不會整個重畫）。"""
import ctypes
import json
import math
import os
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import font as tkfont

from PIL import Image, ImageTk

import cw_art as ART
import cw_data as D
import cw_stats
import cw_system as S

IS_WIN = os.name == "nt"
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "widget_config.json")

BG = "#1F1E1D"
CARD = "#2B2A27"
CARD_DIM = "#252422"
BORDER = "#3D3B36"
TEXT = "#ECE9E2"
SUB = "#CFCAC0"
MUTED = "#A39E93"
DIM = "#7A766E"
ORANGE = "#D97757"
GREEN = "#7FB069"
AMBER = "#E0A84B"
RED = "#E06C6C"
BLUE = "#6A9BD8"
PURPLE = "#A98BE0"
KEY = "#FF00FE"

STATE_STYLE = {
    "busy": ("工作中", ORANGE),
    "waiting": ("等你回答", AMBER),
    "decide": ("等你決定", AMBER),
    "idle": ("已完成", GREEN),
    "bg": ("背景執行中", PURPLE),
}
Q_HEAD = {"decide": "要你決定", "ask": "要你回答", "plan": "要你核准計畫"}

DEFAULTS = {"show_idle": True, "sound": False, "toast": True, "expanded": False, "interval": 5,
            "pinned": [], "sunk": [], "hidden": [], "dnd_until": 0, "fs_hide": True,
            "focus": False,            # 僅顯示需處理
            "pills": "names",          # 膠囊列：names / dots / off
            "ctx_yellow": 120000,      # context 細條轉黃
            "ctx_red": 160000,         # context 細條轉紅
            "mascot_scale": 2.0}       # 小圖案大小（1 = 原本大小）

# Claude 吉祥物（像素圖）：每格寬 1、高 2（與終端機裡的小螃蟹比例相同）
RECENT_SEC = 30 * 60                   # 「剛完成」的時間範圍
MAX_PILLS = 4
POP_BG = "#2F2D2A"
POP_HI = "#4A463F"


def needs_action(s):
    """等你決定 / 等你回答 / 出錯 / 可能卡住。"""
    return s["state"] in ("waiting", "decide") or bool(s.get("failing")) or bool(s.get("stuck_since"))


def pill_style(s):
    """膠囊的顏色與狀態字。"""
    if s.get("failing"):
        return RED, "出錯"
    if s.get("stuck_since"):
        return RED, "可能卡住"
    if s["state"] in ("waiting", "decide"):
        return AMBER, STATE_STYLE[s["state"]][0]
    if s["state"] == "busy":
        return BLUE, "工作中"
    if s["state"] == "bg":
        return PURPLE, "背景執行中（還沒真的完成）"
    return GREEN, "已完成，可派新工作"


def pill_word(s):
    """膠囊列右邊的短狀態字。"""
    if s.get("failing"):
        return "出錯"
    if s.get("stuck_since"):
        return "卡住?"
    if s["state"] == "decide":
        return "等你決定"
    if s["state"] == "waiting":
        return "等你"
    return {"busy": "工作中", "bg": "背景跑"}.get(s["state"], "完成")


def bg_lines(s, limit=3):
    """背景工作的說明文字（含已跑多久、最後輸出時間）。"""
    now = time.time()
    out = []
    for b in (s.get("bg") or [])[:limit]:
        t = f"⏳ 背景：{D.one_line(b['desc'], 50)}（已跑 {D.fmt_dur(now - b['since'])}"
        om = b.get("out_mtime")
        if om and om > b["since"] + 2:
            t += f"，最後輸出 {D.fmt_dur(now - om)}前"
        out.append(t + "）")
    more = len(s.get("bg") or []) - limit
    if more > 0:
        out.append(f"⏳ 還有 {more} 個背景工作")
    return out


def short_name(title, units=8):
    """2~4 個中文字（或約 8 個英數字）的簡稱。"""
    t = "".join(ch for ch in str(title or "") if ch not in "「」『』()（）[]【】<>\"'`")
    t = t.strip()
    # 很多標題都以「Claude」開頭，拿掉才分得出來
    if t.lower().startswith("claude") and len(t) > 7:
        t = t[6:].lstrip(" -:：·")
    out, used = "", 0
    for ch in t:
        w = 2 if ord(ch) > 0x2E7F else 1
        if used + w > units:
            break
        if ch == " " and used >= units - 2:
            break
        out += ch
        used += w
    return out.strip() or "?"


def load_config():
    try:
        with open(CONFIG_PATH, encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except Exception:
        cfg = {}
    for k, v in DEFAULTS.items():
        cfg.setdefault(k, list(v) if isinstance(v, list) else v)
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def work_area_at(x, y, fallback):
    if IS_WIN:
        try:
            class RECT(ctypes.Structure):
                _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]

            class MI(ctypes.Structure):
                _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", RECT), ("rcWork", RECT), ("dwFlags", ctypes.c_ulong)]

            class PT(ctypes.Structure):
                _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
            u32 = ctypes.windll.user32
            u32.MonitorFromPoint.restype = ctypes.c_void_p
            hmon = u32.MonitorFromPoint(PT(int(x), int(y)), 2)
            mi = MI()
            mi.cbSize = ctypes.sizeof(MI)
            if u32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi)):
                w = mi.rcWork
                return w.l, w.t, w.r, w.b
        except Exception:
            pass
    return fallback


def fit_font(font, text, width):
    """文字超過 width 像素就從尾巴截掉並加「…」。"""
    if width <= 0 or font.measure(text) <= width:
        return text
    while text and font.measure(text + "…") > width:
        text = text[:-1]
    return text + "…"


def bind_tree(widget, seq, fn):
    widget.bind(seq, fn)
    for c in widget.winfo_children():
        bind_tree(c, seq, fn)


# ======================================================================
# 一張 session 卡片
# ======================================================================
class Card:
    def __init__(self, app, parent, s):
        self.app = app
        self.sid = s["id"]
        self.s = s
        self.outer = tk.Frame(parent, bg=BG)
        self.ssig = None
        self.w = {}
        self.build(s)

    # 結構簽章：只有這些改變時才重建；其他文字在原處更新
    def struct_sig(self, s):
        a = self.app
        return (s["state"], s["id"] in a.cfg["pinned"], s["id"] in a.cfg["sunk"],
                s["id"] in a.desc_open, json.dumps(s["question"], ensure_ascii=False, sort_keys=True),
                s["recap"] if s["question"] else None, s["closing"] if s["question"] else None,
                bool(s["plan"]), bool(s["files"]), bool(s["errors"]), len(s["warnings"]),
                bool(s["stuck_since"]), bool(s["prompt"]), bool(s["activity"]), bool(s["activity_since"]),
                bool(s.get("failing")), len(s.get("bg") or []))

    def sync(self, s):
        self.s = s
        if self.struct_sig(s) != self.ssig:
            self.build(s)
        else:
            self.update(s)

    def build(self, s):
        a, sc = self.app, self.app.sc
        for c in self.outer.winfo_children():
            c.destroy()
        self.w = {}
        sunk = s["id"] in a.cfg["sunk"]
        pinned = s["id"] in a.cfg["pinned"]
        q = s["question"]
        label, color = STATE_STYLE.get(s["state"], (s["status"], BLUE))
        cbg = CARD_DIM if sunk else CARD
        fg = DIM if sunk else TEXT
        wl = a.PW - int(64 * sc)
        P = lambda n: int(n * sc)

        card = tk.Frame(self.outer, bg=cbg, highlightthickness=2 if q else 1,
                        highlightbackground=AMBER if q else BORDER)
        card.pack(fill="x", pady=(0, P(6)))
        self.w["card"] = card
        self.w["card_hl"] = (2 if q else 1, AMBER if q else BORDER)
        # context 使用量細條（卡片最上方）
        cb = tk.Frame(card, bg="#3A3833", height=max(2, round(2 * sc)))
        cb.pack(side="top", fill="x")
        fill = tk.Frame(cb, bg=GREEN)
        fill.place(x=0, y=0, relheight=1, relwidth=0)
        self.w["ctxbar"] = fill
        tk.Frame(card, bg=DIM if sunk else color, width=P(4)).pack(side="left", fill="y")
        body = tk.Frame(card, bg=cbg)
        body.pack(side="left", fill="both", expand=True, padx=P(10), pady=P(7))

        r1 = tk.Frame(body, bg=cbg)
        r1.pack(fill="x")
        # 右邊的「⋯」和經過時間先排，標題最後排並依剩下的寬度截短，避免把卡片撐出面板
        more = tk.Label(r1, text=" ⋯ ", bg=cbg, fg=MUTED, font=a.f_title, cursor="hand2")
        more.pack(side="right")
        more.bind("<Button-1>", lambda e: a.card_menu(e, self.sid))
        self.w["elapsed"] = tk.Label(r1, text="", bg=cbg, fg=MUTED, font=a.f_small)
        self.w["elapsed"].pack(side="right")
        tags = [(f" {label} ", DIM if sunk else color, "#1F1E1D")]
        if s.get("failing") or s["stuck_since"]:
            tags.append((" 出錯 " if s.get("failing") else " 可能卡住 ", RED, "#1F1E1D"))
        if pinned:
            tags.append((" 釘選 ", "#45423C", SUB))
        used = 0
        for i, (t, bgc, fgc) in enumerate(tags):
            tk.Label(r1, text=t, bg=bgc, fg=fgc, font=a.f_small).pack(side="left", padx=(P(4) if i else 0, 0))
            used += a.f_small.measure(t) + (P(4) if i else 0)
        room = wl - used - P(6) - a.f_title.measure(" ⋯ ") - a.f_small.measure("59分59秒") + P(18)
        tk.Label(r1, text=fit_font(a.f_title, D.safe_text(D.one_line(s["title"], 40)), room), bg=cbg, fg=fg,
                 font=a.f_title, anchor="w").pack(side="left", padx=(P(6), 0))
        self.wl = wl

        self.w["meta"] = tk.Label(body, text="", bg=cbg, fg=DIM if sunk else MUTED, font=a.f_small, anchor="w")
        self.w["meta"].pack(fill="x", pady=(P(2), 0))

        if sunk:
            # 移到下面的卡片：精簡顯示
            if s["activity"]:
                self.w["activity"] = tk.Label(body, text="", bg=cbg, fg=DIM, font=a.f_small, anchor="w")
                self.w["activity"].pack(fill="x")
            if s.get("bg"):
                self.w["bg"] = tk.Label(body, text="", bg=cbg, fg=PURPLE, font=a.f_small, anchor="w",
                                        justify="left", wraplength=wl)
                self.w["bg"].pack(fill="x")
            self._finish(card)
            return

        if q:
            box = tk.Frame(body, bg=cbg)
            box.pack(fill="x", pady=(P(6), 0))
            tk.Label(box, text=Q_HEAD.get(q["kind"], "要你回覆"), bg=cbg, fg=AMBER, font=a.f_small,
                     anchor="w").pack(fill="x")
            tk.Label(box, text=D.safe_text(q["ask"]), bg=cbg, fg=TEXT, font=a.f_ask, anchor="w",
                     justify="left", wraplength=wl).pack(fill="x")
            if q["kind"] == "decide" and s["recap"]:
                self._section(box, "目前進度", D.para(s["recap"]), cbg, wl)
            if q["kind"] == "plan" and q.get("plan"):
                self._section(box, "計畫內容", q["plan"], cbg, wl)
            if s["closing"]:
                full = D.para(s["closing"])
                opened = s["id"] in a.desc_open
                txt = full if opened or len(full) <= 260 else full[:250] + "…"
                self._section(box, "它的說明", txt, cbg, wl)
                if len(full) > 260:
                    tg = tk.Label(box, text="收起 ▴" if opened else "看更多 ▾", bg=cbg, fg=BLUE,
                                  font=a.f_small, cursor="hand2", anchor="w")
                    tg.pack(fill="x")
                    tg.bind("<Button-1>", lambda e: a.toggle_desc(self.sid))
            if q["options"]:
                self._options(box, q, cbg, wl)
            if q.get("note"):
                tk.Label(box, text=D.safe_text(q["note"]), bg=cbg, fg=MUTED, font=a.f_small, anchor="w",
                         justify="left", wraplength=wl).pack(fill="x", pady=(P(3), 0))
        elif s["activity"]:
            self.w["activity"] = tk.Label(body, text="", bg=cbg, fg=TEXT if s["state"] != "idle" else SUB,
                                          font=a.f_body, anchor="w", justify="left", wraplength=wl)
            self.w["activity"].pack(fill="x", pady=(P(4), 0))

        if s.get("bg"):
            self.w["bg"] = tk.Label(body, text="", bg=cbg, fg=PURPLE, font=a.f_body, anchor="w",
                                    justify="left", wraplength=wl)
            self.w["bg"].pack(fill="x", pady=(P(4), 0))
            if s["state"] == "bg":
                tk.Label(body, text="主要回覆已結束，但上面的背景工作還在跑；跑完 Claude 會自動接著處理。",
                         bg=cbg, fg=MUTED, font=a.f_small, anchor="w", justify="left",
                         wraplength=wl).pack(fill="x")
        if s["plan"]:
            pr = tk.Frame(body, bg=cbg)
            pr.pack(fill="x", pady=(P(5), 0))
            self.w["plan_row"] = pr
            bw, bh = P(110), P(6)
            bar = tk.Canvas(pr, width=bw, height=bh, bg="#45423C", highlightthickness=0, bd=0)
            bar.pack(side="left", pady=P(4))
            self.w["bar"] = (bar, bar.create_rectangle(0, 0, 0, bh, fill=color, width=0), bw, bh)
            self.w["plan_n"] = tk.Label(pr, text="", bg=cbg, fg=TEXT, font=a.f_small)
            self.w["plan_n"].pack(side="left")
            self.w["plan_cur"] = tk.Label(body, text="", bg=cbg, fg=color, font=a.f_small, anchor="w",
                                          justify="left", wraplength=wl)
            self.w["plan_cur"].pack(fill="x")
        if s["files"]:
            self.w["files"] = tk.Label(body, text="", bg=cbg, fg=BLUE, font=a.f_small, anchor="w",
                                       justify="left", wraplength=wl)
            self.w["files"].pack(fill="x", pady=(P(3), 0))
        if s["errors"]:
            self.w["errors"] = tk.Label(body, text="", bg=cbg, fg=RED, font=a.f_small, anchor="w",
                                        justify="left", wraplength=wl)
            self.w["errors"].pack(fill="x", pady=(P(2), 0))
        self.w["warn"] = []
        for _ in s["warnings"]:
            lb = tk.Label(body, text="", bg=cbg, fg=AMBER, font=a.f_small, anchor="w", justify="left",
                          wraplength=wl)
            lb.pack(fill="x", pady=(P(2), 0))
            self.w["warn"].append(lb)
        if s["stuck_since"]:
            self.w["stuck"] = tk.Label(body, text="", bg=cbg, fg=AMBER, font=a.f_small, anchor="w",
                                       justify="left", wraplength=wl)
            self.w["stuck"].pack(fill="x", pady=(P(2), 0))
        if s["prompt"]:
            self.w["prompt"] = tk.Label(body, text="", bg=cbg, fg=MUTED, font=a.f_small, anchor="w",
                                        justify="left", wraplength=wl)
            self.w["prompt"].pack(fill="x", pady=(P(3), 0))

        links = tk.Frame(body, bg=cbg)
        links.pack(fill="x", pady=(P(4), 0))
        acts = [("開資料夾", lambda: S.open_folder(self.s["cwd"]))]
        if S.vscode_path():
            acts.append(("VS Code", lambda: S.open_vscode(self.s["cwd"])))
        acts.append(("叫出 Claude", S.open_claude))
        for txt, fn in acts:
            lb = tk.Label(links, text=txt, bg=cbg, fg=BLUE, font=a.f_small, cursor="hand2")
            lb.pack(side="left", padx=(0, P(12)))
            lb.bind("<Button-1>", lambda e, f=fn: f())
        self._finish(card)

    def _section(self, parent, head, text, cbg, wl):
        a = self.app
        tk.Label(parent, text=head, bg=cbg, fg=MUTED, font=a.f_small, anchor="w").pack(
            fill="x", pady=(int(5 * a.sc), 0))
        tk.Label(parent, text=D.safe_text(text), bg=cbg, fg=SUB, font=a.f_body, anchor="w",
                 justify="left", wraplength=wl).pack(fill="x")

    def _options(self, parent, q, cbg, wl):
        a, sc = self.app, self.app.sc
        wrap = tk.Frame(parent, bg=cbg)
        wrap.pack(fill="x", pady=(int(7 * sc), 0))
        # 已經點過的選項（同一個問題）：標成「✓ 已複製」，並在下面說明接下來要做什麼
        picked = a.chosen.get(self.sid)
        picked = picked[1] if picked and picked[0] == q["ask"] else None
        row, used = None, wl + 1
        for i, (lab, desc) in enumerate(q["options"]):
            text = ("✓ " + lab) if lab == picked else lab
            w = a.f_body.measure(text) + int(26 * sc)
            if row is None or used + w > wl:
                row = tk.Frame(wrap, bg=cbg)
                row.pack(fill="x", pady=(0, int(4 * sc)))
                used = 0
            if picked:
                bgc, fgc = (GREEN, "#1F1E1D") if lab == picked else ("#3A3833", MUTED)
            else:
                bgc, fgc = (AMBER, "#1F1E1D") if i == 0 else ("#4A463F", TEXT)
            b = tk.Label(row, text=D.safe_text(text), bg=bgc, fg=fgc, font=a.f_body, padx=int(9 * sc),
                         pady=int(3 * sc), cursor="hand2", wraplength=wl)
            b.pack(side="left", padx=(0, int(6 * sc)))
            used += w + int(6 * sc)
            b.bind("<Button-1>", lambda e, l=lab: a.choose(self.s, l))
            if desc:
                a.tooltip(b, desc)
        if picked:
            tk.Label(parent, text=f"已複製「{D.safe_text(picked)}」。請到 Claude 的這個 session，"
                                  f"在輸入框按 Ctrl+V 貼上、再按 Enter 送出（小視窗沒辦法直接替你回覆）。",
                     bg=cbg, fg=GREEN, font=a.f_small, anchor="w", justify="left",
                     wraplength=wl).pack(fill="x", pady=(int(2 * sc), 0))

    def _finish(self, card):
        bind_tree(card, "<Button-3>", lambda e: self.app.card_menu(e, self.sid))
        self.ssig = self.struct_sig(self.s)
        self.update(self.s)

    def update(self, s):
        w = self.w
        meta = [s["folder"]]
        if s["model"]:
            meta.append(s["model"])
        if s["ctx"]:
            meta.append(f"上下文 {s['ctx'] / 1000:.0f}k")
        if s["state"] == "busy" and s["tools"]:
            meta.append(f"本輪 {s['tools']} 個動作")
        self._set("meta", fit_font(self.app.f_small, D.safe_text(" · ".join(meta)), getattr(self, "wl", 0) + int(20 * self.app.sc)))
        fill = w.get("ctxbar")
        if fill is not None:
            ctx = s["ctx"] or 0
            yel, red = self.app.cfg["ctx_yellow"], self.app.cfg["ctx_red"]
            col = GREEN if ctx < yel else (AMBER if ctx < red else RED)
            frac = round(min(ctx / (red * 1.25), 1.0), 3)
            if fill.cget("bg") != col:
                fill.configure(bg=col)
            if getattr(fill, "_frac", None) != frac:
                fill._frac = frac
                fill.place_configure(relwidth=frac)
        if "bar" in w and s["plan"]:
            bar, rect, bw, bh = w["bar"]
            done = sum(1 for x in s["plan"] if x[1] == "completed")
            bar.coords(rect, 0, 0, bw * done / len(s["plan"]), bh)
            self._set("plan_n", f" {done}/{len(s['plan'])}")
            cur = next((x[0] for x in s["plan"] if x[1] == "in_progress"), None)
            lb = w["plan_cur"]
            if cur:
                self._set("plan_cur", D.safe_text("▶ " + D.one_line(cur, 70)))
                if not lb.winfo_ismapped():
                    lb.pack(fill="x", after=w["plan_row"])
            elif lb.winfo_manager():
                lb.pack_forget()
        if s["files"]:
            fs = s["files"][-5:]
            extra = f" +{len(s['files']) - 5}" if len(s["files"]) > 5 else ""
            self._set("files", D.safe_text("改了：" + "、".join(fs) + extra))
        if s["errors"]:
            self._set("errors", D.safe_text(f"✖ 本輪 {s['errors']} 個指令失敗" +
                                            (f"：{s['last_error']}" if s["last_error"] else "")))
        for lb, txt in zip(w.get("warn", []), s["warnings"]):
            if lb.cget("text") != txt:
                lb.configure(text=D.safe_text("⚠ " + txt))
        if s["prompt"]:
            self._set("prompt", D.safe_text("你：" + D.one_line(s["prompt"], 80)))
        self.tick()

    def tick(self):
        s, now = self.s, time.time()
        self._set("elapsed", D.fmt_dur(now - s["since"]) if s["since"] else "")
        if s["activity"]:
            t = s["activity"]
            if s["activity_since"]:
                t = t.replace("⚙ 執行 ", "⚙ 執行 ", 1) + f"（{D.fmt_dur(now - s['activity_since'])}）"
            self._set("activity", D.safe_text(t))
        if s["stuck_since"]:
            self._set("stuck", f"⚠ 已 {D.fmt_dur(now - s['stuck_since'])} 沒有動靜：可能卡住，或在等你按「允許」")
        if s.get("bg"):
            self._set("bg", D.safe_text("\n".join(bg_lines(s))))

    def _set(self, key, text):
        lb = self.w.get(key)
        if lb is not None and lb.cget("text") != text:
            lb.configure(text=text)

    def flash(self):
        """點膠囊跳過來時，卡片外框閃一下。"""
        card = self.w.get("card")
        if card is None:
            return
        card.configure(highlightthickness=3, highlightbackground=ORANGE)

        def back():
            try:
                if self.w.get("card") is card:
                    t, c = self.w.get("card_hl", (1, BORDER))
                    card.configure(highlightthickness=t, highlightbackground=c)
            except tk.TclError:
                pass
        card.after(2000, back)


# ======================================================================
# 主程式
# ======================================================================
class App:
    def __init__(self):
        if IS_WIN:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except Exception:
                try:
                    ctypes.windll.user32.SetProcessDPIAware()
                except Exception:
                    pass
        self.root = tk.Tk()
        self.root.withdraw()
        self.sc = max(1.0, self.root.winfo_fpixels("1i") / 96.0)
        self.cfg = load_config()
        fams = set(tkfont.families())
        fam = next((f for f in ("Microsoft JhengHei UI", "Microsoft JhengHei", "Segoe UI") if f in fams),
                   "TkDefaultFont")
        self.f_title = tkfont.Font(family=fam, size=10, weight="bold")
        self.f_ask = tkfont.Font(family=fam, size=11, weight="bold")
        self.f_body = tkfont.Font(family=fam, size=9)
        self.f_small = tkfont.Font(family=fam, size=8)
        self.f_head = tkfont.Font(family=fam, size=11, weight="bold")
        self.f_badge = tkfont.Font(family="Segoe UI", size=8, weight="bold")
        self.f_moon = tkfont.Font(family="Segoe UI Symbol", size=11)
        self.f_z = tkfont.Font(family="Segoe UI", size=8, weight="bold")

        self._set_size_vars(float(self.cfg.get("mascot_scale", 2.0)))
        self.PW = int(400 * self.sc)
        self.sessions = []
        self.cards = {}
        self.order = []
        self.desc_open = set()
        self.chosen = {}   # sid -> (問題, 點過的選項)
        self.hidden_open = False
        self.tab = "live"
        self.today = None
        self.today_sig = None
        self.hidden_sig = None
        self.prev_state = None
        self.lock = threading.Lock()
        self.data_ver = 0
        self.shown_ver = -1
        self.pending = None
        self.wake = threading.Event()
        self.stats_wake = threading.Event()
        self.q = queue.Queue()
        self.rot = 0.0
        self.bounce_t = 0
        self.tick_n = 0
        self.bubble = None
        self.tip = None
        self.fs_hidden = False
        self.flash_job = None
        self.last_geom = None
        self.pop = None
        self.pill_sig = None
        self.pill_geom = None

        self._build_mascot()
        self._build_pills()
        self._build_panel()
        self._build_menu()

        x, y = self.cfg.get("x"), self.cfg.get("y")
        if x is None or y is None:
            l, t, r, b = self._area(0, 0)
            x, y = r - self.S - int(30 * self.sc), b - self.S - int(30 * self.sc)
        else:
            # 圖示大小改變時，維持右下角位置不動
            old = int(self.cfg.get("mascot_px") or int(76 * self.sc))
            x, y = int(x) + old - self.S, int(y) + old - self.S
        self.mx, self.my = int(x), int(y)
        self._clamp_mascot()
        self.cfg["x"], self.cfg["y"], self.cfg["mascot_px"] = self.mx, self.my, self.S
        save_config(self.cfg)
        self.mw.geometry(f"{self.S}x{self.S}+{self.mx}+{self.my}")
        self.mw.deiconify()
        if self.cfg["expanded"]:
            self.panel.deiconify()

        hk = S.start_hotkey(lambda: self.q.put("toggle"))
        self.hotkey_ok = getattr(hk, "ok", False)
        self.menu.entryconfigure(self.hk_index, label="快捷鍵 Ctrl+Alt+C：開／關面板" if self.hotkey_ok
                                 else "快捷鍵 Ctrl+Alt+C 被其他程式占用")

        threading.Thread(target=self._worker, daemon=True).start()
        threading.Thread(target=self._stats_worker, daemon=True).start()
        self.root.bind_all("<ButtonPress>", self._global_click, add="+")
        self.root.after(60, self._anim)
        self.root.after(200, self._ui_loop)
        self.root.after(1000, self._second)

    def _area(self, x, y):
        return work_area_at(x, y, (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()))

    # ------------------------------------------------------------ 小圖案
    def _build_mascot(self):
        self.mw = tk.Toplevel(self.root)
        self.mw.withdraw()
        self.mw.overrideredirect(True)
        self.mw.attributes("-topmost", True)
        self.mw.configure(bg=KEY)
        if IS_WIN:
            self.mw.attributes("-transparentcolor", KEY)
        S_ = self.S
        c = self.cv = tk.Canvas(self.mw, width=S_, height=S_, bg=KEY, highlightthickness=0, bd=0, cursor="hand2")
        c.pack()
        # 像素小場景（cw_art 畫的每一格動畫，依狀態切換）
        self.m_img = c.create_image(0, 0, anchor="center")
        self.art_cache = {}
        self.art_key = None
        self.m_badge = c.create_oval(0, 0, 1, 1, fill=ORANGE, outline="#1F1E1D", width=2, state="hidden")
        self.m_badge_t = c.create_text(0, 0, text="", fill="white", font=self.f_badge, state="hidden")
        self.m_moon = c.create_text(0, 0, text="☾", fill="#8FA8D8", font=self.f_moon, state="hidden")
        c.bind("<ButtonPress-1>", self._press)
        c.bind("<B1-Motion>", self._motion)
        c.bind("<ButtonRelease-1>", self._release_mascot)
        c.bind("<Button-3>", self._popup_menu)

    def _set_size_vars(self, k):
        k = min(max(k, 0.8), 3.0)
        self.mk = k
        self.S = int(76 * self.sc * k)
        self.art_px = ART.scene_px(self.S)
        self.art_cache = {}
        self.art_key = None
        self.f_badge.configure(size=max(8, round(6.5 * k)))
        self.f_moon.configure(size=max(11, round(8 * k)))
        self.f_z.configure(size=max(8, round(6 * k)))

    def set_mascot_scale(self, k):
        self.my += self.pill_lift
        self.pill_lift = 0
        self.pill_sig = None        # 卡片寬度變了，膠囊列要重畫
        old = self.S
        self._set_size_vars(k)
        self.cfg["mascot_scale"] = self.mk
        self.cfg["mascot_px"] = self.S
        self.cv.configure(width=self.S, height=self.S)
        self.mx += old - self.S
        self.my += old - self.S
        self._clamp_mascot()
        self.mw.geometry(f"{self.S}x{self.S}+{self.mx}+{self.my}")
        self._drop()
        self._render_pills()

    def _draw_mascot(self):
        c, S_, sc, k = self.cv, self.S, self.sc, self.mk
        t = self.tick_n
        real_busy = sum(1 for s in self.sessions if s["state"] == "busy")
        busy = real_busy + sum(1 for s in self.sessions if s["state"] == "bg")
        waiting = sum(1 for s in self.sessions if s["state"] in ("waiting", "decide"))
        sleepy = not busy and not waiting
        bounce = -abs(math.sin(self.bounce_t * 0.35)) * 8 * sc * k if self.bounce_t > 0 else 0
        # 整體狀態：等你 > 出錯／卡住 > 工作中 > 背景執行中 > 全部完成
        if waiting:
            st = "waiting"
        elif any(s.get("failing") or s.get("stuck_since") for s in self.sessions):
            st = "error"
        elif real_busy:
            st = "busy"
        elif busy:
            st = "bg"
        elif self.sessions:
            st = "idle"
        else:
            st = "none"
        self.m_state = st
        frame = (t * 60 // 90) % ART.FRAMES          # 約 90ms 一格
        P = self.art_px
        c.coords(self.m_img, S_ * 0.46, S_ * 0.54 + bounce)
        key = (st, frame, P)
        if key != self.art_key:
            im = self.art_cache.get(key)
            if im is None:
                pil = ART.render(st, frame).resize((P, P), Image.NEAREST)
                im = self.art_cache[key] = ImageTk.PhotoImage(pil, master=c)
            c.itemconfigure(self.m_img, image=im)
            self.art_key = key
        c.coords(self.m_moon, S_ * 0.16, S_ * 0.86)
        bx, by, br = S_ * 0.82, S_ * 0.18, S_ * 0.12
        c.coords(self.m_badge, bx - br, by - br, bx + br, by + br)
        c.coords(self.m_badge_t, bx, by)
        if waiting:
            c.itemconfigure(self.m_badge, state="normal", fill=AMBER)
            c.itemconfigure(self.m_badge_t, state="normal", text="!", fill="#1F1E1D")
        elif busy:
            c.itemconfigure(self.m_badge, state="normal", fill=ORANGE if real_busy else PURPLE)
            c.itemconfigure(self.m_badge_t, state="normal", text=str(busy), fill="white")
        else:
            c.itemconfigure(self.m_badge, state="hidden")
            c.itemconfigure(self.m_badge_t, state="hidden")
        c.itemconfigure(self.m_moon, state="normal" if self.dnd() else "hidden")

    def _anim(self):
        self.tick_n += 1
        if any(s["state"] in ("busy", "bg") for s in self.sessions):
            self.rot = (self.rot + 4) % 360
        if self.bounce_t > 0:
            self.bounce_t -= 1
        if not self.fs_hidden:
            self._draw_mascot()
        self.root.after(60, self._anim)

    # ------------------------------------------------------------ 拖曳
    def _press(self, e):
        self._drag = (e.x_root, e.y_root, self.mx, self.my, False)

    def _motion(self, e):
        sx, sy, ox, oy, moved = self._drag
        dx, dy = e.x_root - sx, e.y_root - sy
        if not moved and abs(dx) + abs(dy) < 5:
            return
        self._drag = (sx, sy, ox, oy, True)
        self.pill_lift = 0          # 使用者拖到哪就是哪，放開後再看要不要抬高
        self.mx, self.my = ox + dx, oy + dy
        self.mw.geometry(f"+{self.mx}+{self.my}")
        if self.panel.winfo_viewable():
            self._place_panel(force=True)
        self._place_pills(lift=False)

    def _drop(self):
        self._clamp_mascot()
        self.mw.geometry(f"+{self.mx}+{self.my}")
        self.cfg["x"], self.cfg["y"] = self.mx, self.my
        save_config(self.cfg)
        if self.panel.winfo_viewable():
            self._place_panel(force=True)
        self._place_pills()

    def _release_mascot(self, e):
        if self._drag[4]:
            self._drop()
        else:
            self.toggle_panel()

    def _release_head(self, e):
        if self._drag[4]:
            self._drop()

    def _clamp_mascot(self):
        # 讓像素場景整個留在螢幕內（場景中心在視窗的 0.46, 0.54）
        l, t, r, b = self._area(self.mx + self.S // 2, self.my + self.S // 2)
        S_, h = self.S, self.art_px / 2
        self.mx = int(min(max(self.mx, l - (S_ * 0.46 - h)), r - (S_ * 0.46 + h)))
        self.my = int(min(max(self.my, t - (S_ * 0.54 - h)), b - (S_ * 0.54 + h)))

    # ------------------------------------------------------------ 迷你狀態膠囊列（小圖案左邊）
    def _build_pills(self):
        w = self.pw = tk.Toplevel(self.root)
        w.withdraw()
        w.overrideredirect(True)
        w.attributes("-topmost", True)
        w.configure(bg=KEY)
        if IS_WIN:
            w.attributes("-transparentcolor", KEY)
        self.pc = tk.Canvas(w, bg=KEY, highlightthickness=0, bd=0, width=1, height=1)
        self.pc.pack()
        self.pc.bind("<Button-3>", self._popup_menu)
        self.pills_shown = False
        self.pill_data = {}
        self.pill_lift = 0

    def _pick_pills(self):
        cfg, now = self.cfg, time.time()
        ranked = []
        for s in self.sessions:
            sid = s["id"]
            urgent = needs_action(s)
            if (sid in cfg["hidden"] or sid in cfg["sunk"]) and not urgent:
                continue
            if sid in cfg["pinned"]:
                key = (0, cfg["pinned"].index(sid))
            elif s["state"] in ("waiting", "decide"):
                key = (1, -s["since"])
            elif urgent:
                key = (2, -s["since"])
            elif s["state"] == "idle" and s["since"] and now - s["since"] < RECENT_SEC:
                key = (3, -s["since"])
            elif s["state"] in ("busy", "bg"):
                key = (4, -s["since"])
            else:
                continue
            ranked.append((key, s))
        ranked.sort(key=lambda x: x[0])
        return [s for _, s in ranked]

    def _render_pills(self):
        mode = self.cfg.get("pills", "names")
        show = mode != "off" and not self.fs_hidden and not self.cfg["expanded"]
        picks = self._pick_pills() if show else []
        if not picks:
            if self.pills_shown:
                self.pw.withdraw()
                self.pills_shown = False
            self.hide_tip()
            self.pill_sig = None
            if show or mode == "off":
                self._set_pill_lift(0)    # 面板打開時先不動，免得吉祥物跳來跳去
            return
        if len(picks) > MAX_PILLS:
            shown, extra = picks[:MAX_PILLS - 1], len(picks) - (MAX_PILLS - 1)
        else:
            shown, extra = picks, 0
        self.pill_data = {s["id"]: s for s in picks}
        sig = (mode, self.art_px, tuple((s["id"], pill_style(s)[0], pill_word(s), short_name(s["title"], 20)) for s in shown), extra)
        if sig != self.pill_sig:
            self.pill_sig = sig
            self._draw_pills(mode, shown, extra)
            self._place_pills()
        if not self.pills_shown:
            self.pills_shown = True
            self._place_pills(force=True)
            self.pw.deiconify()

    def _round_rect(self, c, x1, y1, x2, y2, r, **kw):
        pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
               x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
        return c.create_polygon(pts, smooth=True, **kw)

    def _fit_text(self, text, width):
        # 字太長就從尾巴截掉並加「…」
        f = self.f_small
        if f.measure(text) <= width:
            return text
        while text and f.measure(text + "…") > width:
            text = text[:-1]
        return text + "…"

    def _draw_pills(self, mode, shown, extra):
        # 在吉祥物卡片正下方，一個 session 一行，寬度和卡片切齊
        c, sc = self.pc, self.sc
        P = lambda n: int(n * sc)
        c.delete("all")
        W = self.art_px
        if mode == "dots":
            d, gap = P(16), P(5)
            per = max(1, (W + gap) // (d + gap))
            items = list(shown) + (["more"] if extra > 0 else [])
            for i, s in enumerate(items):
                r_, c_ = divmod(i, per)
                x, y = c_ * (d + gap), r_ * (d + gap)
                if s == "more":
                    c.create_text(x + d / 2, y + d / 2, text=f"+{extra}", fill=MUTED, font=self.f_small, tags="more")
                    continue
                col, _ = pill_style(s)
                tag = f"p{i}"
                c.create_oval(x, y, x + d, y + d, fill=BG, outline=col, width=max(1, P(2)), tags=tag)
                k = P(4)
                c.create_oval(x + k, y + k, x + d - k, y + d - k, fill=col, outline=col, tags=tag)
                self._bind_pill(c, tag, s["id"])
            rows = (len(items) + per - 1) // per
            Hh = rows * (d + gap) - gap
        else:
            H, gap = P(22), P(3)
            y = 0
            for i, s in enumerate(shown):
                col, _ = pill_style(s)
                word = pill_word(s)
                tag = f"p{i}"
                self._round_rect(c, 0, y, W - 1, y + H - 1, P(6), fill=CARD, outline=col, width=1, tags=tag)
                dx = P(8)
                c.create_oval(dx, y + H / 2 - P(4), dx + P(8), y + H / 2 + P(4), fill=col, outline=col, tags=tag)
                ww = self.f_small.measure(word)
                c.create_text(W - P(7), y + H / 2, text=word, anchor="e", fill=col, font=self.f_small, tags=tag)
                room = W - (dx + P(13)) - ww - P(13)
                c.create_text(dx + P(13), y + H / 2, text=self._fit_text(short_name(s["title"], 20), room), anchor="w",
                              fill=TEXT, font=self.f_small, tags=tag)
                self._bind_pill(c, tag, s["id"])
                y += H + gap
            if extra > 0:
                self._round_rect(c, 0, y, W - 1, y + H - 1, P(6), fill=CARD, outline=BORDER, width=1, tags="more")
                c.create_text(W / 2, y + H / 2, text=f"還有 {extra} 個 session", fill=MUTED, font=self.f_small,
                              tags="more")
                y += H + gap
            Hh = y - gap
        if extra > 0:
            c.tag_bind("more", "<Enter>", lambda e: self.show_tip(
                f"還有 {extra} 個 session\n點一下打開面板看全部", e.x_root, e.y_root))
            c.tag_bind("more", "<Leave>", lambda e: self.hide_tip())
            c.tag_bind("more", "<Button-1>", lambda e: (self.hide_tip(), self.toggle_panel(True)))
        c.configure(width=W, height=max(1, Hh + 1))

    def _bind_pill(self, c, tag, sid):
        c.tag_bind(tag, "<Enter>", lambda e: self._pill_tip(sid, e))
        c.tag_bind(tag, "<Leave>", lambda e: self.hide_tip())
        c.tag_bind(tag, "<Button-1>", lambda e: self.focus_session(sid))

    def _card_box(self):
        """吉祥物卡片（像素場景）在螢幕上的 左, 上, 右, 下。"""
        h = self.art_px / 2
        cx, cy = self.mx + self.S * 0.46, self.my + self.S * 0.54
        return int(cx - h), int(cy - h), int(cx - h) + self.art_px, int(cy + h)

    def _set_pill_lift(self, lift):
        # 下方空間不夠放膠囊列時，暫時把吉祥物往上抬；膠囊列變短或消失時放回原位
        lift = max(0, int(lift))
        if lift == self.pill_lift:
            return
        self.my += self.pill_lift - lift
        self.pill_lift = lift
        self.mw.geometry(f"+{self.mx}+{self.my}")

    def _place_pills(self, force=False, lift=True):
        if not self.pill_sig:
            return
        self.pc.update_idletasks()
        W, H = self.pc.winfo_reqwidth(), self.pc.winfo_reqheight()
        gap = int(4 * self.sc)
        if lift:
            l, t, r, b = self._area(self.mx + self.S // 2, self.my + self.S // 2)
            x0, y0, x1, y1 = self._card_box()
            base_bottom = y1 + self.pill_lift            # 沒抬高時卡片的下緣
            self._set_pill_lift(base_bottom + gap + H - b)
            if self.panel.winfo_viewable():
                self._place_panel(force=True)
        x0, y0, x1, y1 = self._card_box()
        g = f"{W}x{H}+{x0}+{y1 + gap}"
        if force or g != self.pill_geom:
            self.pw.geometry(g)
            self.pill_geom = g

    def _pill_tip(self, sid, e):
        s = self.pill_data.get(sid)
        if not s:
            return
        now = time.time()
        col, word = pill_style(s)
        head = f"● {word}" + (f"（{D.fmt_dur(now - s['since'])}）" if s["since"] else "")
        if s.get("failing"):
            brief = "最後的錯誤：" + (s["last_error"] or "")
        elif s.get("stuck_since"):
            brief = f"已 {D.fmt_dur(now - s['stuck_since'])} 沒有動靜：可能卡住，或在等你按「允許」"
        elif s["question"]:
            brief = "要你決定：" + s["question"]["ask"]
        elif s["state"] == "busy":
            cur = next((x[0] for x in s["plan"] if x[1] == "in_progress"), None)
            brief = ("正在：" + cur) if cur else s["activity"]
        elif s["state"] == "bg":
            brief = ""
        else:
            brief = s.get("recap") or s["activity"] or ""
        lines = [s["title"], head]
        if brief:
            lines.append(D.one_line(brief, 140))
        lines += bg_lines(s)
        lines.append("點一下：打開面板並跳到這張卡片")
        self.show_tip("\n".join(lines), e.x_root, e.y_root)

    def focus_session(self, sid):
        """點膠囊：打開面板、跳到該卡片並閃一下。"""
        self.hide_tip()
        cfg = self.cfg
        s = next((x for x in self.sessions if x["id"] == sid), None)
        if s is None:
            return
        if self.tab != "live":
            self.set_tab("live")
        if sid in cfg["hidden"]:
            self.hidden_open = True
            self.hidden_sig = None
        elif cfg["focus"] and not needs_action(s):
            self.set_focus(False, render=False)
        elif not cfg["show_idle"] and s["state"] == "idle" and sid not in cfg["pinned"]:
            cfg["show_idle"] = True
            self.v_idle.set(True)
            save_config(cfg)
        if not self.panel.winfo_viewable():
            self.toggle_panel(True)
        else:
            self._render_live()
        self.root.after(150, lambda: self._scroll_to(sid))

    def _scroll_to(self, sid=None, widget=None):
        if widget is None:
            widget = self.cards[sid].outer if sid in self.cards else self.hidden_box
        try:
            self.list_frame.update_idletasks()
            lh = max(1, self.list_frame.winfo_reqheight())
            y = widget.winfo_rooty() - self.list_frame.winfo_rooty()
        except tk.TclError:
            return
        self.sc_canvas.yview_moveto(max(0, y - 4) / lh)
        if sid in self.cards:
            self.cards[sid].flash()

    # ------------------------------------------------------------ 面板
    def _build_panel(self):
        sc = self.sc
        P = lambda n: int(n * sc)
        p = self.panel = tk.Toplevel(self.root)
        p.withdraw()
        p.overrideredirect(True)
        p.attributes("-topmost", True)
        try:
            p.attributes("-alpha", 0.97)
        except Exception:
            pass
        p.configure(bg=BORDER)
        inner = tk.Frame(p, bg=BG)
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        head = tk.Frame(inner, bg=BG, cursor="fleur")
        head.pack(fill="x", padx=P(12), pady=(P(10), P(2)))
        ht = tk.Label(head, text="Claude 工作狀態", bg=BG, fg=TEXT, font=self.f_head)
        ht.pack(side="left")
        close = tk.Label(head, text="✕", bg=BG, fg=MUTED, font=self.f_title, cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda e: self.toggle_panel(False))
        self.tab_btn = {}
        for key, txt in (("today", "今日"), ("live", "工作中")):
            b = tk.Label(head, text=f" {txt} ", bg=BG, fg=MUTED, font=self.f_body, cursor="hand2")
            b.pack(side="right", padx=(0, P(6)))
            b.bind("<Button-1>", lambda e, k=key: self.set_tab(k))
            self.tab_btn[key] = b
        for w in (head, ht):
            w.bind("<ButtonPress-1>", self._press)
            w.bind("<B1-Motion>", self._motion)
            w.bind("<ButtonRelease-1>", self._release_head)
            w.bind("<Button-3>", self._popup_menu)
        srow = self.sum_row = tk.Frame(inner, bg=BG)
        srow.pack(fill="x", padx=P(12), pady=(P(2), 0))
        self.filter_btn = {}
        for key, txt in (("focus", "僅需處理"), ("all", "全部")):
            b = tk.Label(srow, text=f" {txt} ", bg=BG, fg=MUTED, font=self.f_small, cursor="hand2")
            b.pack(side="right", padx=(P(4), 0))
            b.bind("<Button-1>", lambda e, k=key: self.set_focus(k == "focus"))
            self.filter_btn[key] = b
        self.h_sum = tk.Label(srow, text="", bg=BG, fg=MUTED, font=self.f_small, anchor="w")
        self.h_sum.pack(side="left", fill="x", expand=True)
        self.h_flash = tk.Label(inner, text="", bg=BG, fg=AMBER, font=self.f_small, anchor="w", justify="left",
                                wraplength=self.PW - P(24))

        wrap = tk.Frame(inner, bg=BG)
        wrap.pack(fill="both", expand=True, padx=P(8), pady=P(8))
        self.sc_canvas = tk.Canvas(wrap, bg=BG, highlightthickness=0, bd=0, width=self.PW - P(18))
        self.sc_canvas.pack(side="left", fill="both", expand=True)
        self.list_frame = tk.Frame(self.sc_canvas, bg=BG)
        self.list_win = self.sc_canvas.create_window((0, 0), window=self.list_frame, anchor="nw",
                                                     width=self.PW - P(18))
        # 卡片寬度固定跟著可視區域，太長的內容在卡片裡截短，不會把卡片撐出面板右邊
        self.sc_canvas.bind("<Configure>", lambda e: self.sc_canvas.itemconfigure(self.list_win, width=e.width))
        self.list_frame.bind("<Configure>", lambda e: self._schedule_fit())

        self.live_box = tk.Frame(self.list_frame, bg=BG)
        self.cards_box = tk.Frame(self.live_box, bg=BG)
        self.cards_box.pack(fill="x")
        self.empty_lbl = tk.Label(self.live_box, text="目前沒有需要顯示的 Claude session", bg=BG, fg=MUTED,
                                  font=self.f_body, pady=P(14))
        self.hidden_box = tk.Frame(self.live_box, bg=BG)
        self.hidden_box.pack(fill="x")
        self.today_box = tk.Frame(self.list_frame, bg=BG)
        self.live_box.pack(fill="x")
        self._style_tabs()
        self._style_filters()

        p.bind_all("<MouseWheel>", self._wheel)
        p.bind("<Button-3>", self._popup_menu)

    def _wheel(self, e):
        if self.panel.winfo_viewable():
            self.sc_canvas.yview_scroll(int(-e.delta / 120), "units")

    def _style_tabs(self):
        for k, b in self.tab_btn.items():
            on = k == self.tab
            b.configure(bg=ORANGE if on else "#34322E", fg="#1F1E1D" if on else SUB)

    def _style_filters(self):
        on = bool(self.cfg.get("focus"))
        n = sum(1 for s in self.sessions if needs_action(s))
        for k, b in self.filter_btn.items():
            act = (k == "focus") == on
            txt = f" 僅需處理 {n} " if k == "focus" else " 全部 "
            kw = dict(text=txt, bg=AMBER if act else "#34322E", fg="#1F1E1D" if act else SUB)
            if any(b.cget(x) != v for x, v in kw.items()):
                b.configure(**kw)

    def set_focus(self, on, render=True):
        if bool(self.cfg.get("focus")) == on:
            return
        self.cfg["focus"] = on
        save_config(self.cfg)
        if hasattr(self, "v_focus"):
            self.v_focus.set(on)
        self._style_filters()
        if render:
            if self.tab != "live":
                self.set_tab("live")
            self._render_live()
            self.sc_canvas.yview_moveto(0)

    def set_tab(self, tab):
        if tab == self.tab:
            return
        self.tab = tab
        self._style_tabs()
        if tab == "live":
            self.today_box.pack_forget()
            self.live_box.pack(fill="x")
        else:
            self.live_box.pack_forget()
            self.today_box.pack(fill="x")
            self.stats_wake.set()
            self._render_today()
        self.sc_canvas.yview_moveto(0)
        self._schedule_fit()

    def _schedule_fit(self):
        if getattr(self, "_fit_job", None) is None:
            self._fit_job = self.root.after(30, self._fit)

    def _fit(self):
        self._fit_job = None
        if self.panel.winfo_viewable():
            self._place_panel()

    def _place_panel(self, force=False):
        self.list_frame.update_idletasks()
        lh = self.list_frame.winfo_reqheight()
        l, t, r, b = self._area(self.mx + self.S // 2, self.my + self.S // 2)
        maxh = min(int(820 * self.sc), (b - t) - int(130 * self.sc))
        ch = max(min(lh, maxh), int(40 * self.sc))
        self.sc_canvas.configure(height=ch, scrollregion=(0, 0, self.PW, lh))
        self.panel.update_idletasks()
        W, H = self.PW, self.panel.winfo_reqheight()
        gap = int(4 * self.sc)
        if self.mx - W - gap >= l:
            px = self.mx - W - gap
        elif self.mx + self.S + gap + W <= r:
            px = self.mx + self.S + gap
        else:
            px = min(max(self.mx + self.S // 2 - W // 2, l), r - W)
        py = self.my + self.S - H
        if py < t:
            py = self.my
        py = min(max(py, t), b - H)
        g = f"{W}x{H}+{int(px)}+{int(py)}"
        if force or g != self.last_geom:
            self.panel.geometry(g)
            self.last_geom = g

    def toggle_panel(self, show=None):
        vis = bool(self.panel.winfo_viewable())
        show = (not vis) if show is None else show
        if show:
            if self.fs_hidden:
                return
            self._render_live()
            self._place_panel(force=True)
            self.panel.deiconify()
            self._place_panel(force=True)
            # 第一次顯示時 Windows 可能套用舊位置，稍後再定位一次
            self.root.after(60, lambda: self._place_panel(force=True))
            self.panel.lift()
            if self.bubble is not None:
                try:
                    self.bubble.destroy()
                except Exception:
                    pass
        else:
            self.close_popup()
            self.panel.withdraw()
        self.cfg["expanded"] = show
        save_config(self.cfg)
        self._render_pills()

    # ------------------------------------------------------------ 卡片清單（差異更新）
    def _visible(self):
        cfg = self.cfg
        live = {s["id"] for s in self.sessions}
        for k in ("pinned", "sunk", "hidden"):
            cleaned = [i for i in cfg[k] if i in live]
            if cleaned != cfg[k] and self.sessions:
                cfg[k] = cleaned
                save_config(cfg)
        hidden = [s for s in self.sessions if s["id"] in cfg["hidden"]]
        rest = [s for s in self.sessions if s["id"] not in cfg["hidden"]]
        if cfg.get("focus"):
            rest = [s for s in rest if needs_action(s)]
        elif not cfg["show_idle"]:
            rest = [s for s in rest if s["state"] != "idle" or s["id"] in cfg["pinned"]]
        pinned = sorted([s for s in rest if s["id"] in cfg["pinned"]], key=lambda s: cfg["pinned"].index(s["id"]))
        sunk = [s for s in rest if s["id"] in cfg["sunk"] and s["id"] not in cfg["pinned"]]
        normal = [s for s in rest if s not in pinned and s not in sunk]
        return pinned + normal + sunk, hidden

    def _render_live(self):
        vis, hidden = self._visible()
        ids = [s["id"] for s in vis]
        for sid in list(self.cards):
            if sid not in ids:
                self.cards.pop(sid).outer.destroy()
        for s in vis:
            if s["id"] in self.cards:
                self.cards[s["id"]].sync(s)
            else:
                self.cards[s["id"]] = Card(self, self.cards_box, s)
        if ids != self.order:
            for sid in ids:
                self.cards[sid].outer.pack_forget()
            for sid in ids:
                self.cards[sid].outer.pack(fill="x")
            self.order = ids
        if vis:
            self.empty_lbl.pack_forget()
        else:
            txt = ("沒有需要你處理的 session ✔（按「全部」看其他的）" if self.cfg.get("focus")
                   else "目前沒有需要顯示的 Claude session")
            if self.empty_lbl.cget("text") != txt:
                self.empty_lbl.configure(text=txt)
            self.empty_lbl.pack(fill="x", before=self.hidden_box)
        self._render_hidden(hidden)
        self._summary()
        self._style_filters()

    def _render_hidden(self, hidden):
        sig = (tuple((s["id"], s["title"], s["state"]) for s in hidden), self.hidden_open)
        if sig == self.hidden_sig:
            return
        self.hidden_sig = sig
        for c in self.hidden_box.winfo_children():
            c.destroy()
        if not hidden:
            return
        P = lambda n: int(n * self.sc)
        t = tk.Label(self.hidden_box,
                     text=(f"▾ 已隱藏 {len(hidden)} 個 session（點這裡收起）" if self.hidden_open
                           else f"▸ 已隱藏 {len(hidden)} 個 session（點這裡展開，可恢復顯示）"),
                     bg="#2A2926", fg=SUB, font=self.f_small, cursor="hand2", anchor="w", padx=P(6), pady=P(3))
        t.pack(fill="x", pady=(P(2), P(4)))
        t.bind("<Button-1>", lambda e: self._toggle_hidden())
        if not self.hidden_open:
            return
        for s in hidden:
            row = tk.Frame(self.hidden_box, bg=CARD_DIM)
            row.pack(fill="x", pady=(0, P(3)))
            label, color = STATE_STYLE.get(s["state"], (s["status"], BLUE))
            tk.Label(row, text=f" {label} ", bg=color, fg="#1F1E1D", font=self.f_small).pack(side="left", padx=P(6), pady=P(4))
            tk.Label(row, text=D.safe_text(D.one_line(s["title"], 28)), bg=CARD_DIM, fg=SUB,
                     font=self.f_small).pack(side="left")
            b = tk.Label(row, text="恢復顯示", bg=CARD_DIM, fg=BLUE, font=self.f_small, cursor="hand2")
            b.pack(side="right", padx=P(8))
            b.bind("<Button-1>", lambda e, i=s["id"]: self.set_flag(i, "hidden", False))

    def _toggle_hidden(self):
        self.hidden_open = not self.hidden_open
        self.hidden_sig = None
        self._render_live()
        if self.hidden_open:
            # 展開的內容在清單最底下，捲過去讓它看得到
            self.root.after(120, lambda: self._scroll_to(widget=self.hidden_box))

    def restore_all_hidden(self):
        self.cfg["hidden"] = []
        save_config(self.cfg)
        self.hidden_sig = None
        self._render_live()
        self._render_pills()

    def _summary(self):
        ss = self.sessions
        n_busy = sum(1 for s in ss if s["state"] == "busy")
        n_wait = sum(1 for s in ss if s["state"] in ("waiting", "decide"))
        n_idle = sum(1 for s in ss if s["state"] == "idle")
        n_bg = sum(1 for s in ss if s["state"] == "bg")
        parts = [f"{len(ss)} 個 session"]
        if n_busy:
            parts.append(f"{n_busy} 工作中")
        if n_bg:
            parts.append(f"{n_bg} 背景執行")
        if n_wait:
            parts.append(f"{n_wait} 等你")
        if n_idle:
            parts.append(f"{n_idle} 已完成")
        extra = "  · 勿擾中" if self.dnd() else ""
        txt = " · ".join(parts) + extra + f" · 每{self.cfg['interval']}秒"
        if self.h_sum.cget("text") != txt:
            self.h_sum.configure(text=txt)

    # ------------------------------------------------------------ 今日
    def _render_today(self):
        st = self.today
        sig = json.dumps(st, ensure_ascii=False, sort_keys=True, default=str) if st else None
        if sig == self.today_sig:
            return
        self.today_sig = sig
        for c in self.today_box.winfo_children():
            c.destroy()
        P = lambda n: int(n * self.sc)
        wl = self.PW - P(50)
        if not st:
            tk.Label(self.today_box, text="統計中…", bg=BG, fg=MUTED, font=self.f_body, pady=P(14)).pack(fill="x")
            return
        top = tk.Frame(self.today_box, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
        top.pack(fill="x", pady=(0, P(8)))
        grid = tk.Frame(top, bg=CARD)
        grid.pack(fill="x", padx=P(10), pady=P(8))
        stats = [(str(st["done"]), "完成項目"), (D.fmt_dur(st["work"]), "工作時間"),
                 (f"{st['out_tokens'] / 1000:.0f}k", "輸出 token"), (str(st["prompts"]), "你的指令")]
        for i, (v, k) in enumerate(stats):
            cell = tk.Frame(grid, bg=CARD)
            cell.grid(row=0, column=i, sticky="w", padx=(0, P(14)))
            tk.Label(cell, text=v, bg=CARD, fg=TEXT, font=self.f_ask).pack(anchor="w")
            tk.Label(cell, text=k, bg=CARD, fg=MUTED, font=self.f_small).pack(anchor="w")
        if not st["sessions"]:
            tk.Label(self.today_box, text="今天還沒有紀錄", bg=BG, fg=MUTED, font=self.f_body).pack(fill="x")
        for p in st["sessions"]:
            box = tk.Frame(self.today_box, bg=CARD, highlightthickness=1, highlightbackground=BORDER)
            box.pack(fill="x", pady=(0, P(6)))
            inner = tk.Frame(box, bg=CARD)
            inner.pack(fill="x", padx=P(10), pady=P(7))
            r = tk.Frame(inner, bg=CARD)
            r.pack(fill="x")
            tk.Label(r, text=D.safe_text(D.one_line(p["title"], 26)), bg=CARD, fg=TEXT, font=self.f_title).pack(side="left")
            tk.Label(r, text=f"{D.fmt_dur(p['work'])} · {p['out_tokens'] / 1000:.0f}k", bg=CARD, fg=MUTED,
                     font=self.f_small).pack(side="right")
            for ts, rc in p["done"][-6:]:
                tk.Label(inner, text=D.safe_text(time.strftime("%H:%M ", time.localtime(ts)) + "✔ " + D.one_line(rc, 120)),
                         bg=CARD, fg=SUB, font=self.f_small, anchor="w", justify="left", wraplength=wl).pack(fill="x", pady=(P(2), 0))
            if not p["done"]:
                tk.Label(inner, text=f"今天 {p['prompts']} 次指令，還沒有完成的項目", bg=CARD, fg=MUTED,
                         font=self.f_small, anchor="w").pack(fill="x")
        tk.Label(self.today_box, text=f"{st['date']} 00:00 起 · 每分鐘更新", bg=BG, fg=DIM, font=self.f_small).pack(fill="x")

    # ------------------------------------------------------------ 選單
    def _build_menu(self):
        self.v_idle = tk.BooleanVar(value=self.cfg["show_idle"])
        self.v_sound = tk.BooleanVar(value=self.cfg["sound"])
        self.v_toast = tk.BooleanVar(value=self.cfg["toast"])
        self.v_fs = tk.BooleanVar(value=self.cfg["fs_hide"])
        self.v_int = tk.IntVar(value=self.cfg["interval"])
        self.v_focus = tk.BooleanVar(value=bool(self.cfg["focus"]))
        self.v_pills = tk.StringVar(value=self.cfg["pills"])
        m = self.menu = tk.Menu(self.root, tearoff=0)
        m.add_command(label="展開／收合面板", command=self.toggle_panel)
        m.add_command(label="快捷鍵 Ctrl+Alt+C", state="disabled")
        self.hk_index = m.index("end")
        m.add_separator()
        m.add_checkbutton(label="僅顯示需處理的 session", variable=self.v_focus, command=self._opt_changed)
        m.add_checkbutton(label="顯示已完成的 session", variable=self.v_idle, command=self._opt_changed)
        m.add_command(label="恢復所有隱藏的 session", command=self.restore_all_hidden)
        pm = tk.Menu(m, tearoff=0)
        for val, txt in (("names", "短名膠囊"), ("dots", "僅圓點"), ("off", "關閉")):
            pm.add_radiobutton(label=txt, value=val, variable=self.v_pills, command=self._opt_changed)
        m.add_cascade(label="小圖案旁的狀態膠囊", menu=pm)
        self.v_mscale = tk.DoubleVar(value=self.mk)
        zm = tk.Menu(m, tearoff=0)
        for val, txt in ((1.0, "原本大小"), (1.5, "1.5 倍"), (2.0, "2 倍"), (2.5, "2.5 倍")):
            zm.add_radiobutton(label=txt, value=val, variable=self.v_mscale,
                               command=lambda: self.set_mascot_scale(self.v_mscale.get()))
        m.add_cascade(label="小圖案大小", menu=zm)
        rm = tk.Menu(m, tearoff=0)
        for n in (3, 5, 10, 30):
            rm.add_radiobutton(label=f"每 {n} 秒", value=n, variable=self.v_int, command=self._opt_changed)
        m.add_cascade(label="更新頻率", menu=rm)
        m.add_separator()
        m.add_checkbutton(label="Windows 系統通知", variable=self.v_toast, command=self._opt_changed)
        m.add_checkbutton(label="提示音", variable=self.v_sound, command=self._opt_changed)
        m.add_checkbutton(label="全螢幕（遊戲／影片）時自動隱藏", variable=self.v_fs, command=self._opt_changed)
        dm = tk.Menu(m, tearoff=0)
        dm.add_command(label="勿擾 1 小時", command=lambda: self.set_dnd(time.time() + 3600))
        dm.add_command(label="勿擾直到我關閉", command=lambda: self.set_dnd(-1))
        dm.add_command(label="關閉勿擾", command=lambda: self.set_dnd(0))
        m.add_cascade(label="勿擾模式", menu=dm)
        m.add_separator()
        m.add_command(label="移回右下角", command=self._reset_pos)
        m.add_command(label="結束小視窗", command=self.quit)

    def _popup_menu(self, e):
        self.close_popup()
        self.hide_tip()
        try:
            self.menu.tk_popup(e.x_root, e.y_root)
        finally:
            self.menu.grab_release()
        return "break"

    def card_menu(self, e, sid):
        cfg = self.cfg
        items = []
        if sid in cfg["pinned"]:
            items.append(("△ 取消釘選", lambda: self.set_flag(sid, "pinned", False)))
        else:
            items.append(("▲ 釘選到最上面", lambda: self.set_flag(sid, "pinned", True)))
        if sid in cfg["sunk"]:
            items.append(("△ 移回原本位置", lambda: self.set_flag(sid, "sunk", False)))
        else:
            items.append(("▼ 移到最下面（精簡顯示）", lambda: self.set_flag(sid, "sunk", True)))
        items.append(None)
        items.append(("✕ 隱藏這個 session", lambda: self.set_flag(sid, "hidden", True)))
        self.popup(items, e.x_root, e.y_root, right_align=True)
        return "break"

    # ------------------------------------------------------------ 自訂深色選單（永遠在面板上面）
    def popup(self, items, x, y, right_align=False):
        self.close_popup()
        self.hide_tip()
        P = lambda n: int(n * self.sc)
        t = self.pop = tk.Toplevel(self.root)
        t.withdraw()
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        if self.panel.winfo_viewable():
            try:
                t.transient(self.panel)
            except tk.TclError:
                pass
        t.configure(bg=BORDER)
        fr = tk.Frame(t, bg=POP_BG)
        fr.pack(padx=1, pady=1)
        for it in items:
            if it is None:
                tk.Frame(fr, bg=BORDER, height=1).pack(fill="x", padx=P(8), pady=P(3))
                continue
            label, cmd = it
            lb = tk.Label(fr, text=label, bg=POP_BG, fg=TEXT, font=self.f_body, anchor="w",
                          padx=P(14), pady=P(5), cursor="hand2")
            lb.pack(fill="x")
            lb.bind("<Enter>", lambda e, w=lb: w.configure(bg=POP_HI))
            lb.bind("<Leave>", lambda e, w=lb: w.configure(bg=POP_BG))
            lb.bind("<ButtonRelease-1>", lambda e, f=cmd: self._pop_pick(f))
        t.update_idletasks()
        w, h = t.winfo_reqwidth(), t.winfo_reqheight()
        l, tp, r, b = self._area(x, y)
        px = x - w if right_align else x
        px = min(max(px, l), r - w)
        py = y if y + h <= b else y - h
        py = max(py, tp)
        t.geometry(f"+{int(px)}+{int(py)}")
        t.deiconify()
        t.lift()
        t.attributes("-topmost", True)
        t.bind("<Escape>", lambda e: self.close_popup())
        t.bind("<FocusOut>", lambda e: self.root.after(150, self._pop_focus_check))
        t.focus_force()

    def _pop_pick(self, fn):
        self.close_popup()
        fn()
        return "break"

    def _pop_focus_check(self):
        if self.pop is None:
            return
        try:
            f = self.pop.focus_get()
        except (tk.TclError, KeyError):
            f = None
        if f is None or not str(f).startswith(str(self.pop)):
            self.close_popup()

    def close_popup(self):
        if self.pop is not None:
            try:
                self.pop.destroy()
            except tk.TclError:
                pass
            self.pop = None

    def _global_click(self, e):
        # 點選單以外的地方 → 關閉選單
        if self.pop is None:
            return
        try:
            if str(e.widget).startswith(str(self.pop)):
                return
        except Exception:
            pass
        self.close_popup()

    def set_flag(self, sid, key, on):
        lst = self.cfg[key]
        if on and sid not in lst:
            lst.append(sid)
            other = {"pinned": "sunk", "sunk": "pinned"}.get(key)
            if other and sid in self.cfg[other]:
                self.cfg[other].remove(sid)
        elif not on and sid in lst:
            lst.remove(sid)
        save_config(self.cfg)
        self._render_live()

    def toggle_desc(self, sid):
        self.desc_open.symmetric_difference_update({sid})
        if sid in self.cards:
            self.cards[sid].sync(self.cards[sid].s)

    def _opt_changed(self):
        self.cfg["show_idle"] = self.v_idle.get()
        self.cfg["sound"] = self.v_sound.get()
        self.cfg["toast"] = self.v_toast.get()
        self.cfg["fs_hide"] = self.v_fs.get()
        self.cfg["interval"] = self.v_int.get()
        self.cfg["focus"] = self.v_focus.get()
        self.cfg["pills"] = self.v_pills.get()
        save_config(self.cfg)
        self.wake.set()
        self._style_filters()
        self._render_live()
        self.pill_sig = None
        self._render_pills()

    def dnd(self):
        u = self.cfg.get("dnd_until", 0)
        if u == -1:
            return True
        if u and time.time() < u:
            return True
        if u:
            self.cfg["dnd_until"] = 0
        return False

    def set_dnd(self, until):
        self.cfg["dnd_until"] = until
        save_config(self.cfg)
        self._summary()

    def _reset_pos(self):
        l, t, r, b = self._area(0, 0)
        self.mx, self.my = r - self.S - int(30 * self.sc), b - self.S - int(30 * self.sc)
        self.pill_lift = 0
        self._drop()

    def quit(self):
        from tkinter import messagebox
        if not messagebox.askyesno("結束小視窗", "確定要關掉 Claude 狀態小視窗嗎？\n（下次開機會自動再開）",
                                   parent=self.mw, default="no"):
            return
        print(time.strftime("[%Y-%m-%d %H:%M:%S] quit from menu"), file=sys.stderr)
        save_config(self.cfg)
        self.root.destroy()

    # ------------------------------------------------------------ 點選項
    def choose(self, s, label):
        self.root.clipboard_clear()
        self.root.clipboard_append(label)
        self.root.update()
        q = s.get("question") or {}
        self.chosen[s["id"]] = (q.get("ask"), label)
        card = self.cards.get(s["id"])
        if card is not None:
            card.build(card.s)   # 按鈕變成「✓ 已複製」並顯示下一步說明
            card.flash()
        S.open_claude()
        self.flash(f"已複製「{label}」→ 到 Claude app 的「{D.one_line(s['title'], 20)}」按 Ctrl+V 貼上、Enter 送出")

    def flash(self, text):
        self.h_flash.configure(text=D.safe_text(text))
        self.h_flash.pack(fill="x", padx=int(12 * self.sc), pady=(int(4 * self.sc), 0), after=self.sum_row)
        if self.flash_job:
            self.root.after_cancel(self.flash_job)
        self.flash_job = self.root.after(10000, self._unflash)
        self._schedule_fit()

    def _unflash(self):
        self.flash_job = None
        self.h_flash.pack_forget()
        self._schedule_fit()

    def show_tip(self, text, x, y):
        self.hide_tip()
        t = self.tip = tk.Toplevel(self.root)
        t.withdraw()
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        t.configure(bg=BORDER)
        tk.Label(t, text=D.safe_text(text), bg="#3A3833", fg=TEXT, font=self.f_small, justify="left",
                 wraplength=int(280 * self.sc), padx=8, pady=5).pack(padx=1, pady=1)
        t.update_idletasks()
        w, h = t.winfo_reqwidth(), t.winfo_reqheight()
        l, tp, r, b = self._area(x, y)
        px = min(max(x + 12, l), r - w)
        py = y + 16 if y + 16 + h <= b else y - h - 10
        t.geometry(f"+{int(px)}+{int(max(py, tp))}")
        t.deiconify()

    def hide_tip(self):
        if self.tip is not None:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None

    def tooltip(self, widget, text):
        widget.bind("<Enter>", lambda e: self.show_tip(text, e.x_root, e.y_root))
        widget.bind("<Leave>", lambda e: self.hide_tip())

    # ------------------------------------------------------------ 提醒
    def notify(self, title, text, color):
        if self.dnd():
            return
        self.bounce_t = 24
        if self.cfg.get("toast"):
            S.toast(title, text)
        if self.cfg.get("sound") and IS_WIN:
            try:
                import winsound
                winsound.MessageBeep(winsound.MB_ICONASTERISK)
            except Exception:
                pass
        if self.panel.winfo_viewable() or self.fs_hidden:
            return
        if self.bubble is not None:
            try:
                self.bubble.destroy()
            except Exception:
                pass
        b = self.bubble = tk.Toplevel(self.root)
        b.overrideredirect(True)
        b.attributes("-topmost", True)
        b.configure(bg=color)
        lab = tk.Label(b, text=D.safe_text(f"{title}\n{text}"), bg=BG, fg=TEXT, font=self.f_body,
                       padx=int(10 * self.sc), pady=int(6 * self.sc), wraplength=int(260 * self.sc),
                       justify="left", cursor="hand2")
        lab.pack(padx=2, pady=2)
        lab.bind("<Button-1>", lambda e: (b.destroy(), self.toggle_panel(True)))
        b.update_idletasks()
        w, h = b.winfo_reqwidth(), b.winfo_reqheight()
        l, t, r, bt = self._area(self.mx, self.my)
        # 泡泡放在卡片左邊（膠囊列在卡片正下方，不會被蓋到）
        x0, y0, x1, y1 = self._card_box()
        x = x0 - w - 6 if x0 - w - 6 >= l else x1 + 6
        y = min(max(y0, t), bt - h)
        b.geometry(f"+{int(x)}+{int(y)}")
        self.root.after(8000, lambda: b.winfo_exists() and b.destroy())

    def _check_transitions(self, data):
        cur = {s["id"]: s for s in data}
        if self.prev_state is not None:
            for sid, s in cur.items():
                old, new = self.prev_state.get(sid), s["state"]
                if old is None or old == new:
                    continue
                t = D.one_line(s["title"], 30)
                hidden = sid in self.cfg["hidden"]
                if new == "idle" and old in ("busy", "waiting", "bg") and not hidden:
                    self.notify(f"✔ 「{t}」完成了", D.one_line(s.get("recap") or s["activity"] or "", 140), GREEN)
                elif new in ("waiting", "decide"):
                    q = s["question"] or {}
                    self.notify(f"？「{t}」在等你", D.one_line(q.get("ask") or "", 140), AMBER)
        self.prev_state = {sid: s["state"] for sid, s in cur.items()}

    # ------------------------------------------------------------ 迴圈
    def _worker(self):
        while True:
            try:
                data = D.collect_sessions()
                with self.lock:
                    self.pending = data
                    self.data_ver += 1
            except Exception as ex:
                print("collect error:", ex, file=sys.stderr)
            self.wake.wait(max(1, int(self.cfg.get("interval", 5))))
            self.wake.clear()

    def _stats_worker(self):
        while True:
            try:
                names = {s["id"]: s["title"] for s in self.sessions}
                st = cw_stats.collect_today(names)
                with self.lock:
                    self.today = st
            except Exception as ex:
                print("stats error:", ex, file=sys.stderr)
            self.stats_wake.wait(60)
            self.stats_wake.clear()

    def _ui_loop(self):
        # 出錯時記下來，但一定要排下一次，不然畫面會停住
        try:
            self._ui_loop_body()
        except Exception:
            self.root.report_callback_exception(*sys.exc_info())
        self.root.after(200, self._ui_loop)

    def _second(self):
        try:
            self._second_body()
        except Exception:
            self.root.report_callback_exception(*sys.exc_info())
        self.root.after(1000, self._second)

    def _ui_loop_body(self):
        try:
            while True:
                msg = self.q.get_nowait()
                if msg == "toggle":
                    self.toggle_panel()
        except queue.Empty:
            pass
        with self.lock:
            ver, data = self.data_ver, self.pending
        if data is not None and ver != self.shown_ver:
            self.shown_ver = ver
            self.sessions = data
            self._check_transitions(data)
            if self.panel.winfo_viewable():
                self._render_live()
            self._render_pills()
        if self.tab == "today" and self.panel.winfo_viewable():
            self._render_today()

    def _second_body(self):
        # 每秒：更新時間文字、全螢幕偵測、維持置頂
        if self.panel.winfo_viewable():
            for c in self.cards.values():
                c.tick()
        fs = self.cfg.get("fs_hide") and S.foreground_is_fullscreen(self.mx + self.S // 2, self.my + self.S // 2)
        if fs and not self.fs_hidden:
            self.fs_hidden = True
            self.close_popup()
            self.hide_tip()
            self.mw.withdraw()
            self.panel.withdraw()
            self._render_pills()
            if self.bubble is not None:
                try:
                    self.bubble.destroy()
                except Exception:
                    pass
        elif not fs and self.fs_hidden:
            self.fs_hidden = False
            self.mw.deiconify()
            if self.cfg["expanded"]:
                self.panel.deiconify()
                self._render_live()
                self._place_panel(force=True)
            self._render_pills()
        if not self.fs_hidden:
            self._unminimize()
            # 維持置頂；但選單開著、或使用者正在操作這個程式時不搶，避免把選單壓到下面
            if self.pop is None and not S.foreground_is_own():
                for w in (self.panel, self.pw, self.mw):
                    try:
                        if w.winfo_viewable():
                            w.attributes("-topmost", True)
                    except Exception:
                        pass
            for w in (self.tip, self.pop):
                if w is not None:
                    try:
                        w.lift()
                        w.attributes("-topmost", True)
                    except Exception:
                        pass

    def _unminimize(self):
        # Win+D「顯示桌面」或其他程式把小視窗縮到最小時，自動把它放回原位
        wins = [self.mw, self.pw]
        if self.cfg.get("expanded"):
            wins.append(self.panel)
        for w in wins:
            try:
                if w.state() == "iconic" or (os.name == "nt" and ctypes.windll.user32.IsIconic(
                        ctypes.windll.user32.GetParent(w.winfo_id()))):
                    w.deiconify()
                    w.overrideredirect(True)
                    w.attributes("-topmost", True)
                    if w is self.pw:
                        self._render_pills()
                    elif w is self.mw:
                        self.mw.geometry(f"{self.S}x{self.S}+{self.mx}+{self.my}")
                        self._render_pills()
                    else:
                        self._place_panel(force=True)
            except Exception:
                pass

    def run(self):
        self.root.mainloop()
