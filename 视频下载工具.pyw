import tkinter as tk
from tkinter import ttk, messagebox, filedialog, scrolledtext
import subprocess
import threading
import os
import sys
import re
import json
import time
import tempfile

try:
    from tkinterdnd2 import TkinterDnD, DND_FILES
    _HAS_DND = True
except ImportError:
    _HAS_DND = False

AUDIO_EXTS = {'.mp3', '.wav', '.m4a', '.ogg', '.flac', '.aac', '.opus', '.webm', '.wma'}
VIDEO_EXTS = {'.mp4', '.mkv', '.avi', '.mov', '.wmv', '.flv', '.ts', '.m2ts', '.rmvb', '.rm'}
IMAGE_EXTS = {'.png', '.jpg', '.jpeg', '.webp', '.bmp', '.gif', '.tiff'}


CONFIG_FILE = os.path.join(os.path.expandvars("%APPDATA%"), "VideoDownloader", "config.json")

DEFAULTS = {
    "save_path":    r"F:\b站直播\b站视频",
    "bili_cookies": r"F:\b站直播\bilibili_cookies.txt",
    "dy_cookies":   r"F:\b站直播\douyin_cookies.txt",
    "xhs_cookies":  r"F:\b站直播\xhs_cookies.txt",
    "groq_api_key": "",
    "obsidian_vault":  r"F:\Obsidian\知识库!",
    "obsidian_subdir": "视频文案",
    "record_dir": r"F:\b站直播\录制",
    "transcript_dir": r"F:\b站直播\文案",
    "screen_quality": "标准 (24fps)",
    "accounts_collapsed": False,   # 账号&密钥卡片是否收起
    "dark_mode": False,            # 深色模式
    "window_geometry": "",         # 记住窗口大小/位置
    "live_chunk_sec": 3,      # 实时字幕分块秒数，越小越快（但更碎、更费API）
    "live_engine": "auto",    # 实时字幕引擎：auto=有GPU优先本地/否则云端，local=强制本地，groq=强制云端
    "live_model": "large-v3-turbo",  # 本地whisper模型：tiny/base/small/medium/large-v3/large-v3-turbo
    "live_language": "auto",  # 实时字幕语言：auto=自动(首段锁定)/zh中文/en英文/ja日文…，锁定可大幅提准
    "live_beam": 5,           # 解码束宽，越大越准越慢（1最快、5较准）
    "overlay_font_size": 17,
    "overlay_font_family": "微软雅黑",
    "overlay_bg": "#141414",
    "overlay_fg": "#FFFFFF",
    "overlay_border": "#38BDF8",
    "overlay_width": 0,        # 0=自动(屏宽70%)
    "overlay_height": 120,
    "overlay_alpha": 88,       # 透明度百分比
    "overlay_lines": 3,        # 显示最近几句
    "overlay_x": -1,           # -1=底部居中
    "overlay_y": -1,
}

# 平台识别：域名关键词 → cookies key
# cookies 策略：file=用文件，browser=从浏览器实时读
PLATFORM_MAP = [
    (["bilibili.com", "b23.tv"],          "file",    "bili_cookies"),
    (["douyin.com"],                      "browser", "edge"),
    (["xiaohongshu.com", "xhslink.com"],  "file",    "xhs_cookies"),
]

# 录屏画质档位 → (帧率, 质量值 crf/cq；越小越清晰)
SCREEN_Q = {
    "流畅 (15fps·最省资源)": (15, 26),
    "标准 (24fps)":          (24, 23),
    "高清 (30fps)":          (30, 20),
    "超清 (60fps)":          (60, 18),
}


class _ToolTip:
    """鼠标悬停时显示说明气泡"""
    def __init__(self, widget, text):
        self.widget = widget
        self.text = text
        self.tip = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")
        widget.bind("<ButtonPress>", self._hide, add="+")

    def _show(self, _e=None):
        if self.tip or not self.text:
            return
        x = self.widget.winfo_rootx() + 16
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 6
        self.tip = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        try:
            tw.attributes("-topmost", True)
        except Exception:
            pass
        tk.Label(tw, text=self.text, justify="left", bg="#1F2937", fg="white",
                 font=("微软雅黑", 9), relief="solid", bd=0,
                 padx=10, pady=7, wraplength=320).pack()

    def _hide(self, _e=None):
        if self.tip:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = None


class VideoDownloader:
    def __init__(self):
        self.root = TkinterDnD.Tk() if _HAS_DND else tk.Tk()
        self.root.withdraw()                      # 先隐藏，避免白屏/黑屏闪烁
        self.root.title("视频文案我全要 v1.7")
        self.root.resizable(True, True)
        self.root.minsize(560, 600)

        cfg = self._load_config()
        self.dark_mode = cfg["dark_mode"]
        self._cancel = False
        self.root.geometry(cfg["window_geometry"] if cfg["window_geometry"] else "580x1130")
        self.root.configure(bg="#1E1E2E" if self.dark_mode else "#f5f5f5")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.save_path    = cfg["save_path"]
        self.bili_cookies = cfg["bili_cookies"]
        self.dy_cookies   = cfg["dy_cookies"]
        self.xhs_cookies  = cfg["xhs_cookies"]
        self.groq_api_key  = cfg["groq_api_key"]
        self.obsidian_vault  = cfg["obsidian_vault"]
        self.obsidian_subdir = cfg["obsidian_subdir"]
        self.record_dir      = cfg["record_dir"]
        self.transcript_dir  = cfg["transcript_dir"]
        self.screen_quality  = cfg["screen_quality"]
        self.accounts_collapsed = cfg["accounts_collapsed"]
        self._has_nvenc      = None
        self._live_chunk     = cfg["live_chunk_sec"]
        self.live_engine     = cfg["live_engine"]
        self.live_model      = cfg["live_model"]
        self.live_language   = cfg["live_language"]
        self.live_beam       = cfg["live_beam"]
        self._live_lang      = None          # 自动模式下锁定的语言
        self._whisper_model  = None          # 本地whisper模型(懒加载)
        self._whisper_failed = False         # 本地引擎是否已确认不可用
        self._whisper_device = None          # "GPU"/"CPU"
        self._whisper_lock   = threading.Lock()
        self._cuda_dll_done  = False
        self.ov = {
            "font_size":   cfg["overlay_font_size"],
            "font_family": cfg["overlay_font_family"],
            "bg":          cfg["overlay_bg"],
            "fg":          cfg["overlay_fg"],
            "border":      cfg["overlay_border"],
            "width":       cfg["overlay_width"],
            "height":      cfg["overlay_height"],
            "alpha":       cfg["overlay_alpha"],
            "lines":       cfg["overlay_lines"],
            "x":           cfg["overlay_x"],
            "y":           cfg["overlay_y"],
        }
        self.download_type = tk.StringVar(value="both")
        self.downloading   = False
        self.extracting    = False
        self.ffmpeg_path     = None
        self.format_map      = {}
        self.local_file_paths = []
        self._last_segments = []   # [{file, path, segments: [(start, end, text)]}]
        self.recording = False
        self._record_path = None
        self.live_on = False
        self._live_q = None
        self._overlay = None
        self._overlay_lines = []
        self.screen_recording = False
        self._screen_proc = None
        self._screen_vid = None
        self._screen_aud = None
        self._batch_win = None

        self.setup_ui()
        self.root.update_idletasks()              # 确保所有控件渲染完毕
        self.root.deiconify()                     # 再显示，直接呈现完整界面
        self.root.after(200, self.check_environment)
        self.root.after(600, self._setup_dnd)   # mainloop 启动后再注册

    # ── 配置文件 ──────────────────────────────────────────
    def _load_config(self):
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception:
            cfg = {}
        out = dict(DEFAULTS)
        for k, v in cfg.items():
            out[k] = v
        return out

    def _save_config(self):
        try:
            os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump({
                    "save_path":    self.save_path,
                    "bili_cookies": self.bili_cookies,
                    "dy_cookies":   self.dy_cookies,
                    "xhs_cookies":  self.xhs_cookies,
                    "groq_api_key": self.groq_api_key,
                    "obsidian_vault":  self.obsidian_vault,
                    "obsidian_subdir": self.obsidian_subdir,
                    "record_dir":      self.record_dir,
                    "transcript_dir":  self.transcript_dir,
                    "screen_quality":  self.screen_quality,
                    "accounts_collapsed": self.accounts_collapsed,
                    "dark_mode": self.dark_mode,
                    "window_geometry": self.root.geometry(),
                    "live_chunk_sec":  self._live_chunk,
                    "live_engine":     self.live_engine,
                    "live_model":      self.live_model,
                    "live_language":   self.live_language,
                    "live_beam":       self.live_beam,
                    "overlay_font_size":   self.ov["font_size"],
                    "overlay_font_family": self.ov["font_family"],
                    "overlay_bg":          self.ov["bg"],
                    "overlay_fg":          self.ov["fg"],
                    "overlay_border":      self.ov["border"],
                    "overlay_width":       self.ov["width"],
                    "overlay_height":      self.ov["height"],
                    "overlay_alpha":       self.ov["alpha"],
                    "overlay_lines":       self.ov["lines"],
                    "overlay_x":           self.ov["x"],
                    "overlay_y":           self.ov["y"],
                }, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _tip(self, widget, text):
        _ToolTip(widget, text)

    # ── UI ───────────────────────────────────────────────
    def setup_ui(self):
        # ── 调色板（明/暗两套）──────────────────────────────
        if self.dark_mode:
            BG="#1E1E2E"; CARD="#2A2A3C"; HDR="#181825"
            TXT="#E5E7EB"; TXT2="#9CA3AF"; BORD="#3F3F50"
            FIELD="#33334A"; SEL="#44445A"; HINT="#6B7280"
        else:
            BG="#F4F6FB"; CARD="#FFFFFF"; HDR="#2C3470"
            TXT="#1E293B"; TXT2="#64748B"; BORD="#E2E8F0"
            FIELD="#FFFFFF"; SEL="#EDE9FE"; HINT="#CBD5E1"
        BLUE    = "#3B82F6"   # 下载/获取（天蓝）
        BLUE_H  = "#2563EB"
        VIOL    = "#7C3AED"   # 文案/识别（紫罗兰）
        VIOL_H  = "#6D28D9"
        EME     = "#10B981"   # 导出/成功（翡翠绿）
        EME_H   = "#059669"
        NEU     = "#64748B"   # 中性操作
        NEU_H   = "#475569"
        RED     = "#EF4444"   # 删除
        self._FIELD = FIELD; self._SEL = SEL   # 供其它方法用

        self.root.configure(bg=BG)

        # ── 顶栏 ──────────────────────────────────────────────
        header = tk.Frame(self.root, bg=HDR, height=52)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(header, text="🎬  视频文案我全要",
                 font=("微软雅黑", 13, "bold"), bg=HDR, fg="white"
                 ).pack(side="left", padx=20, pady=14)
        theme_btn = tk.Label(header, text="🌙" if not self.dark_mode else "☀️",
                             bg=HDR, fg="white", font=("微软雅黑", 13), cursor="hand2")
        theme_btn.pack(side="right", padx=(0, 18))
        theme_btn.bind("<Button-1>", lambda e: self._toggle_theme())
        self._tip(theme_btn, "切换 深色/浅色 模式")
        tk.Label(header, text="支持 B站 · YouTube · 抖音 · 小红书",
                 font=("微软雅黑", 8), bg=HDR, fg="#A5B4FC"
                 ).pack(side="right", padx=8)

        # ── 主体容器 ──────────────────────────────────────────
        outer = tk.Frame(self.root, bg=BG, padx=14, pady=10)
        outer.pack(fill="both", expand=True)

        # 卡片工厂
        def card(parent, expand=False):
            f = tk.Frame(parent, bg=CARD, padx=14, pady=10,
                         highlightbackground=BORD, highlightthickness=1)
            f.pack(fill="both" if expand else "x",
                   expand=expand, pady=(0, 8))
            return f

        def sec_title(parent, text, accent=HDR):
            f = tk.Frame(parent, bg=CARD)
            f.pack(fill="x", pady=(0, 10))
            tk.Frame(f, bg=accent, width=4, height=17).pack(side="left", padx=(0, 8))
            tk.Label(f, text=text, bg=CARD,
                     font=("微软雅黑", 10, "bold"), fg=TXT).pack(side="left")
            return f

        def row(parent):
            f = tk.Frame(parent, bg=CARD)
            f.pack(fill="x", pady=(0, 6))
            return f

        # ── 卡片①：在线提取 ──────────────────────────────────
        c1 = card(outer)
        sec_title(c1, "🔗 在线提取（粘贴链接）", BLUE)

        url_row = row(c1)
        self.url_var = tk.StringVar()
        self.url_entry = tk.Entry(url_row, textvariable=self.url_var,
                                   font=("Arial", 10), relief="solid", bd=1,
                                   bg=FIELD, fg=TXT, insertbackground=TXT)
        self.url_entry.pack(side="left", fill="x", expand=True, ipady=5)
        self.url_entry.bind("<Return>", lambda e: self.start_download())

        abf = tk.Frame(url_row, bg=CARD)
        abf.pack(side="right", padx=(6, 0))
        self.extract_btn = tk.Button(abf, text="📋 提取文案", command=self.extract_text,
                                     bg=VIOL, fg="white", font=("微软雅黑", 9),
                                     relief="flat", cursor="hand2",
                                     activebackground=VIOL_H, activeforeground="white")
        self.download_btn = tk.Button(abf, text="⬇ 下载", command=self.start_download,
                                      bg=BLUE, fg="white", font=("微软雅黑", 9, "bold"),
                                      relief="flat", cursor="hand2",
                                      activebackground=BLUE_H, activeforeground="white")
        self.fetch_btn = tk.Button(abf, text="获取画质", command=self.fetch_formats,
                                   bg=NEU, fg="white", font=("微软雅黑", 9),
                                   relief="flat", cursor="hand2",
                                   activebackground=NEU_H, activeforeground="white")
        for i, b in enumerate((self.extract_btn, self.download_btn, self.fetch_btn)):
            b.grid(row=0, column=i, padx=(0 if i == 0 else 5, 0), ipady=5, sticky="ew")
            abf.columnconfigure(i, weight=1, uniform="topbtn")
        self._tip(self.extract_btn, "粘贴链接 → 自动取字幕，没字幕就下音频用 AI 识别成文字。\n适合 B站/YouTube 等普通视频；会员/充电视频拿不全，请用下方「捕获」。")
        self._tip(self.download_btn, "把链接里的视频下载到本地。\n可在下方选「类型」(仅音频/仅画面/音视频)和「画质」。")
        self._tip(self.fetch_btn, "先解析这个链接有哪些清晰度，再到下方「画质」里选择，然后点下载。")

        # 下载类型 + 画质（同一行）
        opt_row = row(c1)
        tk.Label(opt_row, text="类型：", bg=CARD, font=("微软雅黑", 9), fg=TXT2).pack(side="left")
        for label, val in [("🎵 仅音频", "audio"), ("🎬 仅画面", "video"), ("📦 音视频", "both")]:
            tk.Radiobutton(opt_row, text=label, variable=self.download_type, value=val,
                           bg=CARD, font=("微软雅黑", 9), fg=TXT,
                           activebackground=CARD, selectcolor=CARD,
                           command=self._on_type_change).pack(side="left", padx=(0, 8))
        tk.Label(opt_row, text="  画质：", bg=CARD, font=("微软雅黑", 9), fg=TXT2).pack(side="left")
        self.quality_var = tk.StringVar(value="自动最高画质")
        self.quality_box = ttk.Combobox(opt_row, textvariable=self.quality_var,
                                         values=["自动最高画质"], state="readonly",
                                         width=16, font=("微软雅黑", 9))
        self.quality_box.pack(side="left")

        # 保存路径
        p_row = row(c1)
        p_row.pack(pady=(0, 0))  # 覆盖 row() 默认 pady
        tk.Label(p_row, text="保存到：", bg=CARD, font=("微软雅黑", 9), fg=TXT2).pack(side="left")
        self.path_label = tk.Label(p_row, text=self.save_path, bg=CARD,
                                    font=("微软雅黑", 9), fg=BLUE, cursor="hand2")
        self.path_label.pack(side="left")
        self.path_label.bind("<Button-1>", self.choose_path)
        tk.Label(p_row, text="  点击修改", bg=CARD,
                 font=("微软雅黑", 8), fg=HINT).pack(side="left")

        # 主页批量入口
        batch_row = row(c1)
        batch_btn = tk.Button(batch_row, text="📚 UP主主页 → 批量提取全部视频文案",
                              command=self.open_batch_window, bg=EME, fg="white",
                              font=("微软雅黑", 9), relief="flat", cursor="hand2",
                              pady=4, activebackground=EME_H, activeforeground="white")
        batch_btn.pack(side="left")
        self._tip(batch_btn, "粘贴 UP主主页(如 space.bilibili.com/UID) → 一键列出全部视频 → 勾选 → 批量出文案。\n输出汇总到文案框 + 每条存txt到文件夹(自动打开) + 失败清单。\nB站可用；需 Groq Key。")

        # ── 卡片②：账号配置（可折叠）───────────────────────────
        c2 = card(outer)
        c2_hdr = tk.Frame(c2, bg=CARD)
        c2_hdr.pack(fill="x")
        tk.Frame(c2_hdr, bg=NEU, width=4, height=17).pack(side="left", padx=(0, 8))
        self._c2_arrow = tk.Label(c2_hdr, text="▼", bg=CARD, fg=TXT2,
                                  font=("微软雅黑", 9), cursor="hand2")
        self._c2_arrow.pack(side="left")
        c2_title = tk.Label(c2_hdr, text=" 🔑 账号 & 密钥", bg=CARD,
                            font=("微软雅黑", 10, "bold"), fg=TXT, cursor="hand2")
        c2_title.pack(side="left")
        tk.Label(c2_hdr, text="  （点这里收起/展开）", bg=CARD,
                 font=("微软雅黑", 8), fg=HINT, cursor="hand2").pack(side="left")

        c2_body = tk.Frame(c2, bg=CARD)

        def _toggle_accounts(_e=None):
            if c2_body.winfo_ismapped():
                c2_body.pack_forget()
                self._c2_arrow.config(text="▶")
                self.accounts_collapsed = True
            else:
                c2_body.pack(fill="x", pady=(10, 0))
                self._c2_arrow.config(text="▼")
                self.accounts_collapsed = False
            self._save_config()
        for _w in (c2_hdr, self._c2_arrow, c2_title):
            _w.bind("<Button-1>", _toggle_accounts)

        ck1 = row(c2_body)
        tk.Label(ck1, text="B站 Cookies", bg=CARD, font=("微软雅黑", 9),
                 fg=TXT2, width=13, anchor="w").pack(side="left")
        self.bili_ck_label = tk.Label(ck1, text=self._ck_display(self.bili_cookies),
                                       bg=CARD, font=("微软雅黑", 9), fg=BLUE, cursor="hand2")
        self.bili_ck_label.pack(side="left")
        self.bili_ck_label.bind("<Button-1>", lambda e: self.choose_cookies("bili"))
        self._tip(self.bili_ck_label, "点击选择 B站 cookies.txt 文件。\n下载/提取需要登录或会员的 B站 视频时需要它。")

        ck3 = row(c2_body)
        tk.Label(ck3, text="小红书 Cookies", bg=CARD, font=("微软雅黑", 9),
                 fg=TXT2, width=13, anchor="w").pack(side="left")
        self.xhs_ck_label = tk.Label(ck3, text=self._ck_display(self.xhs_cookies),
                                      bg=CARD, font=("微软雅黑", 9), fg=BLUE, cursor="hand2")
        self.xhs_ck_label.pack(side="left")
        self.xhs_ck_label.bind("<Button-1>", lambda e: self.choose_cookies("xhs"))
        self._tip(self.xhs_ck_label, "点击选择小红书 cookies.txt 文件。\n提取小红书内容时需要它。")
        tk.Label(ck3, text="  点击选择", bg=CARD,
                 font=("微软雅黑", 8), fg=HINT).pack(side="left")

        ck2 = row(c2_body)
        tk.Label(ck2, text="抖音", bg=CARD, font=("微软雅黑", 9),
                 fg=TXT2, width=13, anchor="w").pack(side="left")
        tk.Label(ck2, text="无需配置 · 公开视频自动提取字幕，失败时跳转浏览器解析",
                 bg=CARD, font=("微软雅黑", 9), fg=TXT2).pack(side="left")

        gk = tk.Frame(c2_body, bg=CARD)
        gk.pack(fill="x")
        tk.Label(gk, text="Groq API Key", bg=CARD, font=("微软雅黑", 9),
                 fg=TXT2, width=13, anchor="w").pack(side="left")
        self.groq_key_var = tk.StringVar(value=self.groq_api_key)
        groq_entry = tk.Entry(gk, textvariable=self.groq_key_var,
                              font=("微软雅黑", 9), show="*",
                              relief="solid", bd=1, bg=FIELD, fg=TXT,
                              insertbackground=TXT, width=36)
        groq_entry.pack(side="left")
        groq_entry.bind("<FocusOut>", self._save_groq_key)
        groq_entry.bind("<Return>",   self._save_groq_key)
        tk.Label(gk, text="  ⚡ 填入后极速识别",
                 bg=CARD, font=("微软雅黑", 8), fg=EME).pack(side="left")

        # Groq 今日额度条（在 Key 下面，随账号卡片一起折叠）
        ttk.Style().configure("quota.Horizontal.TProgressbar",
                              troughcolor="#E5E7EB", background=EME)
        q_wrap = tk.Frame(c2_body, bg=CARD)
        q_wrap.pack(fill="x", pady=(6, 0))
        tk.Label(q_wrap, text="Groq额度", bg=CARD, font=("微软雅黑", 9),
                 fg=TXT2, width=13, anchor="w").pack(side="left")
        self.quota_bar = ttk.Progressbar(q_wrap, maximum=100, length=140,
                                         style="quota.Horizontal.TProgressbar")
        self.quota_bar.pack(side="left")
        self.quota_lbl = tk.Label(q_wrap, text="（用一次后显示）", bg=CARD,
                                  font=("微软雅黑", 8), fg=TXT2)
        self.quota_lbl.pack(side="left", padx=(6, 0))
        self._tip(self.quota_bar, "Groq 今日剩余请求次数 / 上限（免费版约 2000次/天）。\n撞限额会临时报错，按时重置，不是永久停。")

        # 实时字幕识别引擎切换（本地 GPU ⇄ Groq 云端）
        eng = tk.Frame(c2_body, bg=CARD)
        eng.pack(fill="x", pady=(8, 0))
        tk.Label(eng, text="字幕引擎", bg=CARD, font=("微软雅黑", 9),
                 fg=TXT2, width=13, anchor="w").pack(side="left")
        self.engine_btn = tk.Button(eng, font=("微软雅黑", 9), relief="flat",
                                    fg="white", cursor="hand2", padx=12, pady=3,
                                    command=self._toggle_live_engine)
        self.engine_btn.pack(side="left")
        self._engine_hint = tk.Label(eng, text="", bg=CARD,
                                     font=("微软雅黑", 8), fg=TXT2)
        self._engine_hint.pack(side="left", padx=(8, 0))
        self._refresh_engine_btn()
        self._tip(self.engine_btn,
                  "统一控制【本地提取】和【实时字幕】两处的识别引擎（点一下切换）：\n"
                  "🖥️ 本地GPU = 用你的显卡跑 whisper(large-v3)，零网络延迟、免费、可离线、无文件大小限制（需独显）。\n"
                  "☁️ Groq云端 = 用 Groq API 识别，无显卡也能用，但走网络略慢、吃额度、大文件要分段。\n"
                  "本地提取：点识别即按此引擎；实时字幕：切换后下次开启生效。")

        # 按上次状态决定初始展开/收起
        if self.accounts_collapsed:
            self._c2_arrow.config(text="▶")
        else:
            c2_body.pack(fill="x", pady=(10, 0))

        # ── 卡片③：本地提取 ───────────────────────────────────
        c3 = card(outer)
        sec_title(c3, "📁 本地提取（视频 / 音频 / 截图）", VIOL)

        self.drop_zone = tk.Label(
            c3,
            text="📂 拖入文件，或点击此处浏览（可多选，拖入追加）",
            bg=FIELD, fg=TXT2,
            font=("微软雅黑", 9), relief="solid", bd=1,
            cursor="hand2", padx=8, pady=6,
        )
        self.drop_zone.pack(fill="x", pady=(0, 3))
        self.drop_zone.bind("<Button-1>", lambda e: self._browse_local_file())

        list_outer = tk.Frame(c3, bg=CARD)
        list_outer.pack(fill="x", pady=(0, 6))

        lb_wrap = tk.Frame(list_outer, bg=CARD)
        lb_wrap.pack(side="left", fill="both", expand=True)

        self.file_listbox = tk.Listbox(
            lb_wrap, height=4, font=("微软雅黑", 9),
            relief="solid", bd=1, bg=FIELD, fg=TXT,
            selectmode="single", activestyle="dotbox",
            selectbackground=SEL, selectforeground=TXT,
        )
        self.file_listbox.pack(side="left", fill="both", expand=True)

        lb_scroll = tk.Scrollbar(lb_wrap, orient="vertical", command=self.file_listbox.yview)
        lb_scroll.pack(side="right", fill="y")
        self.file_listbox.config(yscrollcommand=lb_scroll.set)

        ctrl = tk.Frame(list_outer, bg=CARD)
        ctrl.pack(side="right", padx=(6, 0), anchor="n", pady=1)
        _cb = dict(font=("微软雅黑", 9), relief="flat", cursor="hand2", width=3)
        up_b = tk.Button(ctrl, text="↑", command=self._move_up, bg="#C7D2FE", fg="#312E81", **_cb)
        up_b.pack(pady=(0, 2))
        dn_b = tk.Button(ctrl, text="↓", command=self._move_down, bg="#C7D2FE", fg="#312E81", **_cb)
        dn_b.pack(pady=(0, 6))
        rm_b = tk.Button(ctrl, text="✕", command=self._remove_selected, bg="#FEE2E2", fg=RED, **_cb)
        rm_b.pack()
        self._tip(up_b, "把选中的文件上移一位（影响识别顺序）")
        self._tip(dn_b, "把选中的文件下移一位")
        self._tip(rm_b, "从列表移除选中的文件")

        local_bottom = tk.Frame(c3, bg=CARD)
        local_bottom.pack(fill="x")
        clear_b = tk.Button(local_bottom, text="清空列表", command=self._clear_files,
                  bg=NEU, fg="white", font=("微软雅黑", 9),
                  relief="flat", cursor="hand2", padx=8, pady=4,
                  activebackground=NEU_H, activeforeground="white")
        clear_b.pack(side="left")
        self._tip(clear_b, "清空上方待识别的文件列表（不会删除原文件）")
        self.local_btn = tk.Button(
            local_bottom, text="🎙️ 识别文案", command=self._start_local_transcribe,
            bg=VIOL, fg="white", font=("微软雅黑", 9),
            relief="flat", cursor="hand2", padx=10, pady=4,
            activebackground=VIOL_H, activeforeground="white",
        )
        self.local_btn.pack(side="right")
        self._tip(self.local_btn, "把列表里的文件转成文字：\n视频/音频→语音识别；图片/截图→OCR。\n支持多文件批量，有进度条。")

        # ── 卡片④：捕获系统声音 / 画面 ─────────────────────────
        c_cap = card(outer)
        sec_title(c_cap, "🎧 捕获系统声音 / 画面", RED)

        capg = tk.Frame(c_cap, bg=CARD)
        capg.pack(fill="x")
        for col in range(3):
            capg.columnconfigure(col, weight=1)

        def cap_col(col, text, color, color_h, cmd, caption, tip):
            btn = tk.Button(capg, text=text, command=cmd, bg=color, fg="white",
                            font=("微软雅黑", 10, "bold"), relief="flat", cursor="hand2",
                            pady=7, activebackground=color_h, activeforeground="white")
            btn.grid(row=0, column=col, sticky="ew", padx=(0 if col == 0 else 6, 0))
            self._tip(btn, tip)   # 说明都在悬浮备注里，不再占用一行
            return btn

        self.record_btn = cap_col(
            0, "🎙️ 录音", "#0EA5E9", "#0284C7", self._toggle_record,
            "录声音 → 自动识别",
            "录电脑内部声音（不走麦克风，音质干净）。\n用法：点开始 → 播放视频 → 点停止 → 自动识别成文案。\n录音文件存到下方「保存到」文件夹，完成后自动打开该文件夹。\n适合：会员/充电视频拿文字。")
        self.live_btn = cap_col(
            1, "🎬 实时字幕", "#7C3AED", "#6D28D9", self._toggle_live,
            "实时悬浮字幕",
            "边播边出字幕，弹独立悬浮框：全屏可见、可拖动、拖边/拖角可调大小、⚙ 可调字号/字体/颜色/边框/透明度。\n低延迟引擎：智能断句(不切词)+本地 GPU 识别(RTX 显卡·零网络延迟·约0.1秒/句)，无显卡自动用 Groq 云端。\n停止后完整文稿在下方文案框，可复制/清洗/总结/存。多国语音自动识别。")
        self.screen_btn = cap_col(
            2, "🎥 录屏", "#DC2626", "#B91C1C", self._toggle_screen_record,
            "录完整 mp4",
            "录整个屏幕画面 + 系统声音，存成完整 mp4。\n用法：点开始 → 播放 → 停止 → 自动合并保存到下方「保存到」文件夹（完成自动打开），并加入上方列表可识别。\n画质在下方「录屏画质」选；有 N卡自动用显卡编码(NVENC)省CPU。\n适合：完整存档会员视频。")

        q_row = tk.Frame(c_cap, bg=CARD)
        q_row.pack(fill="x", pady=(10, 0))
        tk.Label(q_row, text="录屏画质：", bg=CARD, font=("微软雅黑", 9), fg=TXT2).pack(side="left")
        self.screen_q_var = tk.StringVar(value=self.screen_quality)
        q_box = ttk.Combobox(q_row, textvariable=self.screen_q_var,
                             values=list(SCREEN_Q.keys()), state="readonly",
                             width=18, font=("微软雅黑", 9))
        q_box.pack(side="left")
        def _on_q(_e=None):
            self.screen_quality = self.screen_q_var.get()
            self._save_config()
        q_box.bind("<<ComboboxSelected>>", _on_q)
        tk.Label(q_row, text="  帧率越高越流畅，越吃资源/文件越大", bg=CARD,
                 font=("微软雅黑", 8), fg=HINT).pack(side="left")
        self._tip(q_box, "录屏帧率/清晰度。\n有 N卡时高档位自动用显卡编码(NVENC)，几乎不占CPU。\n流畅=省资源；超清=最丝滑但最吃资源。")

        rd_row = tk.Frame(c_cap, bg=CARD)
        rd_row.pack(fill="x", pady=(6, 0))
        tk.Label(rd_row, text="保存到：", bg=CARD, font=("微软雅黑", 9), fg=TXT2).pack(side="left")
        self.record_dir_label = tk.Label(
            rd_row, text=self.record_dir, bg=CARD, font=("微软雅黑", 9),
            fg=BLUE, cursor="hand2")
        self.record_dir_label.pack(side="left")
        self.record_dir_label.bind("<Button-1>", self._choose_record_dir)
        tk.Label(rd_row, text="  点击修改 · 完成后自动打开此文件夹", bg=CARD,
                 font=("微软雅黑", 8), fg=HINT).pack(side="left")

        # ── 进度条 + 状态 ──────────────────────────────────────
        prog_wrap = tk.Frame(outer, bg=BG)
        prog_wrap.pack(fill="x", pady=(0, 8))
        style = ttk.Style()
        style.configure("app.Horizontal.TProgressbar",
                        troughcolor="#E0E7FF", background=VIOL)
        self.progress_var = tk.DoubleVar()
        self.progress = ttk.Progressbar(prog_wrap, variable=self.progress_var,
                                         maximum=100, style="app.Horizontal.TProgressbar")
        self.progress.pack(fill="x")
        self.status_var = tk.StringVar(value="⏳ 正在检查运行环境，请稍候...")
        tk.Label(prog_wrap, textvariable=self.status_var, bg=BG,
                 font=("微软雅黑", 9), fg=TXT2,
                 wraplength=532, justify="left").pack(anchor="w", pady=(4, 0))

        # ── 卡片④：提取的文案 ────────────────────────────────
        c4 = card(outer, expand=True)

        txt_hdr = tk.Frame(c4, bg=CARD)
        txt_hdr.pack(fill="x", pady=(0, 6))
        tk.Frame(txt_hdr, bg=EME, width=4, height=17).pack(side="left", padx=(0, 8))
        tk.Label(txt_hdr, text="📝 提取的文案", bg=CARD,
                 font=("微软雅黑", 10, "bold"), fg=TXT).pack(side="left")
        btf = tk.Frame(txt_hdr, bg=CARD)
        btf.pack(side="right")
        _tb = dict(fg="white", font=("微软雅黑", 8), relief="flat",
                   cursor="hand2", pady=4, activeforeground="white")
        self.srt_btn = tk.Button(btf, text="📄 导出", command=self._export_srt,
                                 bg="#CBD5E1", state="disabled", activebackground=EME_H,
                                 disabledforeground="white", **_tb)
        self.obs_btn = tk.Button(btf, text="📥 存库", command=self._save_to_obsidian,
                                 bg=BLUE, activebackground=BLUE_H, **_tb)
        self.clean_btn = tk.Button(btf, text="✨ 清洗", command=self._clean_text,
                                   bg=VIOL, activebackground=VIOL_H, **_tb)
        self.sum_btn = tk.Button(btf, text="📝 总结", command=self._summarize,
                                 bg=EME, activebackground=EME_H, **_tb)
        copy_b = tk.Button(btf, text="📋 复制", command=self._copy_text,
                           bg=NEU, activebackground=NEU_H, **_tb)
        for i, b in enumerate((self.srt_btn, self.obs_btn, self.clean_btn, self.sum_btn, copy_b)):
            b.grid(row=0, column=i, padx=2, sticky="ew")
            btf.columnconfigure(i, weight=1, uniform="txtbtn")
        self._tip(self.srt_btn, "导出带时间戳的 SRT 字幕文件（识别完成后才可用）。")
        self._tip(self.obs_btn, "把文案框内容存进 Obsidian 知识库的「视频文案」文件夹，自动同步手机。")
        self._tip(self.clean_btn, "AI 清洗：去掉「嗯啊这个」口水词、补标点、分段，让转写更干净。需 Groq Key。")
        self._tip(self.sum_btn, "AI 快速总结：主旨 + 大纲，插到文案顶部。再点会替换旧摘要。需 Groq Key。")
        self._tip(copy_b, "把文案框里的全部文字复制到剪贴板。")

        self.text_area = scrolledtext.ScrolledText(
            c4, font=("微软雅黑", 9), relief="solid", bd=1,
            bg=FIELD, fg=TXT, insertbackground=TXT, wrap="word",
            height=14, state="disabled")
        self.text_area.pack(fill="both", expand=True)

    def _on_type_change(self):
        if self.download_type.get() == "audio":
            self.quality_box.config(state="disabled")
            self.quality_var.set("最高音质")
            self.fetch_btn.config(state="disabled")
        else:
            self.quality_box.config(state="readonly")
            self.quality_var.set("自动最高画质")
            self.fetch_btn.config(state="normal")

    def _save_groq_key(self, event=None):
        self.groq_api_key = self.groq_key_var.get().strip()
        self._save_config()

    # ── 本地文件拖放 / 浏览 ───────────────────────────────────
    def _setup_dnd(self):
        if not _HAS_DND:
            self.drop_zone.config(text="📂 点击此处浏览选择文件（拖放库未安装）")
            return
        try:
            self.root.drop_target_register(DND_FILES)
            self.root.dnd_bind("<<Drop>>", self._on_dnd_drop)
        except Exception as e:
            self.drop_zone.config(text=f"📂 点击此处浏览（拖放注册失败：{e}）")

    def _on_dnd_drop(self, event):
        paths = self.root.tk.splitlist(event.data)
        new = [p for p in paths if os.path.isfile(p) and p not in self.local_file_paths]
        if new:
            self.local_file_paths.extend(new)
            self._refresh_file_list()

    def _browse_local_file(self):
        paths = filedialog.askopenfilenames(
            title="选择文件（视频 / 音频 / 图片截图，可多选）",
            filetypes=[
                ("所有支持的文件",
                 "*.mp4 *.mkv *.avi *.mov *.wmv *.flv *.ts "
                 "*.mp3 *.wav *.m4a *.ogg *.flac *.aac *.wma *.opus "
                 "*.png *.jpg *.jpeg *.webp *.bmp *.gif"),
                ("视频文件", "*.mp4 *.mkv *.avi *.mov *.wmv *.flv *.ts *.m2ts"),
                ("音频文件", "*.mp3 *.wav *.m4a *.ogg *.flac *.aac *.wma *.opus"),
                ("图片/截图", "*.png *.jpg *.jpeg *.webp *.bmp *.gif"),
                ("所有文件", "*.*"),
            ],
        )
        if paths:
            new = [p for p in paths if p not in self.local_file_paths]
            self.local_file_paths.extend(new)
            self._refresh_file_list()

    def _refresh_file_list(self):
        self.file_listbox.delete(0, "end")
        for i, path in enumerate(self.local_file_paths, 1):
            self.file_listbox.insert("end", f"{i}. {os.path.basename(path)}")

    def _move_up(self):
        sel = self.file_listbox.curselection()
        if not sel or sel[0] == 0:
            return
        i = sel[0]
        self.local_file_paths[i - 1], self.local_file_paths[i] = (
            self.local_file_paths[i], self.local_file_paths[i - 1])
        self._refresh_file_list()
        self.file_listbox.selection_set(i - 1)

    def _move_down(self):
        sel = self.file_listbox.curselection()
        if not sel or sel[0] >= len(self.local_file_paths) - 1:
            return
        i = sel[0]
        self.local_file_paths[i], self.local_file_paths[i + 1] = (
            self.local_file_paths[i + 1], self.local_file_paths[i])
        self._refresh_file_list()
        self.file_listbox.selection_set(i + 1)

    def _remove_selected(self):
        sel = self.file_listbox.curselection()
        if not sel:
            return
        i = sel[0]
        self.local_file_paths.pop(i)
        self._refresh_file_list()
        if self.local_file_paths:
            self.file_listbox.selection_set(min(i, len(self.local_file_paths) - 1))

    def _clear_files(self):
        self.local_file_paths = []
        self._refresh_file_list()

    # ── 实时字幕（环回滚动分块 + Groq 实时识别，多国语音）──
    def _toggle_live(self):
        if self.live_on:
            self._stop_live()
        else:
            self._start_live()

    def _start_live(self):
        # 决定引擎：本地 GPU 可用且未被强制云端 → 走本地（零网络延迟）
        local_ok = (self.live_engine != "groq") and self._local_engine_possible()
        if not local_ok and not self.groq_api_key:
            messagebox.showwarning("需要 Groq Key 或本地 GPU",
                                   "实时字幕需要 Groq API Key（云端识别），"
                                   "或安装本地 whisper + 独显（零延迟）。")
            return
        self._live_use_local = local_ok
        self._live_lang = None          # 每次开字幕重新锁定语言
        try:
            import soundcard, numpy  # noqa
        except ImportError:
            self.set_status("⏳ 首次使用，安装录音组件中…")
            try:
                subprocess.check_call(
                    [sys.executable, "-m", "pip", "install", "-q", "soundcard", "numpy"],
                    creationflags=subprocess.CREATE_NO_WINDOW)
            except Exception as e:
                messagebox.showerror("安装失败", f"录音组件安装失败：{e}")
                return
        import queue
        self._live_q = queue.Queue()
        self._live_results = {}        # seq -> 转写文本，用于有序输出
        self._live_seq = 0             # 下一个录音片段的序号
        self._live_next_emit = 0       # 下一个该显示的序号
        self._live_lock = threading.Lock()
        self.live_on = True
        self.live_btn.config(text="⏹ 停止字幕", bg="#16A34A", activebackground="#15803D")
        self._set_text("")
        self._overlay_lines = []
        self._create_caption_overlay()
        if self._live_use_local:
            self.set_status("🎬 实时字幕启动中…（本地 GPU 引擎加载模型，约几秒）")
        else:
            self.set_status("🎬 实时字幕中…（Groq 云端识别；悬浮框可拖动）")
        threading.Thread(target=self._live_warmup, daemon=True).start()   # 预热引擎
        threading.Thread(target=self._live_recorder, daemon=True).start()
        for _ in range(3):             # 3 个转写线程（本地用锁串行、云端并行）
            threading.Thread(target=self._live_transcriber, daemon=True).start()

    def _refresh_engine_btn(self):
        """根据当前引擎刷新切换按钮的文字/颜色。"""
        b = getattr(self, "engine_btn", None)
        if b is None:
            return
        if self.live_engine == "groq":
            b.config(text="☁️ Groq 云端", bg="#3B82F6", activebackground="#2563EB")
            hint = "无显卡也可用·走网络·吃额度"
        else:
            b.config(text="🖥️ 本地 GPU", bg="#7C3AED", activebackground="#6D28D9")
            hint = "用显卡·零延迟·免费离线"
        h = getattr(self, "_engine_hint", None)
        if h is not None:
            h.config(text=hint)

    def _toggle_live_engine(self):
        """在 本地GPU(auto) ⇄ Groq云端 之间切换，下次开字幕生效。"""
        self.live_engine = "groq" if self.live_engine != "groq" else "auto"
        self._save_config()
        self._refresh_engine_btn()
        if self.live_on:
            self.set_status("ℹ️ 字幕引擎已切换，停止后重新开启实时字幕即可生效")

    def _local_engine_possible(self):
        """快速判断本地 whisper + CUDA 是否可用（不加载模型）。"""
        try:
            import importlib.util
            if importlib.util.find_spec("faster_whisper") is None:
                return False
            import ctranslate2
            return ctranslate2.get_cuda_device_count() > 0
        except Exception:
            return False

    def _live_warmup(self):
        """预热引擎：本地→加载模型并跑一遍空音频；云端→建好 TLS 连接。"""
        try:
            if self._live_use_local:
                m = self._get_local_whisper()
                if m is not None:
                    import numpy as np
                    list(m.transcribe(np.zeros(16000, "float32"),
                                      language="en", beam_size=1)[0])
                    self.root.after(0, lambda: self.set_status(
                        f"🎬 实时字幕中…（本地 {self._whisper_device} 识别·"
                        f"{self.live_model}·零网络延迟）"))
                    return
                self._live_use_local = False    # 本地加载失败→回退云端
            import io, wave
            buf = io.BytesIO()
            w = wave.open(buf, "wb"); w.setnchannels(1); w.setsampwidth(2)
            w.setframerate(16000); w.writeframes(b"\x00" * 16000); w.close()
            self._groq_transcribe_bytes(buf.getvalue())
        except Exception:
            pass

    # ── 本地 whisper（GPU/CPU）引擎 ──
    def _ensure_cuda_dlls(self):
        """把 pip 装的 CUDA 运行库用全路径预加载，解决 CTranslate2 按名找不到 DLL。"""
        if self._cuda_dll_done:
            return
        self._cuda_dll_done = True
        try:
            import os, ctypes, importlib.util
            spec = importlib.util.find_spec("nvidia")
            if spec is None or not spec.submodule_search_locations:
                return
            dirs = []
            for root in spec.submodule_search_locations:
                for sub in ("cublas/bin", "cudnn/bin", "cuda_runtime/bin"):
                    p = os.path.join(root, *sub.split("/"))
                    if os.path.isdir(p):
                        dirs.append(p); os.add_dll_directory(p)
            for name in ("cudart64_12.dll", "cublasLt64_12.dll",
                         "cublas64_12.dll", "cudnn64_9.dll"):
                for d in dirs:
                    c = os.path.join(d, name)
                    if os.path.exists(c):
                        try:
                            ctypes.WinDLL(c)
                        except Exception:
                            pass
                        break
        except Exception:
            pass

    def _get_local_whisper(self):
        """懒加载本地 whisper 模型（线程安全），优先 GPU、失败退 CPU。"""
        if self._whisper_model is not None:
            return self._whisper_model
        if self._whisper_failed:
            return None
        with self._whisper_lock:
            if self._whisper_model is not None:
                return self._whisper_model
            if self._whisper_failed:
                return None
            try:
                self._ensure_cuda_dlls()
                from faster_whisper import WhisperModel
                name = self.live_model or "small"
                try:
                    m = WhisperModel(name, device="cuda", compute_type="int8_float16")
                    self._whisper_device = "GPU"
                except Exception:
                    m = WhisperModel(name, device="cpu", compute_type="int8")
                    self._whisper_device = "CPU"
                self._whisper_model = m
                return m
            except Exception:
                self._whisper_failed = True
                return None

    def _local_transcribe(self, mono):
        """本地转写一段 float32 音频，返回文本；不可用返回 None（触发回退）。"""
        m = self._get_local_whisper()
        if m is None:
            return None
        # 语言：手动指定优先；auto 模式用首段锁定的语言，避免短片段反复误判
        if self.live_language and self.live_language != "auto":
            lang = self.live_language
        else:
            lang = self._live_lang
        # 中文加提示词：偏简体中文 + 带标点，明显提准
        prompt = "以下是普通话的句子，请用简体中文。" if lang == "zh" else None
        with self._whisper_lock:
            segs, info = m.transcribe(
                mono, language=lang, beam_size=max(1, int(self.live_beam)),
                vad_filter=False, condition_on_previous_text=False,
                initial_prompt=prompt)
            text = "".join(s.text for s in segs).strip()
            # auto 模式：首次检测到高置信语言就锁定，后续片段复用
            if (self.live_language == "auto" and self._live_lang is None
                    and getattr(info, "language_probability", 0) >= 0.6):
                self._live_lang = info.language
            return text

    def _local_transcribe_file(self, audio_path, on_progress=None):
        """本地 GPU/CPU 转写整个音频文件，返回 (text, segs)；不可用返回 None。
        与实时字幕共用同一模型；支持中断(self._cancel)与进度回调。"""
        m = self._get_local_whisper()
        if m is None:
            return None
        lang = self.live_language if (self.live_language and self.live_language != "auto") else None
        prompt = "以下是普通话的句子，请用简体中文。" if lang == "zh" else None
        with self._whisper_lock:
            segs_gen, info = m.transcribe(
                audio_path, language=lang, beam_size=max(1, int(self.live_beam)),
                vad_filter=True, condition_on_previous_text=True,
                initial_prompt=prompt)
            dur = getattr(info, "duration", 0) or 0
            seglist, parts = [], []
            for s in segs_gen:
                if self._cancel:                       # 支持「停止识别」中断
                    break
                seglist.append((s.start, s.end, s.text.strip()))
                parts.append(s.text)
                if on_progress and dur:
                    on_progress(min(1.0, s.end / dur))
            text = "".join(parts).strip()
        return text, seglist

    def _stop_live(self):
        self.live_on = False
        self._destroy_caption_overlay()
        self.live_btn.config(text="🎬 实时字幕", bg="#7C3AED", activebackground="#6D28D9")
        self.set_status("✅ 实时字幕已停止，文稿在下方（可复制 / 清洗 / 总结 / 存Obsidian）")

    # ── 实时字幕悬浮框（置顶，全屏可见，可拖动，样式可调）──
    def _create_caption_overlay(self):
        ov = tk.Toplevel(self.root)
        ov.overrideredirect(True)
        ov.attributes("-topmost", True)
        bg = self.ov["bg"]
        ov.configure(bg=self.ov["border"])         # 外层=边框色

        inner = tk.Frame(ov, bg=bg)                # 内层=内容，留出边框
        inner.pack(fill="both", expand=True, padx=3, pady=3)

        bar = tk.Frame(inner, bg=bg)
        bar.pack(fill="x")
        tk.Label(bar, text="🎬 实时字幕  （拖边可调大小）", bg=bg, fg="#7dd3fc",
                 font=("微软雅黑", 9)).pack(side="left", padx=(12, 0), pady=2)
        close = tk.Label(bar, text="✕ 停止", bg=bg, fg="#f87171",
                         font=("微软雅黑", 9), cursor="hand2")
        close.pack(side="right", padx=10, pady=2)
        close.bind("<Button-1>", lambda e: self._stop_live())
        gear = tk.Label(bar, text="⚙ 设置", bg=bg, fg="#9ca3af",
                        font=("微软雅黑", 9), cursor="hand2")
        gear.pack(side="right", padx=4, pady=2)
        gear.bind("<Button-1>", lambda e: self._open_overlay_settings())

        lbl = tk.Label(inner, text="（等待声音…播放视频即可）", bg=bg, fg=self.ov["fg"],
                       wraplength=400, justify="left", anchor="w")
        lbl.pack(fill="both", expand=True, padx=16, pady=(2, 10))

        # ── 边缘检测 + 拖动/缩放 ──
        EDGE = 8

        def _zone(e):
            x = e.x_root - ov.winfo_rootx()
            y = e.y_root - ov.winfo_rooty()
            w, h = ov.winfo_width(), ov.winfo_height()
            return (x < EDGE, x > w - EDGE, y < EDGE, y > h - EDGE)  # l,r,t,b

        def _on_motion(e):
            l, r, t, b = _zone(e)
            if (l and t) or (r and b):
                cur = "size_nw_se"
            elif (r and t) or (l and b):
                cur = "size_ne_sw"
            elif l or r:
                cur = "sb_h_double_arrow"
            elif t or b:
                cur = "sb_v_double_arrow"
            else:
                cur = "fleur"
            try:
                ov.config(cursor=cur)
            except Exception:
                ov.config(cursor="")

        def _on_press(e):
            ov._sx, ov._sy = e.x_root, e.y_root
            ov._sw, ov._sh = ov.winfo_width(), ov.winfo_height()
            ov._ox, ov._oy = ov.winfo_x(), ov.winfo_y()
            ov._zone = _zone(e)

        def _on_drag(e):
            dx = e.x_root - ov._sx
            dy = e.y_root - ov._sy
            l, r, t, b = ov._zone
            if not any((l, r, t, b)):              # 中间→移动
                nx, ny = ov._ox + dx, ov._oy + dy
                ov.geometry(f"+{nx}+{ny}")
                self.ov["x"], self.ov["y"] = nx, ny
                return
            nw, nh, nx, ny = ov._sw, ov._sh, ov._ox, ov._oy
            if r:
                nw = max(220, ov._sw + dx)
            if b:
                nh = max(60, ov._sh + dy)
            if l:
                nw = max(220, ov._sw - dx); nx = ov._ox + (ov._sw - nw)
            if t:
                nh = max(60, ov._sh - dy); ny = ov._oy + (ov._sh - nh)
            ov.geometry(f"{nw}x{nh}+{nx}+{ny}")
            self.ov["width"], self.ov["height"] = nw, nh
            self.ov["x"], self.ov["y"] = nx, ny
            try:
                self._overlay_lbl.config(wraplength=nw - 32)
            except Exception:
                pass

        for wdg in (ov, inner, bar, lbl):
            wdg.bind("<Motion>", _on_motion)
            wdg.bind("<Button-1>", _on_press)
            wdg.bind("<B1-Motion>", _on_drag)

        self._overlay = ov
        self._overlay_inner = inner
        self._overlay_bar = bar
        self._overlay_lbl = lbl
        self._apply_overlay_style()

    def _apply_overlay_style(self):
        ov = self._overlay
        if ov is None:
            return
        o = self.ov
        sw, sh = ov.winfo_screenwidth(), ov.winfo_screenheight()
        w = int(o["width"]) if o["width"] and o["width"] > 0 else int(sw * 0.7)
        h = int(o["height"])
        x = int(o["x"]) if o["x"] is not None and o["x"] >= 0 else (sw - w) // 2
        y = int(o["y"]) if o["y"] is not None and o["y"] >= 0 else sh - h - 90
        ov.geometry(f"{w}x{h}+{x}+{y}")
        try:
            ov.attributes("-alpha", max(0.2, min(1.0, o["alpha"] / 100.0)))
        except Exception:
            pass
        ov.configure(bg=o["border"])               # 边框色
        self._overlay_inner.configure(bg=o["bg"])
        self._overlay_bar.configure(bg=o["bg"])
        for c in self._overlay_bar.winfo_children():
            try:
                c.configure(bg=o["bg"])
            except Exception:
                pass
        self._overlay_lbl.configure(
            bg=o["bg"], fg=o["fg"], wraplength=w - 32,
            font=(o["font_family"], int(o["font_size"]), "bold"))

    def _destroy_caption_overlay(self):
        ov = self._overlay
        if ov is not None:
            try:
                ov.destroy()
            except Exception:
                pass
        self._overlay = None
        self._save_config()       # 记住位置/样式

    def _update_overlay(self, line):
        if self._overlay is None:
            return
        self._overlay_lines.append(line)
        n = max(1, int(self.ov["lines"]))
        self._overlay_lines = self._overlay_lines[-n:]
        try:
            self._overlay_lbl.config(text="\n".join(self._overlay_lines))
        except Exception:
            pass

    def _open_overlay_settings(self):
        if self._overlay is None:
            return
        from tkinter import colorchooser
        sw = self._overlay.winfo_screenwidth()
        dlg = tk.Toplevel(self.root)
        dlg.title("字幕悬浮框设置")
        dlg.attributes("-topmost", True)
        dlg.geometry("340x430")
        dlg.configure(bg="white")

        def slider(label, key, lo, hi, default):
            row = tk.Frame(dlg, bg="white"); row.pack(fill="x", padx=16, pady=5)
            tk.Label(row, text=label, width=6, anchor="w", bg="white").pack(side="left")
            init = int(self.ov[key]) if self.ov[key] else default
            var = tk.IntVar(value=init)
            def on(v):
                self.ov[key] = int(float(v)); self._apply_overlay_style()
            tk.Scale(row, from_=lo, to=hi, orient="horizontal", variable=var,
                     command=on, bg="white", highlightthickness=0).pack(
                side="left", fill="x", expand=True)

        slider("字号", "font_size", 10, 48, 17)
        slider("行数", "lines", 1, 6, 3)
        slider("宽度", "width", 400, sw, int(sw * 0.7))
        slider("高度", "height", 60, 500, 120)
        slider("透明度", "alpha", 30, 100, 88)

        # 字体
        frow = tk.Frame(dlg, bg="white"); frow.pack(fill="x", padx=16, pady=5)
        tk.Label(frow, text="字体", width=6, anchor="w", bg="white").pack(side="left")
        fam = ttk.Combobox(frow, values=["微软雅黑", "黑体", "宋体", "楷体", "Arial"],
                           state="readonly")
        fam.set(self.ov["font_family"]); fam.pack(side="left", fill="x", expand=True)
        fam.bind("<<ComboboxSelected>>",
                 lambda e: (self.ov.update(font_family=fam.get()), self._apply_overlay_style()))

        # 颜色
        crow = tk.Frame(dlg, bg="white"); crow.pack(fill="x", padx=16, pady=10)
        bg_btn = tk.Button(crow, text="背景色", bg=self.ov["bg"], fg="white", width=8)
        fg_btn = tk.Button(crow, text="字体色", bg=self.ov["fg"], fg="black", width=8)
        bd_btn = tk.Button(crow, text="边框色", bg=self.ov["border"], fg="white", width=8)
        def pick_bg():
            c = colorchooser.askcolor(self.ov["bg"], parent=dlg)[1]
            if c:
                self.ov["bg"] = c; bg_btn.config(bg=c); self._apply_overlay_style()
        def pick_fg():
            c = colorchooser.askcolor(self.ov["fg"], parent=dlg)[1]
            if c:
                self.ov["fg"] = c; fg_btn.config(bg=c); self._apply_overlay_style()
        def pick_bd():
            c = colorchooser.askcolor(self.ov["border"], parent=dlg)[1]
            if c:
                self.ov["border"] = c; bd_btn.config(bg=c); self._apply_overlay_style()
        bg_btn.config(command=pick_bg); fg_btn.config(command=pick_fg); bd_btn.config(command=pick_bd)
        bg_btn.pack(side="left", padx=(0, 8)); fg_btn.pack(side="left", padx=(0, 8)); bd_btn.pack(side="left")

        def done():
            self._save_config(); dlg.destroy()
        tk.Button(dlg, text="保存并关闭", command=done, bg="#10B981", fg="white",
                  relief="flat", padx=12, pady=5).pack(pady=14)

    def _live_recorder(self):
        """VAD 断句录音：在自然停顿处切，不切词；静音不发 API。"""
        import soundcard as sc, numpy as np
        from collections import deque
        SR = 16000
        FRAME = int(SR * 0.15)     # 0.15 秒采集粒度，反应更快
        SIL_THRESH = 0.012         # 静音判定阈值
        SIL_HANG   = 0.3           # 说话后连续静音 0.3 秒 → 断句（越小越跟手）
        MIN_SEG    = 0.5           # 最短片段（秒），过滤杂音/太短识别不准
        MAX_SEG    = 6.0           # 最长片段（秒），连续说话也强制断句保证不滞后
        PREROLL    = 2             # 词头预录帧数(~0.3s)，避免开口第一个音被切掉
        try:
            spk = sc.default_speaker()
            mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
            with mic.recorder(samplerate=SR, channels=1) as rec:
                seg, seg_dur, sil_run = [], 0.0, 0.0
                pre = deque(maxlen=PREROLL)        # 最近的静音帧，作词头预录
                while self.live_on:
                    mono = rec.record(numframes=FRAME)[:, 0]
                    level = float(np.abs(mono).max())
                    if level >= SIL_THRESH:
                        if not seg and pre:          # 开口：把预录的词头补在前面
                            seg.extend(pre); seg_dur += len(pre) * FRAME / SR; pre.clear()
                        seg.append(mono.copy()); seg_dur += FRAME / SR; sil_run = 0.0
                    elif seg:                       # 已在说话，带上静音帧让词尾更完整
                        seg.append(mono.copy()); seg_dur += FRAME / SR; sil_run += FRAME / SR
                    else:                           # 静音中：滚动留作下次词头
                        pre.append(mono.copy())
                    flush = seg and ((sil_run >= SIL_HANG and seg_dur >= MIN_SEG)
                                     or seg_dur >= MAX_SEG)
                    if flush:
                        self._enqueue_live_segment(np.concatenate(seg), SR)
                        seg, seg_dur, sil_run = [], 0.0, 0.0
                if seg and seg_dur >= MIN_SEG:      # 停止时把剩余片段也发出去
                    self._enqueue_live_segment(np.concatenate(seg), SR)
        except Exception as e:
            self.live_on = False
            self.set_status(f"❌ 实时录音失败：{e}")
            self.root.after(0, lambda: self.live_btn.config(
                text="🎬 实时字幕", bg="#7C3AED", activebackground="#6D28D9"))

    def _enqueue_live_segment(self, mono, sr):
        """把一段语音(float32 数组)分配序号后入队，本地引擎直接吃数组、免编码。"""
        import numpy as np
        with self._live_lock:
            seq = self._live_seq
            self._live_seq += 1
        self._live_q.put((seq, np.ascontiguousarray(mono, dtype="float32"), sr))

    def _encode_wav(self, mono, sr):
        """float32 数组 → WAV 字节（仅云端引擎需要）。"""
        import numpy as np, io, wave
        ints = (np.clip(mono, -1, 1) * 32767).astype("<i2")
        buf = io.BytesIO()
        w = wave.open(buf, "wb")
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes(ints.tobytes()); w.close()
        return buf.getvalue()

    def _live_transcriber(self):
        """转写 + 按序号有序输出。本地引擎走 GPU，失败自动回退云端。"""
        while self.live_on or (self._live_q and not self._live_q.empty()):
            try:
                seq, mono, sr = self._live_q.get(timeout=0.4)
            except Exception:
                continue
            text = ""
            try:
                if self._live_use_local:
                    text = self._local_transcribe(mono)
                    if text is None:               # 本地不可用→改走云端
                        self._live_use_local = False
                        text = ""
                if not self._live_use_local:
                    text = self._groq_transcribe_bytes(self._encode_wav(mono, sr))
            except Exception:
                text = ""
            with self._live_lock:
                self._live_results[seq] = text or ""
                while self._live_next_emit in self._live_results:
                    t = self._live_results.pop(self._live_next_emit)
                    self._live_next_emit += 1
                    if t:
                        self._append_text_line(t)

    def _get_groq_session(self):
        """持久 HTTP 连接（keep-alive）：复用 TLS，避免每句都重新握手，大幅降延迟。"""
        s = getattr(self, "_groq_session", None)
        if s is None:
            import requests
            from requests.adapters import HTTPAdapter
            s = requests.Session()
            ad = HTTPAdapter(pool_connections=4, pool_maxsize=4, max_retries=0)
            s.mount("https://", ad)
            self._groq_session = s
        return s

    def _groq_transcribe_bytes(self, wav_bytes):
        """把一段 WAV 字节发给 Groq 实时转写，自动检测语言，返回纯文本"""
        resp = self._get_groq_session().post(
            "https://api.groq.com/openai/v1/audio/transcriptions",
            headers={"Authorization": f"Bearer {self.groq_api_key}"},
            files={"file": ("chunk.wav", wav_bytes, "audio/wav")},
            data={"model": "whisper-large-v3-turbo", "response_format": "text"},
            timeout=30,
        )
        self._update_groq_quota(resp.headers)
        if resp.status_code == 200:
            return resp.text.strip()
        return ""

    def _append_text_line(self, line):
        def _do():
            self.text_area.config(state="normal")
            cur = self.text_area.get("1.0", "end").strip()
            self.text_area.insert("end", ("\n" if cur else "") + line)
            self.text_area.see("end")
            self.text_area.config(state="disabled")
            self._update_overlay(line)          # 同步更新悬浮框
        self.root.after(0, _do)

    def _choose_record_dir(self, _e=None):
        d = filedialog.askdirectory(initialdir=self.record_dir or self.save_path)
        if d:
            self.record_dir = d
            self.record_dir_label.config(text=d if len(d) < 50 else "..." + d[-47:])
            self._save_config()

    def _open_folder(self, path):
        try:
            os.makedirs(path, exist_ok=True)
            self.root.after(0, lambda: os.startfile(path))
        except Exception:
            pass

    # ── 录屏（ffmpeg 录画面 + soundcard 录系统声音 → 合并）──
    def _toggle_screen_record(self):
        if self.screen_recording:
            self._stop_screen_record()
        else:
            self._start_screen_record()

    def _start_screen_record(self):
        try:
            import soundcard, numpy  # noqa
        except ImportError:
            self.set_status("⏳ 首次录屏，安装录音组件中…")
            try:
                subprocess.check_call(
                    [sys.executable, "-m", "pip", "install", "-q", "soundcard", "numpy"],
                    creationflags=subprocess.CREATE_NO_WINDOW)
            except Exception as e:
                messagebox.showerror("安装失败", f"组件安装失败：{e}")
                return
        ffmpeg_exe = self.ffmpeg_path or "ffmpeg"
        tmp = tempfile.gettempdir()
        self._screen_vid = os.path.join(tmp, "screen_video.mp4")
        self._screen_aud = os.path.join(tmp, "screen_audio.wav")
        # 按所选画质构建编码参数；有 N卡用 NVENC（省CPU），否则 libx264
        fps, q = SCREEN_Q.get(self.screen_quality, (24, 23))
        if self._nvenc_available(ffmpeg_exe):
            venc = ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr",
                    "-cq", str(q), "-pix_fmt", "yuv420p"]
            self._enc_name = "显卡NVENC"
        else:
            venc = ["-c:v", "libx264", "-preset", "ultrafast",
                    "-crf", str(q), "-pix_fmt", "yuv420p"]
            self._enc_name = "CPU x264"
        try:
            self._screen_proc = subprocess.Popen(
                [ffmpeg_exe, "-y", "-f", "gdigrab", "-framerate", str(fps),
                 "-i", "desktop"] + venc + [self._screen_vid],
                stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        except Exception as e:
            messagebox.showerror("录屏启动失败", str(e))
            return
        self.screen_recording = True
        self.screen_btn.config(text="⏹ 停止录屏", bg="#16A34A", activebackground="#15803D")
        self.set_status(f"🎥 录屏中…（{self.screen_quality} · {self._enc_name}，录完点「停止录屏」）")
        threading.Thread(target=self._screen_audio_loop, args=(self._screen_aud,), daemon=True).start()

    def _nvenc_available(self, ffmpeg_exe):
        if self._has_nvenc is not None:
            return self._has_nvenc
        try:
            r = subprocess.run([ffmpeg_exe, "-hide_banner", "-encoders"],
                               capture_output=True, text=True, errors="ignore",
                               creationflags=subprocess.CREATE_NO_WINDOW)
            self._has_nvenc = "h264_nvenc" in (r.stdout + r.stderr)
        except Exception:
            self._has_nvenc = False
        return self._has_nvenc

    def _screen_audio_loop(self, path):
        import soundcard as sc
        import numpy as np
        import wave
        try:
            spk = sc.default_speaker()
            mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
            w = wave.open(path, "wb")
            w.setnchannels(2); w.setsampwidth(2); w.setframerate(44100)
            with mic.recorder(samplerate=44100, channels=2) as rec:
                while self.screen_recording:
                    data = rec.record(numframes=4096)
                    ints = (np.clip(data, -1, 1) * 32767).astype("<i2")
                    w.writeframes(ints.tobytes())
            w.close()
        except Exception as e:
            self.set_status(f"⚠️ 录屏声音出错：{e}")

    def _stop_screen_record(self):
        self.screen_recording = False     # 停止音频线程
        self.screen_btn.config(text="🎥 录屏", bg="#DC2626", activebackground="#B91C1C",
                               state="disabled")
        self.set_status("⏳ 正在合并画面与声音…")
        threading.Thread(target=self._finalize_screen_record, daemon=True).start()

    def _finalize_screen_record(self):
        import datetime
        ffmpeg_exe = self.ffmpeg_path or "ffmpeg"
        try:
            # 优雅停止 ffmpeg：发 q，等它写完 mp4
            try:
                self._screen_proc.communicate(input=b"q", timeout=15)
            except Exception:
                try:
                    self._screen_proc.terminate()
                except Exception:
                    pass
            time.sleep(0.8)   # 等音频线程收尾写完 wav
            save_dir = self.record_dir if self.record_dir else self.save_path
            os.makedirs(save_dir, exist_ok=True)
            out = os.path.join(save_dir,
                               f"录屏_{datetime.datetime.now():%Y%m%d_%H%M%S}.mp4")
            if not os.path.exists(self._screen_vid):
                self.set_status("❌ 录屏失败：没有画面文件")
                return
            has_audio = os.path.exists(self._screen_aud) and os.path.getsize(self._screen_aud) > 1000
            if has_audio:
                cmd = [ffmpeg_exe, "-y", "-i", self._screen_vid, "-i", self._screen_aud,
                       "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", out]
            else:
                cmd = [ffmpeg_exe, "-y", "-i", self._screen_vid, "-c:v", "copy", out]
            r = subprocess.run(cmd, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            if r.returncode != 0 or not os.path.exists(out):
                err = r.stderr.decode("utf-8", errors="ignore")[-200:]
                self.set_status(f"❌ 合并失败：{err}")
                return
            # 清理临时
            for p in (self._screen_vid, self._screen_aud):
                try:
                    os.remove(p)
                except Exception:
                    pass
            self.set_status(f"✅ 录屏已保存：{os.path.basename(out)}")
            self._play_done_sound()
            # 自动加入识别列表，方便直接提文案
            self.local_file_paths.append(out)
            self.root.after(0, self._refresh_file_list)
            self._open_folder(save_dir)     # 完成后打开文件夹
        except Exception as e:
            self.set_status(f"❌ 录屏出错：{e}")
        finally:
            self.root.after(0, lambda: self.screen_btn.config(state="normal"))

    # ── 录系统声音（WASAPI 环回，录电脑内部声音）──────────
    def _toggle_record(self):
        if self.recording:
            self._stop_record()
        else:
            self._start_record()

    def _start_record(self):
        # 确保依赖
        try:
            import soundcard  # noqa
            import numpy       # noqa
        except ImportError:
            self.set_status("⏳ 首次录音，安装录音组件中…")
            try:
                subprocess.check_call(
                    [sys.executable, "-m", "pip", "install", "-q", "soundcard", "numpy"],
                    creationflags=subprocess.CREATE_NO_WINDOW)
            except Exception as e:
                messagebox.showerror("安装失败", f"录音组件安装失败：{e}")
                return
        try:
            os.makedirs(self.record_dir, exist_ok=True)
        except Exception:
            pass
        _save_dir = self.record_dir if os.path.isdir(self.record_dir) else tempfile.gettempdir()
        self._record_path = os.path.join(_save_dir,
                                          f"录音_{__import__('datetime').datetime.now():%Y%m%d_%H%M%S}.wav")
        self.recording = True
        self.record_btn.config(text="⏹ 停止录音", bg="#16A34A", activebackground="#15803D")
        self.set_status("🔴 录音中…（播放视频，录完点「停止录音」）")
        threading.Thread(target=self._record_loop, args=(self._record_path,), daemon=True).start()

    def _stop_record(self):
        self.recording = False
        self.record_btn.config(text="🎙️ 录音", bg="#0EA5E9", activebackground="#0284C7")
        self.set_status("⏳ 正在保存录音…")

    def _record_loop(self, path):
        import soundcard as sc
        import numpy as np
        import wave
        try:
            spk = sc.default_speaker()
            mic = sc.get_microphone(id=str(spk.name), include_loopback=True)
            w = wave.open(path, "wb")
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)
            written = 0
            last_sec = -1
            with mic.recorder(samplerate=16000, channels=1) as rec:
                while self.recording:
                    data = rec.record(numframes=4096)
                    ints = (np.clip(data[:, 0], -1, 1) * 32767).astype("<i2")
                    w.writeframes(ints.tobytes())
                    written += len(ints)
                    sec = written // 16000
                    if sec != last_sec:
                        last_sec = sec
                        self.set_status(f"🔴 录音中… {sec // 60:02d}:{sec % 60:02d}（播放视频，录完点「停止录音」）")
            w.close()
            if written < 16000:   # 不足1秒视为无效
                self.set_status("⚠️ 录音太短或没录到声音（确认视频在播放、有声音）")
                return
            # 加入列表并自动识别
            self.local_file_paths.append(path)
            self.root.after(0, self._refresh_file_list)
            self.set_status(f"✅ 录音已保存（{last_sec // 60:02d}:{last_sec % 60:02d}），开始识别…")
            self._open_folder(os.path.dirname(path))     # 完成后打开文件夹
            self.root.after(0, self._start_local_transcribe)
        except Exception as e:
            self.recording = False
            self.set_status(f"❌ 录音失败：{e}")
            self.root.after(0, lambda: self.record_btn.config(
                text="🎙️ 录音", bg="#0EA5E9", activebackground="#0284C7"))
            self.root.after(0, lambda: messagebox.showerror(
                "录音失败", f"{e}\n\n提示：确保系统有默认播放设备（扬声器/耳机）"))

    def _start_local_transcribe(self):
        if self.extracting:
            return
        if not self.local_file_paths:
            messagebox.showwarning("提示", "请先拖入或点击选择视频/音频文件")
            return
        missing = [p for p in self.local_file_paths if not os.path.exists(p)]
        if missing:
            messagebox.showerror("错误", f"文件不存在：{missing[0]}")
            return
        self.extracting = True
        self._cancel = False
        # 识别按钮变「停止」，随时可中断
        self.local_btn.config(text="⏹ 停止识别", bg="#EF4444",
                              activebackground="#DC2626", command=self._cancel_recognition)
        self.extract_btn.config(state="disabled")
        self.srt_btn.config(state="disabled", bg="#CBD5E1")
        n = len(self.local_file_paths)
        self.set_status(f"⏳ 准备识别 {n} 个文件…")
        threading.Thread(target=self._do_transcribe_all, daemon=True).start()

    def _cancel_recognition(self):
        self._cancel = True
        self.set_status("⏳ 正在停止…（完成当前文件后停止）")

    # ── 进度条控制 ──────────────────────────────────────
    def set_progress(self, pct):
        """精确进度（0-100），自动切回 determinate 模式"""
        pct = max(0, min(100, pct))
        def _do():
            try:
                self.progress.stop()
                self.progress.config(mode="determinate")
            except Exception:
                pass
            self.progress_var.set(pct)
        self.root.after(0, _do)

    def pulse_start(self):
        """无法测量进度时的滚动脉冲，表示「正在工作」"""
        def _do():
            try:
                self.progress.config(mode="indeterminate")
                self.progress.start(12)
            except Exception:
                pass
        self.root.after(0, _do)

    def pulse_stop(self):
        def _do():
            try:
                self.progress.stop()
                self.progress.config(mode="determinate")
            except Exception:
                pass
        self.root.after(0, _do)

    def _do_transcribe_all(self):
        import shutil
        files = self.local_file_paths[:]
        total = len(files)
        audio_results = []   # 视频/音频的语音文案（按顺序）
        image_results = []   # 图片 OCR 文字（统一附在最后）
        self._last_segments = []
        whisper_model = None   # 只加载一次，批量复用

        try:
            self.set_progress(0)
            for i, file_path in enumerate(files, 1):
                if self._cancel:                    # 用户中断
                    break
                basename = os.path.basename(file_path)
                base = (i - 1) / total * 100.0      # 本文件进度起点
                span = 100.0 / total                # 本文件占总进度的份额
                self.set_progress(base)
                tmp_dir = tempfile.mkdtemp(prefix="vd_local_")
                try:
                    ext = os.path.splitext(file_path)[1].lower()

                    # ── 图片 OCR 分支（结果统一附到最后）─────────────
                    if ext in IMAGE_EXTS:
                        self.pulse_start()
                        if self.groq_api_key:
                            self.set_status(f"⏳ [{i}/{total}] Groq 视觉识别：{basename}")
                            text = self._ocr_with_groq(file_path)
                        else:
                            self.set_status(f"⏳ [{i}/{total}] 本地 OCR 识别：{basename}（首次需下载模型）")
                            text = self._ocr_with_easyocr(file_path)
                        self.pulse_stop()
                        self._last_segments.append({"file": basename, "path": file_path, "segments": []})
                        image_results.append(f"🖼️ {basename}\n{text or '（未识别到文字）'}")
                        self.set_progress(i / total * 100.0)
                        continue

                    if ext in AUDIO_EXTS:
                        audio_path = file_path
                    else:
                        self.set_status(f"⏳ [{i}/{total}] 提取音频：{basename}")
                        self.pulse_start()
                        ffmpeg_exe = self.ffmpeg_path or "ffmpeg"
                        audio_path = os.path.join(tmp_dir, "audio.mp3")
                        result = subprocess.run(
                            [ffmpeg_exe, "-i", file_path, "-vn",
                             "-acodec", "libmp3lame", "-q:a", "5",
                             audio_path, "-y"],
                            capture_output=True,
                            creationflags=subprocess.CREATE_NO_WINDOW,
                        )
                        self.pulse_stop()
                        if result.returncode != 0 or not os.path.exists(audio_path):
                            err = result.stderr.decode("utf-8", errors="ignore")[-200:]
                            audio_results.append(f"▶ {basename}\n❌ 音频提取失败：{err}")
                            continue

                    file_mb = os.path.getsize(audio_path) / 1024 / 1024
                    # 按「字幕引擎」决定：本地 GPU 优先 / 强制 Groq 云端
                    use_local = (self.live_engine != "groq") and self._local_engine_possible()

                    if use_local:
                        self.set_status(f"⏳ [{i}/{total}] 本地 GPU 识别（{self.live_model}）：{basename}")
                        self.pulse_start()
                        r = self._local_transcribe_file(
                            audio_path,
                            on_progress=lambda p, b=base, s=span: self.set_progress(b + s * p))
                        self.pulse_stop()
                        if r is not None:
                            text, segs = r
                        else:
                            use_local = False           # 本地不可用→回退云端/CPU

                    if not use_local:
                        if self.groq_api_key and file_mb <= 24:
                            self.set_status(f"⏳ [{i}/{total}] Groq 识别：{basename}")
                            self.pulse_start()
                            text, segs = self._transcribe_with_groq(audio_path)
                            self.pulse_stop()
                        elif self.groq_api_key and file_mb > 24:
                            self.set_status(f"⏳ [{i}/{total}] {basename} 较大（{file_mb:.0f}MB），分段用 Groq 识别…")
                            text, segs = self._transcribe_with_groq_chunked(
                                audio_path, i, total, basename, tmp_dir, base=base, span=span)
                        else:
                            if whisper_model is None:
                                self.set_status("⏳ 加载本地识别模型（首次约1-2分钟）…")
                                self.pulse_start()
                                try:
                                    from faster_whisper import WhisperModel
                                except ImportError:
                                    subprocess.check_call(
                                        [sys.executable, "-m", "pip", "install", "-q", "faster-whisper"],
                                        creationflags=subprocess.CREATE_NO_WINDOW)
                                    from faster_whisper import WhisperModel
                                whisper_model = WhisperModel("small", device="cpu", compute_type="int8")
                                self.pulse_stop()
                            self.set_status(f"⏳ [{i}/{total}] 本地识别：{basename}")
                            dur = self._audio_duration(audio_path) or 0
                            segs_gen, _ = whisper_model.transcribe(audio_path, beam_size=5, language=None)
                            segs_list = []
                            for s in segs_gen:           # 边识别边按音频时长更新进度
                                segs_list.append(s)
                                if dur > 0:
                                    self.set_progress(base + span * min(1.0, s.end / dur))
                            text = "".join(s.text for s in segs_list).strip()
                            segs = [(s.start, s.end, s.text.strip()) for s in segs_list]

                    self._last_segments.append({"file": basename, "path": file_path, "segments": segs})
                    audio_results.append(f"▶ {basename}\n{text or '（未识别到语音）'}")
                    self.set_progress(i / total * 100.0)

                except Exception as e:
                    audio_results.append(f"▶ {basename}\n❌ 出错：{e}")
                finally:
                    shutil.rmtree(tmp_dir, ignore_errors=True)

            # 视频/音频文案在前，图片识别文字统一附在最后
            parts = list(audio_results)
            if image_results:
                if audio_results:
                    parts.append("──────── 图片识别文字 ────────")
                parts.extend(image_results)
            combined = "\n\n".join(parts)
            self.root.after(0, lambda t=combined: self._set_text(t))
            self.set_progress(100)
            done = len(audio_results) + len(image_results)
            if self._cancel:
                self.set_status(f"⏹ 已停止，已完成 {done} 个（共 {total} 个）")
            else:
                self.set_status(f"✅ 全部识别完成，共 {total} 个文件")
            self._play_done_sound()
            has_segs = any(e["segments"] for e in self._last_segments)
            if has_segs:
                self.root.after(0, lambda: self.srt_btn.config(
                    state="normal", bg="#10B981"))
            else:
                self.root.after(0, lambda: self.srt_btn.config(
                    state="disabled", bg="#CBD5E1"))

        except Exception as e:
            self.root.after(0, lambda: self._set_text(f"❌ 批量识别出错：{e}"))
            self.set_status(f"❌ 失败：{e}")
        finally:
            self.pulse_stop()
            self.extracting = False
            self._cancel = False
            self.root.after(0, lambda: self.local_btn.config(
                state="normal", text="🎙️ 识别文案", bg="#7C3AED",
                activebackground="#6D28D9", command=self._start_local_transcribe))
            self.root.after(0, lambda: self.extract_btn.config(state="normal", text="📋 提取文案"))

    def _ck_display(self, path):
        if path and os.path.exists(path):
            return f"✅ {os.path.basename(path)}"
        return "⚠️ 未配置（点击选择）"

    def _dy_ck_display(self):
        if self.dy_cookies and os.path.exists(self.dy_cookies):
            return f"✅ {os.path.basename(self.dy_cookies)}"
        return "⚠️ 未配置（点击选择，或将自动获取）"

    def _get_cookie_args(self, url):
        for domains, strategy, value in PLATFORM_MAP:
            if any(d in url for d in domains):
                if strategy == "browser":
                    # 优先用手动导出的抖音 cookies 文件
                    if self.dy_cookies and os.path.exists(self.dy_cookies):
                        return ["--cookies", self.dy_cookies]
                    return None  # 无文件时由 download() 用 Playwright 获取
                else:
                    path = getattr(self, value)
                    if path and os.path.exists(path):
                        return ["--cookies", path]
                return []
        for key in ("bili_cookies", "xhs_cookies"):
            path = getattr(self, key)
            if path and os.path.exists(path):
                return ["--cookies", path]
        return []

    def _is_browser_platform(self, url):
        for domains, strategy, _ in PLATFORM_MAP:
            if strategy == "browser" and any(d in url for d in domains):
                return True
        return False

    # ── 交互 ─────────────────────────────────────────────
    def choose_path(self, event=None):
        path = filedialog.askdirectory(initialdir=self.save_path)
        if path:
            self.save_path = path
            self.path_label.config(text=path if len(path) < 55 else "..." + path[-52:])
            self._save_config()

    def choose_cookies(self, platform):
        if platform == "bili":
            cur = self.bili_cookies
        elif platform == "dy":
            cur = self.dy_cookies
        else:
            cur = self.xhs_cookies
        path = filedialog.askopenfilename(
            title="选择 cookies.txt 文件",
            filetypes=[("文本文件", "*.txt"), ("所有文件", "*.*")],
            initialdir=os.path.dirname(cur) if cur else "F:\\"
        )
        if path:
            if platform == "bili":
                self.bili_cookies = path
                self.bili_ck_label.config(text=self._ck_display(path))
            elif platform == "dy":
                self.dy_cookies = path
                self.dy_ck_label.config(text=self._dy_ck_display())
            else:
                self.xhs_cookies = path
                self.xhs_ck_label.config(text=self._ck_display(path))
            self._save_config()

    def _run(self, cmd):
        return subprocess.run(cmd, capture_output=True, text=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)

    def check_environment(self):
        def _check():
            self.set_status("⏳ 正在升级 yt-dlp 到最新版本...")
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--upgrade", "yt-dlp"],
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)

            r2 = self._run([sys.executable, "-m", "pip", "show", "rookiepy"])
            if "Name: rookiepy" not in r2.stdout:
                self.set_status("⏳ 正在安装 rookiepy（用于读取浏览器 Cookies）...")
                subprocess.run([sys.executable, "-m", "pip", "install", "-q", "rookiepy"],
                               capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)

            try:
                subprocess.run(["ffmpeg", "-version"], capture_output=True, check=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
                self.ffmpeg_path = "ffmpeg"
            except Exception:
                self.ffmpeg_path = None

            if not self.ffmpeg_path:
                self.set_status("⏳ 未检测到 ffmpeg，正在自动安装（约需1-2分钟）...")
                subprocess.run([sys.executable, "-m", "pip", "install", "-q", "imageio[ffmpeg]"],
                               capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                try:
                    import imageio_ffmpeg
                    self.ffmpeg_path = imageio_ffmpeg.get_ffmpeg_exe()
                except Exception:
                    self.ffmpeg_path = None

            self.root.after(0, lambda: self.bili_ck_label.config(text=self._ck_display(self.bili_cookies)))
            self.root.after(0, lambda: self.xhs_ck_label.config(text=self._ck_display(self.xhs_cookies)))
            ver = self._run([sys.executable, "-m", "yt_dlp", "--version"])
            version = ver.stdout.strip() if ver.returncode == 0 else "未知"
            self.set_status(f"✅ 准备就绪 · yt-dlp {version}")
            self._probe_groq_quota()        # 探测一次，显示 Groq 额度

        threading.Thread(target=_check, daemon=True).start()

    def _extract_url(self, text):
        m = re.search(r"https?://[^\s，,。！!）\)】]+", text)
        if not m:
            return None
        url = m.group(0)
        # 抖音 jingxuan?modal_id= / note?modal_id= → 标准视频链接
        dm = re.search(r"modal_id=(\d+)", url)
        if dm and "douyin.com" in url:
            url = f"https://www.douyin.com/video/{dm.group(1)}"
        return url

    def fetch_formats(self):
        raw = self.url_var.get().strip()
        if not raw:
            messagebox.showwarning("提示", "请先粘贴视频链接")
            return
        url = self._extract_url(raw)
        if not url:
            messagebox.showwarning("提示", "未能识别链接，请检查是否包含 http 地址")
            return
        self.url_var.set(url)
        self.fetch_btn.config(state="disabled", text="获取中...")
        self.set_status("⏳ 正在获取可用画质，请稍候...")

        def _fetch():
            cmd = [sys.executable, "-m", "yt_dlp", "--list-formats", "--encoding", "utf-8", url]
            ck = self._get_cookie_args(url)
            if ck is None:
                browser = self._find_browser_cookies()
                ck = ["--cookies-from-browser", browser] if browser else []
            cmd += ck
            r = subprocess.run(cmd, capture_output=True, text=True,
                               encoding="utf-8", errors="ignore",
                               creationflags=subprocess.CREATE_NO_WINDOW)
            output = r.stdout + r.stderr
            entries = []
            for line in output.splitlines():
                m = re.match(r"^\s*(\S+)\s+\S+\s+(\d+x\d+)\s+(\d+)", line)
                if m and "audio only" not in line:
                    fmt_id, resolution, fps = m.group(1), m.group(2), m.group(3)
                    h = int(resolution.split("x")[1])
                    label = self._res_label(h, fps, fmt_id)
                    entries.append((h, int(fps), label, fmt_id))

            seen = {}
            for h, fps, label, fmt_id in sorted(entries, key=lambda x: (x[0], x[1]), reverse=True):
                if label not in seen:
                    seen[label] = fmt_id

            options = ["自动最高画质"] + list(seen.keys())
            self.format_map = {"自动最高画质": None, **seen}

            def update_ui():
                self.quality_box.config(values=options)
                self.quality_var.set(options[1] if len(options) > 1 else "自动最高画质")
                self.fetch_btn.config(state="normal", text=" 获取画质 ")
                if len(options) > 1:
                    self.set_status(f"✅ 找到 {len(options)-1} 个画质选项，请选择后点「下 载」")
                else:
                    self.set_status("⚠️ 未解析到画质列表，将使用自动最高画质下载")

            self.root.after(0, update_ui)

        threading.Thread(target=_fetch, daemon=True).start()

    def _res_label(self, height, fps, fmt_id):
        names = {2160: "4K", 1440: "2K", 1080: "1080P", 720: "720P", 480: "480P", 360: "360P"}
        base = names.get(height, f"{height}P")
        fps_tag = f" {fps}fps" if int(fps) > 30 else ""
        return f"{base}{fps_tag}  [{fmt_id}]"

    def start_download(self):
        if self.downloading:
            return
        raw = self.url_var.get().strip()
        if not raw:
            messagebox.showwarning("提示", "请先粘贴视频链接")
            return
        url = self._extract_url(raw)
        if not url:
            messagebox.showwarning("提示", "未能识别链接，请检查是否包含 http 地址")
            return
        self.url_var.set(url)
        self.downloading = True
        self.download_btn.config(state="disabled", bg="#aaa", text="下载中...")
        self.fetch_btn.config(state="disabled")
        self.progress_var.set(0)
        threading.Thread(target=self.download, args=(url,), daemon=True).start()

    def _get_fresh_douyin_cookies(self):
        """用 Playwright 无头浏览器（伪装真实 Chrome）访问抖音，获取 JS 生成的新鲜 Cookies"""
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return None

        self.set_status("⏳ 正在用内置浏览器访问抖音获取 Cookies（约10秒）...")
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=[
                        "--disable-blink-features=AutomationControlled",
                        "--no-sandbox",
                        "--disable-dev-shm-usage",
                    ]
                )
                ctx = browser.new_context(
                    user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                               "AppleWebKit/537.36 (KHTML, like Gecko) "
                               "Chrome/124.0.0.0 Safari/537.36",
                    viewport={"width": 1280, "height": 800},
                    locale="zh-CN",
                    timezone_id="Asia/Shanghai",
                )
                # 隐藏 webdriver 特征，避免被抖音反爬识别
                ctx.add_init_script("""
                    Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
                    Object.defineProperty(navigator, 'plugins', {get: () => [1,2,3,4,5]});
                    Object.defineProperty(navigator, 'languages', {get: () => ['zh-CN','zh','en']});
                    window.chrome = {runtime: {}, loadTimes: function(){}, csi: function(){}, app: {}};
                """)
                page = ctx.new_page()
                page.goto("https://www.douyin.com/", timeout=30000, wait_until="domcontentloaded")
                page.wait_for_timeout(8000)  # 等待 JS 充分执行，写入 msToken
                cookies = ctx.cookies()
                browser.close()

            if not cookies:
                return None

            # 检查是否拿到了关键的 msToken
            has_mstoken = any(c["name"] == "msToken" for c in cookies)
            if not has_mstoken:
                self.set_status("⚠️ 未获取到 msToken，抖音可能需要手动导出 Cookies")

            with tempfile.NamedTemporaryFile(suffix="_dy_fresh.txt", delete=False, mode="w") as _t:
                tmp = _t.name
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("# Netscape HTTP Cookie File\n")
                for c in cookies:
                    domain = c.get("domain", ".douyin.com")
                    flag = "TRUE" if domain.startswith(".") else "FALSE"
                    secure = "TRUE" if c.get("secure") else "FALSE"
                    exp = int(c.get("expires", 0) or 0)
                    f.write(f"{domain}\t{flag}\t{c.get('path','/')}\t"
                            f"{secure}\t{exp}\t{c['name']}\t{c['value']}\n")
            return tmp
        except Exception as e:
            self.set_status(f"⚠️ Playwright 获取 Cookies 失败：{e}")
            return None

    def _download_douyin_via_dlpanda(self, url):
        """通过 dlpanda.com 解析并下载抖音视频，返回 (bool, msg)"""
        try:
            import requests
        except ImportError:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "requests"],
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            import requests

        hdrs = {
            "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                           "AppleWebKit/537.36 (KHTML, like Gecko) "
                           "Chrome/122.0.0.0 Safari/537.36"),
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Referer": "https://dlpanda.com/zh-CN",
            "Origin":  "https://dlpanda.com",
        }
        session = requests.Session()
        session.headers.update(hdrs)

        # 1. 获取页面，提取 t0ken
        self.set_status("⏳ 正在连接解析服务...")
        r = session.get("https://dlpanda.com/zh-CN", timeout=15)
        m = re.search(r'name=["\']t0ken["\'][^>]*value=["\']([^"\']+)["\']', r.text)
        if not m:
            m = re.search(r'value=["\']([^"\']+)["\'][^>]*name=["\']t0ken["\']', r.text)
        token = m.group(1) if m else "b8b6c49aToTA"

        # 2. 提交视频链接
        self.set_status("⏳ 正在解析视频下载链接...")
        post_r = session.post(
            "https://dlpanda.com/zh-CN",
            data={"url": url, "t0ken": token},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=30,
        )

        # 3. 从响应 HTML 提取下载链接
        # dlpanda 把无水印链接放在 <a href="..."> 里，通常含 /download 或 .mp4
        candidates = re.findall(
            r'href=["\']([^"\']+)["\']',
            post_r.text, re.IGNORECASE
        )
        video_url = None
        for link in candidates:
            if any(k in link.lower() for k in ("aweme", "douyinvod", "bytecdn",
                                                 "tiktokcdn", "download", ".mp4",
                                                 "playwm", "play_addr")):
                if link.startswith("http"):
                    video_url = link
                    break

        if not video_url:
            return False, "dlpanda 未返回下载链接，可能是链接失效或服务繁忙"

        # 4. 下载视频
        self.set_status("⏳ 正在下载视频...")
        vid_r = session.get(video_url, stream=True, timeout=60)
        total = int(vid_r.headers.get("content-length", 0))
        done = 0

        # 从 URL 或 Content-Disposition 取文件名
        fname = re.search(r'filename=["\']?([^"\';\s]+)',
                          vid_r.headers.get("content-disposition", ""))
        filename = fname.group(1) if fname else f"douyin_{re.search(r'/video/(\d+)', url).group(1) if re.search(r'/video/(\d+)', url) else 'video'}.mp4"
        filename = re.sub(r'[\\/:*?"<>|]', '_', filename)
        out_path = os.path.join(self.save_path, filename)

        with open(out_path, "wb") as f:
            for chunk in vid_r.iter_content(65536):
                if chunk:
                    f.write(chunk)
                    done += len(chunk)
                    if total:
                        pct = done / total * 100
                        self.root.after(0, lambda p=pct: self.progress_var.set(p))

        return True, out_path

    def _export_cookies_to_file(self):
        """用 rookiepy 从 Chrome/Edge 读取全部 cookies，导出为临时 Netscape txt 文件"""
        try:
            import rookiepy
        except ImportError:
            return None

        cookies = None
        for fn_name in ("chrome", "edge"):
            try:
                fn = getattr(rookiepy, fn_name)
                cookies = fn()          # 不过滤域名，导出全部
                if cookies:
                    break
            except Exception:
                continue

        if not cookies:
            return None

        try:
            with tempfile.NamedTemporaryFile(suffix="_cookies.txt", delete=False, mode="w") as _t:
                tmp = _t.name
            with open(tmp, "w", encoding="utf-8") as f:
                f.write("# Netscape HTTP Cookie File\n")
                for c in cookies:
                    d = c.get("domain", "")
                    flag = "TRUE" if d.startswith(".") else "FALSE"
                    secure = "TRUE" if c.get("secure") else "FALSE"
                    exp = int(c.get("expires", 0) or 0)
                    f.write(f"{d}\t{flag}\t{c.get('path','/')}\t{secure}\t{exp}\t"
                            f"{c.get('name','')}\t{c.get('value','')}\n")
            return tmp
        except Exception:
            return None

    def _build_base_cmd(self, fmt):
        dtype = self.download_type.get()
        out = os.path.join(self.save_path, "%(title)s.%(ext)s")
        if dtype == "audio":
            cmd = [sys.executable, "-m", "yt_dlp",
                   "-f", "bestaudio/best", "-x", "--audio-format", "mp3",
                   "-o", out, "--no-playlist", "--encoding", "utf-8", "--newline"]
        elif dtype == "video":
            video_fmt = fmt.split("+")[0] if "+" in fmt else fmt
            cmd = [sys.executable, "-m", "yt_dlp",
                   "-f", video_fmt,
                   "-o", out, "--no-playlist", "--encoding", "utf-8", "--newline"]
        else:
            cmd = [sys.executable, "-m", "yt_dlp",
                   "-f", fmt, "--merge-output-format", "mp4",
                   "-o", out, "--no-playlist", "--encoding", "utf-8", "--newline"]
        if self.ffmpeg_path and self.ffmpeg_path != "ffmpeg":
            cmd += ["--ffmpeg-location", self.ffmpeg_path]
        return cmd

    def download(self, url):
        tmp_cookie_file = None
        try:
            selected = self.quality_var.get()
            fmt_id = self.format_map.get(selected)
            dtype = self.download_type.get()
            if dtype == "audio":
                fmt = "bestaudio/best"
            elif dtype == "video":
                fmt = fmt_id if fmt_id else "bestvideo[ext=mp4]/bestvideo"
            else:
                fmt = f"{fmt_id}+bestaudio/best" if fmt_id else "bestvideo+bestaudio/best"

            # 抖音：打开网页手动下载
            if any(d in url for d in ["douyin.com", "v.douyin.com"]):
                import webbrowser
                self.root.clipboard_clear()
                self.root.clipboard_append(url)
                webbrowser.open("https://dlpanda.com/zh-CN")
                self.set_status("✅ 已打开抖音下载网站，链接已复制到剪贴板，直接粘贴即可")
                return

            cookie_args = self._get_cookie_args(url)
            if cookie_args is None:
                cookie_args = []

            cmd = self._build_base_cmd(fmt) + cookie_args
            cmd += [url]

            self.set_status(f"⏳ 正在下载 {selected}...")

            process = subprocess.Popen(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="ignore",
                creationflags=subprocess.CREATE_NO_WINDOW
            )

            last_line = ""
            for line in process.stdout:
                line = line.strip()
                if not line:
                    continue
                last_line = line
                if "[download]" in line and "%" in line:
                    m = re.search(r"(\d+\.?\d*)%", line)
                    if m:
                        pct = float(m.group(1))
                        self.root.after(0, lambda p=pct: self.progress_var.set(p))
                keywords = ["[download]", "[info]", "Merging", "Destination",
                            "Downloading", "already been", "[ffmpeg]", "ERROR"]
                if any(k in line for k in keywords):
                    self.set_status((line[:72] + "...") if len(line) > 72 else line)

            process.wait()
            if process.returncode == 0:
                self.root.after(0, lambda: self.progress_var.set(100))
                self.set_status(f"✅ 下载完成！已保存到：{self.save_path}")
                self._play_done_sound()
                self.root.after(0, lambda: self.url_var.set(""))
                self.root.after(0, lambda: os.startfile(self.save_path))
            else:
                self.set_status(f"❌ 失败：{last_line[:120]}")

        except Exception as e:
            self.set_status(f"❌ 出错：{str(e)[:80]}")
        finally:
            if tmp_cookie_file and os.path.exists(tmp_cookie_file):
                try:
                    os.unlink(tmp_cookie_file)
                except Exception:
                    pass
            self.downloading = False
            self.root.after(0, lambda: self.download_btn.config(
                state="normal", bg="#43A047", text="  下 载  "))
            self.root.after(0, lambda: self.fetch_btn.config(state="normal"))

    def _douyin_browser_fallback(self, url):
        import webbrowser
        self.root.clipboard_clear()
        self.root.clipboard_append(url)
        webbrowser.open("https://dlpanda.com/zh-CN")
        messagebox.showinfo(
            "直接提取失败 → 已跳转浏览器",
            "直接提取抖音文案失败（视频可能需要登录）\n\n"
            "✅ 抖音链接已复制到剪贴板\n"
            "✅ 已打开 dlpanda 解析网站\n\n"
            "粘贴链接到网站里，手动获取视频后\n"
            "再拖入本工具识别文案即可。\n\n"
            "💡 提示：配置抖音 Cookies 可避免此步骤"
        )

    def _show_douyin_cookie_help(self):
        msg = (
            "抖音下载需要有效的 Cookies，建议按以下步骤手动导出一次：\n\n"
            "1. 在 Chrome 或 Edge 浏览器中安装扩展：\n"
            "   「Get cookies.txt LOCALLY」\n"
            "   （在扩展商店搜索即可）\n\n"
            "2. 用浏览器打开并登录 www.douyin.com\n\n"
            "3. 点击扩展图标 → 选择「Export」→ 保存为：\n"
            "   F:\\b站直播\\douyin_cookies.txt\n\n"
            "4. 回到本工具，点击「抖音 Cookies」行选择该文件\n\n"
            "导出一次后可长期使用（约1个月有效期）。"
        )
        messagebox.showinfo("如何获取抖音 Cookies", msg)

    def extract_text(self):
        if self.extracting:
            return
        raw = self.url_var.get().strip()
        if not raw:
            messagebox.showwarning("提示", "请先粘贴视频链接")
            return
        url = self._extract_url(raw)
        if not url:
            messagebox.showwarning("提示", "未能识别链接，请检查是否包含 http 地址")
            return
        self.url_var.set(url)
        self.extracting = True
        self.extract_btn.config(state="disabled", text="提取中…")
        self.set_status("⏳ 正在提取文案，请稍候…")
        threading.Thread(target=self._do_extract, args=(url,), daemon=True).start()

    def _do_extract(self, url):
        import tempfile, shutil
        tmp_dir = tempfile.mkdtemp(prefix="vd_extract_")
        try:
            ck = self._get_cookie_args(url) or []

            # ── Step 1: 尝试直接获取平台字幕 ────────────────
            self.set_status("⏳ 尝试获取平台字幕…")
            cmd_sub = [sys.executable, "-m", "yt_dlp",
                       "--write-auto-subs", "--write-subs",
                       "--sub-langs", "zh.*,zh-Hans,zh-CN,zh-Hant,en",
                       "--sub-format", "vtt/srt/best",
                       "--skip-download", "--no-playlist",
                       "-o", os.path.join(tmp_dir, "%(id)s.%(ext)s"),
                       url] + ck
            subprocess.run(cmd_sub, capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)

            for fname in os.listdir(tmp_dir):
                if fname.endswith((".vtt", ".srt")):
                    sub_text = self._parse_subtitle(os.path.join(tmp_dir, fname))
                    if sub_text:
                        self.root.after(0, lambda t=sub_text: self._set_text(t))
                        self.set_status("✅ 文案提取完成（来源：平台字幕）")
                        self._play_done_sound()
                        return

            # ── Step 2: 下载音频 → Whisper 语音识别 ─────────
            self.set_status("⏳ 无平台字幕，正在下载音频…")
            cmd_audio = [sys.executable, "-m", "yt_dlp",
                         "-f", "bestaudio/best", "-x",
                         "--audio-format", "mp3", "--no-playlist",
                         "-o", os.path.join(tmp_dir, "audio.%(ext)s"),
                         url] + ck
            subprocess.run(cmd_audio, capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)

            audio_files = [f for f in os.listdir(tmp_dir)
                           if f.startswith("audio.") and
                           f.split(".")[-1] in ("mp3", "m4a", "opus", "webm", "wav")]
            if not audio_files:
                if any(d in url for d in ["douyin.com", "v.douyin.com"]):
                    self.set_status("⚠️ 直接提取失败，正在打开浏览器解析…")
                    self.root.after(0, lambda: self._douyin_browser_fallback(url))
                else:
                    self.root.after(0, lambda: self._set_text("❌ 音频下载失败，请检查链接或 Cookies"))
                    self.set_status("❌ 音频下载失败")
                return

            audio_path = os.path.join(tmp_dir, audio_files[0])

            if self.groq_api_key:
                audio_mb = os.path.getsize(audio_path) / 1024 / 1024
                if audio_mb > 24:
                    self.set_status(f"⏳ 音频较大（{audio_mb:.0f}MB），分段用 Groq 识别…")
                    text, _ = self._transcribe_with_groq_chunked(
                        audio_path, 1, 1, os.path.basename(audio_path), tmp_dir)
                else:
                    text, _ = self._transcribe_with_groq(audio_path)
            else:
                self.set_status("⏳ 安装语音识别依赖（首次约1-2分钟）…")
                try:
                    from faster_whisper import WhisperModel
                except ImportError:
                    subprocess.check_call(
                        [sys.executable, "-m", "pip", "install", "-q", "faster-whisper"],
                        creationflags=subprocess.CREATE_NO_WINDOW)
                    from faster_whisper import WhisperModel
                self.set_status("⏳ 加载识别模型（首次需下载约244MB，请耐心等待）…")
                model = WhisperModel("small", device="cpu", compute_type="int8")
                self.set_status("⏳ 正在识别语音，较长视频需要几分钟…")
                segs_gen, _ = model.transcribe(audio_path, beam_size=5, language=None)
                text = "".join(seg.text for seg in segs_gen).strip()

            if text:
                self.root.after(0, lambda t=text: self._set_text(t))
                self.set_status("✅ 语音识别完成")
                self._play_done_sound()
            else:
                self.root.after(0, lambda: self._set_text("未识别到语音内容"))
                self.set_status("⚠️ 未识别到语音")

        except Exception as e:
            self.root.after(0, lambda: self._set_text(f"❌ 出错：{e}"))
            self.set_status(f"❌ 失败：{e}")
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
            self.extracting = False
            self.root.after(0, lambda: self.extract_btn.config(
                state="normal", text="📋 提取文案"))

    # ── 主页批量：提取全部链接 → 批量文案 ──────────────────
    def _fetch_transcript(self, url, ck, tmp_dir):
        """提取单个视频文案，返回 (text, ok, reason)。无 UI 副作用、无浏览器兜底。"""
        try:
            # 字幕优先
            subprocess.run(
                [sys.executable, "-m", "yt_dlp", "--write-auto-subs", "--write-subs",
                 "--sub-langs", "zh.*,zh-Hans,zh-CN,zh-Hant,en", "--sub-format", "vtt/srt/best",
                 "--skip-download", "--no-playlist",
                 "-o", os.path.join(tmp_dir, "%(id)s.%(ext)s"), url] + ck,
                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            for fn in os.listdir(tmp_dir):
                if fn.endswith((".vtt", ".srt")):
                    t = self._parse_subtitle(os.path.join(tmp_dir, fn))
                    if t:
                        return (t, True, "字幕")
            # 下音频
            subprocess.run(
                [sys.executable, "-m", "yt_dlp", "-f", "bestaudio/best", "-x",
                 "--audio-format", "mp3", "--no-playlist",
                 "-o", os.path.join(tmp_dir, "audio.%(ext)s"), url] + ck,
                capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            afs = [f for f in os.listdir(tmp_dir) if f.startswith("audio.")
                   and f.split(".")[-1] in ("mp3", "m4a", "opus", "webm", "wav")]
            if not afs:
                return ("", False, "音频下载失败(需登录/会员/受限)")
            if not self.groq_api_key:
                return ("", False, "未配置 Groq Key(批量需要)")
            ap = os.path.join(tmp_dir, afs[0])
            # 检测会员/充电专属"只下到试看片段"
            adur = self._audio_duration(ap)
            if adur and adur < 20:
                try:
                    rr = subprocess.run(
                        [sys.executable, "-m", "yt_dlp", "--no-warnings", "--skip-download",
                         "--no-playlist", "--print", "%(duration)s", url] + ck,
                        capture_output=True, text=True, encoding="utf-8", errors="ignore",
                        creationflags=subprocess.CREATE_NO_WINDOW)
                    full = float((rr.stdout or "0").strip() or 0)
                except Exception:
                    full = 0
                if full > adur + 30:
                    return ("", False, f"会员/充电专属，只下到{int(adur)}秒试看 → 请用录屏/录音录制")
            mb = os.path.getsize(ap) / 1024 / 1024
            if mb > 24:
                text, _ = self._transcribe_with_groq_chunked(ap, 1, 1, os.path.basename(ap), tmp_dir)
            else:
                text, _ = self._transcribe_with_groq(ap)
            return (text, True, "语音识别") if text else ("", False, "未识别到语音")
        except Exception as e:
            return ("", False, str(e)[:50])

    def open_batch_window(self):
        # 已开过就直接显示（保留之前提取的列表/勾选）
        if self._batch_win is not None and self._batch_win.winfo_exists():
            self._batch_win.deiconify()
            self._batch_win.lift()
            return
        win = tk.Toplevel(self.root)
        self._batch_win = win
        win.title("主页批量提取文案")
        win.geometry("580x620")
        win.configure(bg="#F4F6FB")
        win.protocol("WM_DELETE_WINDOW", win.withdraw)   # 关闭=隐藏，内容保留

        top = tk.Frame(win, bg="#F4F6FB"); top.pack(fill="x", padx=12, pady=10)
        tk.Label(top, text="UP主主页：", bg="#F4F6FB", font=("微软雅黑", 9)).pack(side="left")
        url_var = tk.StringVar(value=self.url_var.get().strip())
        ent = tk.Entry(top, textvariable=url_var, relief="solid", bd=1, font=("Arial", 9))
        ent.pack(side="left", fill="x", expand=True, ipady=3, padx=(0, 6))
        ext_btn = tk.Button(top, text="提取全部视频", bg="#3B82F6", fg="white",
                            relief="flat", cursor="hand2", padx=8)
        ext_btn.pack(side="left")

        bar = tk.Frame(win, bg="#F4F6FB"); bar.pack(fill="x", padx=12)
        cnt_lbl = tk.Label(bar, text="（先提取，再勾选）", bg="#F4F6FB", fg="#64748B", font=("微软雅黑", 8))
        cnt_lbl.pack(side="right")
        sel_all = tk.Button(bar, text="全选", relief="flat", bg="#C7D2FE", fg="#312E81", cursor="hand2")
        sel_none = tk.Button(bar, text="全不选", relief="flat", bg="#E2E8F0", fg="#334155", cursor="hand2")
        sel_all.pack(side="left"); sel_none.pack(side="left", padx=6)

        wrap = tk.Frame(win, bg="white", highlightbackground="#E2E8F0", highlightthickness=1)
        wrap.pack(fill="both", expand=True, padx=12, pady=8)
        canvas = tk.Canvas(wrap, bg="white", highlightthickness=0)
        sb = tk.Scrollbar(wrap, orient="vertical", command=canvas.yview)
        inner = tk.Frame(canvas, bg="white")
        win_id = canvas.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfig(win_id, width=e.width))
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True); sb.pack(side="right", fill="y")
        def _wheel(e):
            if canvas.winfo_exists():
                canvas.yview_scroll(int(-e.delta / 120), "units")
        canvas.bind_all("<MouseWheel>", _wheel)                       # 全程可滚，不再随移入移出失效
        canvas.bind("<Destroy>", lambda e: canvas.unbind_all("<MouseWheel>"))

        save_row = tk.Frame(win, bg="#F4F6FB"); save_row.pack(fill="x", padx=12, pady=(0, 4))
        tk.Label(save_row, text="文案保存到：", bg="#F4F6FB", font=("微软雅黑", 9)).pack(side="left")
        tdir_lbl = tk.Label(save_row, text=self.transcript_dir, bg="#F4F6FB",
                            fg="#3B82F6", cursor="hand2", font=("微软雅黑", 9))
        tdir_lbl.pack(side="left")
        def choose_tdir(_e=None):
            d = filedialog.askdirectory(initialdir=self.transcript_dir or self.save_path, parent=win)
            if d:
                self.transcript_dir = d
                tdir_lbl.config(text=d if len(d) < 46 else "..." + d[-43:])
                self._save_config()
        tdir_lbl.bind("<Button-1>", choose_tdir)
        tk.Label(save_row, text="  点击修改 · 完成后自动打开", bg="#F4F6FB",
                 font=("微软雅黑", 8), fg="#94A3B8").pack(side="left")

        go = tk.Button(win, text="开始提取选中的文案", bg="#7C3AED", fg="white",
                       relief="flat", cursor="hand2", pady=6, font=("微软雅黑", 10, "bold"))
        go.pack(pady=(0, 10), padx=12, fill="x")

        items = []   # (url, vid_id, title_var, sel_var)

        def update_count():
            n = sum(v.get() for *_, v in items)
            cnt_lbl.config(text=f"已选 {n} / {len(items)}")

        def add_rows(links):
            for w in inner.winfo_children():
                w.destroy()
            items.clear()
            for idx, (vid, vurl) in enumerate(links, 1):
                sel = tk.IntVar(value=1)
                tvar = tk.StringVar(value=f"{idx}. {vid}")
                cb = tk.Checkbutton(inner, variable=sel, textvariable=tvar, bg="white",
                                    anchor="w", font=("微软雅黑", 9), command=update_count,
                                    activebackground="white", selectcolor="white")
                cb.grid(row=idx, column=0, sticky="w", padx=6, pady=1)
                items.append((vurl, vid, tvar, sel))
            update_count()
            inner.update_idletasks()
            canvas.configure(scrollregion=canvas.bbox("all"))
            canvas.yview_moveto(0)
            ext_btn.config(state="normal", text="提取全部视频")
            # 后台拉标题
            threading.Thread(target=lambda: self._batch_fetch_titles(items), daemon=True).start()

        def do_extract():
            hp = url_var.get().strip()
            if not hp:
                messagebox.showinfo("提示", "请先粘贴 UP主主页链接", parent=win)
                return
            ext_btn.config(state="disabled", text="提取中…")
            threading.Thread(
                target=lambda: self._batch_list_links(hp, lambda lk: self.root.after(0, lambda: add_rows(lk)), win),
                daemon=True).start()

        def start_go():
            if getattr(self, "_batch_running", False):    # 运行中 → 停止
                self._cancel = True
                self.set_status("⏳ 正在停止…（完成当前视频后停止）")
                return
            chosen = [(u, t.get()) for (u, _id, t, s) in items if s.get()]
            if not chosen:
                messagebox.showinfo("提示", "请至少勾选一个视频", parent=win)
                return
            self._cancel = False
            self._batch_running = True
            go.config(text="⏹ 停止", bg="#EF4444", activebackground="#DC2626")
            threading.Thread(target=lambda: self._batch_run(chosen, win, go), daemon=True).start()

        ext_btn.config(command=do_extract)
        sel_all.config(command=lambda: ([v.set(1) for *_, v in items], update_count()))
        sel_none.config(command=lambda: ([v.set(0) for *_, v in items], update_count()))
        go.config(command=start_go)

    def _batch_list_links(self, homepage, on_done, win):
        ck = self._get_cookie_args(homepage) or []
        try:
            r = subprocess.run(
                [sys.executable, "-m", "yt_dlp", "--flat-playlist", "--no-warnings",
                 "--print", "%(id)s\t%(url)s", homepage] + ck,
                capture_output=True, text=True, encoding="utf-8", errors="ignore",
                creationflags=subprocess.CREATE_NO_WINDOW)
            links = []
            for line in (r.stdout or "").splitlines():
                if "\t" not in line:
                    continue
                vid, vurl = line.split("\t", 1)
                vid = vid.strip()
                vurl = vurl.strip()
                if not vurl or vurl == "NA":
                    vurl = (f"https://www.bilibili.com/video/{vid}"
                            if vid.startswith("BV") else vid)
                if vid:
                    links.append((vid, vurl))
            if not links:
                self.root.after(0, lambda: messagebox.showerror(
                    "提取失败", "没解析到视频，请确认是 UP主主页链接、cookies 有效", parent=win))
            on_done(links)
        except Exception as e:
            self.root.after(0, lambda: messagebox.showerror("提取失败", str(e), parent=win))

    def _batch_fetch_titles(self, items):
        """B站：用 view 接口补全标题（多线程）"""
        try:
            import requests
            from concurrent.futures import ThreadPoolExecutor
        except Exception:
            return
        def one(it):
            vurl, vid, tvar, _sel = it
            if not vid.startswith("BV"):
                return
            try:
                rr = requests.get("https://api.bilibili.com/x/web-interface/view",
                                  params={"bvid": vid},
                                  headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                                         "AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
                                           "Referer": "https://www.bilibili.com/"},
                                  timeout=8)
                title = rr.json().get("data", {}).get("title", "")
                if title:
                    idx = tvar.get().split(".", 1)[0]
                    self.root.after(0, lambda t=f"{idx}. {title}": tvar.set(t))
            except Exception:
                pass
        with ThreadPoolExecutor(max_workers=8) as ex:
            ex.map(one, list(items))

    def _batch_run(self, chosen, win, go_btn):
        import tempfile, shutil, datetime
        total = len(chosen)
        base_dir = self.transcript_dir or self.record_dir
        out_root = os.path.join(base_dir, "批量文案_" +
                                datetime.datetime.now().strftime("%Y%m%d_%H%M%S"))
        os.makedirs(out_root, exist_ok=True)
        results, fails = [], []
        self.root.after(0, lambda: self._set_text(""))
        self.set_progress(0)
        for i, (url, title) in enumerate(chosen, 1):
            if self._cancel:
                break
            self.set_status(f"⏳ 批量提取 {i}/{total}：{title[:24]}")
            self.set_progress((i - 1) / total * 100)
            tmp = tempfile.mkdtemp(prefix="vd_batch_")
            try:
                ck = self._get_cookie_args(url) or []
                text, ok, reason = self._fetch_transcript(url, ck, tmp)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            if ok and text:
                results.append((i, title, url, text))
                safe = re.sub(r'[\\/:*?"<>|]', "_", title)[:40] or f"video_{i}"
                try:
                    with open(os.path.join(out_root, f"{i:02d}_{safe}.txt"), "w", encoding="utf-8") as f:
                        f.write(f"{title}\n{url}\n\n{text}\n")
                except Exception:
                    pass
            else:
                fails.append((title, url, reason))
            self.set_progress(i / total * 100)

        parts = [f"══════ 批量文案 · 选{total}个 / 成功{len(results)} / 失败{len(fails)} ══════\n"]
        for i, title, url, text in results:
            parts.append(f"▶ {i}. {title}\n{url}\n{text}\n")
        if fails:
            parts.append(f"\n──────── ❌ 失败清单（{len(fails)}个）────────")
            for title, url, reason in fails:
                parts.append(f"· {title}  {url}  —— {reason}")
            try:
                with open(os.path.join(out_root, "_失败清单.txt"), "w", encoding="utf-8") as f:
                    f.write("\n".join(f"{t}\t{u}\t{r}" for t, u, r in fails))
            except Exception:
                pass
        combined = "\n".join(parts)
        self.root.after(0, lambda: self._set_text(combined))
        self.set_progress(100)
        tag = "⏹ 已停止" if self._cancel else "✅ 批量完成"
        self.set_status(f"{tag}：成功 {len(results)}，失败 {len(fails)}")
        self._cancel = False
        self._batch_running = False
        self._play_done_sound()
        self._open_folder(out_root)
        self.root.after(0, lambda: go_btn.config(
            state="normal", text="开始提取选中的文案",
            bg="#7C3AED", activebackground="#6D28D9"))

    def _transcribe_with_groq(self, audio_path):
        """返回 (text: str, segments: [(start, end, text)])"""
        try:
            import requests
        except ImportError:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "requests"],
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            import requests
        self.set_status("⏳ 正在调用 Groq 极速识别…")
        with open(audio_path, "rb") as f:
            resp = requests.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {self.groq_api_key}"},
                files={"file": (os.path.basename(audio_path), f, "audio/mpeg")},
                data={"model": "whisper-large-v3-turbo",
                      "response_format": "verbose_json"},
                timeout=60,
            )
        self._update_groq_quota(resp.headers)
        if resp.status_code == 200:
            data = resp.json()
            text = data.get("text", "").strip()
            segs = [(s["start"], s["end"], s["text"].strip())
                    for s in data.get("segments", []) if s.get("text", "").strip()]
            return text, segs
        raise Exception(f"Groq API 错误 {resp.status_code}: {resp.text[:200]}")

    def _audio_duration(self, path):
        """用 ffmpeg 读取音频时长（秒），失败返回 0"""
        ffmpeg_exe = self.ffmpeg_path or "ffmpeg"
        r = subprocess.run([ffmpeg_exe, "-i", path],
                           capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        err = r.stderr.decode("utf-8", errors="ignore")
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)", err)
        if m:
            return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        return 0.0

    def _transcribe_with_groq_chunked(self, audio_path, idx, total, basename, tmp_dir,
                                      base=None, span=None):
        """长音频切成 10 分钟分段，逐段用 Groq 识别后按时间戳拼接，返回 (text, segments)"""
        import glob
        ffmpeg_exe = self.ffmpeg_path or "ffmpeg"
        chunk_dir = os.path.join(tmp_dir, "chunks")
        os.makedirs(chunk_dir, exist_ok=True)
        CHUNK_SEC = 600   # 10 分钟一段，转 16kHz 单声道后每段仅几 MB

        self.set_status(f"⏳ [{idx}/{total}] 正在切分音频：{basename}")
        self.pulse_start()                            # 切分阶段无法测量，先脉冲
        subprocess.run(
            [ffmpeg_exe, "-i", audio_path, "-ar", "16000", "-ac", "1",
             "-f", "segment", "-segment_time", str(CHUNK_SEC),
             "-acodec", "libmp3lame", "-q:a", "9",
             os.path.join(chunk_dir, "chunk_%03d.mp3"), "-y"],
            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        self.pulse_stop()
        chunks = sorted(glob.glob(os.path.join(chunk_dir, "chunk_*.mp3")))
        if not chunks:
            # 切分失败则退回整文件直接尝试（可能因超限报错）
            return self._transcribe_with_groq(audio_path)

        n = len(chunks)
        all_text, all_segs = [], []
        offset = 0.0
        for ci, cpath in enumerate(chunks, 1):
            self.set_status(f"⏳ [{idx}/{total}] Groq 分段识别 {ci}/{n} 段：{basename}")
            try:
                t, segs = self._transcribe_with_groq(cpath)
            except Exception as e:
                t, segs = f"（第{ci}段识别失败：{e}）", []
            if t:
                all_text.append(t)
            for (s, e, txt) in segs:
                all_segs.append((s + offset, e + offset, txt))
            offset += self._audio_duration(cpath)
            if base is not None and span is not None:   # 每段完成更新总进度
                self.set_progress(base + span * (ci / n))

        return "".join(all_text).strip(), all_segs

    def _ocr_with_groq(self, image_path):
        """用 Groq 视觉模型提取图片文字（自动过滤 UI 噪声，保留正文）"""
        import base64
        try:
            import requests
        except ImportError:
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "requests"],
                           capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
            import requests

        file_mb = os.path.getsize(image_path) / 1024 / 1024
        if file_mb > 4:
            self.set_status(f"⚠️ 图片 {file_mb:.1f}MB 超过 Groq 限制（4MB），尝试压缩…")
            try:
                from PIL import Image
                import io
                img = Image.open(image_path)
                img.thumbnail((2048, 2048), Image.LANCZOS)
                buf = io.BytesIO()
                img.save(buf, format="JPEG", quality=85)
                image_b64 = base64.b64encode(buf.getvalue()).decode()
                mime = "image/jpeg"
            except Exception:
                raise Exception(f"图片超过 4MB 且无法自动压缩，请先手动缩小后再试")
        else:
            with open(image_path, "rb") as f:
                image_b64 = base64.b64encode(f.read()).decode()
            ext = os.path.splitext(image_path)[1].lower()
            mime = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
                    "webp": "image/webp", "bmp": "image/bmp", "gif": "image/gif"}.get(ext.lstrip("."), "image/jpeg")

        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.groq_api_key}",
                     "Content-Type": "application/json"},
            json={
                "model": "meta-llama/llama-4-scout-17b-16e-instruct",
                "messages": [{
                    "role": "user",
                    "content": [
                        {"type": "image_url",
                         "image_url": {"url": f"data:{mime};base64,{image_b64}"}},
                        {"type": "text",
                         "text": "请提取这张图片中的正文文字内容。忽略导航栏、按钮、标签、广告等界面元素，只保留主要的文章或帖子正文。直接输出原文，不要加任何解释或前缀。"}
                    ]
                }],
                "max_tokens": 4096,
            },
            timeout=60,
        )
        self._update_groq_quota(resp.headers)
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"].strip()
        raise Exception(f"Groq Vision 错误 {resp.status_code}: {resp.text[:300]}")

    def _ocr_with_easyocr(self, image_path):
        """用 EasyOCR 本地识别图片文字（支持中英文）"""
        self.set_status("⏳ 安装 OCR 依赖（首次约 2-3 分钟）…")
        try:
            import easyocr
        except ImportError:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "-q", "easyocr"],
                creationflags=subprocess.CREATE_NO_WINDOW)
            import easyocr
        self.set_status("⏳ 加载 OCR 模型（首次需下载约 300MB）…")
        reader = easyocr.Reader(["ch_sim", "en"], gpu=False, verbose=False)
        self.set_status("⏳ 正在识别图片文字…")
        results = reader.readtext(image_path, detail=0, paragraph=True)
        return "\n".join(results).strip()

    def _segments_to_srt(self, segments):
        def fmt(sec):
            h, rem = divmod(sec, 3600)
            m, s = divmod(rem, 60)
            ms = round((s - int(s)) * 1000)
            return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{ms:03d}"

        lines = []
        for i, (start, end, text) in enumerate(segments, 1):
            if text:
                lines += [str(i), f"{fmt(start)} --> {fmt(end)}", text, ""]
        return "\n".join(lines)

    def _export_srt(self):
        if not self._last_segments:
            return
        if len(self._last_segments) == 1:
            entry = self._last_segments[0]
            default = os.path.splitext(entry["file"])[0] + ".srt"
            path = filedialog.asksaveasfilename(
                title="保存字幕文件",
                initialfile=default,
                defaultextension=".srt",
                filetypes=[("SRT 字幕", "*.srt"), ("所有文件", "*.*")],
            )
            if path:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self._segments_to_srt(entry["segments"]))
                self.set_status(f"✅ 字幕已保存：{os.path.basename(path)}")
        else:
            # 批量：各自保存到源文件所在目录
            saved, failed = [], []
            for entry in self._last_segments:
                if not entry["segments"]:
                    continue
                srt_path = os.path.join(
                    os.path.dirname(entry["path"]),
                    os.path.splitext(entry["file"])[0] + ".srt",
                )
                try:
                    with open(srt_path, "w", encoding="utf-8") as f:
                        f.write(self._segments_to_srt(entry["segments"]))
                    saved.append(os.path.basename(srt_path))
                except Exception as e:
                    failed.append(f"{entry['file']}：{e}")
            if failed:
                messagebox.showerror("部分保存失败", "\n".join(failed))
            if saved:
                messagebox.showinfo("导出完成",
                    f"已保存 {len(saved)} 个字幕文件到各视频所在目录：\n" +
                    "\n".join(saved))
                self.set_status(f"✅ 已导出 {len(saved)} 个 SRT 字幕文件")

    def _parse_subtitle(self, path):
        try:
            with open(path, encoding="utf-8", errors="ignore") as f:
                content = f.read()
            # 去掉 VTT 头
            content = re.sub(r"WEBVTT[^\n]*\n", "", content)
            # 去掉时间戳行
            content = re.sub(
                r"\d{1,2}:\d{2}:\d{2}[.,]\d{3}\s*-->\s*\d{1,2}:\d{2}:\d{2}[.,]\d{3}[^\n]*\n",
                "", content)
            content = re.sub(
                r"\d{1,2}:\d{2}[.,]\d{3}\s*-->\s*\d{1,2}:\d{2}[.,]\d{3}[^\n]*\n",
                "", content)
            # 去掉 SRT 序号行和 HTML 标签
            content = re.sub(r"^\d+\s*$", "", content, flags=re.MULTILINE)
            content = re.sub(r"<[^>]+>", "", content)
            # 去重行（VTT 滚动字幕会重复）
            lines, seen = [], set()
            for line in content.splitlines():
                line = line.strip()
                if line and line not in seen:
                    seen.add(line)
                    lines.append(line)
            result = "\n".join(lines)
            return result if len(result) > 10 else None
        except Exception:
            return None

    def _set_text(self, text):
        self.text_area.config(state="normal")
        self.text_area.delete("1.0", "end")
        self.text_area.insert("1.0", text)
        self.text_area.config(state="disabled")

    def _copy_text(self):
        text = self.text_area.get("1.0", "end").strip()
        if not text:
            messagebox.showinfo("提示", "还没有提取到文案，请先点「📋 提取文案」")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.set_status("✅ 已复制到剪贴板")

    # ── Groq 文本对话（清洗等通用文本任务）──────────────────
    def _groq_chat(self, prompt, max_tokens=4096):
        import requests
        resp = requests.post(
            "https://api.groq.com/openai/v1/chat/completions",
            headers={"Authorization": f"Bearer {self.groq_api_key}",
                     "Content-Type": "application/json"},
            json={"model": "llama-3.3-70b-versatile",
                  "messages": [{"role": "user", "content": prompt}],
                  "temperature": 0.3, "max_tokens": max_tokens},
            timeout=60,
        )
        self._update_groq_quota(resp.headers)
        if resp.status_code == 200:
            return resp.json()["choices"][0]["message"]["content"].strip()
        raise Exception(f"Groq 错误 {resp.status_code}: {resp.text[:200]}")

    # ── 文本清洗 ────────────────────────────────────────────
    def _clean_text(self):
        text = self.text_area.get("1.0", "end").strip()
        if not text:
            messagebox.showinfo("提示", "还没有文案可清洗")
            return
        if not self.groq_api_key:
            messagebox.showwarning("需要 Groq Key", "文本清洗需要在上方填入 Groq API Key")
            return
        self.clean_btn.config(state="disabled", text="清洗中…")
        self.set_status("⏳ 正在用 AI 清洗文本…")
        threading.Thread(target=self._do_clean, args=(text,), daemon=True).start()

    def _do_clean(self, text):
        try:
            # 过长则分块清洗，避免超出上下文
            chunk_size = 6000
            blocks = [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]
            cleaned_parts = []
            for bi, block in enumerate(blocks, 1):
                if len(blocks) > 1:
                    self.set_status(f"⏳ AI 清洗中 {bi}/{len(blocks)} 段…")
                prompt = (
                    "下面是一段语音转写的文案，比较口语化、没有标点。请帮我清洗：\n"
                    "1. 去掉「嗯、啊、那个、这个、就是说」等口水词和重复；\n"
                    "2. 补全标点符号、合理分段；\n"
                    "3. 不改变原意、不增删信息、不做总结。\n"
                    "直接输出清洗后的正文，不要任何解释或前缀。\n\n" + block
                )
                cleaned_parts.append(self._groq_chat(prompt))
            cleaned = "\n\n".join(cleaned_parts)
            self.root.after(0, lambda c=cleaned: self._set_text(c))
            self.set_status("✅ 文本清洗完成")
            self._play_done_sound()
        except Exception as e:
            self.set_status(f"❌ 清洗失败：{e}")
            self.root.after(0, lambda: messagebox.showerror("清洗失败", str(e)[:200]))
        finally:
            self.root.after(0, lambda: self.clean_btn.config(state="normal", text="✨ 清洗"))

    # ── AI 快速总结 ─────────────────────────────────────────
    def _summarize(self):
        text = self.text_area.get("1.0", "end").strip()
        # 去掉已有摘要，只统计正文
        marker = "──────── 正文 ────────"
        body_only = text.split(marker, 1)[1].strip() if marker in text else text
        if not body_only:
            messagebox.showinfo("提示", "还没有文案可总结")
            return
        if not self.groq_api_key:
            messagebox.showwarning("需要 Groq Key", "AI 总结需要在上方填入 Groq API Key")
            return
        self.sum_btn.config(state="disabled", text="总结中…")
        self.set_status("⏳ 正在用 AI 总结…")
        threading.Thread(target=self._do_summarize, args=(body_only,), daemon=True).start()

    def _do_summarize(self, text):
        try:
            # 过长先分段缩写再汇总（map-reduce）
            if len(text) > 12000:
                chunk_size = 8000
                blocks = [text[i:i + chunk_size] for i in range(0, len(text), chunk_size)]
                partials = []
                for bi, b in enumerate(blocks, 1):
                    self.set_status(f"⏳ 总结中 {bi}/{len(blocks)} 段…")
                    partials.append(self._groq_chat("用一段话概括这部分内容的要点：\n" + b, max_tokens=400))
                base = "\n".join(partials)
            else:
                base = text
            prompt = (
                "用中文总结下面的视频文案，按这个格式输出：\n"
                "【主旨】一句话说清讲了什么\n"
                "【大纲】3-6 条核心要点，每条一行，简洁\n"
                "总共不超过 350 字，不要加别的解释。\n\n" + base
            )
            summary = self._groq_chat(prompt, max_tokens=800)
            self.root.after(0, lambda s=summary: self._prepend_summary(s))
            self.set_status("✅ 总结完成")
            self._play_done_sound()
        except Exception as e:
            self.set_status(f"❌ 总结失败：{e}")
            self.root.after(0, lambda: messagebox.showerror("总结失败", str(e)[:200]))
        finally:
            self.root.after(0, lambda: self.sum_btn.config(state="normal", text="📝 总结"))

    def _prepend_summary(self, summary):
        """把摘要放到文本区顶部；重复总结时替换旧摘要，正文不变"""
        cur = self.text_area.get("1.0", "end").strip()
        marker = "──────── 正文 ────────"
        body = cur.split(marker, 1)[1].strip() if marker in cur else cur
        new = f"📝 AI 摘要\n{summary}\n\n{marker}\n{body}"
        self._set_text(new)

    # ── 一键存进 Obsidian ───────────────────────────────────
    def _save_to_obsidian(self):
        text = self.text_area.get("1.0", "end").strip()
        if not text:
            messagebox.showinfo("提示", "还没有文案可保存")
            return
        vault = self.obsidian_vault
        if not vault or not os.path.isdir(vault):
            messagebox.showerror("Obsidian 库不存在",
                                 f"配置的库路径无效：\n{vault}\n\n请在配置文件里修改 obsidian_vault")
            return
        try:
            out_dir = os.path.join(vault, self.obsidian_subdir or "视频文案")
            os.makedirs(out_dir, exist_ok=True)
            # 用文案首行（去▶标记）当标题
            first = text.splitlines()[0].lstrip("▶ ").strip()
            title = re.sub(r'[\\/:*?"<>|]', "_", first)[:40] or "视频文案"
            import datetime
            today = datetime.date.today().isoformat()
            fname = f"{today}_{title}.md"
            path = os.path.join(out_dir, fname)
            # 重名加序号
            base, ext = os.path.splitext(path)
            k = 1
            while os.path.exists(path):
                path = f"{base}_{k}{ext}"
                k += 1
            now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
            with open(path, "w", encoding="utf-8") as f:
                f.write(f"# {title}\n\n> 来源：视频文案我全要 · {now}\n\n---\n\n{text}\n")
            self.set_status(f"✅ 已存入 Obsidian：{os.path.basename(path)}")
            messagebox.showinfo("已存入 Obsidian",
                                f"保存成功：\n{path}\n\n（在「{self.obsidian_subdir}」文件夹，会自动同步到手机）")
        except Exception as e:
            self.set_status(f"❌ 保存失败：{e}")
            messagebox.showerror("保存失败", str(e)[:200])

    def set_status(self, text):
        self.root.after(0, lambda: self.status_var.set(text))

    def _update_groq_quota(self, headers):
        """从 Groq 响应头读取剩余请求额度，更新进度条"""
        try:
            lim = int(headers.get("x-ratelimit-limit-requests", 0))
            rem = int(headers.get("x-ratelimit-remaining-requests", -1))
            reset = headers.get("x-ratelimit-reset-requests", "")
            if lim <= 0 or rem < 0:
                return
            pct = rem / lim * 100
            color = "#10B981" if pct > 30 else ("#F59E0B" if pct > 10 else "#EF4444")
            def _do():
                try:
                    ttk.Style().configure("quota.Horizontal.TProgressbar", background=color)
                    self.quota_bar["value"] = pct
                    self.quota_lbl.config(text=f"{rem}/{lim} 次" + (f" · {reset}后重置" if reset else ""))
                except Exception:
                    pass
            self.root.after(0, _do)
        except Exception:
            pass

    def _probe_groq_quota(self):
        """启动时用一小段静音探测一次，立刻显示额度"""
        if not self.groq_api_key:
            return
        try:
            import io, wave, requests
            buf = io.BytesIO()
            w = wave.open(buf, "wb"); w.setnchannels(1); w.setsampwidth(2)
            w.setframerate(16000); w.writeframes(b"\x00" * 32000); w.close()
            r = requests.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {self.groq_api_key}"},
                files={"file": ("a.wav", buf.getvalue(), "audio/wav")},
                data={"model": "whisper-large-v3-turbo", "response_format": "text"},
                timeout=20)
            self._update_groq_quota(r.headers)
        except Exception:
            pass

    def _play_done_sound(self):
        """下载/识别完成时播放提示音（异步，不阻塞）"""
        def _beep():
            try:
                import winsound
                winsound.PlaySound("SystemAsterisk",
                                   winsound.SND_ALIAS | winsound.SND_ASYNC)
            except Exception:
                pass
        threading.Thread(target=_beep, daemon=True).start()

    def _toggle_theme(self):
        if (self.extracting or getattr(self, "_batch_running", False)
                or self.recording or self.live_on or self.screen_recording):
            messagebox.showinfo("提示", "正在录制/识别中，完成后再切换主题")
            return
        self.dark_mode = not self.dark_mode
        self._save_config()
        self._rebuild_ui()

    def _rebuild_ui(self):
        text, url = "", ""
        files = self.local_file_paths[:]
        segs = self._last_segments
        try:
            text = self.text_area.get("1.0", "end")
            url = self.url_var.get()
        except Exception:
            pass
        for w in self.root.winfo_children():
            try:
                w.destroy()
            except Exception:
                pass
        self.root.configure(bg="#1E1E2E" if self.dark_mode else "#f5f5f5")
        self.setup_ui()
        self.local_file_paths = files
        self._last_segments = segs
        try:
            self.url_var.set(url)
            self._refresh_file_list()
            self._set_text(text.strip())
        except Exception:
            pass
        self.set_status("✅ 已切换" + ("深色" if self.dark_mode else "浅色") + "模式")

    def _on_close(self):
        try:
            self._save_config()       # 记住窗口大小/深色模式等
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = VideoDownloader()
    app.run()
