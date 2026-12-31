# -*- coding: utf-8 -*-
"""网易云「看广告免费听」时长领取（下载器内置的一键助手）。

实际协议由随项目附带的 ad_reward_helper（开源项目
Hareovo/netease-music-free-listen，MIT）完成：拉激励广告 → 等待广告要求的停留时间 →
领取免费听权益。这里只负责把下载器当前登录的 Cookie 通过环境变量传给它在后台运行，
不把 Cookie 写到磁盘，也不打印到日志。

领到权益后，同一账号在本机播放/下载纯 VIP 歌曲时，官方播放接口会返回完整的标准音质
MP3（当前实测 128 kbps），不再是 30 秒试听；高音质/无损仍由会员权益决定。
"""
import os
import re
import shutil
import subprocess
import time


class AdRewardError(RuntimeError):
    pass


def helper_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "ad_reward_helper")


def _find_node():
    exe = shutil.which("node")
    if not exe:
        raise AdRewardError("没找到 Node.js（node.exe）。免费听助手需要 Node.js 18 以上。")
    return exe


_NOISE = (
    "china_ip_ranges.txt",
    "[config] 游客 token 失败",
)


def claim_free_listen(cookie, times=1, target_minutes=1000000, timeout=120):
    """领取免费听时长。返回 (成功时的增量分钟数或 None, 剩余分钟数或 None, 可读日志行列表)。

    times=1 表示本次只领一次广告奖励；target_minutes 默认足够大，所以即使账号已有剩余时长
    也会照常再领一次。重复调用可继续领取（服务端每日有上限）。
    """
    if not cookie or "MUSIC_U=" not in cookie:
        raise AdRewardError("请先用有网易云登录态的账号扫码登录，再领取免费听时长。")
    script = os.path.join(helper_dir(), "music_listen.js")
    if not os.path.isfile(script):
        raise AdRewardError("缺少免费听助手目录 ad_reward_helper。")
    if not os.path.isfile(os.path.join(helper_dir(), "netease-api", "node_modules", "axios", "package.json")):
        raise AdRewardError("免费听助手依赖未安装：请在 ad_reward_helper/netease-api 运行 "
                            "pnpm install --frozen-lockfile --prod --ignore-scripts 后重试。")
    node = _find_node()
    env = os.environ.copy()
    env["NETEASE_COOKIE"] = cookie
    env["PYTHONIOENCODING"] = "utf-8"
    cmd = [node, script, "free", "--times", str(max(1, int(times))),
           "--target", str(max(0, int(target_minutes)))]
    kwargs = dict(cwd=helper_dir(), env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                  text=True, encoding="utf-8", errors="replace")
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(cmd, **kwargs)
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        proc.kill()
        out, _ = proc.communicate()
        raise AdRewardError("领取超时（可能广告服务或网络较慢），请稍后重试。")
    ansi = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
    lines = []
    for raw in (out or "").splitlines():
        line = ansi.sub("", raw).strip()
        if not line or any(n in line for n in _NOISE):
            continue
        if line.startswith("[INFO]") or line.startswith("[config]"):
            continue
        lines.append(line)
    joined = "\n".join(lines)
    m_gain = re.search(r"领取成功[:：]\s*\+(\d+)\s*分钟", joined)
    m_remain = re.findall(r"现在剩余\s*([0-9.]+)\s*分钟", joined)
    if m_gain:
        gained = int(m_gain.group(1))
        remain = float(m_remain[-1]) if m_remain else None
        return gained, remain, lines
    # 失败时把助手最后几行有效输出交给界面显示，便于判断是登录过期还是今日已达上限
    detail = "；".join(lines[-3:]) if lines else ("退出码 %s" % proc.returncode)
    raise AdRewardError(detail)
