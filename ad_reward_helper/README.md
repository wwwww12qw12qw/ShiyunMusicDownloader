# 网易云音乐免费听

把手机上两个「白嫖畅听」的活动搬进一个本机网页 + 命令行：**免费听时长**（看广告领畅听分钟数）和 **拼图得全天免费听**（看广告点亮拼图 → 集齐 → 领全天畅听，每天 2 轮）。电脑端网易云都没有入口，这里复刻的是 App v9.5.61 的接口调用，全部走 `xeapi` 加密（`netease-api/util/request.js`），浏览器只跟本机服务说话。

两个活动共用同一份登录（`data/music-listen.cookie` 里的 `MUSIC_U`）和同一份领取记录（`data/records.jsonl`）。

## 快速开始（跑源码）

需要 Node 22+ 和一个能装包的网络。仓库不含 `node_modules` 和 `dist/`，克隆后先装依赖：

```powershell
git clone https://github.com/Hareovo/netease-music-free-listen
cd netease-music-free-listen
cd netease-api; pnpm install --frozen-lockfile --prod --ignore-scripts; cd ..
node music_listen.js login    # 终端出二维码，手机网易云扫一下
node music_listen.js status   # 看两个活动当前状态
node music_listen.js free     # 跑免费听时长
node music_listen.js puzzle   # 跑拼图全天畅听
node web_server.js            # 或者起网页版 http://127.0.0.1:8787
```

想双击就用 exe：见下面「exe」，或者直接 `docker compose up -d --build` 起网页版。

## 抓到的调用链

全部 `POST`，`xeapi` v3 加密。

### 功能 A：免费听时长

| # | 接口 | body | 返回 / 作用 |
|---|------|------|------------|
| 1 | `/api/ad/homepage/free/tab/extend/v2` | `{entrance:'FREE_LISTEN_RN'}` | `data.rightsRemainingTime`（毫秒）/ `rightsEndTime` / `rightsUpperLimit`（今日是否到上限） |
| 2 | `/api/ad/get` | `{type_ids:'["400002_0"]'}` | `ads[hash]` 广告对象。`generalRightsInfo`（JSON 串）里含 `rightsGainMethod`=4（点击+停留）、`clickStayTime`（停留秒数）、`source`=130、`extraRightsType` 等；`extJson.contextInfo.req_id` 即 `reqUid` |
| 3 | 停留 `clickStayTime` 秒 | — | 模拟观看；不等直接提交拿不到 `gainFlag` |
| 4 | `/api/ad/listening/rights/gain` | `{reqParam:<JSON 串>}`，字段见 core `gainFree()` | `data.gainFlag=true`、`gainRightsDuration`=分钟数 → 剩余时长增加；到上限时 `rightsUpperLimit=true` |

#### 为什么有时不是 +30 分钟

广告元数据里没有任何写死的时长（`generalRightsInfo.rightsGainDuration` 恒为 0，客户端弹窗「领30分钟」只是固定文案）。实际发的分钟数是 `/api/ad/listening/rights/gain` 响应里的 `gainRightsDuration`，由服务端按当日已领次数分档下发。12-22 实测同一账号连领的一串返回值：

```
30 → 30 → 30 → 30 → 30 → 30 → 30 → 22 → 20 → 18 → 16 → 14 → 12 → 10 → 8 → 6 → 4 → 2 → 0 → 30 → 30 …
```

（12-21 三次都是 30；12-22 上午 08:32 之后开始递减，尾档降到 2/0 后又回到 30。）每次响应还带一句 `continueContent`（「再看一个最高获得X分钟时长」），就是下一档的预告。程序不预测时长：拿到多少记多少，`rightsUpperLimit=true` 或服务端不再给正数时长才停。

### 功能 B：拼图得 24 小时免费听

| # | 接口 | body | 返回 / 作用 |
|---|------|------|------------|
| 1 | `/api/ad/right/center/jigsaw/status` | `{}` | `unlockNum` 已点亮块数（**接口不下发总数**）、`button`：`UNLOCK` 还能点亮 / `GAIN` 集齐可领 / `TOMORROW` 今天已领、`title`、`unlockUrl` |
| 2 | `/api/ad/get` | 同功能 A，但多带 `adextjson:{preExtraInfo:'{"preRights":{"rightType":"1","resource":{"worth":null}}}', source:123}` | 同上的广告对象；`source` 是 123 |
| 3 | 停留 `clickStayTime` 秒 | — | 模拟观看 |
| 4 | `/api/ad/listening/rights/gain` | `{reqParam: JSON 串}`：`reqUid, exposureTime, clickTime, playContinuously:false, source:123, creativeType, rightsGainMethod, generalRightsInfo(原串), contextInfo(JSON 串)` | `data.gainFlag=true`、`showContent="恭喜您已成功解锁拼图"` → `unlockNum` +1 |
| 5 | `/api/ad/right/direct/gain/form` | `{source:123, rightType:1, reqUid:<uuid>}` | 成功判据 `data.actionTitle` 存在（`"知道了"`）；`rightsEndDialogTitle:"恭喜获得全天畅听"`、`rightsDurationUnit:"全天"` |

辅助状态接口：`/api/ad/listening/rights/info`（`rightsCoverToday`、`rightsEndTime`）、`/api/ad/right/center/lottery/status`（`allDayRightsNum`：今日已发放的全天权益次数）。

### 块数凭什么按 button 算

`jigsaw/status` 的 `data` 里只有 `unlockNum`、`button`、`unlockUrl`、`title` 四个键，没有总数字段。状态机只有三个按钮态：`UNLOCK`（没满）→ `GAIN`（满了可领）→ `TOMORROW`（今天领过了）。App 里那张拼图卡是写死的 4 槽（抓到的 H5 bundle：`[0,1,2,3].map(...)`，副标题「解锁四张拼图碎片，必得全天免费听」），但线上运营放 5 块的话接口照旧只有 `button` 这一个「满了没有」的信号。所以本程序不写死块数：

```
while (button === 'UNLOCK' && attempts < MAX_UNLOCK_ATTEMPTS) { 拉广告 → 停留 → rights/gain → 重读 status }
button === 'GAIN' → gain/form 领取
```

实测一条广告点亮一块（`unlockNum` 0→1→…→4 时 `button` 变 `GAIN`）。`MAX_UNLOCK_ATTEMPTS = 12` 只是防死循环的闸，不是块数。网页上的拼图槽位按 `unlockNum` 现场画，没集齐时多画一个虚线「+」——不假装总共几块。

### 每天 2 轮，每轮多覆盖一天

一轮 = 全天权益 `rightsEndTime` 往后多覆盖一个自然日（12-21 实测：12-22 01:29:59 → 12-23 01:29:59，第 2 轮 → 12-23 23:59:59）。`button` 领完后立刻变 `TOMORROW`、`unlockNum` 还是满的；第二轮照常走 `ad → rights/gain → gain/form`，服务端照收。`status` 只有一个 `TOMORROW`「已领」态，分不出今天领了 1 轮还是 2 轮，所以：

`claimsDone = min(2, max(本地 data/daily.json 计数, button === 'TOMORROW' ? 1 : 0))`

第二轮在 `TOMORROW` 下先直接试 `gain/form`，被拒就补一条广告（`/api/ad/get → 停留 → rights/gain`）再领 —— 实测过的路径。

## 两种用法

### exe（Windows，拷到任何一台电脑双击就能用）

`dist\music-listen.exe` 是桌面版：WinForms 窗口 + WebView2 里显示操作页，窗口后面是一个内嵌的 Node 24 后端（pkg 打的 `dist\music-listen-cli.exe`，约 123 MB）。整只 exe 约 124 MB，目标机器不用装 Node。

> 仓库里不带打包产物（`dist/` 在 `.gitignore`，单只 120 MB 以上，超过 GitHub 的单文件上限）。要 exe 就本地跑一次 `build.ps1`，见下面「重新打包」。

- 双击 `music-listen.exe`：开一个 980×720 的窗口（按显示器 DPI 换算），后台起服务绑一个随机本地端口，窗口里打开操作页。关窗即停后端（Job Object 兜底，外壳崩了后端也一起死）。再双击一次只是把已开的窗口提到前面（`Local\MusicListenClient` 互斥量）。exe 和窗口标题栏用的是 `client\app.ico`（蓝紫渐变圆角方块 + 白色耳机）。
- 操作页一屏装完：顶栏（标题 + 头像昵称 + 退出登录）、并排两张功能卡（免费听时长 / 拼图得全天畅听）、下方「最近操作」列表。整页不出现纵向滚动条，记录多了只在记录卡内部滚。窗口被拖窄到 860px 以下才改成单列、整页可滚。
- 目标机器没装 WebView2 运行时：窗口留着，改用默认浏览器打开同一地址，关窗照样停服务。
- 运行时文件：后端 exe 和 `WebView2Loader.dll` 首次启动释放到 `%LOCALAPPDATA%\music-listen\bin\`（大小一致就跳过，之后每次启动不重写），WebView2 缓存和用户数据在 `%LOCALAPPDATA%\music-listen\webview2\`，后端日志在 `%LOCALAPPDATA%\music-listen\logs\backend.log`。
- 数据目录固定 `%LOCALAPPDATA%\music-listen\data\`（cookie、`daily.json`、`records.jsonl`、`tmp\` 里的 xeapi 令牌）。
- 换机器不用重新扫码：把 `%LOCALAPPDATA%\music-listen\data\` 拷到新机器的同一位置，登录态就在。
- 命令行版：`dist\music-listen-cli.exe status | login | ad | free | puzzle | records`，参数和 `node music_listen.js` 完全一样；不带参数就是网页版（默认 `http://127.0.0.1:8787`，被占用就往后试到 8797，自动打开默认浏览器）。外壳不转发命令行参数，要敲命令就用这只。

重新打包（改完代码之后，在仓库根目录）：

```powershell
powershell -ExecutionPolicy Bypass -File build.ps1
```

`build.ps1` 两步：先 `pkg` 把 `music_listen_exe.js` 打成 `dist\music-listen-cli.exe`，再 `csc` 编译 `client\Program.cs` 成 `dist\music-listen.exe` 并把上一只作为资源 `backend.exe` 嵌进去。打包前先把正在跑的 `music-listen` 关掉（exe 被占用写不进去）。

| 文件 | 作用 |
|------|------|
| `client\Program.cs` | 桌面外壳源码（WinForms + WebView2，单实例、Job Object、DPI） |
| `client\app.manifest` | PerMonitorV2 DPI 感知 + Win8–Win11 支持声明 |
| `client\app.ico` | 程序图标（`csc /win32icon:` 用，窗口也用 exe 的关联图标） |
| `client\make_icon.py` | 生成 `app.ico` 的 Pillow 脚本（需要 Pillow；改配色/形状后重跑再打包） |
| `client\sdk\` | WebView2 托管 DLL 与 `WebView2Loader.dll`（编译时引用，运行时嵌进 exe） |

`pkg.config.json` 里 assets 列了 `netease-api/data/china_ip_ranges.txt`、`netease-api/util/config.json`——这两个是运行时用 `__dirname` 读的文件，不列就会被漏掉。`netease-api/` 是上游 NeteaseCloudMusicApiEnhanced 的裁剪版，只留了本次用到的 12 个 module 和 10 个 util 文件，没有服务入口、没有 public/。

打包相关的三处坑：

- `music_listen_core.js` 用 `__dirname` 拼出来的是只读快照 `C:\snapshot\...`，所以 `DATA_DIR` 走 `path.dirname(process.execPath)`。
- 依赖必须写成字面量相对路径 `require('./netease-api/util/request.js')`，pkg 靠静态分析收集；`path.join(ROOT, ...)` 那种它认不出，打进去就是运行时的 `Cannot find module`。
- `netease-api/util/zstd.js`：Api 的 neapi 配置帧最后缺一个空 last block，Node 24.24（pkg 带的运行时）比 24.18 严格，会抛 `unexpected end of file`。`decompress()` 现在先按原样解，失败就补 `01 00 00` 再试一次（fzstd 分支同样处理）。

打包时会看到一条 `yargs` 的 esm.js 生成 bytecode 失败的 warning，无害。

### Web（推荐：扫码一次，之后免登录）

```powershell
git clone https://github.com/Hareovo/netease-music-free-listen
cd netease-music-free-listen
docker compose up -d --build
# 浏览器打开 http://127.0.0.1:8787
```

1. `/login` 显示二维码（服务端调 `login_qr_key` → `login_qr_create{qrimg:true}`，每 1.5 秒轮询 `login_qr_check{type:3}`，处理 801/802/803/800，过期自动换码）。
2. 网易云音乐 App 扫码确认 → cookie 写入 `data/music-listen.cookie`，浏览器拿到 `mlid` 会话 cookie。
3. `/app` 一个页面两张功能卡：
   - **免费听时长**：大号剩余时长 + 「看广告领时长」（一次：拉广告 → 停留 → 领取）和「自动连领」（连领到上限或点「停止」，最多 20 次）。
   - **拼图得全天**：已点亮块数 + 「开始拼图」→ 自动循环到 `button` 变 `GAIN` 并领取；今日 2 轮领完按钮禁用。
   页面下方是「记录」（最近 200 条，来自 `data/records.jsonl`，可清空）。
4. 重启/重建容器不用再扫码——cookie 在挂载卷里（`data/music-listen.cookie`）。

容器里：`docker compose ps` / `docker compose logs -f`；退出登录点页面「退出登录」或 `POST /api/logout`（会删 cookie 文件）。

### 命令行

```powershell
cd netease-music-free-listen
node music_listen.js status          # 两个活动的状态
node music_listen.js login           # 终端出二维码：data/login-qr.png + 链接
node music_listen.js free            # 免费听时长：广告 → 停留 → 领取（--times N --target MIN --stay SEC）
node music_listen.js puzzle          # 拼图全天：解锁到集齐 → 领取（--rounds N --stay SEC）
node music_listen.js ad [free|puzzle] # 调试：拉一条广告打印解析出的参数
node music_listen.js records         # 已保存的领取记录
```

cookie 来源优先级：`--cookie` 参数 > 环境变量 `NETEASE_COOKIE` > 文件 `data/music-listen.cookie`。

## 文件

| 文件 | 作用 |
|------|------|
| `music_listen_core.js` | 两个活动的全部逻辑（抓包调用、状态合成、每日计数），CLI 与 Web 共用 |
| `music_listen.js` | 命令行：`login / status / ad / free / puzzle / records` |
| `web_server.js` | Web 服务（容器里跑 8787）：`/login` 扫码，`/app` 操作页，`/api/*` 接口 |
| `web_ui.js` | 两个页面的 HTML 与样式（iOS 风格：分组列表、大标题、胶囊按钮、浅/深色跟随系统） |
| `music_listen_exe.js` | exe 后端入口：不带参数起 Web，带子命令走 CLI |
| `pkg.config.json` | pkg 打包配置（目标、assets、GZip 压缩） |
| `build.ps1` | 一条命令重打包：pkg 出后端 → csc 编外壳 |
| `client/` | 桌面外壳源码与 WebView2 SDK（见「exe」一节） |
| `record_store.js` | 记录持久化：append-only JSONL，512KB 上界，坏行跳过 |
| `data/` | 运行期生成（已 gitignore）：登录 cookie、二维码、xeapi 令牌（`data/tmp`）、`daily.json`、`records.jsonl`；挂卷 |
| `netease-api/` | 上游 NeteaseCloudMusicApiEnhanced 精简拷贝（xeapi 加密、请求封装、登录 module） |
| `LICENSE` | MIT（含上游 netease-api 的 MIT 声明，见 `netease-api/LICENSE`） |

## Web 接口（浏览器 → 本机服务）

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/` `/login` `/app` | 首页重定向；二维码登录页；操作页 |
| POST | `/api/qr/new` | 生成二维码 `{key, qrimg, qrurl}` |
| GET | `/api/qr/poll?key=` | 轮询扫码状态 `{ok, code}`，803 时写 cookie 并建会话 |
| GET | `/api/me` | `{loggedIn, userId, profile, state:{free, puzzle}}` |
| POST | `/api/logout` | 清会话 + 删 cookie 文件 |
| GET | `/api/state` | 两个活动状态 |
| POST | `/api/free/ad` → `/api/free/claim` `{id}` | 免费听时长：拉广告（返回 `id, staySec`）→ 停留够后凭 `id` 领取 |
| POST | `/api/puzzle/ad` → `/api/puzzle/unlock` `{id}` | 拼图：拉广告 → 停留够后凭 `id` 解锁一块 |
| POST | `/api/puzzle/claim` | 拼图：领全天畅听 |
| GET | `/api/records?limit=` / POST `/api/records/clear` | 记录 |

广告会话只在服务端内存里存 10 分钟，`claim/unlock` 会校验停留时长不够就拒绝（返回还差几秒），不信任浏览器传来的时间。

## 免责声明

本项目仅供个人学习、技术交流与研究使用，请勿用于任何商业用途或非法用途。

- 项目与网易云音乐官方没有任何关联，也未获得其授权或认可；所有接口、字段与流程来自对客户端网络请求的抓包分析。
- 使用者应自行承担使用本项目带来的一切后果（包括但不限于账号被限制、封禁以及相关服务条款风险）。因使用、修改或分发本项目而产生的任何直接或间接损失，作者不承担责任。
- 若本项目的任何内容侵犯了相关方的合法权益，请联系作者删除。