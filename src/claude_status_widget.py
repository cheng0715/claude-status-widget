# -*- coding: utf-8 -*-
"""
Claude 工作狀態桌面小視窗 v2
  python claude_status_widget.py              啟動小視窗
  python claude_status_widget.py --dump       在終端機印出目前讀到的 session 資料與今日統計
  python claude_status_widget.py --test-toast 測試 Windows 系統通知
資料來源（唯讀）：~/.claude/sessions/*.json、~/.claude/projects/*/<sessionId>.jsonl
"""
import ctypes
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def single_instance():
    if os.name != "nt":
        return True
    k = ctypes.windll.kernel32
    single_instance.handle = k.CreateMutexW(None, False, "ClaudeStatusWidget_Mutex")
    return k.GetLastError() != 183


if __name__ == "__main__":
    if "--dump" in sys.argv:
        import cw_data
        import cw_stats
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        for s in cw_data.collect_sessions():
            print(json.dumps(s, ensure_ascii=False, indent=1))
        print(json.dumps(cw_stats.collect_today(), ensure_ascii=False, indent=1))
        sys.exit(0)
    if "--test-toast" in sys.argv:
        import cw_system
        import time
        cw_system.toast("Claude 狀態小視窗", "這是測試通知：session 完成或等你時會這樣提醒你。")
        time.sleep(4)
        sys.exit(0)
    if not single_instance():
        sys.exit(0)
    # pythonw 沒有 stderr：錯誤寫進 widget.log，並避免單一錯誤讓整個小視窗關掉
    import time
    import traceback
    LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "widget.log")
    try:
        if os.path.getsize(LOG) > 512 * 1024:
            os.replace(LOG, LOG + ".old")
    except OSError:
        pass
    _logf = open(LOG, "a", encoding="utf-8", buffering=1)
    if sys.stderr is None or "pythonw" in sys.executable.lower():
        sys.stderr = _logf
        sys.stdout = _logf

    def log_exc(*exc):
        _logf.write(time.strftime("\n[%Y-%m-%d %H:%M:%S] ") + "".join(traceback.format_exception(*exc)))

    import faulthandler
    import threading
    faulthandler.enable(file=_logf)   # 連 Python 本身當掉也會留下紀錄
    threading.excepthook = lambda a: log_exc(a.exc_type, a.exc_value, a.exc_traceback)
    _logf.write(time.strftime("[%Y-%m-%d %H:%M:%S] start\n"))
    import cw_ui
    app = cw_ui.App()
    app.root.report_callback_exception = lambda *exc: log_exc(*exc)
    import atexit
    atexit.register(lambda: _logf.write(time.strftime("[%Y-%m-%d %H:%M:%S] exit\n")))

    def heartbeat():
        # 每 10 分鐘記一筆，下次不見時可以知道大約幾點消失的
        _logf.write(time.strftime("[%Y-%m-%d %H:%M:%S] alive\n"))
        app.root.after(600000, heartbeat)
    app.root.after(600000, heartbeat)
    try:
        app.run()
        _logf.write(time.strftime("[%Y-%m-%d %H:%M:%S] mainloop ended\n"))
    except BaseException:
        log_exc(*sys.exc_info())
        raise
