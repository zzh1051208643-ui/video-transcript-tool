# 视频文案我全要

一个 Windows 桌面小工具：**下载视频 + 一键提取文案**。支持 B站、YouTube、抖音、小红书等数百个网站，也支持本地视频 / 音频 / 截图的文字识别。

![Python](https://img.shields.io/badge/Python-3.10+-blue) ![Platform](https://img.shields.io/badge/Platform-Windows-lightgrey)

## ✨ 功能

- **在线下载**：粘贴链接即可下载，支持选择画质 / 仅音频 / 仅画面
- **在线提取文案**：自动获取平台字幕，没有字幕则下载音频做语音识别
- **本地批量识别**：拖入多个视频 / 音频 / 截图，批量提取文字
  - 视频 / 音频 → 语音转文字
  - 图片 / 截图 → OCR 识别（自动附在文案最后）
- **长视频自动分段**：超过 25MB 的音频自动切段识别，1 小时视频也能几分钟搞定
- **SRT 字幕导出**：带时间戳，可导出标准 SRT
- **完成提示音**：下载 / 识别完成自动提醒

## 🚀 使用

1. 安装依赖：
   ```bash
   pip install yt-dlp tkinterdnd2 requests
   ```
   （首次运行会自动安装 ffmpeg、faster-whisper 等其余依赖）
2. 双击运行 `视频下载工具.pyw`

## ⚙️ 识别引擎

| 情况 | 引擎 |
|------|------|
| 填了 Groq API Key | Groq 极速云端识别（推荐） |
| 没填 Key | 本地模型（faster-whisper / EasyOCR），免费但较慢 |

> Groq Key 在软件界面内填写，保存在本机 `%APPDATA%\VideoDownloader\config.json`，**不会随代码上传**。

## 🔒 隐私说明

- API Key、Cookies 等敏感信息均存储在本地用户目录，不包含在代码仓库中
- 使用 Groq 云端识别时，音频 / 图片会上传至 Groq 服务器处理；介意隐私可不填 Key，改用本地模型

## 📝 说明

本工具仅供个人学习与备份用途，请遵守各平台的服务条款与版权规定。
