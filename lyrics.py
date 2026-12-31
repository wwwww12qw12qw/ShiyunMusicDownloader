# -*- coding: utf-8 -*-
"""歌词处理：把网易云原文 LRC 与中文翻译（或罗马音）合并成双语 LRC。

输出「原文一行、译文紧跟一行、两行使用同一时间戳」的堆叠格式，方便 PotPlayer 等
支持多行字幕的播放器上下显示：
    [00:18.642]Ice man baby why you so cold
    [00:18.642]冷酷的人啊 宝贝 为何你如此冷漠
（网易云音乐客户端对同时间戳的重复行只显示第一条；若要在网易云里看双语，
需要改回单行 `原文  /  译文` 格式。）
"""
import re

_TS_RE = re.compile(r"^\s*((?:\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\])+)(.*)$")
_ONE_TS_RE = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")


def _parse_ts(line):
    """若行以时间轴开头，返回 (毫秒整数, 原始时间戳前缀, 该行文本)。"""
    m = _TS_RE.match(line)
    if not m:
        return None
    prefix, text = m.group(1), m.group(2)
    ts = _ONE_TS_RE.match(prefix)
    if not ts:
        return None
    mm, ss, frac = ts.group(1), ts.group(2), ts.group(3) or ""
    ms = int((frac + "000")[:3]) if frac else 0
    return int(mm) * 60000 + int(ss) * 1000 + ms, prefix, text


def _translation_map(translation):
    """时间戳(ms) -> [译文文本,...]；自动忽略 [by:xxx] 这类署名行。"""
    out = {}
    for raw in (translation or "").splitlines():
        parsed = _parse_ts(raw)
        if not parsed:
            continue
        ms, prefix, text = parsed
        text = text.strip()
        if not text:
            continue
        # 一行里有多个时间戳的情况，把文本挂到每个时间戳上
        stamps = _ONE_TS_RE.findall(prefix)
        if len(stamps) > 1:
            for mm, ss, frac in stamps:
                m2 = int((frac + "000")[:3]) if frac else 0
                k = int(mm) * 60000 + int(ss) * 1000 + m2
                out.setdefault(k, []).append(text)
        else:
            out.setdefault(ms, []).append(text)
    return out


def merge_bilingual_lyrics(original, translation="", romaji=""):
    """
    原文每一行保留；若同一时间戳有译文，就在原文下一行插入同时间戳的译文，形成上下双语。
    translation 为空时退回 romaji（日文歌的罗马音）。返回 (合并文本, 是否附加了译文)。
    """
    original = (original or "").strip()
    translation = (translation or "").strip()
    romaji = (romaji or "").strip()
    extra = translation or romaji
    if not original:
        # 极少数歌曲只有译文没有原文
        return (extra, bool(extra))
    if not extra:
        return original, False
    trans_map = _translation_map(extra)
    if not trans_map:
        # 译文是无时间轴的纯文本
        return original + "\n\n" + extra, True

    out = []
    used = False
    any_timestamp = False
    for raw in original.splitlines():
        parsed = _parse_ts(raw)
        if not parsed:
            out.append(raw)
            continue
        any_timestamp = True
        ms, prefix, text = parsed
        text_clean = text.strip()
        lines = trans_map.get(ms)
        picked = []
        if lines:
            for tr in lines:
                tr = tr.strip()
                if tr and tr != text_clean and tr not in picked:
                    picked.append(tr)
        out.append(raw)
        if picked:
            for tr in picked:
                out.append(prefix + tr)
            used = True
    if not any_timestamp:
        # 原歌词本身没有时间轴（纯文本歌词）
        return original + "\n\n" + extra, True
    if not used:
        # 时间戳完全对不上（版本不同等），直接把译文附在后面，不丢内容
        return original + "\n\n" + extra, True
    return "\n".join(out) + "\n", True
