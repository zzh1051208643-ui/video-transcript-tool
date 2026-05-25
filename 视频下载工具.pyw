import tkinter as tk
from tkinter import ttk, messagebox, filedialog, scrolledtext
import subprocess
import threading
import os
import sys
import re
import json
import tempfile


CONFIG_FILE = os.path.join(os.path.expandvars("%APPDATA%"), "VideoDownloader", "config.json")

DEFAULTS = {
    "save_path":    r"F:\b站直播\b站视频",
    "bili_cookies": r"F:\b站直播\bilibili_cookies.txt",
    "dy_cookies":   r"F:\b站直播\douyin_cookies.txt",
    "xhs_cookies":  r"F:\b站直播\xhs_cookies.txt",
    "groq_api_key": "",
}

# 平台识别：域名关键词 → cookies key
# cookies 策略：file=用文件，browser=从浏览器实时读
PLATFORM_MAP = [
    (["bilibili.com", "b23.tv"],          "file",    "bili_cookies"),
    (["douyin.com"],                      "browser", "edge"),
    (["xiaohongshu.com", "xhslink.com"],  "file",    "xhs_cookies"),
]


class VideoDownloader:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("视频下载工具 v1.7")
        self.root.geometry("580x690")
        self.root.resizable(False, True)
        self.root.configure(bg="#f5f5f5")

        cfg = self._load_config()
        self.save_path    = cfg["save_path"]
        self.bili_cookies = cfg["bili_cookies"]
        self.dy_cookies   = cfg["dy_cookies"]
        self.xhs_cookies  = cfg["xhs_cookies"]
        self.groq_api_key  = cfg["groq_api_key"]
        self.download_type = tk.StringVar(value="both")
        self.downloading   = False
        self.extracting    = False
        self.ffmpeg_path  = None
        self.format_map   = {}

        self.setup_ui()
        self.root.after(200, self.check_environment)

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
                }, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # ── UI ───────────────────────────────────────────────
    def setup_ui(self):
        header = tk.Frame(self.root, bg="#1976D2", height=52)
        header.pack(fill="x")
        header.pack_propagate(False)
        tk.Label(header, text="🎬  视频下载工具",
                 font=("微软雅黑", 13, "bold"), bg="#1976D2", fg="white"
                 ).pack(side="left", padx=20, pady=14)
        tk.Label(header, text="支持 B站 · YouTube · 抖音 · 小红书 等数百个网站",
                 font=("微软雅黑", 8), bg="#1976D2", fg="#BBDEFB"
                 ).pack(side="right", padx=20)

        body = tk.Frame(self.root, bg="#f5f5f5", padx=24, pady=14)
        body.pack(fill="both", expand=True)

        tk.Label(body, text="粘贴视频链接", bg="#f5f5f5",
                 font=("微软雅黑", 10, "bold"), fg="#333").pack(anchor="w")

        url_row = tk.Frame(body, bg="#f5f5f5")
        url_row.pack(fill="x", pady=(4, 10))
        self.url_var = tk.StringVar()
        self.url_entry = tk.Entry(url_row, textvariable=self.url_var,
                                   font=("Arial", 11), relief="solid", bd=1, bg="white")
        self.url_entry.pack(side="left", fill="x", expand=True, ipady=6)
        self.url_entry.bind("<Return>", lambda e: self.start_download())

        self.fetch_btn = tk.Button(url_row, text=" 获取画质 ", command=self.fetch_formats,
                                    bg="#1976D2", fg="white", font=("微软雅黑", 9),
                                    relief="flat", cursor="hand2",
                                    activebackground="#1565C0", activeforeground="white")
        self.fetch_btn.pack(side="right", padx=(6, 0), ipady=6)

        self.download_btn = tk.Button(url_row, text="  下 载  ", command=self.start_download,
                                       bg="#43A047", fg="white", font=("微软雅黑", 10, "bold"),
                                       relief="flat", cursor="hand2",
                                       activebackground="#388E3C", activeforeground="white")
        self.download_btn.pack(side="right", padx=(6, 0), ipady=6)

        self.extract_btn = tk.Button(url_row, text="📋 提取文案", command=self.extract_text,
                                      bg="#F57C00", fg="white", font=("微软雅黑", 9),
                                      relief="flat", cursor="hand2",
                                      activebackground="#E65100", activeforeground="white")
        self.extract_btn.pack(side="right", padx=(6, 0), ipady=6)

        # 下载类型
        type_row = tk.Frame(body, bg="#f5f5f5")
        type_row.pack(fill="x", pady=(0, 6))
        tk.Label(type_row, text="下载类型：", bg="#f5f5f5", font=("微软雅黑", 9), fg="#666").pack(side="left")
        for label, val in [("🎵 仅音频", "audio"), ("🎬 仅画面", "video"), ("📦 音频+画面", "both")]:
            tk.Radiobutton(type_row, text=label, variable=self.download_type, value=val,
                           bg="#f5f5f5", font=("微软雅黑", 9), activebackground="#f5f5f5",
                           command=self._on_type_change).pack(side="left", padx=(0, 10))

        # 画质
        q_row = tk.Frame(body, bg="#f5f5f5")
        q_row.pack(fill="x", pady=(0, 8))
        tk.Label(q_row, text="画质选择：", bg="#f5f5f5", font=("微软雅黑", 9), fg="#666").pack(side="left")
        self.quality_var = tk.StringVar(value="自动最高画质")
        self.quality_box = ttk.Combobox(q_row, textvariable=self.quality_var,
                                         values=["自动最高画质"], state="readonly",
                                         width=28, font=("微软雅黑", 9))
        self.quality_box.pack(side="left")
        tk.Label(q_row, text="  （先点「获取画质」加载选项）",
                 bg="#f5f5f5", font=("微软雅黑", 8), fg="#bbb").pack(side="left")

        # 保存路径
        p_row = tk.Frame(body, bg="#f5f5f5")
        p_row.pack(fill="x", pady=(0, 6))
        tk.Label(p_row, text="保存到：", bg="#f5f5f5", font=("微软雅黑", 9), fg="#666").pack(side="left")
        self.path_label = tk.Label(p_row, text=self.save_path, bg="#f5f5f5",
                                    font=("微软雅黑", 9), fg="#1976D2", cursor="hand2")
        self.path_label.pack(side="left")
        self.path_label.bind("<Button-1>", self.choose_path)
        tk.Label(p_row, text="  （点击修改）", bg="#f5f5f5", font=("微软雅黑", 8), fg="#bbb").pack(side="left")

        # Cookies — B站
        ck1 = tk.Frame(body, bg="#f5f5f5")
        ck1.pack(fill="x", pady=(0, 3))
        tk.Label(ck1, text="B站 Cookies：", bg="#f5f5f5", font=("微软雅黑", 9), fg="#666", width=13, anchor="w").pack(side="left")
        self.bili_ck_label = tk.Label(ck1, text=self._ck_display(self.bili_cookies),
                                       bg="#f5f5f5", font=("微软雅黑", 9), fg="#1976D2", cursor="hand2")
        self.bili_ck_label.pack(side="left")
        self.bili_ck_label.bind("<Button-1>", lambda e: self.choose_cookies("bili"))

        # 抖音 → 跳转网页
        ck2 = tk.Frame(body, bg="#f5f5f5")
        ck2.pack(fill="x", pady=(0, 3))
        tk.Label(ck2, text="抖音：", bg="#f5f5f5", font=("微软雅黑", 9), fg="#666", width=13, anchor="w").pack(side="left")
        tk.Label(ck2, text="粘贴链接后点「下载」→ 自动打开下载网站并复制链接",
                 bg="#f5f5f5", font=("微软雅黑", 9), fg="#43A047").pack(side="left")

        # Cookies — 小红书
        ck3 = tk.Frame(body, bg="#f5f5f5")
        ck3.pack(fill="x", pady=(0, 10))
        tk.Label(ck3, text="小红书 Cookies：", bg="#f5f5f5", font=("微软雅黑", 9), fg="#666", width=13, anchor="w").pack(side="left")
        self.xhs_ck_label = tk.Label(ck3, text=self._ck_display(self.xhs_cookies),
                                      bg="#f5f5f5", font=("微软雅黑", 9), fg="#1976D2", cursor="hand2")
        self.xhs_ck_label.pack(side="left")
        self.xhs_ck_label.bind("<Button-1>", lambda e: self.choose_cookies("xhs"))
        tk.Label(ck3, text="  （点击选择，各平台分开配置）",
                 bg="#f5f5f5", font=("微软雅黑", 8), fg="#999").pack(side="left")

        # Groq API Key
        gk_row = tk.Frame(body, bg="#f5f5f5")
        gk_row.pack(fill="x", pady=(0, 10))
        tk.Label(gk_row, text="Groq API Key：", bg="#f5f5f5", font=("微软雅黑", 9),
                 fg="#666", width=13, anchor="w").pack(side="left")
        self.groq_key_var = tk.StringVar(value=self.groq_api_key)
        groq_entry = tk.Entry(gk_row, textvariable=self.groq_key_var,
                              font=("微软雅黑", 9), show="*",
                              relief="solid", bd=1, bg="white", width=40)
        groq_entry.pack(side="left")
        groq_entry.bind("<FocusOut>", self._save_groq_key)
        groq_entry.bind("<Return>",   self._save_groq_key)
        tk.Label(gk_row, text="  ⚡ 填入后极速识别",
                 bg="#f5f5f5", font=("微软雅黑", 8), fg="#43A047").pack(side="left")

        # 进度条
        style = ttk.Style()
        style.configure("green.Horizontal.TProgressbar", troughcolor="#e0e0e0", background="#43A047")
        self.progress_var = tk.DoubleVar()
        self.progress = ttk.Progressbar(body, variable=self.progress_var,
                                         maximum=100, style="green.Horizontal.TProgressbar")
        self.progress.pack(fill="x", pady=(0, 8))

        self.status_var = tk.StringVar(value="⏳ 正在检查运行环境，请稍候...")
        tk.Label(body, textvariable=self.status_var, bg="#f5f5f5", font=("微软雅黑", 9),
                 fg="#444", wraplength=532, justify="left").pack(anchor="w")

        # ── 文案区域 ─────────────────────────────────────────
        sep = tk.Frame(body, bg="#e0e0e0", height=1)
        sep.pack(fill="x", pady=(10, 6))

        txt_hdr = tk.Frame(body, bg="#f5f5f5")
        txt_hdr.pack(fill="x")
        tk.Label(txt_hdr, text="提取的文案", bg="#f5f5f5",
                 font=("微软雅黑", 9, "bold"), fg="#333").pack(side="left")
        tk.Button(txt_hdr, text="复制全文", command=self._copy_text,
                  bg="#546E7A", fg="white", font=("微软雅黑", 8),
                  relief="flat", cursor="hand2", pady=2, padx=8).pack(side="right")

        self.text_area = scrolledtext.ScrolledText(
            body, font=("微软雅黑", 9), relief="solid", bd=1,
            bg="white", wrap="word", height=9, state="disabled")
        self.text_area.pack(fill="both", expand=True, pady=(4, 0))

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
                self.root.after(0, lambda: self._set_text("❌ 音频下载失败，请检查链接或 Cookies"))
                self.set_status("❌ 音频下载失败")
                return

            audio_path = os.path.join(tmp_dir, audio_files[0])

            if self.groq_api_key:
                text = self._transcribe_with_groq(audio_path)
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
                segments, _ = model.transcribe(audio_path, beam_size=5, language=None)
                text = "".join(seg.text for seg in segments).strip()

            if text:
                self.root.after(0, lambda t=text: self._set_text(t))
                self.set_status("✅ 语音识别完成")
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

    def _transcribe_with_groq(self, audio_path):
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
                      "response_format": "text"},
                timeout=60,
            )
        if resp.status_code == 200:
            return resp.text.strip()
        raise Exception(f"Groq API 错误 {resp.status_code}: {resp.text[:200]}")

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

    def set_status(self, text):
        self.root.after(0, lambda: self.status_var.set(text))

    def run(self):
        self.root.mainloop()


if __name__ == "__main__":
    app = VideoDownloader()
    app.run()
