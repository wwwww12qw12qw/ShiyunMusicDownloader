# -*- coding: utf-8 -*-
"""单曲下载流程：解析直链 → 流式下载 → 识别真实格式 → 写入封面/歌词/标签 → 落盘。"""
import os
import re
import time

from netease_api import LEVEL_DESC, LEVEL_WEIGHT, NeteaseError
from tagging import detect_audio_format, embed_metadata
from lyrics import merge_bilingual_lyrics
from unlock_vip import resolve_candidates, download_candidate, UnlockError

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


def _level_from_br(br):
    if br >= 999000:
        return "lossless"
    if br >= 320000:
        return "exhigh"
    if br >= 192000:
        return "higher"
    return "standard"


def download_song(api, song, level, outdir, embed=True, save_lrc=True, progress=None, log=None,
                  cancel_event=None, allow_unlock=True):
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

    base = sanitize_filename("%s - %s" % (artist, title))
    part_path = os.path.join(outdir, ".ncm_dl_%d_%d.part" % (os.getpid(), int(time.time() * 1000) % 100000000))
    try:
        log("解析下载地址：%s - %s（目标音质：%s）" % (artist, title, LEVEL_DESC.get(level, level)))
        official_info = None
        official_error = None
        try:
            official_info = api.get_audio_url(song, level)
            api_level = official_info.get("level") or level
            log("  网易云实际返回音质：%s，类型：%s，大小：%s" % (
                LEVEL_DESC.get(api_level, api_level),
                (official_info.get("type") or "").upper(), _fmt_size(official_info.get("size"))))
        except Exception as e:
            official_error = e
            log("  网易云取地址失败：%s" % (str(e) or e.__class__.__name__))

        trial = official_info.get("trial") if official_info else None
        requested_weight = int(LEVEL_WEIGHT.get(level, 0))
        actual_weight = int(LEVEL_WEIGHT.get((official_info or {}).get("level") or "", 0))
        need_unlock = False
        unlock_reason = ""
        if allow_unlock:
            if official_info is None:
                need_unlock = True
                unlock_reason = "网易云未返回可用播放地址"
            elif trial:
                need_unlock = True
                unlock_reason = "网易云仅返回试听片段"
            elif song.get("fee") and requested_weight >= 3 and actual_weight < requested_weight:
                need_unlock = True
                unlock_reason = "网易云实际音质低于请求档位"

        unlock_info = None
        unlock_attempted = False
        unlock_last_error = ""
        if need_unlock:
            unlock_attempted = True
            log("  %s，启用 VIP 解锁：本地多平台音源匹配……" % unlock_reason)
            try:
                candidates = resolve_candidates(song["id"], level)
            except Exception as e:
                candidates = []
                unlock_last_error = str(e) or e.__class__.__name__
                log("  VIP 解锁未命中：%s" % unlock_last_error)
            for cand in candidates:
                if cancel_event is not None and cancel_event.is_set():
                    break
                source_name = str(cand.get("source") or "unknown").upper()
                pre_level = cand.get("level") or _level_from_br(cand.get("br") or 0)
                log("  VIP 解锁候选：%s（标称 %s）" % (
                    source_name, LEVEL_DESC.get(pre_level, "未知")))
                try:
                    download_candidate(cand, part_path, progress=progress, cancel_event=cancel_event)
                    fmt = detect_audio_format(part_path)
                    if fmt not in ("mp3", "flac", "m4a", "ogg", "wav"):
                        raise UnlockError("返回的是未知/加密格式，已丢弃")
                    # 音源平台偶尔会把同名/错版歌匹配进来：用真实文件时长和网易云详情交叉校验，
                    # 偏差超过 5 秒或 3% 就丢弃，避免把别的歌套上本曲标签保存。
                    expected_ms = int(song.get("duration") or 0)
                    mf = None
                    if expected_ms > 0:
                        try:
                            import mutagen
                            mf = mutagen.File(part_path)
                            actual_ms = int(mf.info.length * 1000)
                        except Exception:
                            actual_ms = 0
                        if actual_ms > 0:
                            tolerance = max(5000, int(expected_ms * 0.03))
                            if abs(actual_ms - expected_ms) > tolerance:
                                raise UnlockError("时长不符（实际 %.0f 秒 / 网易云 %.0f 秒），疑似错版，已丢弃" % (
                                    actual_ms / 1000.0, expected_ms / 1000.0))
                    br_val = int(cand.get("br") or 0)
                    cand_level = cand.get("level")
                    if fmt == "flac":
                        br_val = max(br_val, 999000)
                        try:
                            bits = int(getattr(mf.info, "bits_per_sample", 0) or 0) if mf else 0
                            sr = int(getattr(mf.info, "sample_rate", 0) or 0) if mf else 0
                        except Exception:
                            bits, sr = 0, 0
                        if bits > 16 or sr > 48000:
                            cand_level = "hires"
                            br_val = max(br_val, 1600000)
                        elif cand_level not in ("lossless", "hires"):
                            cand_level = "lossless"
                    elif fmt == "mp3" and br_val <= 0:
                        br_val = 128000
                    if not cand_level:
                        cand_level = _level_from_br(br_val)
                    unlock_info = {
                        "url": cand.get("url"), "type": fmt, "level": cand_level, "br": br_val,
                        "size": os.path.getsize(part_path), "source": "unlock:" + source_name,
                        "unlock_source": source_name,
                    }
                    log("  VIP 解锁成功：来源 %s，实际音质 %s，类型 %s，大小 %s" % (
                        source_name, LEVEL_DESC.get(cand_level, cand_level), fmt.upper(),
                        _fmt_size(unlock_info["size"])))
                    break
                except Exception as e:
                    unlock_last_error = str(e) or e.__class__.__name__
                    log("    候选不可用：%s" % unlock_last_error)
                    try:
                        if os.path.exists(part_path):
                            os.remove(part_path)
                    except OSError:
                        pass

        if unlock_info is not None:
            info = unlock_info
            api_level = info.get("level") or level
        else:
            if official_info is None:
                detail = ("VIP 解锁也没有找到可用完整音源" +
                          (("（" + unlock_last_error + "）") if unlock_last_error else ""))
                raise NeteaseError("网易云取地址失败：%s；%s" % (
                    str(official_error or "没有可用地址"), detail))
            info = official_info
            api_level = info.get("level") or level
            # 网易云对无权益账号的 VIP/付费歌曲会返回 30 秒试听片段：
            # freeTrialInfo={start:0,end:30}。解锁失败时绝不能把试听保存成完整歌曲。
            if trial:
                try:
                    secs = int(round((int(trial.get("end") or 0) - int(trial.get("start") or 0))))
                except Exception:
                    secs = 30
                if secs <= 0:
                    secs = 30
                extra = ("；VIP 解锁也没有找到可用完整音源" +
                         (("（" + unlock_last_error + "）") if unlock_last_error else "")) if unlock_attempted else ""
                msg = ("VIP/版权限制：当前账号只能拿到 %d 秒试听片段（不是完整歌曲）%s。" % (secs, extra))
                log("  " + msg + "；已停止，不保存试听片段。")
                raise NeteaseError(msg)
            log("  使用网易云原始音源下载")

        if unlock_info is None:
            log("开始下载：%s" % title)
            api.download_to(info["url"], part_path, progress=progress, cancel_event=cancel_event)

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
