# -*- coding: utf-8 -*-
"""QQ 音乐来源：公开搜索 / 歌曲详情 / 歌词 / vkey 取流 + 下载落盘。

独立实现，仅使用 requests 访问 QQ 音乐公开 Web 接口的协议参数。
匿名状态实测可完整下载 QQ 音乐允许免费完整播放的歌曲（标准 128kbps MP3）；
VIP / 数字专辑等需要登录权益的曲目，服务端不会向匿名会话下发 vkey，本模块会明确报错。
"""
import asyncio
import html
import os
import re
import time

import requests

from tagging import detect_audio_format, embed_metadata
from lyrics import merge_bilingual_lyrics

# QQ 音乐登录 / 凭证续期 / 带账号权益的 vkey 使用 QQMusicApi（GPL-3.0-or-later）。
# 因此本项目整体也以 GPL-3.0-or-later 发布；详见根目录 LICENSE 与 THIRD_PARTY_NOTICES.md。
from qqmusic_api import Client as QQApiClient, Platform as QQApiPlatform, Credential as QQCredential
from qqmusic_api.modules.login import QRLoginType as QQLoginType
from qqmusic_api.models.login import QRCodeLoginEvents as QQRCodeEvents
from qqmusic_api.modules.song import SongFileInfo as QQSongFileInfo, SongFileType as QQSongFileType


class QQMusicError(RuntimeError):
    pass


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
REFERER = "https://y.qq.com/"
SONG_PAGE = "https://y.qq.com/n/ryqq/songDetail/%s"

# QQ 音乐 vkey 文件名前缀 → (本项目统一音质键, 容器, 标称码率 bps)
_PREFIX_INFO = {
    "M500": ("standard", "mp3", 128000),
    "M800": ("exhigh", "mp3", 320000),
    "F000": ("lossless", "flac", 999000),
}


def parse_qq_input(text):
    """识别 QQ 音乐单曲链接或 songmid；其他内容按关键词搜索。返回 ('song', mid) 或 ('keyword', text)。"""
    t = (text or "").strip()
    # 新版 songDetail/MID、旧版 playsong.html?songmid=MID、带 songmid= 的链接
    m = re.search(r"(?:songDetail/|[?&](?:songmid|mid|songMid)=)([0-9A-Za-z]{10,20})", t)
    if m:
        return ("song", m.group(1))
    # 纯 songmid：QQ 音乐 mid 通常是 14 位字母数字混合，且以数字开头
    if re.fullmatch(r"[0-9][0-9A-Za-z]{13}", t) and re.search(r"[A-Za-z]", t):
        return ("song", t)
    return ("keyword", t)


# QQMusicApi 的文件档位枚举
_PACKAGE_FILE_TYPES = {
    "M500": QQSongFileType.MP3_128,
    "M800": QQSongFileType.MP3_320,
    "F000": QQSongFileType.FLAC,
}


def create_qq_login_qr():
    """申请 QQ 音乐登录二维码，返回 qqmusic_api 的 QR 数据对象（含 PNG 字节）。"""
    async def run():
        c = QQApiClient(platform=QQApiPlatform.WEB)
        try:
            return await c.login.get_qrcode(QQLoginType.QQ)
        finally:
            try:
                await c.close()
            except Exception:
                pass
    return asyncio.run(run())


def check_qq_login_qr(qr):
    """轮询 QQ 登录二维码。返回 (事件名, 可持久化的 credential 字典或 None)。"""
    async def run():
        c = QQApiClient(platform=QQApiPlatform.WEB)
        try:
            res = await c.login.check_qrcode(qr)
            cred_dict = None
            if res.credential is not None:
                cred_dict = res.credential.model_dump(mode="json")
            return res.event.name, cred_dict
        finally:
            try:
                await c.close()
            except Exception:
                pass
    return asyncio.run(run())


class QQMusicClient:
    def __init__(self, cookie="", credential=None):
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": UA, "Referer": REFERER})
        if cookie:
            self.session.headers.update({"Cookie": cookie})
        self._cache = {}
        self.credential = None
        self.set_credential(credential)

    def set_credential(self, credential):
        """credential 可以是 QQMusicApi Credential 实例、model_dump 后的字典或 None。"""
        self.credential = None
        if credential is None:
            return
        try:
            if isinstance(credential, QQCredential):
                self.credential = credential
            elif isinstance(credential, dict):
                self.credential = QQCredential.model_validate(credential)
        except Exception:
            self.credential = None

    @property
    def logged_in(self):
        return self.credential is not None

    def account_tag(self):
        if not self.credential:
            return ""
        mid = str(getattr(self.credential, "musicid", "") or "")
        return ("尾号 " + mid[-4:]) if len(mid) >= 4 else "已登录"

    # ------------------------------------------------------------------ 数据规整
    @staticmethod
    def _normalize(raw):
        mid = raw.get("mid") or raw.get("songmid") or ""
        singers = raw.get("singer") or []
        artist = " / ".join([s.get("name", "") for s in singers if s.get("name")]) or "未知歌手"
        album = raw.get("album") or {}
        if not isinstance(album, dict):
            album = {}
        # 备用搜索入口忽略 new_json，返回旧字段：songmid / songname / albummid / albumname
        if not album:
            album = {"mid": raw.get("albummid") or raw.get("album_mid") or "",
                     "name": raw.get("albumname") or raw.get("album_name") or ""}
        pay = raw.get("pay") or {}
        pay_play = pay.get("pay_play") if pay.get("pay_play") is not None else pay.get("payplay")
        fee = 0 if int(pay_play or 0) == 0 else 1
        album_mid = album.get("mid") or ""
        cover = ("https://y.qq.com/music/photo_new/T002R500x500M000%s.jpg" % album_mid) if album_mid else ""
        return {
            "source": "qq", "id": mid, "mid": mid, "song_id": raw.get("id") or raw.get("songid") or 0,
            "name": raw.get("title") or raw.get("name") or raw.get("songname") or "未知歌曲", "artist": artist,
            "album": album.get("name") or "", "album_mid": album_mid,
            # 项目统一按毫秒存时长（format_duration 会除以 1000），QQ 接口返回的是秒
            "duration": int(raw.get("interval") or 0) * 1000, "fee": fee,
            "cover": cover, "track_no": 0, "track_total": 0,
        }

    def _remember(self, songs):
        for s in songs:
            if s.get("mid"):
                self._cache[s["mid"]] = s

    # ------------------------------------------------------------------ 搜索 / 详情
    def search(self, keyword, limit=30):
        keyword = (keyword or "").strip()
        if not keyword:
            raise QQMusicError("请输入要搜索的 QQ 音乐关键词。")
        params = {"format": "json", "p": 1, "n": max(1, min(int(limit), 50)), "w": keyword,
                  "cr": 1, "new_json": 1, "platform": "yqq.json"}
        # 两个同协议搜索入口轮询：旧入口 client_search_cp 偶尔限流返回 HTTP 500 空包，
        # search_for_qq_cp 通常仍可用，避免用户搜一次失败就得重开。
        last_err = ""
        j = None
        for url in ("https://c.y.qq.com/soso/fcgi-bin/search_for_qq_cp",
                    "https://c.y.qq.com/soso/fcgi-bin/client_search_cp"):
            try:
                r = self.session.get(url, params=params, timeout=20)
                if r.status_code != 200 or not r.text.strip():
                    last_err = "HTTP %s 空响应" % r.status_code
                    continue
                candidate = r.json()
                if candidate.get("code") not in (0, "0", None):
                    last_err = "code=%s" % candidate.get("code")
                    continue
                j = candidate
                break
            except Exception as e:
                last_err = str(e) or e.__class__.__name__
                continue
        if j is None:
            raise QQMusicError("QQ 音乐搜索失败（%s），请稍后重试或检查网络。" % last_err)
        raw_list = (((j.get("data") or {}).get("song") or {}).get("list") or [])
        songs = [self._normalize(x) for x in raw_list if (x.get("mid") or x.get("songmid"))]
        songs = [s for s in songs if s.get("mid")]
        self._remember(songs)
        return songs

    def get_song_detail(self, mid):
        mid = str(mid or "").strip()
        if mid in self._cache:
            return dict(self._cache[mid])
        payload = {
            "req_0": {"module": "music.pf_song_detail_svr", "method": "get_song_detail_yqq",
                      "param": {"song_mid": mid}},
            "comm": {"uin": 0, "format": "json", "ct": 24, "cv": 0},
        }
        try:
            r = self.session.post("https://u.y.qq.com/cgi-bin/musicu.fcg", json=payload, timeout=20)
            j = r.json()
            ti = ((j.get("req_0") or {}).get("data") or {}).get("track_info") or {}
        except Exception as e:
            raise QQMusicError("读取 QQ 音乐歌曲详情失败：%s" % (str(e) or e.__class__.__name__))
        if not ti.get("mid"):
            raise QQMusicError("没有找到这个 QQ 音乐 songmid：%s" % mid)
        s = self._normalize(ti)
        # 详情接口的 pay 结构有时与搜索不同，保留搜索结果里的付费标记
        old = self._cache.get(mid)
        if old and old.get("fee"):
            s["fee"] = old["fee"]
        self._remember([s])
        return dict(s)

    # ------------------------------------------------------------------ 歌词 / 封面
    def get_lyric_bundle(self, mid):
        out = {"original": "", "translation": "", "romaji": ""}
        try:
            r = self.session.get("https://c.y.qq.com/lyric/fcgi-bin/fcg_query_lyric_new.fcg",
                                 params={"songmid": mid, "format": "json", "nobase64": 1}, timeout=20)
            j = r.json()
            if j.get("retcode") in (0, "0", None):
                out["original"] = html.unescape((j.get("lyric") or "")).strip()
                out["translation"] = html.unescape((j.get("trans") or "")).strip()
        except Exception:
            pass
        return out

    def fetch_bytes(self, url, timeout=30):
        if not url:
            return None
        try:
            r = self.session.get(url, timeout=timeout)
            return r.content if r.status_code == 200 else None
        except Exception:
            return None

    # ------------------------------------------------------------------ 取流
    def _vkey_via_account(self, mid, prefix):
        """带登录凭证取流：请求由 QQMusicApi 签名，权限由登录账号的会员/免费听权益决定。"""
        file_type = _PACKAGE_FILE_TYPES[prefix]

        async def run():
            c = QQApiClient(credential=self.credential, platform=QQApiPlatform.WEB)
            try:
                res = await c.song.get_song_urls([QQSongFileInfo(mid=mid)], file_type=file_type)
                if not res.data or not res.data[0].purl:
                    return None
                purl = res.data[0].purl
                if purl.startswith("http"):
                    return purl
                dispatch = await c.song.get_cdn_dispatch()
                sips = list(dispatch.sip or [])
                base = sips[0] if sips else "http://aqqmusic.tc.qq.com/"
                return base + purl
            finally:
                try:
                    await c.close()
                except Exception:
                    pass

        try:
            return asyncio.run(run())
        except Exception as e:
            name = e.__class__.__name__
            if any(k in name for k in ("Credential", "Login", "Auth")):
                raise QQMusicError("QQ 音乐登录已失效，请在右上角重新点「QQ扫码登录」。")
            raise QQMusicError("QQ 音乐账号取流失败：%s" % (str(e) or name))

    def _vkey_once(self, mid, prefix):
        if self.credential is not None:
            return self._vkey_via_account(mid, prefix)
        ext = ".flac" if prefix == "F000" else ".mp3"
        filename = prefix + mid + mid + ext
        payload = {
            "req_0": {"module": "vkey.GetVkeyServer", "method": "CgiGetVkey",
                      "param": {"guid": "10000", "songmid": [mid], "songtype": [0], "uin": "0",
                                "loginflag": 1, "platform": "20", "filename": [filename]}},
            "comm": {"uin": 0, "format": "json", "ct": 24, "cv": 0},
        }
        try:
            r = self.session.post("https://u.y.qq.com/cgi-bin/musicu.fcg", json=payload, timeout=20)
            j = r.json()
        except Exception as e:
            raise QQMusicError("QQ 音乐取流失败：%s" % (str(e) or e.__class__.__name__))
        data = ((j.get("req_0") or {}).get("data") or {})
        infos = data.get("midurlinfo") or []
        if not infos or not infos[0].get("purl"):
            return None
        purl = infos[0]["purl"]
        sips = data.get("sip") or []
        url = purl if purl.startswith("http") else ((sips[0] if sips else "https://ws.stream.qqmusic.qq.com/") + purl)
        return url

    def get_audio_url(self, song, level="standard"):
        mid = song.get("mid") or song.get("id")
        if not mid:
            raise QQMusicError("缺少 QQ 音乐 songmid。")
        # 请求档位从高到低尝试；QQ 音乐按账号权益返回实际可给的最高档。
        from netease_api import LEVEL_WEIGHT
        w = int(LEVEL_WEIGHT.get(level, 1))
        if w <= 1:
            order = ["M500"]
        elif w == 2:
            order = ["M500"]  # QQ 音乐没有独立的 192k 档，直接标准档
        elif w == 3:
            order = ["M800", "M500"]
        else:
            order = ["F000", "M800", "M500"]
        for prefix in order:
            url = self._vkey_once(mid, prefix)
            if url:
                lv, typ, br = _PREFIX_INFO[prefix]
                return {"url": url, "type": typ, "level": lv, "br": br, "size": 0, "source": "qq"}
        if self.logged_in:
            raise QQMusicError(
                "QQ 音乐账号没有返回这首歌的完整播放地址：当前登录的 QQ 账号没有相应播放权益（需要绿钻会员，"
                "或在手机 QQ 音乐领取的免费听权益），也可能受版权、地区限制。")
        raise QQMusicError(
            "QQ 音乐没有返回可用的完整播放地址：这首歌需要 QQ 音乐会员/付费专辑权益，"
            "或受版权、地区限制。当前 QQ 音乐来源为匿名访问，仅支持可免费完整播放的歌曲（标准 128k MP3）。")

    def download_to(self, url, part_path, progress=None, cancel_event=None, timeout=(15, 60)):
        headers = {"User-Agent": UA, "Referer": REFERER}
        try:
            with self.session.get(url, headers=headers, stream=True, timeout=timeout) as r:
                if r.status_code not in (200, 206):
                    raise QQMusicError("QQ 音乐音频服务器返回 HTTP %s" % r.status_code)
                ctype = (r.headers.get("Content-Type") or "").lower()
                if "text/html" in ctype or "application/json" in ctype:
                    raise QQMusicError("QQ 音乐返回的不是音频（%s）" % ctype)
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                with open(part_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=256 * 1024):
                        if cancel_event is not None and cancel_event.is_set():
                            raise QQMusicError("已取消")
                        if not chunk:
                            continue
                        f.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(done, total)
                if done == 0:
                    raise QQMusicError("QQ 音乐下载到的文件为空")
                if total and done < total:
                    raise QQMusicError("QQ 音乐下载不完整（%d/%d 字节）" % (done, total))
                return done
        except QQMusicError:
            raise
        except requests.RequestException as e:
            raise QQMusicError("QQ 音乐下载失败：%s" % e.__class__.__name__)


def download_qq_song(client, song, level, outdir, embed=True, save_lrc=True, progress=None, log=None,
                     cancel_event=None):
    """QQ 音乐单曲下载流程。返回结构与 downloader.download_song 对齐。"""
    from downloader import sanitize_filename, unique_base, _fmt_size
    from netease_api import LEVEL_DESC
    if log is None:
        log = lambda s: None
    song = dict(song)
    try:
        detail = client.get_song_detail(song.get("mid") or song["id"])
        for k, v in detail.items():
            if v not in (None, "", 0) or k == "fee":
                song[k] = v
    except Exception:
        pass
    title = song.get("name") or "未知歌曲"
    artist = song.get("artist") or "未知歌手"
    album = song.get("album") or ""
    log("解析 QQ 音乐下载地址：%s - %s（目标音质：%s）" % (artist, title, LEVEL_DESC.get(level, level)))
    info = client.get_audio_url(song, level)
    url = info["url"]
    api_level = info.get("level") or "standard"
    log("  实际返回音质：%s，类型：%s，来源：QQ 音乐" %
        (LEVEL_DESC.get(api_level, api_level), (info.get("type") or "").upper()))
    if info.get("fee") or song.get("fee"):
        # 只提示，不阻断：有些标着会员的试听/活动曲目仍会实际下发完整流，最终以下载结果为准。
        log("  提示：QQ 音乐将这首歌标记为会员/付费曲，已拿到完整播放地址。")
    os.makedirs(outdir, exist_ok=True)
    base = sanitize_filename("%s - %s" % (artist, title))
    part_path = os.path.join(outdir, ".qq_dl_%d_%d.part" % (os.getpid(), int(time.time() * 1000) % 100000000))
    try:
        log("开始下载（QQ 音乐）：%s" % title)
        client.download_to(url, part_path, progress=progress, cancel_event=cancel_event)
        fmt = detect_audio_format(part_path)
        if fmt == "unknown":
            fmt = (info.get("type") or "mp3").lower()
        if fmt not in ("mp3", "flac", "m4a", "ogg", "wav"):
            fmt = "mp3"
        final_base = unique_base(outdir, base)
        final_path = os.path.join(outdir, final_base + "." + fmt)
        os.replace(part_path, final_path)
        lyrics = ""
        warnings = []
        if embed or save_lrc:
            try:
                bundle = client.get_lyric_bundle(song.get("mid") or song["id"])
                lyrics, bilingual_added = merge_bilingual_lyrics(
                    bundle.get("original", ""), bundle.get("translation", ""), "")
                if bundle.get("translation"):
                    log("  歌词：发现翻译，已按时间轴合并为双语歌词")
                elif lyrics:
                    log("  歌词：已获取 QQ 音乐原文歌词")
            except Exception:
                lyrics = ""
        cover = client.fetch_bytes(song.get("cover")) if embed and song.get("cover") else None
        if embed:
            warnings = embed_metadata(final_path, fmt, title=title, artist=artist, album=album,
                                      track_no=song.get("track_no") or 0, track_total=song.get("track_total") or 0,
                                      cover=cover, lyrics=lyrics, publisher=song.get("publisher") or "",
                                      publish_time=song.get("publish_time") or 0,
                                      source_url=SONG_PAGE % (song.get("mid") or song["id"]))
            for w in warnings:
                log("  提示：" + w)
        lrc_path = None
        if save_lrc:
            if lyrics:
                lrc_path = os.path.join(outdir, final_base + ".lrc")
                with open(lrc_path, "w", encoding="utf-8", newline="\n") as f:
                    f.write(lyrics)
            else:
                log("  QQ 音乐没有返回这首歌的歌词，跳过 .lrc")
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
