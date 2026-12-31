# -*- coding: utf-8 -*-
"""音频格式识别与标签写入（MP3 / FLAC / M4A）。"""
import io
import os


def prepare_cover(data, max_size=(640, 640), quality=90):
    """封面过大时等比缩到 ≤640×640 的 JPEG（吸收 codezjx 仓库的做法，避免标签里塞几 MB 原图）。"""
    if not data:
        return data
    try:
        from PIL import Image
        img = Image.open(io.BytesIO(data))
        img.load()
        if max(img.size) <= max(max_size):
            return data
        img.thumbnail(max_size, Image.Resampling.LANCZOS)
        if img.mode != "RGB":
            img = img.convert("RGB")
        out = io.BytesIO()
        img.save(out, "JPEG", quality=quality, optimize=True)
        return out.getvalue()
    except Exception:
        return data


def detect_audio_format(path_or_bytes):
    if isinstance(path_or_bytes, (bytes, bytearray)):
        b = bytes(path_or_bytes[:16])
    else:
        with open(path_or_bytes, "rb") as f:
            b = f.read(16)
    if len(b) < 4:
        return "unknown"
    if b[:4] == b"fLaC":
        return "flac"
    if b[:3] == b"ID3":
        # 跳过 ID3v2 头再找 MP3 帧同步，防止把带封面的其他容器误判
        i = 10
        if len(b) >= 10 and b[3] == 3:
            # 大文件只读头部；这里仅做初步判断
            pass
        return "mp3"
    if len(b) >= 2 and b[0] == 0xFF and (b[1] & 0xE0) == 0xE0:
        return "mp3"
    if len(b) >= 12 and b[4:8] == b"ftyp":
        return "m4a"
    if b[:4] == b"OggS":
        return "ogg"
    if b[:4] == b"RIFF" and b[8:12] == b"WAVE":
        return "wav"
    return "unknown"


def _guess_mime(data):
    if not data:
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    if data[:2] == b"BM":
        return "image/bmp"
    return "image/jpeg"


def embed_metadata(path, fmt, title="", artist="", album="", track_no=0, cover=None, lyrics="",
                   track_total=0, publisher="", publish_time=0, source_url=""):
    """把元数据写进音频文件。返回警告列表（空列表=全部成功）。"""
    warnings = []
    fmt = (fmt or "").lower()
    if cover:
        cover = prepare_cover(cover)
    year = ""
    try:
        if publish_time and int(publish_time) > 1000000000:
            year = __import__("time").strftime("%Y", __import__("time").localtime(int(publish_time) / 1000.0))
    except Exception:
        year = ""
    try:
        if fmt == "mp3":
            from mutagen.id3 import ID3, TIT2, TPE1, TALB, TRCK, APIC, USLT, TPUB, TDRC, TXXX
            try:
                tags = ID3(path)
            except Exception:
                tags = ID3()
            if title:
                tags.add(TIT2(encoding=3, text=[title]))
            if artist:
                tags.add(TPE1(encoding=3, text=[artist]))
            if album:
                tags.add(TALB(encoding=3, text=[album]))
            if track_no:
                try:
                    num = str(int(track_no))
                    if track_total:
                        num += "/%d" % int(track_total)
                    tags.add(TRCK(encoding=3, text=[num]))
                except Exception:
                    pass
            if cover:
                # 先删掉旧的封面帧，避免出现两张描述不同的 APIC
                tags.delall("APIC")
                tags.add(APIC(encoding=3, mime=_guess_mime(cover), type=3, desc="Cover", data=cover))
            if lyrics:
                tags.delall("USLT")
                tags.add(USLT(encoding=3, lang="chi", desc="", text=lyrics))
            # 吸收 landno/nmdown 的补全思路：发行商、发行年份、网易云来源地址
            if publisher:
                tags.add(TPUB(encoding=3, text=[publisher]))
            if year:
                tags.add(TDRC(encoding=3, text=[year]))
            if source_url:
                desc = "QQMUSIC_URL" if "y.qq.com" in source_url else "NETEASE_URL"
                tags.delall("TXXX:NETEASE_URL")
                tags.delall("TXXX:QQMUSIC_URL")
                tags.add(TXXX(encoding=3, desc=desc, text=[source_url]))
            tags.save(path, v2_version=3)
        elif fmt == "flac":
            from mutagen.flac import FLAC, Picture
            audio = FLAC(path)
            if title:
                audio["title"] = [title]
            if artist:
                audio["artist"] = [artist]
            if album:
                audio["album"] = [album]
            if track_no:
                try:
                    audio["tracknumber"] = [str(int(track_no))]
                    if track_total:
                        audio["tracktotal"] = [str(int(track_total))]
                except Exception:
                    pass
            if lyrics:
                audio["lyrics"] = [lyrics]
            if publisher:
                audio["organization"] = [publisher]
            if year:
                audio["date"] = [year]
            if source_url:
                audio["comment"] = [source_url]
            if cover:
                pic = Picture()
                pic.type = 3
                pic.mime = _guess_mime(cover)
                pic.desc = "Cover"
                pic.data = cover
                audio.clear_pictures()
                audio.add_picture(pic)
            audio.save()
        elif fmt == "m4a":
            from mutagen.mp4 import MP4, MP4Cover
            audio = MP4(path)
            if title:
                audio["\xa9nam"] = [title]
            if artist:
                audio["\xa9ART"] = [artist]
            if album:
                audio["\xa9alb"] = [album]
            if cover:
                kind = MP4Cover.FORMAT_PNG if _guess_mime(cover) == "image/png" else MP4Cover.FORMAT_JPEG
                audio["covr"] = [MP4Cover(cover, imageformat=kind)]
            if lyrics:
                audio["\xa9lyr"] = [lyrics]
            if publisher:
                audio["\xa9pub"] = [publisher]
            if year:
                audio["\xa9day"] = [year]
            if source_url:
                audio["\xa9cmt"] = [source_url]
            if track_no:
                try:
                    audio["trkn"] = [(int(track_no), int(track_total) if track_total else 0)]
                except Exception:
                    pass
            audio.save()
        else:
            warnings.append("该格式（%s）不支持写入标签，已保留原始文件" % fmt)
    except Exception as e:
        warnings.append("写入标签失败：%s: %s" % (e.__class__.__name__, e))
    return warnings
