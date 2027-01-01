# -*- coding: utf-8 -*-
"""
拾云音乐下载器 · 独立桌面版（网易云音乐 + QQ 音乐）
运行：python app.py         或双击「启动拾云下载器.cmd」
"""
import io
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
from qq_music import (QQMusicClient, QQMusicError, parse_qq_input, download_qq_song,
                      create_qq_login_qr, check_qq_login_qr)

APP_NAME = "拾云音乐下载器"
APP_TITLE = APP_NAME + " · 独立桌面版"
BG = "#ECF2F9"
CARD = "#FFFFFF"
INK = "#17243B"
MUTED = "#66768D"
LINE = "#D8E2EF"
SOFT = "#F4F8FC"
BRAND = "#2F5BEA"
BRAND_SOFT = "#E9F0FF"
RED = "#2F5BEA"       # 旧代码里的强调色变量保留为品牌蓝（弹窗等继续引用）
FONT = "Microsoft YaHei UI"

# 双曲库各自的强调色：网易云红 / QQ 绿，切换来源时整窗重点控件跟随变化
SOURCE_THEME = {
    "netease": {"label": "网易云音乐", "accent": "#E5484D", "hover": "#C9343A",
                "pale": "#FFF0F0", "selected": "#FFDCDC", "chip": "#B4232A"},
    "qq": {"label": "QQ 音乐", "accent": "#0D9F6E", "hover": "#0A825A",
           "pale": "#E6FAF1", "selected": "#C8F2DF", "chip": "#086C4C"},
}


class App:
    def __init__(self, root):
        self.root = root
        self.root.title(APP_TITLE)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        w, h = min(1200, sw - 40), min(800, sh - 76)
        root.geometry("%dx%d+%d+%d" % (w, h, max(0, (sw - w) // 2), max(0, (sh - h) // 2 - 24)))
        root.minsize(min(1020, w), min(700, h))
        self.root.configure(bg=BG)

        cfg = load_config()
        self.cookie = cfg.get("cookie", "") or ""
        self.client = NeteaseClient(self.cookie)
        self.qq = QQMusicClient(os.environ.get("QQMUSIC_COOKIE", "") or cfg.get("qq_cookie", "") or "",
                                credential=cfg.get("qq_credential"))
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
        self.qq_qr_win = None
        self.qq_qr_photo = None
        self.qq_qr_obj = None
        self.qq_qr_polling = False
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
        self._style = st
        st.configure(".", font=(FONT, 10), background=BG, foreground=INK)
        st.configure("TFrame", background=BG)
        st.configure("Card.TFrame", background=CARD, relief="flat")
        st.configure("TLabel", background=BG, foreground=INK, font=(FONT, 10))
        st.configure("Card.TLabel", background=CARD, foreground=INK, font=(FONT, 10))
        st.configure("Muted.TLabel", background=CARD, foreground=MUTED, font=(FONT, 9))
        st.configure("Hint.TLabel", background=BG, foreground=MUTED, font=(FONT, 9))
        st.configure("Treeview", background="#ffffff", fieldbackground="#ffffff", foreground=INK,
                     rowheight=36, font=(FONT, 10), borderwidth=0, relief="flat")
        st.configure("Treeview.Heading", font=(FONT, 9, "bold"), background="#EEF4FB",
                     foreground="#4A5D77", relief="flat", padding=(8, 9))
        st.map("Treeview.Heading", background=[("active", "#E3EDF9")])
        st.map("Treeview", background=[("selected", "#FFDCDC")], foreground=[("selected", INK)])
        st.configure("TCombobox", padding=6, fieldbackground=SOFT, background="#E4EDF8",
                     foreground=INK, bordercolor=LINE, lightcolor=LINE, darkcolor=LINE,
                     arrowcolor="#526B8A", selectbackground=SOFT, selectforeground=INK)
        st.map("TCombobox", fieldbackground=[("readonly", SOFT), ("disabled", "#EEF2F7")],
               foreground=[("readonly", INK)], selectbackground=[("readonly", SOFT)],
               selectforeground=[("readonly", INK)], bordercolor=[("focus", BRAND)])
        st.configure("Card.TCheckbutton", background=CARD, foreground="#34465E", font=(FONT, 9),
                     focuscolor=CARD)
        st.map("Card.TCheckbutton", background=[("active", CARD)], foreground=[("active", INK)])
        st.configure("Accent.TButton", font=(FONT, 9, "bold"), padding=(14, 6), background=BRAND,
                     foreground="#FFFFFF", borderwidth=0, focusthickness=0)
        st.map("Accent.TButton", background=[("active", "#2449C4")])
        st.configure("Accent.Horizontal.TProgressbar", troughcolor="#E7EEF7", background=BRAND,
                     thickness=10, borderwidth=0, lightcolor=BRAND, darkcolor=BRAND)
        st.configure("Vertical.TScrollbar", background="#D7E2EF", troughcolor=CARD, borderwidth=0,
                     arrowsize=13, relief="flat")
        self.root.option_add("*TCombobox*Listbox.font", (FONT, 10))
        self.root.option_add("*TCombobox*Listbox.background", CARD)
        self.root.option_add("*TCombobox*Listbox.foreground", INK)
        self.root.option_add("*TCombobox*Listbox.selectBackground", BRAND_SOFT)
        self.root.option_add("*TCombobox*Listbox.selectForeground", INK)

    # ------------------------------------------------------------------ 界面
    def _build_ui(self):
        root = self.root
        cfg = self._saved_settings
        outer = tk.Frame(root, bg=BG)
        outer.pack(fill="both", expand=True, padx=16, pady=12)
        self._theme_key = "qq" if cfg.get("source") == "qq" else "netease"

        # ===== 顶部品牌 / 网易云账号 =====
        head = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        head.pack(fill="x")
        brand = tk.Frame(head, bg=CARD)
        brand.pack(side="left", padx=18, pady=13)
        logo = tk.Canvas(brand, width=48, height=48, bg=CARD, highlightthickness=0)
        logo.pack(side="left", padx=(0, 12))
        logo.create_oval(2, 2, 46, 46, fill=BRAND, outline="")
        logo.create_oval(10, 10, 38, 38, fill="#5F84F5", outline="")
        logo.create_oval(18, 18, 30, 30, fill="#FFFFFF", outline="")
        logo.create_oval(22, 22, 26, 26, fill=BRAND, outline="")
        brand_text = tk.Frame(brand, bg=CARD)
        brand_text.pack(side="left")
        title_row = tk.Frame(brand_text, bg=CARD)
        title_row.pack(anchor="w")
        tk.Label(title_row, text="拾云", bg=CARD, fg=BRAND, font=(FONT, 21, "bold")).pack(side="left")
        tk.Label(title_row, text="音乐下载器", bg=CARD, fg=INK, font=(FONT, 21, "bold")).pack(side="left")
        tk.Label(brand_text, text="SHIYUN MUSIC   ·   网易云 / QQ 音乐双源桌面下载",
                 bg=CARD, fg=MUTED, font=(FONT, 9)).pack(anchor="w", pady=(1, 0))

        hright = tk.Frame(head, bg=CARD)
        hright.pack(side="right", padx=16, pady=9)
        # 网易云账号（第一行）
        nerow = tk.Frame(hright, bg=CARD)
        nerow.pack(anchor="e")
        self.account_var = tk.StringVar(value="网易云账号：检测中…")
        account_chip = tk.Frame(nerow, bg="#FFECEE")
        account_chip.pack(side="left", padx=(0, 8))
        self.account_lbl = tk.Label(account_chip, textvariable=self.account_var, bg="#FFECEE",
                                    fg="#A92A33", font=(FONT, 9), padx=10, pady=4)
        self.account_lbl.pack()
        tk.Button(nerow, text="网易云扫码", command=self.open_qr_login, bg="#1D2E50", fg="#FFFFFF",
                  activebackground="#2D4678", activeforeground="#FFFFFF", font=(FONT, 9, "bold"),
                  relief="flat", bd=0, highlightthickness=0, padx=10, pady=4, cursor="hand2").pack(side="left", padx=(0, 5))
        tk.Button(nerow, text="导入 Cookie", command=self.open_cookie_dialog, bg="#EAF1FA", fg="#314867",
                  activebackground="#DCE8F7", activeforeground=INK, font=(FONT, 9), relief="flat", bd=0,
                  highlightthickness=0, padx=9, pady=4, cursor="hand2").pack(side="left", padx=(0, 5))
        self.logout_btn = tk.Button(nerow, text="退出网易云", command=self.logout, bg="#F3F6FA", fg="#586B85",
                                    activebackground="#E6EDF6", activeforeground=INK, font=(FONT, 9), relief="flat", bd=0,
                                    highlightthickness=0, padx=9, pady=4, cursor="hand2")
        self.logout_btn.pack(side="left")
        # QQ 音乐账号（独立第二行，和网易云登录态互不覆盖）
        qqrow = tk.Frame(hright, bg=CARD)
        qqrow.pack(anchor="e", pady=(6, 0))
        self.qq_account_var = tk.StringVar(value="QQ 音乐 · 未登录（匿名 128k）")
        self.qq_account_lbl = tk.Label(qqrow, textvariable=self.qq_account_var, bg="#E6FAF1", fg="#086C4C",
                                       font=(FONT, 9), padx=10, pady=4)
        self.qq_account_lbl.pack(side="left", padx=(0, 8))
        self.qq_login_btn = tk.Button(qqrow, text="QQ 扫码登录", command=self.open_qq_qr_login, bg="#0D9F6E",
                                      fg="#FFFFFF", activebackground="#0A825A", activeforeground="#FFFFFF",
                                      font=(FONT, 9, "bold"), relief="flat", bd=0, highlightthickness=0,
                                      padx=10, pady=4, cursor="hand2")
        self.qq_login_btn.pack(side="left", padx=(0, 5))
        self.qq_logout_btn = tk.Button(qqrow, text="退出 QQ", command=self.logout_qq, bg="#F3F6FA", fg="#586B85",
                                       activebackground="#E6EDF6", activeforeground=INK, font=(FONT, 9), relief="flat",
                                       bd=0, highlightthickness=0, padx=9, pady=4, cursor="hand2")
        self.qq_logout_btn.pack(side="left")

        # ===== 搜索区：来源色块切换 + 大输入框 =====
        search = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        search.pack(fill="x", pady=(10, 8))
        srow = tk.Frame(search, bg=CARD)
        srow.pack(fill="x", padx=18, pady=(12, 7))
        tk.Label(srow, text="搜索与添加", bg=CARD, fg=INK, font=(FONT, 11, "bold")).pack(side="left")
        self.source_state_var = tk.StringVar()
        self.source_state_lbl = tk.Label(srow, textvariable=self.source_state_var, font=(FONT, 9, "bold"),
                                         padx=10, pady=3)
        self.source_state_lbl.pack(side="right")
        srow2 = tk.Frame(search, bg=CARD)
        srow2.pack(fill="x", padx=18, pady=(0, 7))
        self.source_var = tk.StringVar(value="QQ 音乐" if cfg.get("source") == "qq" else "网易云音乐")
        self.source_buttons = {}
        for value in ("网易云音乐", "QQ 音乐"):
            b = tk.Button(srow2, text=value, command=lambda v=value: self._select_source(v),
                          font=(FONT, 10, "bold"), relief="flat", bd=0, highlightthickness=0,
                          padx=15, pady=8, cursor="hand2")
            b.pack(side="left", padx=(0, 6))
            self.source_buttons[value] = b
        self.query_var = tk.StringVar()
        self.query_entry = tk.Entry(srow2, textvariable=self.query_var, font=(FONT, 12), bg=SOFT, fg=INK,
                                    insertbackground=INK, relief="flat", bd=0, highlightthickness=1,
                                    highlightbackground="#D5E0ED", highlightcolor=BRAND)
        self.query_entry.pack(side="left", fill="x", expand=True, ipady=8, padx=(8, 8))
        self.query_entry.bind("<Return>", self.on_query)
        self.query_btn = tk.Button(srow2, text="搜索 / 添加", command=self.on_query, bg=BRAND, fg="#FFFFFF",
                                   activebackground="#2449C4", activeforeground="#FFFFFF", disabledforeground="#B9C6D8",
                                   font=(FONT, 10, "bold"), relief="flat", bd=0, highlightthickness=0,
                                   padx=20, pady=8, cursor="hand2")
        self.query_btn.pack(side="left")
        self.search_hint_var = tk.StringVar()
        tk.Label(search, textvariable=self.search_hint_var, bg=CARD, fg=MUTED, font=(FONT, 9),
                 anchor="w", justify="left").pack(fill="x", padx=18, pady=(0, 11))

        # ===== 下载选项 =====
        opt = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        opt.pack(fill="x", pady=(0, 8))
        orow = tk.Frame(opt, bg=CARD)
        orow.pack(fill="x", padx=18, pady=(11, 5))
        tk.Label(orow, text="下载设置", bg=CARD, fg=INK, font=(FONT, 11, "bold")).pack(side="left", padx=(0, 16))
        tk.Label(orow, text="音质", bg=CARD, fg="#50627B", font=(FONT, 9)).pack(side="left")
        self.quality_names = [name for _, name, _ in QUALITY_OPTIONS]
        self._qq_quality_options = [("standard", "标准 128k MP3"), ("exhigh", "320k MP3（需 QQ 会员）"),
                                    ("lossless", "无损 FLAC（需 QQ 会员）")]
        self._netease_quality_options = [(key, name) for key, name, _ in QUALITY_OPTIONS]
        self._current_quality_options = (self._qq_quality_options if self.source_var.get() == "QQ 音乐"
                                         else self._netease_quality_options)
        if self.source_var.get() == "QQ 音乐":
            want_q = cfg.get("qq_quality") or "standard"
            saved_quality = next((label for key, label in self._current_quality_options if key == want_q),
                                 self._current_quality_options[0][1])
        else:
            saved_quality = cfg.get("quality")
            if saved_quality not in self.quality_names:
                saved_quality = "极高 320k MP3"
        self.quality_var = tk.StringVar(value=saved_quality)
        self.quality_box = ttk.Combobox(orow, textvariable=self.quality_var,
                                        values=[label for _, label in self._current_quality_options],
                                        state="readonly", width=24, font=(FONT, 10))
        self.quality_box.pack(side="left", padx=(7, 18))
        self.quality_box.bind("<<ComboboxSelected>>", self._save_settings)
        tk.Label(orow, text="保存到", bg=CARD, fg="#50627B", font=(FONT, 9)).pack(side="left")
        default_dir = os.path.join(os.path.expanduser("~"), "Music", "拾云下载")
        saved_outdir = cfg.get("outdir")
        if not isinstance(saved_outdir, str) or not saved_outdir.strip():
            saved_outdir = default_dir
        self.outdir_var = tk.StringVar(value=os.path.expanduser(saved_outdir.strip()))
        self.outdir_entry = tk.Entry(orow, textvariable=self.outdir_var, font=(FONT, 9), bg=SOFT, fg=INK,
                                     insertbackground=INK, relief="flat", bd=0, highlightthickness=1,
                                     highlightbackground="#D5E0ED", highlightcolor=BRAND)
        self.outdir_entry.pack(side="left", fill="x", expand=True, padx=(7, 7), ipady=5)
        self.outdir_entry.bind("<FocusOut>", self._save_settings)
        self.outdir_entry.bind("<Return>", self._save_settings)
        self._tiny_btn(orow, "浏览…", self.choose_dir).pack(side="left", padx=(0, 6))
        self._tiny_btn(orow, "打开目录", self.open_outdir).pack(side="left")

        orow2 = tk.Frame(opt, bg=CARD)
        orow2.pack(fill="x", padx=18, pady=(1, 11))
        tk.Frame(orow2, bg=CARD, width=96, height=1).pack(side="left")
        saved_meta = cfg.get("embed_meta", True)
        saved_lrc = cfg.get("save_lrc", True)
        saved_unlock = cfg.get("unlock_vip", True)
        self.meta_var = tk.BooleanVar(value=bool(saved_meta) if isinstance(saved_meta, bool) else True)
        self.lrc_var = tk.BooleanVar(value=bool(saved_lrc) if isinstance(saved_lrc, bool) else True)
        self.unlock_var = tk.BooleanVar(value=bool(saved_unlock) if isinstance(saved_unlock, bool) else True)
        tk.Checkbutton(orow2, text="写入标签（标题 / 歌手 / 专辑 / 封面 / 歌词）", variable=self.meta_var,
                       command=self._save_settings, onvalue=True, offvalue=False, indicatoron=False,
                       bg="#F1F5FB", fg="#4C627D", selectcolor="#DCEAFF", activebackground="#E6EEF8",
                       activeforeground=INK, font=(FONT, 9), relief="flat", bd=0, highlightthickness=0,
                       padx=10, pady=4, cursor="hand2").pack(side="left")
        tk.Checkbutton(orow2, text="同时保存 .lrc 歌词文件", variable=self.lrc_var,
                       command=self._save_settings, onvalue=True, offvalue=False, indicatoron=False,
                       bg="#F1F5FB", fg="#4C627D", selectcolor="#DCEAFF", activebackground="#E6EEF8",
                       activeforeground=INK, font=(FONT, 9), relief="flat", bd=0, highlightthickness=0,
                       padx=10, pady=4, cursor="hand2").pack(side="left", padx=(10, 0))
        tk.Checkbutton(orow2, text="VIP 解锁（第三方音源）", variable=self.unlock_var,
                       command=self._save_settings, onvalue=True, offvalue=False, indicatoron=False,
                       bg="#F1F5FB", fg="#4C627D", selectcolor="#DCEAFF", activebackground="#E6EEF8",
                       activeforeground=INK, font=(FONT, 9), relief="flat", bd=0, highlightthickness=0,
                       padx=10, pady=4, cursor="hand2").pack(side="left", padx=(10, 0))
        tk.Label(orow2, text="实际音质以账号权益和音源为准", bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side="right")

        # ===== 结果区：工具栏和歌曲表格在同一张白卡片内 =====
        table_wrap = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        table_wrap.pack(fill="both", expand=True)
        act = tk.Frame(table_wrap, bg=CARD)
        act.pack(fill="x", padx=16, pady=(11, 10))
        self.dl_selected_btn = tk.Button(act, text="⬇  下载选中", command=self.download_selected, bg=BRAND, fg="#FFFFFF",
                                         activebackground="#2449C4", activeforeground="#FFFFFF", font=(FONT, 10, "bold"),
                                         relief="flat", bd=0, highlightthickness=0, padx=15, pady=7, cursor="hand2")
        self.dl_selected_btn.pack(side="left")
        self.dl_all_btn = tk.Button(act, text="下载全部", command=self.download_all, bg="#E8EFF9", fg="#2C4665",
                                    activebackground="#D9E6F6", activeforeground=INK, font=(FONT, 10),
                                    relief="flat", bd=0, highlightthickness=0, padx=15, pady=7, cursor="hand2")
        self.dl_all_btn.pack(side="left", padx=(7, 0))
        self.reward_btn = tk.Button(act, text="🎁 领免费听 30 分钟", command=self.grant_free_listen,
                                    font=(FONT, 9, "bold"), relief="flat", bd=0, highlightthickness=0,
                                    padx=13, pady=7, cursor="hand2")
        self.reward_btn.pack(side="left", padx=(7, 0))
        self.queue_var = tk.StringVar(value="队列空闲")
        tk.Label(act, textvariable=self.queue_var, bg="#F0F5FB", fg="#526882", font=(FONT, 9),
                 padx=10, pady=5).pack(side="right")
        self.result_count_var = tk.StringVar(value="还没有歌曲")
        tk.Label(act, textvariable=self.result_count_var, bg=CARD, fg=MUTED, font=(FONT, 9)).pack(side="right", padx=(0, 10))
        tk.Frame(table_wrap, bg="#E8EEF6", height=1).pack(fill="x", padx=1)

        cols = ("idx", "title", "artist", "album", "dur", "tag", "status")
        table_body = tk.Frame(table_wrap, bg=CARD)
        table_body.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table_body, columns=cols, show="headings", selectmode="extended")
        headers = {"idx": ("#", 44, "center"), "title": ("歌曲名", 275, "w"), "artist": ("歌手", 180, "w"),
                   "album": ("专辑", 215, "w"), "dur": ("时长", 72, "center"), "tag": ("权限", 92, "center"),
                   "status": ("状态", 235, "w")}
        for c in cols:
            text, width, anchor = headers[c]
            self.tree.heading(c, text=text)
            self.tree.column(c, width=width, anchor=anchor, stretch=(c in ("title", "artist", "album", "status")),
                             minwidth=40)
        self.tree.tag_configure("odd", background="#F7FAFD")
        self.tree.tag_configure("even", background="#FFFFFF")
        # 表格内边距：用空列无法加左边距，给行高和首列宽度留一点呼吸
        vsb = ttk.Scrollbar(table_body, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(0, 0), pady=(0, 0))
        vsb.pack(side="right", fill="y")
        self.tree.bind("<Double-1>", lambda e: self.download_selected())

        # ===== 进度 + 日志 =====
        bottom = tk.Frame(outer, bg=CARD, highlightbackground=LINE, highlightthickness=1)
        # 进度/日志固定在底部并先于可伸缩表格占位，窗口再矮也不会被挤掉
        bottom.pack(side="bottom", fill="x", pady=(9, 0), before=table_wrap)
        prow = tk.Frame(bottom, bg=CARD)
        prow.pack(fill="x", padx=16, pady=(10, 4))
        tk.Label(prow, text="下载进度", bg=CARD, fg=INK, font=(FONT, 9, "bold")).pack(side="left", padx=(0, 12))
        self.progressbar = ttk.Progressbar(prow, mode="determinate", maximum=100, length=280,
                                           style="Accent.Horizontal.TProgressbar")
        self.progressbar.pack(side="left")
        self.progress_var = tk.StringVar(value="就绪")
        tk.Label(prow, textvariable=self.progress_var, bg=CARD, fg="#405572", font=(FONT, 9)).pack(side="left", padx=(12, 0))
        self.log_text = tk.Text(bottom, height=4, bg="#F7FAFD", fg="#40536D", relief="flat", bd=0,
                                font=(FONT, 9), wrap="word", state="disabled", padx=12, pady=7,
                                insertbackground=INK, highlightthickness=0, selectbackground="#DCE8FA")
        self.log_text.pack(fill="x", padx=1, pady=(0, 1))
        self._refresh_qq_account_ui()
        self._apply_source_theme()
        self._log("欢迎使用拾云音乐下载器。上方可切换网易云 / QQ 音乐曲库；右上角两个平台账号独立登录、互不影响。")

    # ------------------------------------------------------------------ 外观 / 曲库切换
    def _tiny_btn(self, parent, text, command):
        return tk.Button(parent, text=text, command=command, bg="#EAF1FA", fg="#35506F",
                         activebackground="#DAE7F7", activeforeground=INK, font=(FONT, 9),
                         relief="flat", bd=0, highlightthickness=0, padx=11, pady=5, cursor="hand2")

    def _refresh_quality_options(self):
        """按当前曲库切换音质列表，并恢复该曲库上次选择。"""
        cfg = self._saved_settings or {}
        if self.source_var.get() == "QQ 音乐":
            self._current_quality_options = self._qq_quality_options
            key = cfg.get("qq_quality") or "standard"
            label = next((lb for k, lb in self._qq_quality_options if k == key), self._qq_quality_options[0][1])
        else:
            self._current_quality_options = self._netease_quality_options
            label = cfg.get("quality")
            if label not in self.quality_names:
                label = "极高 320k MP3"
        self.quality_box.configure(values=[lb for _, lb in self._current_quality_options])
        self.quality_var.set(label)

    def _update_reward_button(self):
        """网易云专属按钮：QQ 曲库或领取中禁用；可用时用琥珀色强调。"""
        if not hasattr(self, "reward_btn"):
            return
        if self.reward_running:
            self.reward_btn.configure(state="disabled", text="正在领取…", bg="#F5E8BF", fg="#8A6417",
                                      disabledforeground="#8A6417")
        elif self.source_var.get() == "QQ 音乐":
            self.reward_btn.configure(state="disabled", text="🎁 领免费听 30 分钟", bg="#EEF2F7",
                                      fg="#A0ACBB", disabledforeground="#A0ACBB")
        else:
            self.reward_btn.configure(state="normal", text="🎁 领免费听 30 分钟", bg="#FFF0C7", fg="#805000",
                                      activebackground="#FFE29A", activeforeground="#6B4200",
                                      disabledforeground="#A0ACBB")

    def _apply_source_theme(self):
        """按当前曲库设置强调色、来源提示和音质选项。"""
        key = "qq" if self.source_var.get() == "QQ 音乐" else "netease"
        self._theme_key = key
        th = SOURCE_THEME[key]
        accent, hover, pale, chip = th["accent"], th["hover"], th["pale"], th["chip"]
        for value, btn in self.source_buttons.items():
            k = "qq" if value == "QQ 音乐" else "netease"
            t = SOURCE_THEME[k]
            if value == self.source_var.get():
                btn.configure(bg=t["accent"], fg="#FFFFFF", activebackground=t["hover"], activeforeground="#FFFFFF")
            else:
                btn.configure(bg="#EBF1F8", fg="#5C6F87", activebackground="#DEE8F4", activeforeground=INK)
        self.query_btn.configure(bg=accent, activebackground=hover, activeforeground="#FFFFFF")
        self.dl_selected_btn.configure(bg=accent, activebackground=hover, activeforeground="#FFFFFF")
        self.source_state_lbl.configure(bg=pale, fg=chip)
        self.source_state_var.set(("当前 · QQ 音乐（已登录）" if self.qq.logged_in else "当前 · QQ 音乐（匿名）")
                                  if key == "qq" else "当前 · 网易云音乐")
        if key == "qq":
            if self.qq.logged_in:
                self.search_hint_var.set("支持歌曲名 / 歌手 / 专辑搜索，或粘贴 QQ 音乐歌曲链接、songmid　·　已登录 QQ 音乐：按账号权益取流（绿钻或已领取的免费听权益）")
            else:
                self.search_hint_var.set("支持歌曲名 / 歌手 / 专辑搜索，或粘贴 QQ 音乐歌曲链接、songmid　·　匿名仅可下可免费完整播放的歌曲（标准 128k）")
        else:
            self.search_hint_var.set("支持歌曲名 / 歌手 / 专辑，或网易云歌曲、歌单、专辑、歌手链接与歌曲 ID　·　VIP / 无损由账号权益决定")
        self.query_entry.configure(highlightcolor=accent)
        self._style.configure("Accent.Horizontal.TProgressbar", background=accent, lightcolor=accent, darkcolor=accent)
        self._style.map("Treeview", background=[("selected", th["selected"])], foreground=[("selected", INK)])
        self._refresh_quality_options()
        self._update_reward_button()

    def _select_source(self, value):
        if self.source_var.get() != value:
            self.source_var.set(value)
            self._on_source_change()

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
        for key, disp in self._current_quality_options:
            if disp == name:
                return key
        return "standard" if self.source_var.get() == "QQ 音乐" else "exhigh"

    def _set_status(self, iid, text, state=None):
        if self.tree.exists(iid):
            self.tree.set(iid, "status", text)
        if state:
            self.row_state[iid] = state

    def _save_settings(self, event=None):
        """把界面上的下载设置写回本机配置（与登录 Cookie 存在同一个文件里，互不覆盖）。"""
        try:
            cfg = load_config()
            if self.source_var.get() == "QQ 音乐":
                cfg["qq_quality"] = self._selected_quality()
            else:
                cfg["quality"] = self.quality_var.get()
            outdir = self.outdir_var.get().strip()
            if outdir:
                cfg["outdir"] = outdir
            cfg["embed_meta"] = bool(self.meta_var.get())
            cfg["save_lrc"] = bool(self.lrc_var.get())
            cfg["unlock_vip"] = bool(self.unlock_var.get())
            cfg["source"] = "qq" if self.source_var.get() == "QQ 音乐" else "netease"
            save_config(cfg)
            self._saved_settings = cfg
        except Exception:
            pass

    def _on_source_change(self, event=None):
        self._apply_source_theme()
        self._save_settings()
        if self.source_var.get() == "QQ 音乐":
            self._log("已切换曲库：QQ 音乐。匿名可下可免费完整播放的歌曲（标准 128k MP3）；VIP/付费曲需 QQ 音乐会员权益。")
        else:
            self._log("已切换曲库：网易云音乐。")

    def choose_dir(self):
        d = filedialog.askdirectory(initialdir=self.outdir_var.get() or os.path.expanduser("~"))
        if d:
            self.outdir_var.set(os.path.normpath(d))
            self._save_settings()

    def open_outdir(self):
        d = self.outdir_var.get().strip() or os.path.join(os.path.expanduser("~"), "Music", "拾云下载")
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
        self._update_reward_button()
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
            self.account_var.set("网易云账号：匿名模式")
            return
        self.account_var.set("网易云账号：验证中…")

        def work():
            try:
                nick = self.client.get_account()
            except Exception:
                nick = None
            self.events.put(("account", nick))
        threading.Thread(target=work, daemon=True).start()

    def _on_account(self, nick):
        if self.client.is_logged_in_hint():
            self.account_var.set("网易云 · %s" % (nick or "已登录"))
            self._log("网易云账号已登录：%s" % (nick or "网易云用户"))
        else:
            self.account_var.set("网易云账号：匿名模式")

    def logout(self):
        if not self.cookie:
            return
        if not messagebox.askyesno("退出网易云", "要清除本机保存的网易云登录 Cookie 吗？\nQQ 音乐登录态独立保存，不受影响。"):
            return
        self.cookie = ""
        self.client.set_cookie("")
        cfg = load_config()
        cfg.pop("cookie", None)
        save_config(cfg)
        self.account_var.set("网易云账号：匿名模式")
        self._log("已退出网易云登录，回到网易云匿名模式；QQ 音乐登录态未改动。")

    # ------------------------------------------------------------------ QQ 音乐独立账号
    def _refresh_qq_account_ui(self):
        if self.qq.logged_in:
            self.qq_account_var.set("QQ 音乐 · 已登录（%s）" % self.qq.account_tag())
            self.qq_logout_btn.configure(state="normal")
        else:
            self.qq_account_var.set("QQ 音乐 · 未登录（匿名 128k）")
            self.qq_logout_btn.configure(state="disabled", disabledforeground="#A0ACBB")

    def _on_qq_credential(self, cred):
        self.qq.set_credential(cred)
        if not self.qq.logged_in:
            self._log("QQ 音乐登录凭证解析失败，请重新扫码。")
            return False
        cfg = load_config()
        cfg["qq_credential"] = cred
        save_config(cfg)
        self._saved_settings = cfg
        self._refresh_qq_account_ui()
        if self.source_var.get() == "QQ 音乐":
            self._apply_source_theme()
        self._log("QQ 音乐登录成功，凭证已单独保存（%s）。网易云登录态不受影响。" % self.qq.account_tag())
        return True

    def logout_qq(self):
        if not self.qq.logged_in:
            return
        if not messagebox.askyesno("退出 QQ 音乐", "要清除本机保存的 QQ 音乐登录凭证吗？\n网易云账号不会被退出。"):
            return
        self.qq.set_credential(None)
        cfg = load_config()
        cfg.pop("qq_credential", None)
        save_config(cfg)
        self._saved_settings = cfg
        self._refresh_qq_account_ui()
        self._apply_source_theme()
        self._log("已退出 QQ 音乐，回到匿名 128k 模式；网易云登录态保留。")

    def open_qq_qr_login(self):
        if self.qq_qr_win is not None and self.qq_qr_win.winfo_exists():
            self.qq_qr_win.lift()
            return
        win = tk.Toplevel(self.root)
        win.title("QQ 音乐扫码登录")
        win.geometry("390x520")
        win.configure(bg=CARD)
        win.resizable(False, False)
        win.transient(self.root)
        self.qq_qr_win = win
        self.qq_qr_obj = None
        self.qq_qr_polling = False
        tk.Label(win, text="QQ 音乐 · 独立账号登录", bg=CARD, fg="#086C4C", font=(FONT, 14, "bold")).pack(pady=(20, 4))
        tk.Label(win, text="打开手机 QQ → 扫一扫；确认后凭证只保存在本机\n与网易云登录互不影响，退出一个不会影响另一个", bg=CARD,
                 fg=MUTED, font=(FONT, 9), justify="center").pack()
        self.qq_img_label = tk.Label(win, bg="white", width=270, height=270)
        self.qq_img_label.pack(pady=12)
        self.qq_status_var = tk.StringVar(value="正在获取 QQ 登录二维码…")
        tk.Label(win, textvariable=self.qq_status_var, bg=CARD, fg=INK, font=(FONT, 10), wraplength=340).pack()
        tk.Button(win, text="刷新二维码", command=self._start_qq_qr, bg="#E6FAF1", fg="#086C4C", relief="flat",
                  font=(FONT, 9), padx=12, pady=5, cursor="hand2").pack(pady=12)
        win.protocol("WM_DELETE_WINDOW", self._close_qq_qr)
        self._start_qq_qr()

    def _close_qq_qr(self):
        self.qq_qr_obj = None
        try:
            if self.qq_qr_win is not None and self.qq_qr_win.winfo_exists():
                self.qq_qr_win.destroy()
        except Exception:
            pass

    def _qq_qr_alive(self):
        try:
            return self.qq_qr_win is not None and self.qq_qr_win.winfo_exists()
        except Exception:
            return False

    def _start_qq_qr(self):
        if not self._qq_qr_alive():
            return
        self.qq_qr_polling = False
        self.qq_qr_obj = None
        self.qq_status_var.set("正在获取 QQ 登录二维码…")

        def work():
            try:
                qr = create_qq_login_qr()
                img = Image.open(io.BytesIO(qr.data)).convert("RGB").resize((260, 260), Image.Resampling.NEAREST)
                self.events.put(("qq_qr_image", qr, img))
            except Exception as e:
                self.events.put(("qq_qr_error", str(e) or e.__class__.__name__))
        threading.Thread(target=work, daemon=True).start()

    def _qq_qr_poll(self, qr_obj):
        if not self._qq_qr_alive() or self.qq_qr_obj is not qr_obj or self.qq_qr_polling:
            return
        self.qq_qr_polling = True

        def work():
            try:
                event, cred = check_qq_login_qr(qr_obj)
                self.events.put(("qq_qr_status", qr_obj, event, cred))
            except Exception as e:
                self.events.put(("qq_qr_error", "轮询登录状态失败：%s" % (str(e) or e.__class__.__name__)))
        threading.Thread(target=work, daemon=True).start()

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
        if hasattr(self, "result_count_var"):
            self.result_count_var.set("还没有歌曲")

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
        if hasattr(self, "result_count_var"):
            self.result_count_var.set("共 %d 首" % len(self.order))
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
                    self._update_reward_button()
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
                elif typ == "qq_qr_image":
                    _, qr_obj, img = ev
                    if not self._qq_qr_alive():
                        continue
                    self.qq_qr_obj = qr_obj
                    try:
                        self.qq_qr_photo = ImageTk.PhotoImage(img)
                        self.qq_img_label.configure(image=self.qq_qr_photo, width=260, height=260)
                    except Exception:
                        pass
                    self.qq_status_var.set("请用手机 QQ 扫描二维码")
                    self.root.after(1500, lambda q=qr_obj: self._qq_qr_poll(q))
                elif typ == "qq_qr_error":
                    if self._qq_qr_alive():
                        self.qq_qr_polling = False
                        self.qq_status_var.set("QQ 音乐登录失败：%s" % ev[1])
                elif typ == "qq_qr_status":
                    _, qr_obj, event, cred = ev
                    if qr_obj is not self.qq_qr_obj:
                        continue
                    self.qq_qr_polling = False
                    if not self._qq_qr_alive():
                        continue
                    if event == "TIMEOUT":
                        self.qq_status_var.set("二维码已过期，请点「刷新二维码」")
                    elif event == "SCAN":
                        self.qq_status_var.set("等待手机 QQ 扫码…")
                        self.root.after(1500, lambda q=qr_obj: self._qq_qr_poll(q))
                    elif event == "CONF":
                        self.qq_status_var.set("已扫码，请在手机上确认登录")
                        self.root.after(1200, lambda q=qr_obj: self._qq_qr_poll(q))
                    elif event == "REFUSE":
                        self.qq_status_var.set("已取消登录，请重新扫码")
                    elif event == "DONE":
                        if cred and self._on_qq_credential(cred):
                            self.qq_status_var.set("QQ 音乐登录成功！")
                            self.root.after(700, self._close_qq_qr)
                        else:
                            self.qq_status_var.set("QQ 音乐登录未返回有效凭证，请刷新重试")
                    else:
                        self.qq_status_var.set("等待手机扫码…（%s）" % event)
                        self.root.after(1800, lambda q=qr_obj: self._qq_qr_poll(q))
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
        outdir = self.outdir_var.get().strip() or os.path.join(os.path.expanduser("~"), "Music", "拾云下载")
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
                            "outdir": outdir, "embed": embed, "save_lrc": save_lrc,
                            "unlock": bool(self.unlock_var.get())})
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
                                        progress=progress, log=log, cancel_event=self.cancel_event,
                                        allow_unlock=task.get("unlock", True))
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
