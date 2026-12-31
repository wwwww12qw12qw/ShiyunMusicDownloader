# -*- coding: utf-8 -*-
"""单曲下载流程：解析直链 → 流式下载 → 识别真实格式 → 写入封面/歌词/标签 → 落盘。"""
import os
import re
import time

from netease_api import LEVEL_DESC, NeteaseError
from tagging import detect_audio_format, embed_metadata
from lyrics import merge_bilingual_lyrics

_INVALID = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def sanitize_filename(name, maxlen=110):
    name = (name or "").strip()
    name = _INVALID.sub("_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = "未知歌曲"
    if len(name) > maxlen:
        name = name[:maxlen].rstrip(" .")
    return name


def unique_base(outdir, base):
    """为一首歌选一个不冲突的文件主名（同时考虑音频与 .lrc 伴随文件）。"""
    candidate = base
    n = 2
    while True:
        exists = any(os.path.exists(os.path.join(outdir, candidate + ext))
                     for ext in (".mp3", ".flac", ".m4a", ".ogg", ".wav", ".lrc"))
        if not exists:
            return candidate
        candidate = "%s (%d)" % (base, n)
        n += 1


def _fmt_size(n):
    n = float(n or 0)
    if n >= 1048576:
        return "%.1f MB" % (n / 1048576.0)
    if n >= 1024:
        return "%.0f KB" % (n / 1024.0)
    return "%d B" % int(n)


def download_song(api, song, level, outdir, embed=True, save_lrc=True, progress=None, log=None,
                  cancel_event=None):
    """
    下载一首歌。progress(loaded, total)；log(str)。
    返回 dict(path,lrc_path,format,level,size,warnings,title,artist)。
    """
    if log is None:
        log = lambda s: None
    os.makedirs(outdir, exist_ok=True)
    song = dict(song)
    # 尽量补全详情（封面 / 曲目号 / 专辑）
    try:
        detail = api.get_song_detail(song["id"])
        for k, v in detail.items():
            if v not in (None, "", 0) or k == "fee":
                song[k] = v
    except Exception:
        pass
    title = song.get("name") or "未知歌曲"
    artist = song.get("artist") or "未知歌手"
    album = song.get("album") or ""

    log("解析下载地址：%s - %s（目标音质：%s）" % (artist, title, LEVEL_DESC.get(level, level)))
    info = api.get_audio_url(song, level)
    url = info["url"]
    api_level = info.get("level") or level
    log("  实际返回音质：%s，类型：%s，大小：%s" % (LEVEL_DESC.get(api_level, api_level),
                                                (info.get("type") or "").upper(), _fmt_size(info.get("size"))))
    # 网易云对无权益账号的 VIP/付费歌曲会返回 30 秒试听片段：freeTrialInfo={start:0,end:30}
    # 这种片段不能当完整歌曲保存，直接明确报错，避免下出一个 30 秒的假“完整文件”。
    trial = info.get("trial")
    if trial:
        try:
            secs = int(round((int(trial.get("end") or 0) - int(trial.get("start") or 0))))
        except Exception:
            secs = 30
        if secs <= 0:
            secs = 30
        msg = ("VIP/版权限制：当前账号只能拿到 %d 秒试听片段（不是完整歌曲）。"
               "需要登录有黑胶 VIP/SVIP 权益的账号" % secs)
        log("  " + msg + "；已停止，不保存试听片段。")
        raise NeteaseError(msg)

    base = sanitize_filename("%s - %s" % (artist, title))
    part_path = os.path.join(outdir, ".ncm_dl_%d_%d.part" % (os.getpid(), int(time.time() * 1000) % 100000000))
    try:
        log("开始下载：%s" % title)
        api.download_to(url, part_path, progress=progress, cancel_event=cancel_event)

        fmt = detect_audio_format(part_path)
        if fmt == "unknown":
            fmt = (info.get("type") or "mp3").lower()
        if fmt not in ("mp3", "flac", "m4a", "ogg", "wav"):
            fmt = "mp3"
        final_base = unique_base(outdir, base)
        final_path = os.path.join(outdir, final_base + "." + fmt)
        os.replace(part_path, final_path)

        warnings = []
        cover = None
        lyrics = ""
        bilingual_added = False
        need_lyrics = embed or save_lrc
        if need_lyrics:
            try:
                bundle = api.get_lyric_bundle(song["id"])
                lyrics, bilingual_added = merge_bilingual_lyrics(
                    bundle.get("original", ""), bundle.get("translation", ""), bundle.get("romaji", ""))
                if bundle.get("translation"):
                    log("  歌词：发现中文翻译，已按时间轴合并为双语歌词")
                elif bundle.get("romaji"):
                    log("  歌词：发现罗马音，已按时间轴合并")
            except Exception:
                lyrics = ""
        if embed and song.get("cover"):
            cover = api.fetch_bytes(song["cover"])
        if embed:
            warnings = embed_metadata(final_path, fmt, title=title, artist=artist, album=album,
                                      track_no=song.get("track_no") or 0, track_total=song.get("track_total") or 0,
                                      cover=cover, lyrics=lyrics, publisher=song.get("publisher") or "",
                                      publish_time=song.get("publish_time") or 0,
                                      source_url="https://music.163.com/song?id=%s" % song.get("id"))
            for w in warnings:
                log("  提示：" + w)

        lrc_path = None
        if save_lrc:
            if lyrics:
                lrc_path = os.path.join(outdir, final_base + ".lrc")
                with open(lrc_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(lyrics)
            else:
                log("  网易云没有这首歌的歌词（纯音乐/未上传），跳过 .lrc")

        size = os.path.getsize(final_path)
        res = {"path": final_path, "lrc_path": lrc_path, "format": fmt, "level": api_level,
               "size": size, "warnings": warnings, "title": title, "artist": artist,
               "requested_level": level, "br": info.get("br") or 0}
        log("下载完成：%s  [%s %s]" % (final_path, fmt.upper(), _fmt_size(size)))
        return res
    finally:
        try:
            if os.path.exists(part_path):
                os.remove(part_path)
        except OSError:
            pass
