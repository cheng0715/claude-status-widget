# -*- coding: utf-8 -*-
"""小圖案的像素場景：Clawd 在深色小房間裡的書桌前，不同狀態有不同動畫。

render(state, f) 回傳 42x42 的 PIL 影像（透明的圓角用 KEY 顏色），f = 0..FRAMES-1。
state: "busy" 工作中、"waiting" 等你、"bg" 背景執行中、"idle" 全部完成、"error" 出錯 / 可能卡住、"none" 沒有 session
"""
import math

from PIL import Image, ImageDraw

G = 42
FRAMES = 16
KEY = (255, 0, 254)

# ---- 調色盤（暖色、深色的像素風）
WALL = (26, 24, 23)
WALL_LIGHT = (34, 31, 29)
WIN_FRAME = (58, 51, 47)
WIN_SKY = (17, 21, 38)
WIN_SKY2 = (23, 29, 52)
STAR_DIM = (110, 120, 160)
STAR = (245, 238, 200)
MOON = (245, 232, 180)
DESK_TOP = (74, 53, 41)
DESK_HI = (94, 68, 52)
DESK_EDGE = (52, 37, 29)
DESK_SHADOW = (38, 27, 21)

C_BASE = (217, 119, 87)
C_HI = (237, 152, 122)
C_BRIGHT = (247, 184, 156)
C_SHADE = (180, 88, 60)
C_DARK = (138, 61, 40)
EYE = (24, 18, 16)
SHINE = (255, 245, 235)
BLUSH = (229, 102, 86)
BAND = (245, 240, 230)
BAND_SHADE = (204, 196, 184)
BAND_RED = (217, 78, 65)
SWEAT = (130, 218, 250)
SWEAT_HI = (230, 250, 255)

MON = (56, 54, 58)
MON_HI = (82, 79, 85)
MON_DARK = (34, 32, 36)
SCREEN = (18, 20, 26)
SCREEN_BAR = (28, 33, 44)
CODE = [(235, 134, 96), (225, 222, 216), (122, 204, 235), (126, 214, 148), (242, 205, 116)]
KB = (62, 60, 66)
KB_DARK = (38, 36, 42)
KB_KEY = (195, 190, 182)
KB_HIT = (235, 134, 96)
MUG = (238, 230, 216)
MUG_SHADE = (186, 176, 162)
COFFEE = (72, 42, 28)
STEAM = [(210, 204, 196), (150, 144, 138), (92, 88, 84)]
GOLD = (255, 224, 125)
WHITE = (255, 250, 238)
BAR_BG = (20, 18, 18)
BAR_LINE = (44, 40, 38)
TEXT = (214, 206, 196)

ORANGE = (217, 119, 87)
AMBER = (224, 168, 75)
AMBER_DIM = (150, 108, 45)
PURPLE = (169, 139, 224)
PURPLE_DIM = (98, 80, 140)
GREEN = (127, 176, 105)
GREEN_DIM = (70, 105, 60)
RED = (224, 108, 108)
RED_DIM = (130, 50, 50)

FONT = {
    "A": "010 101 111 101 101", "B": "110 101 110 101 110", "D": "110 101 101 101 110",
    "E": "111 100 110 100 111", "F": "111 100 110 100 100", "G": "111 100 101 101 111",
    "I": "111 010 010 010 111", "K": "101 101 110 101 101", "L": "100 100 100 100 111",
    "N": "110 101 101 101 101", "O": "111 101 101 101 111", "R": "110 101 110 101 101",
    "S": "111 100 111 001 111", "T": "111 010 010 010 010", "U": "101 101 101 101 111",
    "W": "101 101 111 111 101", "Y": "101 101 010 010 010", "!": "010 010 010 000 010",
    "?": "111 001 011 000 010", ".": "000 000 000 000 010", " ": "000 000 000 000 000",
    "Z": "111 001 010 100 111",
}


def _rect(d, x, y, w, h, col):
    if w > 0 and h > 0:
        d.rectangle([x, y, x + w - 1, y + h - 1], fill=col)


def _px(img, x, y, col):
    if 0 <= x < G and 0 <= y < G:
        img.putpixel((int(x), int(y)), col)


def _text(img, x, y, s, col):
    for ch in s:
        rows = FONT.get(ch, FONT[" "]).split()
        for ry, row in enumerate(rows):
            for rx, b in enumerate(row):
                if b == "1":
                    _px(img, x + rx, y + ry, col)
        x += 4


# ------------------------------------------------------------------ 共用場景
def _room(img, d, f, glow, night=True):
    _rect(d, 1, 1, G - 2, 32, WALL)
    if glow:
        for y in range(4, 27):
            for x in range(18, 41):
                dist = math.hypot((x - 31) * 0.9, y - 15)
                if dist < 9:
                    _px(img, x, y, glow)
                elif dist < 13 and (x + y) % 2 == 0:
                    _px(img, x, y, WALL_LIGHT)
    # 夜晚的小窗戶
    _rect(d, 2, 3, 11, 10, WIN_FRAME)
    _rect(d, 3, 4, 9, 8, WIN_SKY)
    _rect(d, 3, 9, 9, 3, WIN_SKY2)
    _rect(d, 7, 4, 1, 8, WIN_FRAME)
    _rect(d, 3, 8, 9, 1, WIN_FRAME)
    _rect(d, 1, 13, 13, 1, (68, 60, 56))
    if night:
        for x, y in ((4, 5), (5, 5), (4, 6), (4, 7), (5, 7)):
            _px(img, x, y, MOON)
        for i, (sx, sy) in enumerate(((10, 5), (9, 10), (5, 10))):
            _px(img, sx, sy, STAR if (f + i * 5) % 16 < 3 else STAR_DIM)
    # 便利貼
    _rect(d, 15, 5, 3, 3, (238, 208, 112))
    _rect(d, 15, 6, 2, 1, (140, 115, 60))
    _rect(d, 19, 4, 3, 3, (226, 136, 106))
    _rect(d, 19, 5, 2, 1, (130, 62, 46))
    # 桌子
    _rect(d, 1, 26, G - 2, 1, DESK_HI)
    _rect(d, 1, 27, G - 2, 4, DESK_TOP)
    _rect(d, 1, 31, G - 2, 1, DESK_EDGE)
    _rect(d, 1, 32, G - 2, 1, DESK_SHADOW)


def _monitor(img, d, f, led=None):
    mx, my, mw, mh = 24, 8, 16, 16
    _rect(d, 30, 24, 4, 2, MON_DARK)
    _rect(d, 27, 25, 10, 1, MON)
    _rect(d, mx, my, mw, mh, MON)
    _rect(d, mx, my, mw, 1, MON_HI)
    _rect(d, mx, my, 1, mh, MON_HI)
    _rect(d, mx + mw - 1, my, 1, mh, MON_DARK)
    _rect(d, mx, my + mh - 1, mw, 1, MON_DARK)
    _rect(d, 26, 10, 12, 11, SCREEN)
    if led:
        _px(img, 38, 22, led)
    return 26, 10, 12, 11       # 螢幕內部 x, y, w, h


def _clawd(img, d, cx, cy, face="right", eyes="open", band=False, f=0, legs_to=25, nubs=True):
    """畫 Clawd：13x9 的方形身體 + 兩側小手 + 四隻腳。"""
    bw, bh = 13, 11
    # 腳（一直接到桌面）
    for lx in (2, 4, 8, 10):
        _rect(d, cx + lx, cy + bh, 1, max(1, legs_to - (cy + bh) + 1), C_SHADE if lx < 6 else C_BASE)
    _rect(d, cx, cy, bw, bh, C_BASE)
    _rect(d, cx, cy, 1, bh, C_SHADE)
    _rect(d, cx, cy + bh - 1, bw, 1, C_DARK)
    _rect(d, cx + bw - 1, cy, 1, bh - 1, C_HI)
    _rect(d, cx + 1, cy, bw - 2, 1, C_HI)
    if nubs:
        _rect(d, cx - 2, cy + 5, 2, 3, C_SHADE)
        _rect(d, cx + bw, cy + 5, 2, 3, C_HI)
    if band:
        _rect(d, cx, cy + 1, bw, 2, BAND)
        _rect(d, cx, cy + 1, 1, 2, BAND_SHADE)
        _rect(d, cx + 7, cy + 1, 2, 1, BAND_RED)
        w = 1 if (f // 2) % 2 else 0
        _rect(d, cx - 3, cy + 1 - w, 3, 1, BAND)
        _rect(d, cx - 4, cy + 2 + w, 3, 1, BAND_SHADE)
    # 眼睛
    if face == "right":
        e1, e2 = cx + 5, cx + 9
    else:
        e1, e2 = cx + 3, cx + 8
    ey = cy + 4
    for ex in (e1, e2):
        if eyes == "open":
            _rect(d, ex, ey, 2, 3, EYE)
            _px(img, ex + 1, ey, SHINE)
        elif eyes == "closed":
            _rect(d, ex, ey + 2, 2, 1, EYE)
        elif eyes == "half":
            _rect(d, ex, ey + 1, 2, 2, EYE)
            _rect(d, ex, ey + 1, 2, 1, C_DARK)
        elif eyes == "shock":
            _rect(d, ex, ey, 2, 3, SHINE)
            _px(img, ex + (1 if face == "right" else 0), ey + 1, EYE)
    _px(img, e1 - 2, ey + 3, BLUSH)
    _px(img, e2 + 3, ey + 3, BLUSH)
    return e1, e2, ey


def _bar(img, d, f, label, icon, icol, dots=False, tcol=TEXT):
    _rect(d, 1, 33, G - 2, 8, BAR_BG)
    _rect(d, 1, 33, G - 2, 1, BAR_LINE)
    tx = 9
    if len(label) > 7 and not dots:
        tx = 3          # 字太長就不放小圖示
    else:
        icon(img, d, f, 4, 37, icol)
    _text(img, tx, 35, label, tcol)
    if dots:
        n = (f // 4) % 3
        x = tx + len(label) * 4
        for i in range(n):
            _px(img, x + i * 2, 39, tcol)


# ---- 狀態列小圖示（以 (x, y) 為中心）
def _ic_spin(img, d, f, x, y, c):
    s = (f // 2) % 4
    _px(img, x, y, C_HI)
    pts = {0: ((-1, 0), (1, 0), (0, -1), (0, 1)), 1: ((-1, -1), (1, -1), (-1, 1), (1, 1)),
           2: ((-1, 0), (1, 0), (0, -1), (0, 1), (-1, -1), (1, -1), (-1, 1), (1, 1)),
           3: ((-1, 0), (1, 0), (0, -1), (0, 1))}[s]
    for dx, dy in pts:
        _px(img, x + dx, y + dy, c)
    if s == 2:
        _px(img, x, y, WHITE)


def _ic_q(img, d, f, x, y, c):
    if (f // 4) % 2 == 0:
        _text(img, x - 1, y - 2, "?", c)


def _ic_glass(img, d, f, x, y, c):
    # 沙漏：上下框 + 中間細腰，沙子從上面流到下面
    _rect(d, x - 1, y - 2, 3, 1, c)
    _rect(d, x - 1, y + 2, 3, 1, c)
    _px(img, x, y, c)
    top = f % 16 < 8
    _rect(d, x - 1, y - 1, 3, 1, c if top else PURPLE_DIM)
    _rect(d, x - 1, y + 1, 3, 1, PURPLE_DIM if top else c)


def _ic_check(img, d, f, x, y, c):
    for dx, dy in ((-1, 0), (0, 1), (1, 0), (2, -1)):
        _px(img, x + dx, y + dy, c)


def _ic_bang(img, d, f, x, y, c):
    if (f // 2) % 2 == 0:
        _text(img, x - 1, y - 2, "!", c)


# ------------------------------------------------------------------ 各狀態
def _busy(img, d, f):
    _room(img, d, f, (45, 38, 34))
    sx, sy, sw, sh = _monitor(img, d, f, led=(126, 214, 148))
    _rect(d, sx, sy, sw, 1, SCREEN_BAR)
    for i, c in enumerate(((224, 92, 82), CODE[4], CODE[3])):
        _px(img, sx + 1 + i * 2, sy, c)
    pat = [(1, 8), (2, 6), (2, 9), (3, 5), (1, 4), (2, 8), (3, 6), (1, 7)]
    for i in range(5):
        ind, ln = pat[(i + f // 2) % len(pat)]
        _rect(d, sx + ind, sy + 2 + i * 2, min(ln, sw - ind - 1), 1, CODE[(i + f // 2) % len(CODE)])
    if f % 4 < 2:
        _rect(d, sx + 1, sy + sh - 1, 2, 1, C_BASE)
    up = 1 if f % 4 in (0, 2) else 0
    cx, cy = 5, 13 - up
    e1, e2, ey = _clawd(img, d, cx, cy, "right", "closed" if f == 15 else "open", band=True, f=f)
    # 汗珠
    st = f % 8
    if st in (2, 3):
        _px(img, cx + 1, cy + 3, SWEAT_HI)
        _px(img, cx + 1, cy + 4, SWEAT)
    elif st == 4:
        _px(img, cx + 1, cy + 5, SWEAT)
        _px(img, cx + 1, cy + 6, SWEAT)
    # 鍵盤 + 打字的手
    _rect(d, 17, 27, 12, 3, KB)
    _rect(d, 17, 29, 12, 1, KB_DARK)
    hit = f % 4
    for col in range(5):
        kx = 18 + col * 2
        _px(img, kx, 28, KB_HIT if (hit == 0 and col in (0, 1)) or (hit == 2 and col in (3, 4)) else KB_KEY)
    for side, px0, down in ((0, 18, hit == 0), (1, 23, hit == 2)):
        py = 26 if down else (24 if (hit + side * 2) % 4 == 1 else 23)
        _rect(d, px0 - 1, py, 4, 2, C_DARK)
        _rect(d, px0, py, 2, 1, C_HI if side else C_BASE)
        if down:
            _px(img, px0 + 1, py - 2, WHITE)
            _px(img, px0 - 1, py - 1, GOLD)
            _px(img, px0 + 3, py - 1, GOLD)
    # 飄起來的小火花
    t = f % 8
    _px(img, 22, 16 - t, GOLD if t < 5 else C_HI)
    _bar(img, d, f, "WORKING", _ic_spin, C_BASE, dots=True)


def _waiting(img, d, f):
    _room(img, d, f, (52, 44, 30))
    sx, sy, sw, sh = _monitor(img, d, f, led=AMBER if f % 8 < 4 else AMBER_DIM)
    _rect(d, sx, sy, sw, 1, SCREEN_BAR)
    _rect(d, sx + 1, sy + 3, 7, 1, (110, 104, 98))
    _rect(d, sx + 1, sy + 5, 5, 1, (110, 104, 98))
    _px(img, sx + 1, sy + 8, AMBER)
    _px(img, sx + 2, sy + 9, AMBER)
    _px(img, sx + 1, sy + 10, AMBER)
    if (f // 4) % 2 == 0:
        _rect(d, sx + 4, sy + 8, 2, 3, AMBER)
    sway = (0, 0, 1, 1, 1, 1, 0, 0, 0, 0, -1, -1, -1, -1, 0, 0)[f]
    cx, cy = 6 + sway, 13
    _clawd(img, d, cx, cy, "front", "closed" if f in (7,) else "open", nubs=False)
    # 左手放旁邊，右手舉高揮動
    _rect(d, cx - 2, cy + 5, 2, 3, C_SHADE)
    wave = (f // 2) % 2
    _rect(d, cx + 13, cy + 3, 2, 2, C_HI)
    _rect(d, cx + 14 + wave, cy - 1, 2, 4, C_HI)
    _px(img, cx + 14 + wave, cy - 1, C_BRIGHT)
    # 頭上的 ? 對話框
    by = 3 + (1 if f % 8 >= 4 else 0)
    bx = cx + 2
    _rect(d, bx, by, 9, 8, (60, 52, 40))
    _rect(d, bx + 1, by, 7, 8, WHITE)
    _rect(d, bx, by + 1, 9, 6, WHITE)
    _px(img, bx + 3, by + 8, WHITE)
    _px(img, bx + 2, by + 9, WHITE)
    _text(img, bx + 3, by + 1, "?", AMBER if (f // 4) % 2 == 0 else C_SHADE)
    _bar(img, d, f, "YOUR TURN", _ic_q, AMBER, tcol=AMBER)


def _bg(img, d, f):
    _room(img, d, f, (40, 34, 52))
    sx, sy, sw, sh = _monitor(img, d, f, led=PURPLE)
    _rect(d, sx, sy, sw, 1, SCREEN_BAR)
    # 一行一行的測試紀錄 + 進度條
    for i in range(3):
        on = (f // 4 + i) % 4 != 3
        _rect(d, sx + 1, sy + 2 + i * 2, (5, 7, 4)[i], 1, (126, 214, 148) if on else (60, 70, 64))
    _rect(d, sx + 1, sy + 8, sw - 2, 3, (40, 36, 56))
    fill = 1 + (f * (sw - 4)) // (FRAMES - 1)
    _rect(d, sx + 2, sy + 9, fill, 1, PURPLE)
    cx, cy = 5, 13
    _clawd(img, d, cx, cy, "right", "half", f=f, nubs=False)
    _rect(d, cx - 2, cy + 5, 2, 3, C_SHADE)
    # 拿著馬克杯喝咖啡（每一輪喝一口）
    sip = 6 <= f <= 10
    mx, my = (cx + 12, cy + 1) if sip else (cx + 14, cy + 4)
    _rect(d, cx + 13, cy + (2 if sip else 4), 2, 3, C_HI)
    _rect(d, mx, my, 4, 4, MUG)
    _rect(d, mx + 3, my, 1, 4, MUG_SHADE)
    _rect(d, mx, my, 4, 1, COFFEE)
    _px(img, mx + 4, my + 1, MUG_SHADE)
    _px(img, mx + 4, my + 2, MUG_SHADE)
    if not sip:
        for i, ph in enumerate((0, 8)):
            t = (f + ph) % 16
            _px(img, mx + 1 + i + int(round(math.sin(t * 0.8))), my - 1 - t // 3, STEAM[min(2, t // 6)])
    _bar(img, d, f, "RUNNING", _ic_glass, PURPLE, dots=True, tcol=(205, 190, 235))


def _idle(img, d, f, label="ALL DONE"):
    _room(img, d, f, None)
    sx, sy, sw, sh = _monitor(img, d, f, led=GREEN if f < 8 else GREEN_DIM)
    _ic_check(img, d, f, sx + 5, sy + 5, GREEN_DIM if label == "ALL DONE" else (40, 44, 52))
    breathe = 1 if (f // 4) % 2 else 0
    cx, cy = 7, 14 + breathe
    _clawd(img, d, cx, cy, "front", "closed", f=f)
    # 往上飄的 z
    for i in range(2):
        t = (f + i * 8) % 16
        zx, zy = cx + 12 + t // 4, cy - 2 - t // 2
        if t < 13:
            col = TEXT if t < 7 else (130, 122, 114)
            if i == 0:
                _text(img, zx, zy - 4, "Z", col)
            else:
                _rect(d, zx, zy, 2, 1, col)
                _px(img, zx + 1, zy + 1, col)
                _px(img, zx, zy + 2, col)
                _rect(d, zx, zy + 2, 2, 1, col)
    if label == "ALL DONE":
        _bar(img, d, f, label, _ic_check, GREEN, tcol=(180, 215, 165))
    else:
        _bar(img, d, f, label, _ic_check, (90, 86, 80), tcol=(150, 144, 136))


def _error(img, d, f):
    flash = (f // 2) % 2 == 0
    _room(img, d, f, (60, 30, 28) if flash else (40, 28, 26))
    sx, sy, sw, sh = _monitor(img, d, f, led=RED if flash else RED_DIM)
    _rect(d, sx, sy, sw, sh, (120, 28, 28) if flash else (80, 22, 22))
    _rect(d, sx + 5, sy + 2, 2, 5, WHITE)
    _rect(d, sx + 5, sy + 8, 2, 2, WHITE)
    jit = (1, -1, 1, 0)[f % 4] if f < 8 else 0
    cx, cy = 5 + jit, 13
    _clawd(img, d, cx, cy, "right", "shock", f=f, nubs=False)
    # 兩手抱頭
    _rect(d, cx - 2, cy + 1, 2, 3, C_SHADE)
    _rect(d, cx + 13, cy + 1, 2, 3, C_HI)
    st = f % 8
    for x in (cx - 1, cx + 14):
        if st < 5:
            _px(img, x + (0 if x < cx else 1), cy - 1 + st, SWEAT if st > 0 else SWEAT_HI)
    _bar(img, d, f, "ERROR", _ic_bang, RED, tcol=(240, 170, 170))


BORDER = {"busy": ORANGE, "waiting": AMBER, "bg": PURPLE, "idle": GREEN, "error": RED, "none": (90, 86, 80)}
BORDER_DIM = {"waiting": AMBER_DIM, "error": RED_DIM}


def render(state, f):
    img = Image.new("RGB", (G, G), KEY)
    d = ImageDraw.Draw(img)
    f %= FRAMES
    if state == "busy":
        _busy(img, d, f)
    elif state == "waiting":
        _waiting(img, d, f)
    elif state == "bg":
        _bg(img, d, f)
    elif state == "error":
        _error(img, d, f)
    elif state == "none":
        _idle(img, d, f, "RESTING")
    else:
        _idle(img, d, f)
    # 外框（狀態顏色；等你 / 出錯時會閃）
    col = BORDER.get(state, ORANGE)
    if state in BORDER_DIM and (f // 4) % 2:
        col = BORDER_DIM[state]
    _rect(d, 0, 0, G, 1, col)
    _rect(d, 0, G - 1, G, 1, col)
    _rect(d, 0, 0, 1, G, col)
    _rect(d, G - 1, 0, 1, G, col)
    # 圓角
    for x, y in ((0, 0), (1, 0), (0, 1)):
        for mx, my in ((x, y), (G - 1 - x, y), (x, G - 1 - y), (G - 1 - x, G - 1 - y)):
            img.putpixel((mx, my), KEY)
    for mx, my in ((1, 1), (G - 2, 1), (1, G - 2), (G - 2, G - 2)):
        img.putpixel((mx, my), col)
    return img


def scene_px(S):
    """小圖案視窗邊長 S 時，場景要畫多大（盡量用整數倍，像素才會銳利）。"""
    want = S * 0.84
    k = round(want / G)
    if k >= 1 and k * G <= S * 0.9:
        return k * G
    k = int(want // G)
    return k * G if k >= 2 else int(want)


if __name__ == "__main__":
    import os
    import sys
    states = ["busy", "waiting", "bg", "idle", "error", "none"]
    k = 4
    sheet = Image.new("RGB", (G * k * 8, G * k * len(states)), (40, 40, 40))
    for r, st in enumerate(states):
        for c in range(8):
            im = render(st, c * 2).resize((G * k, G * k), Image.NEAREST)
            sheet.paste(im, (c * G * k, r * G * k))
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(__file__), "preview.png")
    sheet.save(out)
    print(out)
