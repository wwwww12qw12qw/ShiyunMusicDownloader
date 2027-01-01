# -*- coding: utf-8 -*-
"""网易云 VIP 歌曲解锁（第三方音源匹配）。

当网易云播放接口对 VIP 歌只返回试听，或实际档位低于请求时，调用本机
unblock_helper（UnblockNeteaseMusic，LGPL-3.0-only）在酷我/JOOX/咪咕/QQ/酷狗等
公开平台找同曲的完整音源，下载成普通 MP3/FLAC 后继续沿用网易云的标签、封面、歌词。
这是音源替换，不改网易云客户端，也不伪造会员账号状态。
"""
import html
import json
import os
import re
import shutil
import subprocess

import requests


class UnlockError(RuntimeError):
    pass


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
MIRROR_API = "https://api.qijieya.cn/meting/"
BYFUNS_API = "https://api.byfuns.top/1/"


def helper_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "unblock_helper")


def resolve_mirror_candidate(song_id, level="lossless"):
    """优先问 Meting 公共镜像；成功时它 302 到网易云官方 CDN 的原始 FLAC/MP3。

    这不是会员账号授权，而是镜像维护者自己的可用凭证；优点是无损文件来自官方 CDN，
    质量通常高于第三方平台翻录/转码源。镜像按歌而异，拿不到就返回空列表走后续兜底。
    """
    from netease_api import LEVEL_WEIGHT
    w = int(LEVEL_WEIGHT.get(level, 0))
    br = 999 if w >= 4 else (320 if w >= 3 else 128)
    params = {"server": "netease", "type": "url", "id": str(int(song_id)), "br": br}
    try:
        r = requests.get(MIRROR_API, params=params, headers={"User-Agent": UA},
                         stream=True, timeout=(8, 25), allow_redirects=True)
        try:
            if r.status_code != 200:
                return []
            final_url = r.url or ""
            size = int(r.headers.get("Content-Length") or 0)
            head = next(r.iter_content(128), b"")
        finally:
            r.close()
        if not re.search(r"music\.(?:126\.net|163\.com)", final_url):
            return []
        # 小于 1.5MB 可能是 VIP 歌的 30 秒试听（约 481KB），不接收
        if size and size < 1500 * 1024:
            return []
        fmt = ""
        if head.startswith(b"fLaC"):
            fmt = "flac"
        elif head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
            fmt = "mp3"
        elif len(head) >= 12 and head[4:8] == b"ftyp":
            fmt = "m4a"
        if not fmt:
            return []
        out_br = 999000 if fmt == "flac" else (320000 if br >= 320 else 128000)
        return [{"source": "网易云镜像", "url": final_url, "br": out_br, "size": size,
                 "duration": 0, "format": fmt, "official": True}]
    except Exception:
        return []


def resolve_byfuns_candidate(song_id, level="lossless"):
    """按网易云原始档位精确取官方 CDN 直链（支持到 Hi-Res）；失败返回空列表。"""
    from netease_api import LEVEL_WEIGHT
    w = int(LEVEL_WEIGHT.get(level, 0))
    if w >= 5:
        lv = "hires"
    elif w == 4:
        lv = "lossless"
    elif w == 3:
        lv = "exhigh"
    elif w == 2:
        lv = "higher"
    else:
        lv = "standard"
    try:
        r = requests.get(BYFUNS_API, params={"id": str(int(song_id)), "level": lv},
                         headers={"User-Agent": UA}, timeout=(7, 20))
        url = (r.text or "").strip()
        if r.status_code != 200 or not url.startswith(("http://", "https://")):
            return []
        with requests.get(url, headers={"User-Agent": UA, "Range": "bytes=0-127"},
                          stream=True, timeout=(7, 25)) as rr:
            if rr.status_code not in (200, 206):
                return []
            final_url = rr.url or url
            size = 0
            cr = rr.headers.get("Content-Range") or ""
            if "/" in cr:
                try:
                    size = int(cr.rsplit("/", 1)[-1])
                except Exception:
                    size = 0
            if not size:
                size = int(rr.headers.get("Content-Length") or 0)
            head = next(rr.iter_content(128), b"")
        if size and size < 1500 * 1024:
            return []
        fmt = "flac" if head.startswith(b"fLaC") else (
            "mp3" if head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0) else
            ("m4a" if len(head) >= 12 and head[4:8] == b"ftyp" else ""))
        if not fmt:
            return []
        br_map = {"standard": 128000, "higher": 192000, "exhigh": 320000,
                  "lossless": 999000, "hires": 1600000}
        return [{"source": "网易云官方", "url": final_url, "br": br_map[lv], "level": lv,
                 "size": size, "duration": 0, "format": fmt, "official": True}]
    except Exception:
        return []


def resolve_candidates(song_id, level="lossless", timeout=100):
    """返回按音质从高到低排序的候选 [{source,url,br,size,duration}]，失败抛 UnlockError。"""
    from netease_api import LEVEL_WEIGHT
    requested_weight = int(LEVEL_WEIGHT.get(level, 0))
    candidates = []
    mirror = resolve_byfuns_candidate(song_id, level)
    if not mirror:
        mirror = resolve_mirror_candidate(song_id, level)
    candidates.extend(mirror)
    # 镜像给到官方 FLAC 时已经是最可靠的高品质来源；否则继续找第三方平台候选
    mirror_is_flac = bool(mirror and mirror[0].get("format") == "flac")
    need_platforms = not (mirror_is_flac or (mirror and requested_weight <= 3))
    if not need_platforms:
        return candidates

    node = shutil.which("node")
    if not node:
        if candidates:
            return candidates
        raise UnlockError("未找到 Node.js，无法启动 VIP 解锁匹配器。")
    root = helper_dir()
    script = os.path.join(root, "unblock_match.js")
    pkg = os.path.join(root, "node_modules", "@unblockneteasemusic", "server", "package.json")
    if not os.path.isfile(pkg):
        if candidates:
            return candidates
        raise UnlockError("VIP 解锁依赖未安装：请在 unblock_helper 目录执行 npm install --omit=dev --no-audit --no-fund。")
    env = os.environ.copy()
    env["ENABLE_FLAC"] = "true"
    env["LOG_LEVEL"] = "silent"
    kwargs = dict(cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                  text=True, encoding="utf-8", errors="replace")
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        p = subprocess.run([node, script, str(int(song_id))], timeout=timeout, **kwargs)
    except subprocess.TimeoutExpired:
        if candidates:
            return candidates
        raise UnlockError("VIP 解锁音源匹配超时（%d 秒）。" % timeout)
    except Exception as e:
        if candidates:
            return candidates
        raise UnlockError("VIP 解锁匹配器启动失败：%s" % (str(e) or e.__class__.__name__))
    for line in (p.stdout or "").splitlines():
        if line.startswith("UNBLOCK_JSON:"):
            try:
                raw = json.loads(line[len("UNBLOCK_JSON:"):])
            except Exception:
                continue
            out = []
            for c in raw or []:
                url = html.unescape(str(c.get("url") or "")).strip()
                if not url.startswith(("http://", "https://")):
                    continue
                out.append({"source": c.get("source") or "unknown", "url": url,
                            "br": int(c.get("br") or 0), "size": int(c.get("size") or 0),
                            "duration": int(c.get("duration") or 0)})
            if out:
                candidates.extend(out)
                candidates.sort(key=lambda c: -int(c.get("br") or 0))
                return candidates
    err = ""
    for line in (p.stderr or "").splitlines():
        if "UNBLOCK_ERROR" in line:
            err = line.split("UNBLOCK_ERROR:", 1)[-1].strip()
    if candidates:
        return candidates
    raise UnlockError("VIP 解锁匹配器没有找到可用的完整音源%s。" % (("：" + err) if err else ""))


def download_candidate(candidate, part_path, progress=None, cancel_event=None, timeout=(15, 70)):
    """把候选音源流式下载到 part_path；HTML/JSON 错误页或截断会抛 UnlockError。"""
    try:
        with requests.get(candidate["url"], headers={"User-Agent": UA}, stream=True, timeout=timeout) as r:
            if r.status_code not in (200, 206):
                raise UnlockError("音源服务器 HTTP %s" % r.status_code)
            ctype = (r.headers.get("Content-Type") or "").lower()
            if "text/html" in ctype or "application/json" in ctype:
                raise UnlockError("音源返回的不是音频（%s）" % ctype)
            total = int(r.headers.get("Content-Length") or 0)
            done = 0
            with open(part_path, "wb") as f:
                for chunk in r.iter_content(chunk_size=256 * 1024):
                    if cancel_event is not None and cancel_event.is_set():
                        raise UnlockError("已取消")
                    if not chunk:
                        continue
                    f.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
            if done < 1024:
                raise UnlockError("音源文件过小（%d 字节）" % done)
            if total and done < total:
                raise UnlockError("音源下载不完整（%d/%d 字节）" % (done, total))
            return done
    except UnlockError:
        raise
    except requests.RequestException as e:
        raise UnlockError("音源下载失败：%s" % e.__class__.__name__)
