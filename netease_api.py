# -*- coding: utf-8 -*-
"""
网易云音乐独立下载器 —— 接口层
不依赖 Tampermonkey / 浏览器扩展，直接使用网页版同源的公开接口：
  · /api/search/get/web                 搜索歌曲
  · /api/song/detail                    歌曲详情（封面、时长、曲目号）
  · /api/v6/playlist/detail             歌单详情
  · /api/song/enhance/player/url/v1     播放地址（按音质请求）
  · /api/song/enhance/download/url/v1   下载地址（免费歌曲优先尝试更高音质）
  · /api/song/lyric                     歌词
  · /api/login/qrcode/*                 扫码登录
登录后的 Cookie 只保存在本机 %APPDATA%\\NeteaseDesktopDownloader\\config.json。
"""
import json
import os
import re
import threading
import time
from urllib.parse import urlparse, parse_qs

import requests

BASE = "https://music.163.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
APP_COOKIE = ("os=pc; appver=3.1.22.204707; channel=netease; "
              "osver=Microsoft-Windows-10-Professional-build-19045-64bit;")

# (接口值, 界面显示, 权重)
QUALITY_OPTIONS = [
    ("standard", "标准 128k MP3", 1),
    ("higher", "较高 192k MP3", 2),
    ("exhigh", "极高 320k MP3", 3),
    ("lossless", "无损 FLAC", 4),
    ("hires", "Hi-Res 无损", 5),
    ("jyeffect", "高清环绕声", 6),
    ("sky", "沉浸环绕声", 7),
    ("dolby", "杜比全景声", 8),
    ("jymaster", "超清母带", 9),
    ("vivid", "臻音全景声", 10),
]
LEVEL_WEIGHT = {k: w for k, _, w in QUALITY_OPTIONS}
LEVEL_WEIGHT["none"] = 0
LEVEL_DESC = {k: name for k, name, _ in QUALITY_OPTIONS}
FEE_DESC = {0: "免费", 1: "VIP", 4: "付费专辑", 8: "会员/试听"}


class NeteaseError(Exception):
    pass


CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")),
                          "NeteaseDesktopDownloader")
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")


def load_config():
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        tmp = CONFIG_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, CONFIG_PATH)
    except Exception:
        pass


def _clean_cookie(cookie):
    if not cookie:
        return ""
    c = str(cookie).strip()
    if c.lower().startswith("cookie:"):
        c = c[7:]
    c = re.sub(r"[\r\n]+", " ", c).strip().rstrip(";").strip()
    return c


def _merge_cookie(*parts):
    seen, out = set(), []
    for part in parts:
        for piece in _clean_cookie(part).split(";"):
            piece = piece.strip()
            if not piece or "=" not in piece:
                continue
            k = piece.split("=", 1)[0].strip()
            if k.lower() in seen:
                continue
            seen.add(k.lower())
            out.append(piece)
    return "; ".join(out)


def format_duration(ms):
    try:
        s = int(round(float(ms or 0) / 1000.0))
        return "%d:%02d" % (s // 60, s % 60)
    except Exception:
        return "0:00"


def _normalize_old_song(s):
    artists = s.get("artists") or s.get("ar") or []
    album = s.get("album") or s.get("al") or {}
    return {
        "id": s.get("id"),
        "name": s.get("name") or "未知歌曲",
        "artists": [a.get("name", "") for a in artists if isinstance(a, dict)],
        "artist": " / ".join([a.get("name", "") for a in artists if isinstance(a, dict)]) or "未知歌手",
        "album": album.get("name", "") or "",
        "cover": album.get("picUrl", "") or "",
        "duration": s.get("duration") or s.get("dt") or 0,
        "fee": s.get("fee", 0),
        "track_no": s.get("no") or s.get("track") or 0,
        "track_total": album.get("size") or album.get("trackCount") or 0,
        "publisher": album.get("company") or "",
        "publish_time": album.get("publishTime") or 0,
        "alias": " / ".join(s.get("alias") or s.get("alia") or s.get("tns") or []),
    }


class NeteaseClient:
    def __init__(self, cookie=""):
        self.session = requests.Session()
        self.user_cookie = _clean_cookie(cookie)
        self._qr_session = None
        self._qr_unikey = None

    # ------------------------------------------------------------------ 基础
    def _cookie_header(self):
        return _merge_cookie(APP_COOKIE, self.user_cookie)

    def _headers(self, extra=None):
        h = {"User-Agent": UA, "Referer": BASE + "/", "Cookie": self._cookie_header()}
        if extra:
            h.update(extra)
        return h

    def _get_json(self, path, params=None, timeout=20, with_cookie=True):
        url = path if path.startswith("http") else BASE + path
        headers = self._headers() if with_cookie else {"User-Agent": UA, "Referer": BASE + "/"}
        try:
            r = self.session.get(url, params=params or {}, headers=headers, timeout=timeout)
        except requests.RequestException as e:
            raise NeteaseError("网络请求失败：%s" % e.__class__.__name__)
        if r.status_code != 200:
            raise NeteaseError("接口返回 HTTP %s" % r.status_code)
        text = r.text.strip()
        if not text:
            raise NeteaseError("接口返回空内容")
        try:
            return r.json()
        except Exception:
            raise NeteaseError("接口返回的不是 JSON（可能被风控或需要更新）")

    # ------------------------------------------------------------------ 账号
    def set_cookie(self, cookie):
        self.user_cookie = _clean_cookie(cookie)

    def is_logged_in_hint(self):
        return "MUSIC_U=" in self.user_cookie

    def get_account(self):
        """返回已登录昵称；匿名返回 None。"""
        if not self.is_logged_in_hint():
            return None
        try:
            j = self._get_json("/api/nuser/account/get", timeout=10)
            p = j.get("profile") or {}
            return p.get("nickname") or ("用户%s" % str(p.get("userId", ""))[:4])
        except Exception:
            return "已登录"

    def create_qr(self):
        """申请登录二维码，返回 (unikey, PIL.Image)。"""
        import qrcode
        self._qr_session = requests.Session()
        headers = {"User-Agent": UA, "Referer": BASE + "/", "Cookie": APP_COOKIE}
        last = None
        for _ in range(3):
            try:
                r = self._qr_session.post(BASE + "/api/login/qrcode/unikey", data={"type": 1},
                                          headers=headers, timeout=15)
                j = r.json()
                if j.get("code") == 200 and j.get("unikey"):
                    self._qr_unikey = j["unikey"]
                    url = "https://music.163.com/login?codekey=" + j["unikey"]
                    img = qrcode.make(url)
                    return j["unikey"], img
                last = j
            except Exception as e:
                last = e
            time.sleep(0.4)
        raise NeteaseError("获取登录二维码失败：%s" % last)

    def poll_qr(self, unikey=None):
        """轮询扫码状态。返回 dict: code 800过期 801等待 802已扫码 803成功；成功时带 cookie。"""
        unikey = unikey or self._qr_unikey
        if not unikey or self._qr_session is None:
            raise NeteaseError("二维码会话不存在")
        headers = {"User-Agent": UA, "Referer": BASE + "/", "Cookie": APP_COOKIE}
        r = self._qr_session.post(BASE + "/api/login/qrcode/client/login",
                                  params={"key": unikey, "type": 1},
                                  data={"key": unikey, "type": 1}, headers=headers, timeout=15)
        try:
            j = r.json()
        except Exception:
            raise NeteaseError("扫码状态返回异常")
        code = j.get("code")
        out = {"code": code, "message": j.get("message", "")}
        if code == 803:
            pieces = []
            # 响应 Set-Cookie
            for k, v in r.cookies.get_dict().items():
                pieces.append("%s=%s" % (k, v))
            # 响应体里的 cookie 字符串
            if isinstance(j.get("cookie"), str):
                pieces.append(j["cookie"])
            # 会话里累积的 cookie
            for k, v in self._qr_session.cookies.get_dict().items():
                pieces.append("%s=%s" % (k, v))
            merged = _merge_cookie(*pieces)
            if "MUSIC_U=" not in merged:
                raise NeteaseError("扫码成功但没有拿到登录凭据，请改用「导入 Cookie」")
            self.user_cookie = merged
            out["cookie"] = merged
        return out

    # ------------------------------------------------------------------ 搜索 / 详情
    def search(self, keyword, limit=30, offset=0):
        keyword = (keyword or "").strip()
        if not keyword:
            return []
        j = self._get_json("/api/search/get/web",
                           {"s": keyword, "type": 1, "limit": limit, "offset": offset, "total": "true"})
        if j.get("code") != 200:
            raise NeteaseError("搜索失败：%s" % j.get("message", j.get("code")))
        result = j.get("result") or {}
        songs = result.get("songs") or []
        return [_normalize_old_song(s) for s in songs if s.get("id")]

    def get_song_detail(self, song_id):
        j = self._get_json("/api/song/detail", {"ids": json.dumps([int(song_id)])})
        songs = j.get("songs") or []
        if not songs:
            raise NeteaseError("歌曲不存在或已下架")
        return _normalize_old_song(songs[0])

    def get_playlist(self, playlist_id, limit=1000):
        j = self._get_json("/api/v6/playlist/detail", {"id": int(playlist_id), "n": int(limit)})
        if j.get("code") != 200:
            raise NeteaseError("获取歌单失败：%s" % j.get("message", j.get("code")))
        pl = j.get("playlist") or {}
        tracks = pl.get("tracks") or []
        songs = []
        for t in tracks:
            if not t.get("id"):
                continue
            s = _normalize_old_song(t)
            songs.append(s)
        return {"name": pl.get("name") or ("歌单 %s" % playlist_id), "songs": songs,
                "track_count": pl.get("trackCount", len(songs)),
                "cover": pl.get("coverImgUrl", "")}

    def get_album(self, album_id):
        """专辑全部歌曲。"""
        j = self._get_json("/api/album/%d" % int(album_id))
        if j.get("code") != 200:
            raise NeteaseError("获取专辑失败：%s" % j.get("message", j.get("code")))
        al = j.get("album") or {}
        raw = al.get("songs") or []
        songs = []
        for t in raw:
            if not t.get("id"):
                continue
            if not t.get("album") and not t.get("al"):
                t = dict(t)
                t["album"] = al
            s = _normalize_old_song(t)
            if not s.get("cover"):
                s["cover"] = al.get("picUrl") or al.get("blurPicUrl") or ""
            s["track_total"] = al.get("size") or len(raw)
            songs.append(s)
        return {"name": al.get("name") or ("专辑 %s" % album_id), "songs": songs,
                "track_count": al.get("size", len(songs)), "cover": al.get("picUrl", "")}

    def get_artist_hot(self, artist_id, limit=50):
        """歌手热门歌曲（接口最多给 50 首，可按 limit 截取）。"""
        j = self._get_json("/api/artist/%d" % int(artist_id))
        if j.get("code") != 200:
            raise NeteaseError("获取歌手失败：%s" % j.get("message", j.get("code")))
        ar = j.get("artist") or {}
        raw = j.get("hotSongs") or []
        songs = [_normalize_old_song(t) for t in raw if t.get("id")]
        if limit and limit > 0:
            songs = songs[:int(limit)]
        return {"name": ar.get("name") or ("歌手 %s" % artist_id), "songs": songs,
                "track_count": len(songs), "cover": ar.get("picUrl", "")}

    # ------------------------------------------------------------------ 音质 / 地址
    def _try_player_url(self, song_id, level):
        try:
            j = self._get_json("/api/song/enhance/player/url/v1",
                               {"ids": json.dumps([int(song_id)]), "level": level, "encodeType": "mp3"})
        except NeteaseError:
            return None
        data = j.get("data") or []
        if not data or not isinstance(data[0], dict):
            return None
        d = data[0]
        if not d.get("url"):
            return None
        return {"url": d.get("url"), "type": (d.get("type") or "mp3").lower(),
                "level": d.get("level") or level, "size": d.get("size") or 0,
                "br": d.get("br") or 0, "fee": d.get("fee"), "source": "player",
                "trial": d.get("freeTrialInfo") or None, "duration_ms": d.get("time") or 0}

    # ---- eapi（吸收 Suxiaoqinx/Netease_url 的高音质通道）----
    _EAPI_URL = "https://interface3.music.163.com/eapi/song/enhance/player/url/v1"
    _EAPI_UA = ("Mozilla/5.0 (Windows NT 10.0; WOW64) AppleWebKit/537.36 (KHTML, like Gecko) "
                "Safari/537.36 Chrome/91.0.4472.164 NeteaseMusicDesktop/2.10.2.200154")
    _EAPI_KEY = b"e82ckenh8dichen8"

    def _eapi_params(self, url, payload):
        """eapi 签名：MD5 校验串 + AES-128-ECB，输出十六进制 params。"""
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        import hashlib
        import urllib.parse
        path = urllib.parse.urlparse(url).path.replace("/eapi/", "/api/")
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        digest = hashlib.md5(("nobody%suse%smd5forencrypt" % (path, text)).encode("utf-8")).hexdigest()
        msg = "%s-36cd479b6b5-%s-36cd479b6b5-%s" % (path, text, digest)
        padder = padding.PKCS7(128).padder()
        data = padder.update(msg.encode("utf-8")) + padder.finalize()
        encryptor = Cipher(algorithms.AES(self._EAPI_KEY), modes.ECB()).encryptor()
        return (encryptor.update(data) + encryptor.finalize()).hex()

    def _try_eapi_player_url(self, song_id, level):
        """interface3 eapi 播放地址：登录态下可请求 jyeffect/sky/jymaster/vivid/dolby 等更高档位。"""
        try:
            import random
            cfg = {"os": "pc", "appver": "", "osver": "", "deviceId": "pyncm!",
                   "requestId": str(random.randrange(20000000, 30000000))}
            payload = {"ids": [int(song_id)], "level": level,
                       "encodeType": "mp4" if level == "dolby" else "flac",
                       "header": json.dumps(cfg)}
            if level == "sky":
                payload["immerseType"] = "c51"
            params = self._eapi_params(self._EAPI_URL, payload)
            headers = {"User-Agent": self._EAPI_UA, "Referer": BASE + "/",
                       "Cookie": self._cookie_header(),
                       "Content-Type": "application/x-www-form-urlencoded"}
            r = self.session.post(self._EAPI_URL, data={"params": params}, headers=headers, timeout=20)
            if r.status_code != 200 or not r.text.strip():
                return None
            j = r.json()
            data = j.get("data") or []
            if not data or not isinstance(data[0], dict) or not data[0].get("url"):
                return None
            d = data[0]
            return {"url": d.get("url"), "type": (d.get("type") or "mp3").lower(),
                    "level": d.get("level") or level, "size": d.get("size") or 0,
                    "br": d.get("br") or 0, "fee": d.get("fee"), "source": "eapi",
                    "trial": d.get("freeTrialInfo") or None, "duration_ms": d.get("time") or 0}
        except Exception:
            return None

    def _try_download_url(self, song_id, level):
        try:
            j = self._get_json("/api/song/enhance/download/url/v1",
                               {"id": int(song_id), "level": level, "encodeType": "mp3"})
        except NeteaseError:
            return None
        d = j.get("data") or {}
        if not isinstance(d, dict) or not d.get("url"):
            return None
        return {"url": d.get("url"), "type": (d.get("type") or "mp3").lower(),
                "level": d.get("level") or level, "size": d.get("size") or 0,
                "br": d.get("br") or 0, "fee": d.get("fee"), "source": "download",
                "trial": d.get("freeTrialInfo") or None, "duration_ms": d.get("time") or 0}

    def get_audio_url(self, song, level="exhigh"):
        """按所选音质取音频直链；返回 dict(url/type/level/size/br/source)。"""
        song_id = int(song["id"])
        target_w = LEVEL_WEIGHT.get(level, 3)
        def rank(p):
            if not p:
                return (-1, -1)
            fmt_bonus = 2 if p.get("type") in ("flac", "mp4") else (1 if p.get("type") == "m4a" else 0)
            return (LEVEL_WEIGHT.get(p.get("level"), 0), fmt_bonus)

        player = self._try_player_url(song_id, level)
        # 高音质档位或已登录时，再走 interface3 的 eapi 通道（加密签名，能返回环绕声/母带等档位）
        eapi = None
        if target_w >= LEVEL_WEIGHT["lossless"] or self.is_logged_in_hint():
            eapi = self._try_eapi_player_url(song_id, level)
        best = max([p for p in (player, eapi) if p], key=rank, default=None)
        if best is None and eapi is None:
            best = self._try_eapi_player_url(song_id, level)
        # 免费歌曲：下载接口有时能给出比播放接口更高的音质（对齐网页端增强脚本的做法）
        fee = song.get("fee")
        if fee is None:
            fee = (player or {}).get("fee")
        if fee == 0 or fee is None:
            dl_level = "hires" if target_w > LEVEL_WEIGHT["hires"] else level
            dl = self._try_download_url(song_id, dl_level)
            if dl and (best is None or rank(dl) > rank(best)):
                best = dl
        if best is None:
            # 免费曲目播放接口失败时最后再试一次下载接口
            dl = self._try_download_url(song_id, level)
            if dl:
                best = dl
        if best is None:
            raise NeteaseError("没有拿到可播放地址（可能受版权/会员权限限制，可尝试登录或降低音质）")
        return best

    def get_lyric_bundle(self, song_id):
        """返回 {'original': 原文LRC, 'translation': 中文翻译LRC, 'romaji': 罗马音LRC}。
        用 lv/tv/rv = -1 取各版本里的最新版；旧写法 lv=1 对部分歌曲拿不到新版歌词。"""
        out = {"original": "", "translation": "", "romaji": ""}
        try:
            j = self._get_json("/api/song/lyric", {
                "id": int(song_id), "lv": -1, "kv": -1, "tv": -1,
                "rv": -1, "yv": -1, "ytv": -1, "yrv": -1,
            })
            out["original"] = ((j.get("lrc") or {}).get("lyric") or "").strip()
            out["translation"] = ((j.get("tlyric") or {}).get("lyric") or "").strip()
            out["romaji"] = ((j.get("romalrc") or {}).get("lyric") or "").strip()
        except Exception:
            pass
        return out

    def get_lyrics(self, song_id):
        return self.get_lyric_bundle(song_id)["original"]

    def fetch_bytes(self, url, timeout=30):
        try:
            r = self.session.get(url, headers={"User-Agent": UA, "Referer": BASE + "/"}, timeout=timeout)
            if r.status_code != 200:
                return None
            return r.content
        except Exception:
            return None

    def download_to(self, url, part_path, progress=None, cancel_event=None, timeout=(15, 60)):
        """流式下载到 part_path。progress(loaded, total)。返回字节数。"""
        headers = {"User-Agent": UA, "Referer": BASE + "/"}
        try:
            with self.session.get(url, headers=headers, stream=True, timeout=timeout) as r:
                if r.status_code != 200:
                    raise NeteaseError("音频服务器返回 HTTP %s" % r.status_code)
                ctype = (r.headers.get("Content-Type") or "").lower()
                if "text/html" in ctype or "application/json" in ctype:
                    raise NeteaseError("音频地址返回的不是音频（%s）" % ctype)
                total = int(r.headers.get("Content-Length") or 0)
                done = 0
                with open(part_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=256 * 1024):
                        if cancel_event is not None and cancel_event.is_set():
                            raise NeteaseError("已取消")
                        if not chunk:
                            continue
                        f.write(chunk)
                        done += len(chunk)
                        if progress:
                            progress(done, total)
                if done == 0:
                    raise NeteaseError("下载到的文件为空")
                if total and done < total:
                    raise NeteaseError("下载不完整（%d/%d 字节）" % (done, total))
                return done
        except requests.RequestException as e:
            raise NeteaseError("下载失败：%s" % e.__class__.__name__)


# ---------------------------------------------------------------------- 链接解析
def parse_music_input(text):
    """把用户粘贴的内容解析成 ('song'|'playlist'|'album'|'artist', id) 或 ('keyword', text)。"""
    t = (text or "").strip()
    if not t:
        return ("keyword", "")
    if re.fullmatch(r"\d{4,15}", t):
        return ("song", int(t))
    found = re.search(r"music\.163\.com/[^\s]*?[?&#/](song|playlist|album|artist)[?&/]?(?:id=)?(\d+)", t)
    if found:
        return (found.group(1), int(found.group(2)))
    # 形如 https://music.163.com/song?id=123 或 .../song/123
    found = re.search(r"music\.163\.com/(song|playlist|album|artist)(?:/|(?:\?|#)[^\s]*?id=)(\d+)", t)
    if found:
        return (found.group(1), int(found.group(2)))
    found = re.search(r"[?&](?:id|codekey)=(\d{4,15})", t)
    if found and "music.163.com" in t:
        return ("song", int(found.group(1)))
    if "music.163.com" in t:
        found = re.search(r"(\d{6,15})", t)
        if found:
            return ("song", int(found.group(1)))
    return ("keyword", t)
