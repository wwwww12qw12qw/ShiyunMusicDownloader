# 拾云音乐下载器 · 独立桌面版

> **拾云（Shiyun）** —— 从两片音乐云里挑歌收藏。网易云音乐 + QQ 音乐双源 Windows 桌面下载器，GPL-3.0-or-later 开源。

[![License: GPL v3](https://img.shields.io/badge/license-GPL--3.0--or--later-blue.svg)](LICENSE)
[![Platform](https://img.shields.io/badge/platform-Windows-0078D6.svg)](#环境要求)

一个不依赖浏览器扩展、不注入网页的 Windows 桌面音乐下载器：**网易云音乐 + QQ 音乐**双曲库。支持搜索、歌曲 ID / 链接、批量下载原始音频，写入标签、封面、歌词；网易云侧还带一个「看广告免费听」时长领取助手。界面按当前曲库切换强调色：网易云为红色、QQ 音乐为绿色，顶部品牌和账户区明确区分「网易云账号」与匿名 QQ 曲库。

> 定位：把**自动领免费听时长 + 试听片段拦截 + 独立桌面下载器**做成一体化。仅用于个人学习、技术交流与正常试听备份，请遵守平台规则；本项目与网易云音乐官方无关。

## 功能

- **搜索 / 解析**：歌名、歌手、专辑名、纯数字歌曲 ID，或歌曲 / 歌单 / 专辑 / 歌手网页链接。
- **双曲库切换**：搜索框左侧「曲库」可选「网易云音乐」或「QQ 音乐」，粘贴对应歌曲链接会自动切库。QQ 音乐侧支持关键词搜索、songmid、新版 `y.qq.com/n/ryqq/songDetail/{mid}` 和旧版 `playsong.html?songmid=...` 链接。
- **音质档位**：标准 128k、较高 192k、极高 320k、无损 FLAC、Hi-Res、高清环绕声、沉浸环绕声、杜比全景声、超清母带、臻音全景声。实际返回档位由账号权益与歌曲音源决定，日志会如实写明。
- **完整下载**：拿到的是 CDN 原始音频流，写入临时 `.part`，校验大小与文件头后落盘为 `歌手 - 歌名.ext`；不二次压缩音频，不覆盖已有同名文件。
- **标签 / 封面 / 歌词**：MP3 写 ID3v2，FLAC 写 Vorbis Comment + Picture，M4A 写 iTunes 标签；封面大于 640×640 会等比压缩；双语歌词按时间戳堆叠为原文一行、译文一行（同一时间戳），同时嵌入标签并保存同名 `.lrc`。
- **双账号独立登录**：右上角两行账号区，网易云和 QQ 音乐分开登录、分开保存、分开退出，互不覆盖。网易云支持手机扫码或粘贴 Cookie；QQ 音乐支持手机 QQ 扫码登录并保存 `qq_credential`。两者都只存本机 `%APPDATA%\NeteaseDesktopDownloader\config.json`，不进仓库、不打印。改名前的配置目录沿用，老用户升级不丢登录和设置。
- **下载队列**：单线程队列，实时状态 / 进度条 / 日志；设置即时保存。
- **🎁 领免费听时长**：点一次完成一次激励广告停留并领取账号的免费听权益，到账后可下载 VIP 歌曲的**完整标准音质 MP3（当前实测 128 kbps）**。
- **试听片段拦截**：无权益时接口对纯 VIP 歌只返回 `freeTrialInfo={start:0,end:30}` 的 30 秒片段；下载器会报错并停止，绝不把它保存成「完整歌曲」。
- **网易云 VIP 解锁**：勾选「VIP 解锁（第三方音源）」后，网易云只给试听、不给地址、或实际档位低于请求时，自动用本地 UnblockNeteaseMusic 在酷我 / 咪咕 / JOOX / QQ / 酷狗等平台匹配完整音源，下载后做文件头与真实时长校验，再沿用网易云的标题 / 歌手 / 专辑 / 封面 / 歌词写标签。加密 `.mflac/.mgg` 会跳过；错版同名歌按时长丢弃。
- **QQ 音乐两种取流**：匿名走公开 Web 接口，可下允许免费完整播放的歌曲，标准 128 kbps MP3。登录 QQ 音乐后通过 `qqmusic-api-python` 的带凭证签名取流，按当前 QQ 账号的绿钻会员 / 已到账的免费听权益返回实际可用档位（匿名无权益的曲目会明确报权益限制）。QQ 曲目同样写入标题 / 歌手 / 专辑 / 封面 / 歌词与 `QQMUSIC_URL` 来源标签。

## 环境要求

- Windows 10 / 11
- Python 3.10+，Python 依赖见 `requirements.txt`
- Node.js 18+（仅「免费听时长」按钮需要；助手依赖由 pnpm 安装）
- pnpm（仅首次安装助手依赖用）

## 快速开始

```powershell
git clone https://github.com/wwwww12qw12qw/ShiyunMusicDownloader.git
cd ShiyunMusicDownloader

# 1) Python 依赖
python -m pip install -r requirements.txt

# 2) 首次安装免费听助手依赖（已装可跳过）
cd ad_reward_helper\netease-api
pnpm install --frozen-lockfile --prod --ignore-scripts
cd ..\..

# 2.1) 首次安装网易云 VIP 解锁助手（已装可跳过）
cd unblock_helper
npm install --omit=dev --no-audit --no-fund
cd ..

# 3) 启动
python app.py
```

也可以双击 `启动拾云下载器.cmd`（自动检查 / 安装 Python 依赖并启动 GUI）。仓库不包含 `node_modules`、运行数据或任何账号登录态。

1. 右上角「扫码登录」用手机网易云扫码，或「导入 Cookie」。
2. 搜索 / 粘贴链接，选中歌曲，点「下载选中」或「下载全部」。
3. 下 VIP 歌前先点「🎁 领免费听 30 分钟」，等几秒看日志到账，再下载。
4. 默认保存目录为 `C:\Users\<你>\Music\网易云下载\`，可在界面修改或点「打开目录」。

## 广告免费听 → 下载 VIP 完整歌：实测与边界

原理不是破解加密流，而是利用官方给账号的临时播放权益：

1. 激励广告要求点击后停留约 6 秒，助手完成停留并请求 `/api/ad/listening/rights/gain`，服务端给账号增加 `rightsRemainingTime`。
2. 权益生效期间，同一账号请求播放地址接口，纯 VIP 歌不再带 `freeTrialInfo`，返回完整标准音质 MP3。
3. 下载器只是保存账号当前有权播放的直链，所以无需改选路或解密，就能下到完整歌。到期后又只返回 30 秒试听，被下载器拦截。

实测（感谢 [Hareovo/netease-music-free-listen](https://github.com/Hareovo/netease-music-free-listen) 提供的协议实现）：

- 领取前，《孤勇者》请求 Hi-Res 只返回 128 kbps、约 480 KB、30 秒试听，响应带 `freeTrialInfo={start:0,end:30}`。
- 领取后同一首歌返回 128 kbps、约 4.1 MB、256 秒完整 MP3；实际下载成片经 mutagen 检查为 **256.03 秒、128000 bps、约 4.0 MB**，标签与歌词正常。
- 请求无损 / Hi-Res 仍会回落标准音质；**广告权益不等于会员**，不给无损、不给更高码率、不给数字专辑 / 付费单曲的特殊权限，每日领取有上限，时长到期即失效。
- 按钮每次只领一条广告奖励；实际到账分钟数由服务端按当日档位决定（实测首次 +30、随后 +26）。点一次等约 6 秒是协议要求的停留时间，助手通过接口复现流程，不是播放真实广告视频。
- 权益领取依赖第三方接口，网易随时可能调整；失败时界面会显示助手返回的原因，不影响普通下载。

## QQ 音乐来源：实测与边界

- 搜索接口 `c.y.qq.com/soso/fcgi-bin/client_search_cp` 无需登录，可返回 songmid、标题、歌手、专辑、时长、封面与 `pay.pay_play` 付费标记。
- 下载走 QQ 音乐官方 vkey 协议：按档位请求 `M500`（128k MP3）/ `M800`（320k MP3）/ `F000`（FLAC），拿到 `purl` 后拼 CDN 地址流式下载。匿名会话实测 320k / 无损拿不到，会回落到标准档；实际档位会如实写进日志。登录后改用 `QQMusicApi.song.get_song_urls` 的凭证签名请求，同样按 F000 → M800 → M500 顺序测实际可得的最高档。
- 端到端实测歌曲《起风了》买辣椒也用券（songmid `003hKob536i6FA`）：匿名请求无损最终得到 **标准 128 kbps MP3、5,257,560 字节、325.87 秒**；ID3 有 TIT2 / TPE1 / TALB / APIC 封面 / USLT 歌词 / `TXXX:QQMUSIC_URL`，同名 `.lrc` 正常生成。
- 对照：周杰伦《晴天》等 QQ 会员 / 付费曲目，匿名请求 M500 / M800 / F000 均拿不到 `purl`，下载器明确提示「需要 QQ 音乐会员/付费专辑权益」并停止，不会保存空文件或试听片。
- **当前边界**：QQ 音乐匿名只支持可免费完整播放的歌曲，标准 128k MP3；QQ 扫码登录与凭证保存已接入，但登录后的高音质 / 会员曲取流依赖你自己的 QQ 账号权益，开发环境没有可扫码的 QQ 账号，因此带凭证的实际档位需你用自己账号验证。QQ 音乐 App 里的「看广告免费听」活动主要在手机端 / 广告联盟完成，本工具目前**没有**自动完成 QQ 广告任务或领取 QQ 免费听时长的按钮；如果同一 QQ 账号已在手机端领到权益，可登录本工具尝试按该账号权益取流，不保证所有曲目 / 档位可用。不提供数字专辑代购或绕过付费。

## 网易云 VIP 解锁：原理、实测与边界

它不是改客户端界面或伪造会员标记。流程是：网易云播放接口只返回试听 / 空地址 / 低档位 → 先问公开解析源（`api.byfuns.top` 按 requested level 精确取到 Hi-Res / lossless / 320 / 192 / 128；`api.qijieya.cn` Meting `br=999/320/128` 兜底）拿网易云官方 CDN 原始文件；镜像没有或档位不够再让本地 `unblock_helper` 用 [UnblockNeteaseMusic](https://github.com/UnblockNeteaseMusic/server) 匹配其他平台同曲 → Python 下载候选音源 → 校验文件头与真实时长 → 用网易云的元数据、封面、歌词落盘。

- **纯试听阻断 + 官方 CDN Hi-Res**：实测陈奕迅《孤勇者》（`fee=1`，请求 Hi-Res）网易云只返回 470KB 试听；公开解析源返回网易云官方 CDN 的 Hi-Res FLAC，成片 **256.00 秒、48kHz/24bit FLAC（Hi-Res，约 51.3 MB）**，标题歌手歌词正常。对照同一首歌曲：网易云 lossless 文件为 16bit/48kHz（约 27.7 MB），Hi-Res 为 24bit/48kHz（约 51.2 MB），程序按实际文件位深 / 采样率标注档位，不把 16bit 无损冒充 Hi-Res。
- **低档位升级无损**：实测《起风了》（买辣椒也用券）网易云只给 320k MP3；镜像返回官方 CDN FLAC（约 115MB，`br=999`），校验无损格式成功。
- **第三方兜底**：镜像不可用 / 只给低档位时，本地 UnblockNeteaseMusic 会匹配酷我明文 FLAC、咪咕/JOOX 等完整源；实测第三方酷我可拿到 24bit FLAC，但不是每首都有。加密 `.mflac/.mgg` 会被丢弃。
- **错版防护**：实测《晚安》（颜人中）第三方返回的酷我 FLAC 实际是另一首 233 秒的歌（网易云详情 289 秒），咪咕候选实际 252 秒；两个都被时长校验丢弃，自动回落到网易云自己的 320k 完整文件或官方镜像，不会给错歌套名字。
- **不支持/会跳过**：酷我加密 `.mflac/.mgg` 不是可播放 FLAC，直接跳过；匹配不到、时长不符、文件头不是音频都会继续下一个候选，全部失败则回落网易云原结果；原结果仍是试听就报错，绝不保存假完整。
- **质量与范围**：当前公开完整源最高实测到 **网易云官方 Hi-Res 24bit/48kHz FLAC**；请求 `jymaster`（超清母带）/ `vivid` / 杜比 / 沉浸声时，可用公开源通常只到 Hi-Res，程序会按实际结果标注，超清母带暂未找到可用的完整公开源。镜像拿不到才用第三方平台，可能是无损也可能只有 128k/320k；个别版权下架歌没有完整源。只在用户主动勾选时启用（默认开），可在界面一键关闭。公开解析源可用性由第三方决定，失败会自动降级。

## 项目结构

```text
ShiyunMusicDownloader/
├─ 启动拾云下载器.cmd         双击入口（检查 Python 依赖 → pythonw 启动）
├─ app.py                    Tkinter 界面、下载队列、扫码 / Cookie、免费听按钮
├─ ad_rewards.py             调用内置助手领广告时长，不落盘 / 不打印 Cookie
├─ netease_api.py            搜索 / 详情 / 歌单 / 播放与下载直链 / 歌词 / 登录 / 链接解析
├─ downloader.py             单曲流程：解析 → 流式下载 → 校验 → 试听拦截 → 标签落盘
├─ unlock_vip.py             网易云 VIP 解锁：调用本地匹配器、下载候选、错版校验
├─ qq_music.py               QQ 音乐公开接口：搜索 / 详情 / vkey 取流 / 歌词封面 / 下载
├─ lyrics.py                 原文 + 翻译 / 罗马音按时间戳合并成双语堆叠 LRC
├─ tagging.py                MP3 / FLAC / M4A 标签与封面
├─ ad_reward_helper/         内置的免费听时长助手（第三方 MIT 源码副本，见 THIRD_PARTY_NOTICES.md）
├─ unblock_helper/           VIP 解锁匹配器（依赖 @unblockneteasemusic/server，LGPL-3.0-only）
├─ requirements.txt          Python 依赖
├─ LICENSE                   本项目 GPL-3.0-or-later（QQMusicApi GPL / UnblockNeteaseMusic LGPL）
├─ THIRD_PARTY_NOTICES.md    第三方组件声明
└─ README.md
```

### 关于 ad_reward_helper

`ad_reward_helper/` 来自开源项目 [Hareovo/netease-music-free-listen](https://github.com/Hareovo/netease-music-free-listen)，保留其 MIT LICENSE 及 `netease-api` 上游 LICENSE。`ad_rewards.py` 仅把当前登录 Cookie 通过子进程环境变量传给助手，不写入助手目录、不写日志；助手运行时产生的 `data/`、`node_modules/` 已被 `.gitignore` 排除。助手内置的登录 / 网页 / 打包文件是上游源码的一部分，本项目 GUI 只调用其 `free --times 1`。

如只想要纯下载，不装 Node / 助手依赖也可以正常使用其余全部功能。

## 音质、权限与已知限制

- 匿名可下大部分免费歌；免费曲请求高音质可能实际得到标准 / 极高档，下载器按实际 `level` 写入标签并显示。
- VIP / 付费曲实际可下载音质取决于账号权益和歌曲音源；请求无损只返回 320k 或 128k 时日志会如实提示，不会伪装。
- 纯音乐或网易云未上传歌词的歌不会生成 `.lrc`；外文歌有中文翻译或罗马音时输出双语堆叠行（`[时间]原文` 下一行 `[时间]译文`），这种格式适合 PotPlayer 等支持双行字幕的播放器；网易云客户端对同时间戳重复行只显示第一条，这是客户端解析限制。
- 极少数歌曲可能受地区、版权下架、数字专辑、付费单曲限制，接口不返回可用流；这不是下载器能绕过的。
- QQ 音乐匿名只下可免费完整播放的歌、只有标准 128k；VIP / 付费曲需 QQ 会员权益，当前没有 QQ 扫码或会员取流保证。网易云的「领免费听时长」按钮仅给网易云账号加权益，对 QQ 音乐无效，选 QQ 曲库时该按钮自动禁用。
- 本项目仅支持 Windows（Tkinter + `.cmd` 启动脚本 + 助手协议为 Windows 环境验证）；音质实测环境为 Windows、Python 3.12、Node 26。

## 参考与致谢

接口路线与标签思路参考了 Cinvin/myuserscripts、Suxiaoqinx/Netease_url、codezjx/netease-cloud-music-dl、landno/nmdown 等开源项目的公开实现；本项目为独立 Python 实现，未打包任何油猴脚本、音源或音乐文件。

广告时长领取直接基于 [Hareovo/netease-music-free-listen](https://github.com/Hareovo/netease-music-free-listen)；另感谢早期公开探索「免费听权益放行 VIP 播放」思路的项目，如 [XX-Trader/cloudmusic-free-listen-simulator](https://github.com/XX-Trader/cloudmusic-free-listen-simulator)。完整许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

## 免责声明

本项目只用于个人学习、研究及对**自己账号有权播放的内容**做本地试听备份，不提供任何音源、不破解会员状态。广告免费听权益由第三方助手按其接口流程领取，是否可用、能领多少、持续多久均由网易服务端决定。下载文件的版权归原权利人所有，请勿传播或商业使用。使用本项目产生的账号、版权或其他风险由使用者自行承担。
