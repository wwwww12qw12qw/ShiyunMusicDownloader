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
import shutil
import subprocess

import requests


class UnlockError(RuntimeError):
    pass


UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


def helper_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "unblock_helper")


def resolve_candidates(song_id, timeout=100):
    """返回按音质从高到低排序的候选 [{source,url,br,size,duration}]，失败抛 UnlockError。"""
    node = shutil.which("node")
    if not node:
        raise UnlockError("未找到 Node.js，无法启动 VIP 解锁匹配器。")
    root = helper_dir()
    script = os.path.join(root, "unblock_match.js")
    pkg = os.path.join(root, "node_modules", "@unblockneteasemusic", "server", "package.json")
    if not os.path.isfile(pkg):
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
        raise UnlockError("VIP 解锁音源匹配超时（%d 秒）。" % timeout)
    except Exception as e:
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
                return out
    err = ""
    for line in (p.stderr or "").splitlines():
        if "UNBLOCK_ERROR" in line:
            err = line.split("UNBLOCK_ERROR:", 1)[-1].strip()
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
