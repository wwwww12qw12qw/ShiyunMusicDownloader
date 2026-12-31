# Third-party notices / 第三方组件声明

本项目自身的 Python 下载器源码以根目录 `LICENSE`（MIT）授权。
以下第三方组件分别保留其原始许可证；本仓库未打包任何音频、音源或账号数据。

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
