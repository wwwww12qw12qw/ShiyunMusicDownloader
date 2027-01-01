# Third-party notices / 第三方组件声明

本项目整体以根目录 `LICENSE`（GPL-3.0-or-later）授权：早期版本为 MIT，加入 QQ 音乐登录后使用了 GPL-3.0-or-later 的 QQMusicApi，因此当前版本转为 GPL-3.0-or-later。以下第三方组件分别保留其原始许可证；本仓库未打包任何音频、音源或账号数据。

## QQMusicApi / qqmusic-api-python

通过 pip 安装的运行时依赖（不静态拷贝进本仓库）：[l-1124/QQMusicApi](https://github.com/l-1124/QQMusicApi) v0.9.1。

- GPL-3.0-or-later，用于 QQ 音乐扫码登录、凭证轮询与带账号权益的取流签名。
- 本项目选择 GPL-3.0-or-later 作为整体许可证以保持兼容；不再以 MIT 单独分发包含该依赖的组合版本。

## UnblockNeteaseMusic / @unblockneteasemusic/server

`unblock_helper/` 通过 npm 安装的运行时依赖：[UnblockNeteaseMusic/server](https://github.com/UnblockNeteaseMusic/server) v0.30.0。

- LGPL-3.0-only，用于网易云 VIP / 试听歌曲的多平台音源匹配。
- 本仓库不包含其 `node_modules`；由 `npm install` 获取。项目整体 GPL-3.0-or-later 与其兼容。

## ad_reward_helper

`ad_reward_helper/` 是 [Hareovo/netease-music-free-listen](https://github.com/Hareovo/netease-music-free-listen)
的源码副本（未包含 `node_modules`、运行记录和本地登录态），用于「看广告免费听」时长的领取流程。

- Copyright (c) 2026 Hareovo
- MIT License，完整文本见 `ad_reward_helper/LICENSE`
- 上游项目及本项目均与网易云音乐无隶属或授权关系；接口与活动规则可能随时变化。

## ad_reward_helper/netease-api

上述项目的 `netease-api/` 来自 NeteaseCloudMusicApiEnhanced（精简），再上游为 Binaryify/NeteaseCloudMusicApi。

- Copyright (c) 2013-2022 Binaryify
- MIT License，完整文本见 `ad_reward_helper/netease-api/LICENSE`

## Python dependencies

运行时不静态包含，由 pip 按 `requirements.txt` 安装：`requests`、`mutagen`、`Pillow`、`qrcode`、`cryptography`。
各依赖使用自己的开源许可证，详见其发行包。
