# -*- coding: utf-8 -*-
"""
网易云音乐下载器 · 独立桌面版（不需要 Tampermonkey）
运行：python app.py         或双击「启动网易云下载器.cmd」
"""
import os
import queue
import re
import sys
import threading
import time
import traceback
import webbrowser

import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from PIL import Image, ImageTk

from netease_api import (NeteaseClient, NeteaseError, QUALITY_OPTIONS, LEVEL_DESC,
                         FEE_DESC, format_duration, load_config, save_config,
                         parse_music_input)
from downloader import download_song, _fmt_size
from ad_rewards import claim_free_listen, AdRewardError
from qq_music import QQMusicClient, QQMusicError, parse_qq_input, download_qq_song

APP_TITLE = "网易云 / QQ 音乐下载器 · 独立桌面版"
BG = "#f4f6fb"
CARD = "#ffffff"
INK = "#1f2937"
MUTED = "#6b7280"
RED = "#d8262e"
LINE = "#e5e7eb"
FONT = "Microsoft YaHei UI"


class App:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(1180, sw - 40), min(740, sh - 110)
        root.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 2 - 24)))
        root.minsize(min(980, w), min(620, h))
        self.root.configure(bg=BG)

        cfg = load_config()
        self.cookie = cfg.get("cookie", "") or ""
        self.client = NeteaseClient(self.cookie)
        self.qq = QQMusicClient(os.environ.get("QQMUSIC_COOKIE", "") or cfg.get("qq_cookie", "") or "")
        self._saved_settings = cfg

        self.songs = {}          # iid -> song dict
        self.order = []          # iids in display order
        self.row_state = {}      # iid -> queued/working/ok/fail
        self.events = queue.Queue()
        self.tasks = queue.Queue()
        self.cancel_event = threading.Event()
        self.searching = False
        self.current_iid = None
        self.qr_win = None
        self.qr_photo = None
        self.qr_unikey = None
        self.qr_polling = False
        self.reward_running = False
        self._closing = False

        self._init_style()
        self._build_ui()
        self._refresh_account_async()

        self.worker = threading.Thread(target=self._worker_loop, daemon=True)
        self.worker.start()
        self.root.after(80, self._drain_events)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------ 样式
    def _init_style(self):
        st = ttk.Style(self.root)
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure(".", font=(FONT, 10), background=BG, foreground=INK)
        st.configure("TFrame", background=BG)
        st.configure("Card.TFrame", background=CARD, relief="flat")
        st.configure("TLabel", background=BG, foreground=INK, font=(FONT, 10))
        st.configure("Card.TLabel", background=CARD, foreground=INK, font=(FONT, 10))
        st.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=(FONT, 9))
        st.configure("Hint.TLabel", background=BG, foreground=MUTED, font=(FONT, 9))
        st.configure("Title.TLabel", background=CARD, foreground=RED, font=(FONT, 20, "bold"))
        st.configure("Sub.TLabel", background=CARD, foreground=MUTED, font=(FONT, 10))
        st.configure("TButton", font=(FONT, 10), padding=(10, 5))
        st.configure("Small.TButton", font=(FONT, 9), padding=(8, 4))
        st.configure("Accent.TButton", font=(FONT, 10, "bold"), padding=(14, 7),
                     background=RED, foreground="#ffffff", borderwidth=0, focusthickness=0)
        st.map("Accent.TButton", background=[("active", "#b81f26"), ("disabled", "#e5a3a6")])
        st.configure("Soft.TButton", font=(FONT, 10), padding=(12, 7),
                     background="#eef1f7", foreground=INK, borderwidth=0)
        st.map("Soft.TButton", background=[("active", "#e2e6ef")])
        st.configure("Treeview", background="#ffffff", fieldbackground="#ffffff", foreground=INK,
                     rowheight=30, font=(FONT, 10), borderwidth=0)
        st.configure("Treeview.Heading", font=(FONT, 10, "bold"), background="#edf0f6",
                     foreground="#374151", relief="flat", padding=(6, 6))
        st.map("Treeview", background=[("selected", "#fde2e3")], foreground=[("selected", "#111827")])
        st.configure("TCombobox", padding=4)
        st.configure("TCheckbutton", background=CARD, font=(FONT, 10))
        st.configure("TProgressbar", troughcolor="#eceff5", background=RED, thickness=10)

    # ------------------------------------------------------------------ 界面
    def _build_ui(self):
        root = self.root
        cfg = self._saved_settings
        outer = ttk.Frame(root, padding=(16, 12, 16, 10))
        outer.pack(fill="both", expand=True)

        # ===== 顶部品牌 / 账号 =====
        head = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        head.pack(fill="x")
        hleft = tk.Frame(head, bg=CARD)
        hleft.pack(side="left", padx=18, pady=12)
        ttk.Label(hleft, text="网易云 / QQ 音乐下载器", style="Title.TLabel").pack(anchor="w")
        ttk.Label(hleft, text="独立桌面版 · 搜索 / 链接 / ID · 网易云歌单/专辑/歌手 · 标签 / 封面 / 双语歌词",
                  style="Sub.TLabel").pack(anchor="w", pady=(2, 0))
        hright = tk.Frame(head, bg=CARD)
        hright.pack(side="right", padx=16, pady=12)
        self.account_var = tk.StringVar(value="账号：检测中…")
        self.account_lbl = ttk.Label(hright, textvariable=self.account_var, style="Card.TLabel")
        self.account_lbl.pack(side="left", padx=(0, 10))
        ttk.Button(hright, text="扫码登录", style="Accent.TButton", command=self.open_qr_login).pack(side="left", padx=3)
        ttk.Button(hright, text="导入 Cookie", style="Small.TButton", command=self.open_cookie_dialog).pack(side="left", padx=3)
        self.logout_btn = ttk.Button(hright, text="退出", style="Small.TButton", command=self.logout)
        self.logout_btn.pack(side="left", padx=3)

        # ===== 搜索区 =====
        search = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        search.pack(fill="x", pady=(10, 8))
        srow = tk.Frame(search, bg=CARD)
        srow.pack(fill="x", padx=16, pady=(12, 4))
        ttk.Label(srow, text="歌曲名 / 歌手 / 专辑名，或粘贴歌曲、歌单链接或歌曲ID", style="Card.TLabel").pack(anchor="w")
        srow2 = tk.Frame(search, bg=CARD)
        srow2.pack(fill="x", padx=16, pady=(4, 4))
        ttk.Label(srow2, text="曲库", style="Card.TLabel").pack(side="left", padx=(0, 5))
        self.source_var = tk.StringVar(value="QQ 音乐" if cfg.get("source") == "qq" else "网易云音乐")
        self.source_box = ttk.Combobox(srow2, textvariable=self.source_var, values=["网易云音乐", "QQ 音乐"],
                                       state="readonly", width=11, font=(FONT, 10))
        self.source_box.pack(side="left", padx=(0, 8))
        self.source_box.bind("<<ComboboxSelected>>", self._on_source_change)
        self.query_var = tk.StringVar()
        self.query_entry = ttk.Entry(srow2, textvariable=self.query_var, font=(FONT, 12))
        self.query_entry.pack(side="left", fill="x", expand=True, ipady=4)
        self.query_entry.bind("<Return>", self.on_query)
        self.query_btn = ttk.Button(srow2, text="搜索 / 添加", style="Accent.TButton", command=self.on_query)
        self.query_btn.pack(side="left", padx=(8, 0))
        srow3 = tk.Frame(search, bg=CARD)
        srow3.pack(fill="x", padx=16, pady=(0, 10))
        ttk.Label(srow3, text="例：夜曲   |   歌曲/歌单/专辑/歌手链接或ID，如 https://music.163.com/album?id=18883   |   https://music.163.com/artist?id=6452",
                  style="Muted.TLabel").pack(anchor="w")

        # ===== 下载选项 =====
        opt = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        opt.pack(fill="x", pady=(0, 8))
        orow = tk.Frame(opt, bg=CARD)
        orow.pack(fill="x", padx=16, pady=(10, 4))
        ttk.Label(orow, text="音质", style="Card.TLabel").pack(side="left")
        self.quality_names = [name for _, name, _ in QUALITY_OPTIONS]
        saved_quality = cfg.get("quality")
        if saved_quality not in self.quality_names:
            saved_quality = "极高 320k MP3"
        self.quality_var = tk.StringVar(value=saved_quality)
        self.quality_box = ttk.Combobox(orow, textvariable=self.quality_var, values=self.quality_names,
                                        state="readonly", width=20, font=(FONT, 10))
        self.quality_box.pack(side="left", padx=(6, 18))
        self.quality_box.bind("<<ComboboxSelected>>", self._save_settings)
        ttk.Label(orow, text="保存到", style="Card.TLabel").pack(side="left")
        default_dir = os.path.join(os.path.expanduser("~"), "Music", "网易云下载")
        saved_outdir = cfg.get("outdir")
        if not isinstance(saved_outdir, str) or not saved_outdir.strip():
            saved_outdir = default_dir
        self.outdir_var = tk.StringVar(value=os.path.expanduser(saved_outdir.strip()))
        self.outdir_entry = ttk.Entry(orow, textvariable=self.outdir_var, font=(FONT, 10))
        self.outdir_entry.pack(side="left", fill="x", expand=True, padx=(6, 6), ipady=3)
        self.outdir_entry.bind("<FocusOut>", self._save_settings)
        self.outdir_entry.bind("<Return>", self._save_settings)
        ttk.Button(orow, text="浏览…", style="Small.TButton", command=self.choose_dir).pack(side="left", padx=(0, 6))
        ttk.Button(orow, text="打开目录", style="Small.TButton", command=self.open_outdir).pack(side="left")

        orow2 = tk.Frame(opt, bg=CARD)
        orow2.pack(fill="x", padx=16, pady=(2, 10))
        saved_meta = cfg.get("embed_meta", True)
        saved_lrc = cfg.get("save_lrc", True)
        self.meta_var = tk.BooleanVar(value=bool(saved_meta) if isinstance(saved_meta, bool) else True)
        self.lrc_var = tk.BooleanVar(value=bool(saved_lrc) if isinstance(saved_lrc, bool) else True)
        ttk.Checkbutton(orow2, text="写入歌曲标签（标题 / 歌手 / 专辑 / 封面 / 歌词）", variable=self.meta_var,
                        command=self._save_settings).pack(side="left")
        ttk.Checkbutton(orow2, text="同时保存 .lrc 歌词文件", variable=self.lrc_var,
                        command=self._save_settings).pack(side="left", padx=(18, 0))
        ttk.Label(orow2, text="实际音质由账号权限和歌曲本身决定", style="Muted.TLabel").pack(side="right")

        # ===== 操作栏 =====
        act = ttk.Frame(outer)
        act.pack(fill="x", pady=(0, 6))
        ttk.Button(act, text="⬇ 下载选中", style="Accent.TButton", command=self.download_selected).pack(side="left")
        ttk.Button(act, text="下载全部", style="Soft.TButton", command=self.download_all).pack(side="left", padx=(8, 0))
        self.reward_btn = ttk.Button(act, text="🎁 领免费听 30 分钟", style="Soft.TButton",
                                     command=self.grant_free_listen)
        self.reward_btn.pack(side="left", padx=(8, 0))
        if self.source_var.get() == "QQ 音乐":
            self.reward_btn.configure(state="disabled")
        self.queue_var = tk.StringVar(value="队列空闲")
        ttk.Label(act, textvariable=self.queue_var, style="Hint.TLabel").pack(side="right")

        # ===== 结果表格 =====
        table_wrap = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        table_wrap.pack(fill="both", expand=True)
        cols = ("idx", "title", "artist", "album", "dur", "tag", "status")
        self.tree = ttk.Treeview(table_wrap, columns=cols, show="headings", selectmode="extended")
        headers = {"idx": ("#", 44, "center"), "title": ("歌曲名", 260, "w"), "artist": ("歌手", 170, "w"),
                   "album": ("专辑", 190, "w"), "dur": ("时长", 66, "center"), "tag": ("权限", 78, "center"),
                   "status": ("状态", 250, "w")}
        for c in cols:
            text, width, anchor = headers[c]
            self.tree.heading(c, text=text)
            self.tree.column(c, width=width, anchor=anchor, stretch=(c in ("title", "artist", "album", "status")),
                             minwidth=40)
        self.tree.tag_configure("odd", background="#f8fafc")
        self.tree.tag_configure("even", background="#ffffff")
        vsb = ttk.Scrollbar(table_wrap, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)
        vsb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.download_selected())

        # ===== 进度 + 日志 =====
        bottom = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        bottom.pack(fill="x", pady=(8, 0))
        prow = tk.Frame(bottom, bg=CARD)
        prow.pack(fill="x", padx=14, pady=(8, 4))
        self.progressbar = ttk.Progressbar(prow, mode="determinate", maximum=100, length=260)
        self.progressbar.pack(side="left")
        self.progress_var = tk.StringVar(value="就绪")
        ttk.Label(prow, textvariable=self.progress_var, style="Card.TLabel").pack(side="left", padx=(10, 0))
        self.log_text = tk.Text(bottom, height=7, bg="#fbfcfe", fg="#374151", relief="flat",
                                font=(FONT, 9), wrap="word", state="disabled", padx=10, pady=6)
        self.log_text.pack(fill="x", padx=1, pady=(0, 1))
        self._log("欢迎使用。右上角「曲库」可切换网易云音乐 / QQ 音乐；网易云免费听时长按钮仅作用于网易云账号。")

    # ------------------------------------------------------------------ 小工具
    def _log(self, msg):
        line = "[%s] %s\n" % (time.strftime("%H:%M:%S"), msg)
        self.log_text.configure(state="normal")
        self.log_text.insert("end", line)
        self.log_text.see("end")
        # 限制日志长度
        if int(self.log_text.index("end-1c").split(".")[0]) > 400:
            self.log_text.delete("1.0", "80.0")
        self.log_text.configure(state="disabled")

    def _selected_quality(self):
        name = self.quality_var.get()
        for key, disp, _ in QUALITY_OPTIONS:
            if disp == name:
                return key
        return "exhigh"

    def _set_status(self, iid, text, state=None):
        if self.tree.exists(iid):
            self.tree.set(iid, "status", text)
        if state:
            self.row_state[iid] = state

    def _save_settings(self, event=None):
        """把界面上的下载设置写回本机配置（与登录 Cookie 存在同一个文件里，互不覆盖）。"""
        try:
            cfg = load_config()
            cfg["quality"] = self.quality_var.get()
            outdir = self.outdir_var.get().strip()
            if outdir:
                cfg["outdir"] = outdir
            cfg["embed_meta"] = bool(self.meta_var.get())
            cfg["save_lrc"] = bool(self.lrc_var.get())
            cfg["source"] = "qq" if self.source_var.get() == "QQ 音乐" else "netease"
            save_config(cfg)
        except Exception:
            pass

    def _on_source_change(self, event=None):
        self._save_settings()
        if self.source_var.get() == "QQ 音乐":
            if not self.reward_running:
                self.reward_btn.configure(state="disabled")
            self._log("已切换曲库：QQ 音乐。匿名可下可免费完整播放的歌曲（标准 128k MP3）；VIP/付费曲需 QQ 音乐会员权益。")
        else:
            if not self.reward_running:
                self.reward_btn.configure(state="normal")
            self._log("已切换曲库：网易云音乐。")

    def choose_dir(self):
        d = filedialog.askdirectory(initialdir=self.outdir_var.get() or os.path.expanduser("~"))
        if d:
            self.outdir_var.set(os.path.normpath(d))
            self._save_settings()

    def open_outdir(self):
        d = self.outdir_var.get().strip() or os.path.join(os.path.expanduser("~"), "Music", "网易云下载")
        try:
            os.makedirs(d, exist_ok=True)
            os.startfile(d)
        except Exception as e:
            messagebox.showerror("打开失败", str(e))

    # ------------------------------------------------------------------ 免费听时长
    def grant_free_listen(self):
        """点一次 = 通过助手完成一次激励广告的停留/领奖，给当前账号增加免费听 VIP 的时长。"""
        if self.reward_running:
            return
        if not self.cookie or "MUSIC_U=" not in self.cookie:
            messagebox.showinfo("免费听时长", "请先扫码登录网易云账号，再领取。")
            return
        self.reward_running = True
        self.reward_btn.configure(state="disabled")
        self._log("正在领取免费听时长（激励广告需要停留约 6 秒）…")

        def work():
            try:
                gained, remain, lines = claim_free_listen(self.cookie, times=1)
                for line in lines:
                    self.events.put(("log", None, "  [免费听] " + line))
                self.events.put(("reward_done", True, gained, remain))
            except Exception as e:
                self.events.put(("reward_done", False, str(e), None))

        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ 账号
    def _refresh_account_async(self):
        if not self.client.is_logged_in_hint():
            self.account_var.set("账号：匿名模式")
            return
        self.account_var.set("账号：验证中…")

        def work():
            try:
                nick = self.client.get_account()
            except Exception:
                nick = None
            self.events.put(("account", nick))
        threading.Thread(target=work, daemon=True).start()

    def _on_account(self, nick):
        if self.client.is_logged_in_hint():
            self.account_var.set("账号：已登录 · %s" % (nick or "网易云用户"))
            self._log("已登录：%s" % (nick or "网易云用户"))
        else:
            self.account_var.set("账号：匿名模式")

    def logout(self):
        if not self.cookie:
            return
        if not messagebox.askyesno("退出登录", "要清除本机保存的网易云登录 Cookie 吗？"):
            return
        self.cookie = ""
        self.client.set_cookie("")
        cfg = load_config()
        cfg.pop("cookie", None)
        save_config(cfg)
        self.account_var.set("账号：匿名模式")
        self._log("已退出登录，回到匿名模式。")

    def open_cookie_dialog(self):
        dlg = tk.Toplevel(self.root)
        dlg.title("导入 Cookie")
        dlg.geometry("680x360")
        dlg.configure(bg=CARD)
        dlg.transient(self.root)
        dlg.grab_set()
        wrap = tk.Frame(dlg, bg=CARD)
        wrap.pack(fill="both", expand=True, padx=16, pady=14)
        tip = ("在浏览器登录 music.163.com → 按 F12 打开开发者工具 → Network（网络）→ 刷新页面 → "
               "点任意一条 music.163.com 的请求 → 在 Request Headers 中找到 Cookie，复制整行内容粘贴到下面。\n"
               "Cookie 中需要包含 MUSIC_U=…（HttpOnly，网站脚本读不到，请从请求头复制）。")
        tk.Label(wrap, text=tip, bg=CARD, fg=MUTED, font=(FONT, 9), justify="left", wraplength=630).pack(anchor="w")
        txt = tk.Text(wrap, height=8, font=("Consolas", 10), wrap="word", relief="solid", bd=1)
        txt.pack(fill="both", expand=True, pady=(8, 8))
        if self.cookie:
            txt.insert("1.0", self.cookie)
        btns = tk.Frame(wrap, bg=CARD)
        btns.pack(fill="x")

        def ok():
            c = txt.get("1.0", "end").strip()
            if not c or "MUSIC_U=" not in c:
                if not messagebox.askyesno("确认", "粘贴的内容里没有找到 MUSIC_U=，仍然保存吗？", parent=dlg):
                    return
            self.cookie = re.sub(r"[\r\n]+", " ", c).strip().rstrip(";").strip()
            self.client.set_cookie(self.cookie)
            cfg = load_config()
            cfg["cookie"] = self.cookie
            save_config(cfg)
            self._log("已导入 Cookie。")
            self._refresh_account_async()
            dlg.destroy()
        ttk.Button(btns, text="保存", style="Accent.TButton", command=ok).pack(side="right")
        ttk.Button(btns, text="取消", command=dlg.destroy).pack(side="right", padx=(0, 8))
        ttk.Button(btns, text="清除", command=lambda: txt.delete("1.0", "end")).pack(side="left")

    def open_qr_login(self):
        if self.qr_win is not None and self.qr_win.winfo_exists():
            self.qr_win.lift()
            return
        win = tk.Toplevel(self.root)
        win.title("扫码登录网易云音乐")
        win.geometry("380x500")
        win.configure(bg=CARD)
        win.resizable(False, False)
        win.transient(self.root)
        self.qr_win = win
        self.qr_unikey = None
        self.qr_polling = False
        tk.Label(win, text="网易云音乐 App 扫码登录", bg=CARD, fg=INK, font=(FONT, 14, "bold")).pack(pady=(18, 4))
        tk.Label(win, text="打开手机网易云音乐 → 右上角「扫一扫」", bg=CARD, fg=MUTED, font=(FONT, 9)).pack()
        self.qr_img_label = tk.Label(win, bg="white", width=270, height=270)
        self.qr_img_label.pack(pady=12)
        self.qr_status_var = tk.StringVar(value="正在获取二维码…")
        tk.Label(win, textvariable=self.qr_status_var, bg=CARD, fg=INK, font=(FONT, 10), wraplength=330).pack()
        tk.Button(win, text="刷新二维码", command=self._start_qr, bg="#eef1f7", fg=INK, relief="flat",
                  font=(FONT, 9), padx=12, pady=4, cursor="hand2").pack(pady=12)
        win.protocol("WM_DELETE_WINDOW", self._close_qr)
        self._start_qr()

    def _close_qr(self):
        self.qr_unikey = None
        try:
            if self.qr_win is not None and self.qr_win.winfo_exists():
                self.qr_win.destroy()
        except Exception:
            pass

    def _qr_alive(self):
        try:
            return self.qr_win is not None and self.qr_win.winfo_exists()
        except Exception:
            return False

    def _start_qr(self):
        if not self._qr_alive():
            return
        self.qr_polling = False
        self.qr_unikey = None
        self.qr_status_var.set("正在获取二维码…")

        def work():
            try:
                unikey, img = self.client.create_qr()
                self.events.put(("qr_image", unikey, img))
            except Exception as e:
                self.events.put(("qr_error", str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _qr_poll(self, key):
        if not self._qr_alive() or self.qr_unikey != key or self.qr_polling:
            return
        self.qr_polling = True

        def work():
            try:
                res = self.client.poll_qr(key)
            except Exception as e:
                res = {"code": "err", "message": str(e)}
            self.events.put(("qr_status", key, res))
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ 查询
    def on_query(self, event=None):
        text = self.query_var.get().strip()
        if not text or self.searching:
            return
        # 粘贴链接时自动切到对应曲库，避免默认在网易云里搜一段 QQ 链接
        if "music.163.com" in text and self.source_var.get() != "网易云音乐":
            self.source_var.set("网易云音乐")
            self._on_source_change()
        elif ("y.qq.com" in text or "i.y.qq.com" in text) and self.source_var.get() != "QQ 音乐":
            if parse_qq_input(text)[0] == "song":
                self.source_var.set("QQ 音乐")
                self._on_source_change()
        if self.source_var.get() == "QQ 音乐":
            kind, val = parse_qq_input(text)
            if kind == "song":
                self._async_qq_single(val)
            else:
                self._async_qq_search(text)
            return
        kind, val = parse_music_input(text)
        if kind == "song":
            self._async_single(val)
        elif kind == "playlist":
            self._async_playlist(val)
        elif kind == "album":
            self._async_album(val)
        elif kind == "artist":
            self._async_artist(val)
        else:
            self._async_search(text)

    def _async_search(self, text):
        self.searching = True
        self.query_btn.configure(state="disabled")
        self._log("搜索：%s" % text)

        def work():
            try:
                songs = self.client.search(text, limit=30)
                self.events.put(("search_ok", text, songs))
            except Exception as e:
                self.events.put(("search_err", text, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _async_qq_search(self, text):
        self.searching = True
        self.query_btn.configure(state="disabled")
        self._log("搜索 QQ 音乐：%s" % text)

        def work():
            try:
                songs = self.qq.search(text, limit=30)
                self.events.put(("search_ok", text, songs))
            except Exception as e:
                self.events.put(("search_err", text, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _async_qq_single(self, mid):
        self.searching = True
        self.query_btn.configure(state="disabled")
        self._log("读取 QQ 音乐歌曲详情：songmid %s" % mid)

        def work():
            try:
                song = self.qq.get_song_detail(mid)
                self.events.put(("single_ok", song))
            except Exception as e:
                self.events.put(("single_err", mid, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _async_single(self, song_id):
        self.searching = True
        self.query_btn.configure(state="disabled")
        self._log("读取歌曲详情：ID %s" % song_id)

        def work():
            try:
                song = self.client.get_song_detail(song_id)
                self.events.put(("single_ok", song))
            except Exception as e:
                self.events.put(("single_err", song_id, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _async_playlist(self, pid):
        self.searching = True
        self.query_btn.configure(state="disabled")
        self._log("读取歌单：ID %s …" % pid)

        def work():
            try:
                pl = self.client.get_playlist(pid)
                self.events.put(("playlist_ok", pl))
            except Exception as e:
                self.events.put(("playlist_err", pid, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _async_album(self, aid):
        self.searching = True
        self.query_btn.configure(state="disabled")
        self._log("读取专辑：ID %s …" % aid)

        def work():
            try:
                data = self.client.get_album(aid)
                self.events.put(("album_ok", data))
            except Exception as e:
                self.events.put(("album_err", aid, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _async_artist(self, aid):
        self.searching = True
        self.query_btn.configure(state="disabled")
        self._log("读取歌手热门歌曲：ID %s …" % aid)

        def work():
            try:
                data = self.client.get_artist_hot(aid, limit=50)
                self.events.put(("artist_ok", data))
            except Exception as e:
                self.events.put(("artist_err", aid, str(e)))
        threading.Thread(target=work, daemon=True).start()

    def _clear_rows(self):
        for iid in list(self.songs):
            if self.tree.exists(iid):
                self.tree.delete(iid)
        self.songs.clear()
        self.order.clear()
        self.row_state.clear()

    def _add_row(self, song, status="待下载"):
        # 当前列表内按歌曲 ID 去重
        for iid, s in self.songs.items():
            if s.get("id") == song.get("id"):
                return iid
        idx = len(self.order) + 1
        fee = song.get("fee", 0)
        if song.get("source") == "qq":
            fee_text = "会员/付费" if fee else "免费"
        else:
            fee_text = FEE_DESC.get(fee, "免费" if fee == 0 else "其他")
        iid = self.tree.insert("", "end", values=(
            idx, song.get("name", ""), song.get("artist", ""), song.get("album", ""),
            format_duration(song.get("duration", 0)), fee_text, status),
            tags=("odd" if idx % 2 else "even",))
        self.songs[iid] = song
        self.order.append(iid)
        self.row_state[iid] = "idle"
        return iid

    # ------------------------------------------------------------------ 事件处理
    def _drain_events(self):
        if self._closing:
            return
        try:
            for _ in range(200):
                try:
                    ev = self.events.get_nowait()
                except queue.Empty:
                    break
                typ = ev[0]
                if typ == "search_ok":
                    _, kw, songs = ev
                    self.searching = False
                    self.query_btn.configure(state="normal")
                    self._clear_rows()
                    for s in songs:
                        self._add_row(s)
                    self._log("搜索「%s」：找到 %d 首" % (kw, len(songs)))
                    if not songs:
                        messagebox.showinfo("搜索", "没有找到相关歌曲，换个关键词试试。")
                elif typ == "search_err":
                    self.searching = False
                    self.query_btn.configure(state="normal")
                    self._log("搜索失败：%s" % ev[2])
                    messagebox.showerror("搜索失败", ev[2])
                elif typ == "single_ok":
                    self.searching = False
                    self.query_btn.configure(state="normal")
                    iid = self._add_row(ev[1], "已添加")
                    self.tree.selection_set(iid)
                    self.tree.see(iid)
                    self._log("已添加：%s - %s" % (ev[1]["artist"], ev[1]["name"]))
                elif typ == "single_err":
                    self.searching = False
                    self.query_btn.configure(state="normal")
                    self._log("读取歌曲失败：%s" % ev[2])
                    messagebox.showerror("读取失败", ev[2])
                elif typ == "playlist_ok":
                    self.searching = False
                    self.query_btn.configure(state="normal")
                    pl = ev[1]
                    self._clear_rows()
                    for s in pl["songs"]:
                        self._add_row(s, "已添加")
                    self._log("歌单「%s」：共 %d 首（本次载入 %d 首）" % (pl["name"], pl.get("track_count", 0), len(pl["songs"])))
                    if not pl["songs"] or pl.get("track_count", 0) > len(pl["songs"]):
                        self._log("  提示：歌单未完整载入或部分歌曲受版权限制不可见")
                elif typ == "playlist_err":
                    self.searching = False
                    self.query_btn.configure(state="normal")
                    self._log("读取歌单失败：%s" % ev[2])
                    messagebox.showerror("读取歌单失败", ev[2])
                elif typ == "album_ok":
                    self.searching = False
                    self.query_btn.configure(state="normal")
                    al = ev[1]
                    self._clear_rows()
                    for s in al["songs"]:
                        self._add_row(s, "已添加")
                    self._log("专辑「%s」：共 %d 首（本次载入 %d 首）" % (al["name"], al.get("track_count", 0), len(al["songs"])))
                elif typ == "album_err":
                    self.searching = False
                    self.query_btn.configure(state="normal")
                    self._log("读取专辑失败：%s" % ev[2])
                    messagebox.showerror("读取专辑失败", ev[2])
                elif typ == "artist_ok":
                    self.searching = False
                    self.query_btn.configure(state="normal")
                    ar = ev[1]
                    self._clear_rows()
                    for s in ar["songs"]:
                        self._add_row(s, "已添加")
                    self._log("歌手「%s」热门歌曲：载入 %d 首（接口最多返回 50 首）" % (ar["name"], len(ar["songs"])))
                elif typ == "artist_err":
                    self.searching = False
                    self.query_btn.configure(state="normal")
                    self._log("读取歌手失败：%s" % ev[2])
                    messagebox.showerror("读取歌手失败", ev[2])
                elif typ == "account":
                    self._on_account(ev[1])
                elif typ == "reward_done":
                    _, ok, a, b = ev
                    self.reward_running = False
                    try:
                        if self.source_var.get() == "网易云音乐":
                            self.reward_btn.configure(state="normal")
                    except Exception:
                        pass
                    if ok:
                        tail = ("，当前剩余 %g 分钟" % b) if b is not None else ""
                        self._log("免费听时长领取成功：+%d 分钟%s。有效期内可下载 VIP 歌曲的完整标准音质 MP3（128kbps）。" % (a, tail))
                        self.progress_var.set("免费听时长：+%d 分钟%s" % (a, tail))
                    else:
                        self._log("领取免费听时长失败：%s" % a)
                        messagebox.showwarning("免费听时长", "本次没有领到：\n%s\n\n如果提示今日已达上限，明天再来；否则检查登录态或稍后重试。" % a)
                elif typ == "qr_image":
                    _, key, img = ev
                    if not self._qr_alive():
                        continue
                    self.qr_unikey = key
                    try:
                        img = img.convert("RGB").resize((260, 260), Image.Resampling.NEAREST)
                        self.qr_photo = ImageTk.PhotoImage(img)
                        self.qr_img_label.configure(image=self.qr_photo, width=260, height=260)
                    except Exception:
                        pass
                    self.qr_status_var.set("请用网易云音乐 App 扫描二维码")
                    self.root.after(1400, lambda k=key: self._qr_poll(k))
                elif typ == "qr_error":
                    if self._qr_alive():
                        self.qr_status_var.set("获取二维码失败：%s" % ev[1])
                elif typ == "qr_status":
                    _, key, res = ev
                    if key != self.qr_unikey:
                        continue
                    self.qr_polling = False
                    if not self._qr_alive():
                        continue
                    code = res.get("code")
                    if code == 800:
                        self.qr_status_var.set("二维码已过期，请点「刷新二维码」")
                    elif code == 801:
                        self.qr_status_var.set("等待手机扫码…")
                        self.root.after(1200, lambda k=key: self._qr_poll(k))
                    elif code == 802:
                        self.qr_status_var.set("已扫码，请在手机上点确认登录")
                        self.root.after(1200, lambda k=key: self._qr_poll(k))
                    elif code == 803:
                        self.qr_status_var.set("登录成功！")
                        self.cookie = res.get("cookie", "")
                        self.client.set_cookie(self.cookie)
                        cfg = load_config()
                        cfg["cookie"] = self.cookie
                        save_config(cfg)
                        self._log("扫码登录成功，Cookie 已保存在本机。")
                        self._refresh_account_async()
                        self.root.after(700, self._close_qr)
                    else:
                        self.qr_status_var.set("登录失败：%s" % (res.get("message") or code))
                elif typ == "row":
                    _, iid, text, *rest = ev
                    self._set_status(iid, text, rest[0] if rest else None)
                elif typ == "progress":
                    _, iid, done, total = ev
                    if not self.tree.exists(iid):
                        continue
                    title = self.songs.get(iid, {}).get("name", "")
                    if total and total > 0:
                        pct = min(100.0, done * 100.0 / total)
                        self._set_status(iid, "下载中 %d%%（%s / %s）" % (pct, _fmt_size(done), _fmt_size(total)), "working")
                        if iid == self.current_iid:
                            self.progressbar["value"] = pct
                            self.progress_var.set("正在下载：%s   %s / %s" % (title, _fmt_size(done), _fmt_size(total)))
                    else:
                        self._set_status(iid, "下载中 %s" % _fmt_size(done), "working")
                        if iid == self.current_iid:
                            self.progress_var.set("正在下载：%s   %s" % (title, _fmt_size(done)))
                elif typ == "start":
                    _, iid, title = ev
                    self.current_iid = iid
                    self.progressbar["value"] = 0
                    self.progress_var.set("正在处理：%s" % title)
                elif typ == "log":
                    self._log(ev[2])
                elif typ == "done":
                    _, iid, res = ev
                    if res:
                        self.progressbar["value"] = 100
                        self.progress_var.set("完成：%s   已保存到 %s" % (res["title"], os.path.dirname(res["path"])))
                    else:
                        self.progressbar["value"] = 0
                        self.progress_var.set("下载失败，详情见下方日志")
                elif typ == "queue":
                    n = self.tasks.qsize()
                    self.queue_var.set("队列剩余 %d 首" % n if n else "队列空闲")
        except Exception:
            self._log("界面事件异常：" + traceback.format_exc().splitlines()[-1])
        if not self._closing:
            self.root.after(80, self._drain_events)

    # ------------------------------------------------------------------ 下载队列
    def download_selected(self):
        iids = list(self.tree.selection())
        if not iids:
            messagebox.showinfo("下载", "请先在列表里选中歌曲（按住 Ctrl / Shift 可多选，或双击歌曲）。")
            return
        self._enqueue(iids)

    def download_all(self):
        if not self.order:
            messagebox.showinfo("下载", "列表是空的，先搜索或添加歌曲吧。")
            return
        self._enqueue(list(self.order))

    def _enqueue(self, iids):
        self._save_settings()
        outdir = self.outdir_var.get().strip() or os.path.join(os.path.expanduser("~"), "Music", "网易云下载")
        try:
            os.makedirs(outdir, exist_ok=True)
        except Exception as e:
            messagebox.showerror("保存目录不可用", str(e))
            return
        level = self._selected_quality()
        embed = bool(self.meta_var.get())
        save_lrc = bool(self.lrc_var.get())
        added = 0
        for iid in iids:
            if iid not in self.songs or self.row_state.get(iid) in ("queued", "working"):
                continue
            self.row_state[iid] = "queued"
            self.tree.set(iid, "status", "排队中…")
            self.tasks.put({"iid": iid, "song": dict(self.songs[iid]), "level": level,
                            "outdir": outdir, "embed": embed, "save_lrc": save_lrc})
            added += 1
        if added:
            self.queue_var.set("已加入 %d 首，队列共 %d 首" % (added, self.tasks.qsize()))
            self._log("已加入下载队列：%d 首 · 音质 %s · 目录 %s" % (added, LEVEL_DESC.get(level, level), outdir))

    def _worker_loop(self):
        while True:
            task = self.tasks.get()
            if task is None:
                self.tasks.task_done()
                break
            iid = task["iid"]
            song = task["song"]
            self.events.put(("start", iid, "%s - %s" % (song.get("artist", ""), song.get("name", ""))))
            self._set_worker_status = None

            def progress(done, total, _iid=iid):
                self.events.put(("progress", _iid, done, total))

            def log(msg, _iid=iid):
                self.events.put(("log", _iid, msg))

            try:
                self.events.put(("row", iid, "解析下载地址…", "working"))
                if song.get("source") == "qq":
                    res = download_qq_song(self.qq, song, task["level"], task["outdir"],
                                           embed=task["embed"], save_lrc=task["save_lrc"],
                                           progress=progress, log=log, cancel_event=self.cancel_event)
                else:
                    res = download_song(self.client, song, task["level"], task["outdir"],
                                        embed=task["embed"], save_lrc=task["save_lrc"],
                                        progress=progress, log=log, cancel_event=self.cancel_event)
                summary = "完成 · %s · %s %s" % (LEVEL_DESC.get(res["level"], res["level"]),
                                                res["format"].upper(), _fmt_size(res["size"]))
                # 如果实际音质低于请求音质，在日志里说明
                from netease_api import LEVEL_WEIGHT
                if LEVEL_WEIGHT.get(res["level"], 0) < LEVEL_WEIGHT.get(task["level"], 0):
                    log("  注意：请求的是「%s」，实际只拿到「%s」（账号权限或歌曲音源限制）" %
                        (LEVEL_DESC.get(task["level"], task["level"]), LEVEL_DESC.get(res["level"], res["level"])))
                self.events.put(("row", iid, summary, "ok"))
                self.events.put(("done", iid, res))
            except Exception as e:
                msg = str(e) or e.__class__.__name__
                self.events.put(("row", iid, "失败：" + msg[:48], "fail"))
                self.events.put(("log", iid, "失败：%s - %s → %s" % (song.get("artist", ""), song.get("name", ""), msg)))
                self.events.put(("done", iid, None))
            finally:
                self.tasks.task_done()
                self.events.put(("queue",))

    # ------------------------------------------------------------------ 退出
    def _on_close(self):
        self._save_settings()
        if self.tasks.qsize() > 0:
            if not messagebox.askyesno("退出", "还有下载任务在进行，确定退出吗？"):
                return
        self._closing = True
        self.cancel_event.set()
        self.tasks.put(None)
        try:
            self.root.destroy()
        except Exception:
            pass


def main():
    # 高 DPI 清晰一点
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    try:
        root.call("tk", "scaling", 1.15)
    except Exception:
        pass
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
