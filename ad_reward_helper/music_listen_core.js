'use strict'

// 网易云音乐「免费听」自动化（合并版）—— 两个活动的核心逻辑，CLI (music_listen.js) 与
// Web 服务 (web_server.js) 共用。两个活动共用同一个登录 cookie (MUSIC_U) 和一份领取记录。
//
// ── 功能 A：免费听时长（看广告领畅听时长，可反复领到服务端上限）───────────────
//   抓包得到的调用链 (App v9.5.61, 全部走 xeapi 加密):
//   1. POST /api/ad/homepage/free/tab/extend/v2  body {entrance:'FREE_LISTEN_RN'}
//        → data.rightsRemainingTime(毫秒) / data.rightsEndTime / data.rightsUpperLimit
//   2. POST /api/ad/get  body {type_ids:'["400002_0"]'} → 广告对象
//        generalRightsInfo(JSON 串) 里有 rightsGainMethod=4(点击+停留) / clickStayTime(停留秒数) /
//        source=130 / extraRightsType …；extJson.contextInfo.req_id 就是 reqUid
//   3. 停留 clickStayTime 秒
//   4. POST /api/ad/listening/rights/gain  body {reqParam:<21 字段 JSON>}
//        → data.gainFlag=true, data.gainRightsDuration=分钟数；被限时 data.rightsUpperLimit=true
//
// ── 功能 B：拼图得 24 小时免费听（看广告点亮拼图 → 集齐 → 领全天畅听，每天 2 轮）──
//   1. POST /api/ad/right/center/jigsaw/status  body {}
//        → data.unlockNum 已点亮块数；data.button：UNLOCK=还能点亮 / GAIN=集齐可领 / TOMORROW=今天已领
//        块数由服务端决定（实测 4 块，也有 5 块的版本），接口不下发总数，程序只认 button
//   2. POST /api/ad/get  同上，但多带 adextjson:{preExtraInfo, source:123}
//   3. 停留 clickStayTime 秒
//   4. POST /api/ad/listening/rights/gain  body {reqParam} → gainFlag=true → unlockNum+1
//   5. 拼图集齐 (button === 'GAIN'): POST /api/ad/right/direct/gain/form
//        body {source:123, rightType:1, reqUid:<uuid>} → data.actionTitle 存在即成功
//        全天权益 rightsEndTime 往后多覆盖一个自然日；同一天第 2 轮照常能领 (每天 2 轮)。
//        status 只有 TOMORROW 一个「已领」态，分不出 1 轮还是 2 轮，所以今天领了几轮靠
//        本地 data/daily.json 计数 + button 推出来的下线，取大者。

const fs = require('node:fs')
const os = require('node:os')
const path = require('node:path')
const crypto = require('node:crypto')

const ROOT = __dirname
// 登录 cookie、二维码、xeapi 令牌、拼图每日计数、记录全放 DATA_DIR。
// 打包成 exe 后 __dirname 是只读的 pkg 快照（C:\snapshot\...），只能读不能写，
// 所以默认数据目录挪到 exe 同级的 data\；那儿写不进去（exe 放在 Program Files 之类）就退到
// %LOCALAPPDATA%\music-listen\data。容器里由 MUSIC_LISTEN_DATA_DIR 指到挂载卷。
const PACKAGED = Boolean(process.pkg)

function resolveDataDir() {
  const explicit = process.env.MUSIC_LISTEN_DATA_DIR
  const candidates = explicit
    ? [explicit]
    : PACKAGED
      ? [
          path.join(path.dirname(process.execPath), 'data'),
          path.join(process.env.LOCALAPPDATA || os.homedir(), 'music-listen', 'data'),
        ]
      : [path.join(ROOT, 'data')]
  for (const dir of candidates) {
    try {
      fs.mkdirSync(path.join(dir, 'tmp'), { recursive: true })
      return dir
    } catch {}
  }
  throw new Error('无法创建数据目录: ' + candidates.join(' | '))
}

const DATA_DIR = resolveDataDir()
const TMP_DIR = path.join(DATA_DIR, 'tmp')
// netease-api/util/request.js 在 require 时用 os.tmpdir() 读 anonymous_token / xeapi_public_key。
// 先把 tmpdir 指到 DATA_DIR/tmp，xeapi 令牌就落在自己的数据目录里，跟别的工具互不干扰。
for (const k of ['TMPDIR', 'TEMP', 'TMP']) process.env[k] = TMP_DIR
// request.js 在 require 时同步读 anonymous_token，全新的数据目录先占位空文件，ensureConfig() 再刷新
const TOKEN_FILE = path.join(TMP_DIR, 'anonymous_token')
if (!fs.existsSync(TOKEN_FILE)) fs.writeFileSync(TOKEN_FILE, '', 'utf8')

const COOKIE_FILE = path.join(DATA_DIR, 'music-listen.cookie')
const QR_FILE = path.join(DATA_DIR, 'login-qr.png')
const DAILY_FILE = path.join(DATA_DIR, 'daily.json')

const { createRecordStore } = require('./record_store.js')
const records = createRecordStore(path.join(DATA_DIR, 'records.jsonl'))

// 底层 request + option 发 xeapi 请求 (拼图的几个接口 netease-api 里没有 module)；
// 扫码登录、login_status、免费听时长那条路走现成 module。
// 这里全部用字面量相对路径：pkg 打包器靠静态分析收集依赖，path.join(ROOT, ...) 那种拼出来的
// 路径它认不出，打到 exe 里就会 require 失败。
const request = require('./netease-api/util/request.js')
const createOption = require('./netease-api/util/option.js')
const { cookieToJson, generateRandomChineseIP } = require('./netease-api/util/index.js')
const { loadNeapiKey } = require('./netease-api/util/neapiKey.js')
const { getXeapiPublicKey } = require('./netease-api/util/xeapiKey.js')
const registerNeapikey = require('./netease-api/module/register_neapikey.js')

// netease-api 的 module 签名是 (query, request) => Promise，上游 main.js 给每个 module 包了一层
// cookie 解析；这里只装用到的 7 个，自己包（netease-api/ 已裁掉 main.js 和无关 module）。
function moduleApi(fileModule) {
  return (data = {}) => {
    const cookie = typeof data.cookie === 'string' ? cookieToJson(data.cookie) : data.cookie
    return fileModule({ ...data, cookie }, request)
  }
}

const api = {
  login_qr_key: moduleApi(require('./netease-api/module/login_qr_key.js')),
  login_qr_create: moduleApi(require('./netease-api/module/login_qr_create.js')),
  login_qr_check: moduleApi(require('./netease-api/module/login_qr_check.js')),
  login_status: moduleApi(require('./netease-api/module/login_status.js')),
  ad_listening_rights: moduleApi(require('./netease-api/module/ad_listening_rights.js')),
  ad_listening_rights_gain: moduleApi(require('./netease-api/module/ad_listening_rights_gain.js')),
  register_anonimous: moduleApi(require('./netease-api/module/register_anonimous.js')),
}

const AD_TYPE_IDS = '["400002_0"]'
const AD_POSITION = '400002' // actionUrl 里写明的广告位: adPosition=400002
const DEFAULT_RIGHTS_GAIN_METHOD = 4 // 点击 + 停留
const DEFAULT_FREE_STAY = 6 // 秒，免费听时长的广告没下发 clickStayTime 时兜底
const DEFAULT_PUZZLE_STAY = 10 // 秒，拼图活动广告兜底
const FREE_SOURCE = 130
const PUZZLE_SOURCE = 123
// 一局最多看几条广告。块数不写死 (服务端不下发总数，只有 button=GAIN 表示集齐)，
// 这个上限只防死循环：1 条广告点亮 1 块，正常远用不到。
const MAX_UNLOCK_ATTEMPTS = 12
// 拼图每天 2 轮：每轮走完 ad → gain×(块数) → form，全天权益 rightsEndTime 往后多覆盖一天。
const PUZZLE_DAILY_LIMIT = 2

// 两个活动的广告请求参数不一样 (抓包得到)：免费听时长只要 type_ids；
// 拼图要带 adextjson，里面 preRights.rightType=1 指「全天畅听」权益位。
const AD_FEATURES = {
  free: { source: FREE_SOURCE, stay: DEFAULT_FREE_STAY, adextJson: false },
  puzzle: { source: PUZZLE_SOURCE, stay: DEFAULT_PUZZLE_STAY, adextJson: true },
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms))

// ---------- 运行配置 (xeapi 令牌) ----------

// 全新机器上 xeapi_public_key / anonymous_token 不在，refreshConfig() 补齐。
//   pass 1  register_anonimous 因缺公钥报错 → 只写出 xeapi_public_key
//   pass 2+ 公钥有了，上游 register_anonimous 偶尔回 code=400 (不写 token)，重试才有 cookie
const CONFIG_FILES = ['xeapi_public_key', 'anonymous_token']

function missingConfigFiles() {
  return CONFIG_FILES.filter((f) => {
    const p = path.join(os.tmpdir(), f)
    return !fs.existsSync(p) || !fs.readFileSync(p, 'utf8').trim()
  })
}

async function ensureConfig() {
  fs.mkdirSync(os.tmpdir(), { recursive: true })
  let need = missingConfigFiles()
  if (need.length === 0) return
  console.log(`补齐运行配置 (${need.join(', ')}) …`)
  for (let pass = 0; pass < 6 && need.length > 0; pass++) {
    await refreshConfig()
    need = missingConfigFiles()
  }
  if (need.length) console.log(`[warn] 仍缺少: ${need.join(', ')}（xeapi 请求可能失败）`)
}

// 上游 generateConfig.js 的原逻辑：游客 token → xeapi 公钥 → neapi 配置。
// 那个文件依赖服务入口，已被裁掉，所以在这里就地重写一遍。
// 三步各自 try/catch：前一步失败不影响后一步，ensureConfig 会多跑几轮补齐。
async function refreshConfig() {
  global.cnIp = generateRandomChineseIP()
  try {
    const res = await api.register_anonimous({})
    const cookie = res && res.body && res.body.cookie
    if (cookie) {
      const token = cookieToJson(cookie).MUSIC_A
      if (token) fs.writeFileSync(path.resolve(os.tmpdir(), 'anonymous_token'), token, 'utf-8')
    }
  } catch (e) {
    console.log('[config] 游客 token 失败:', e && e.message ? e.message : e)
  }
  try {
    let current = {}
    try {
      current = JSON.parse(fs.readFileSync(path.resolve(os.tmpdir(), 'xeapi_public_key'), 'utf-8'))
    } catch {}
    const publicKey = await getXeapiPublicKey(current, global.deviceId)
    fs.writeFileSync(path.resolve(os.tmpdir(), 'xeapi_public_key'), JSON.stringify(publicKey), 'utf-8')
  } catch (e) {
    console.log('[config] xeapi 公钥失败:', e && e.message ? e.message : e)
  }
  try {
    const cur = loadNeapiKey()
    await registerNeapikey({ version: cur ? cur.version : 0, behavior: cur ? 'update' : 'open' }, null)
  } catch (e) {
    console.log('[config] neapi 配置失败:', e && e.stack ? e.stack : e)
  }
}

// ---------- cookie ----------

// 登录接口回传的是原始 Set-Cookie 拼串 (带 Path/Expires/Domain 属性)，只保留 name=value
const COOKIE_ATTRS = new Set(['path', 'domain', 'expires', 'max-age', 'httponly', 'secure', 'samesite', 'priority'])

function cleanCookieString(raw) {
  const pairs = []
  for (const part of raw.split(';')) {
    const eq = part.indexOf('=')
    if (eq <= 0) continue
    const name = part.slice(0, eq).trim()
    if (COOKIE_ATTRS.has(name.toLowerCase())) continue
    pairs.push(`${name}=${part.slice(eq + 1).trim()}`)
  }
  return pairs.join('; ')
}

function loadCookie(cliCookie) {
  const raw = cliCookie || process.env.NETEASE_COOKIE || (fs.existsSync(COOKIE_FILE) ? fs.readFileSync(COOKIE_FILE, 'utf8').trim() : '')
  return raw ? cleanCookieString(raw) : ''
}

function saveCookie(cookie) {
  fs.writeFileSync(COOKIE_FILE, cookie, 'utf8')
}

function clearCookie() {
  if (fs.existsSync(COOKIE_FILE)) fs.unlinkSync(COOKIE_FILE)
}

function hasMusicU(cookie) {
  return /(?:^|;\s*)MUSIC_U=[^;]/.test(cookie)
}

// ---------- 调用封装 (错误都是值) ----------

// xeapi 请求: 成功 {ok:true, body}; 失败 {ok:false, error, code, body}
async function xe(uri, body, cookie) {
  try {
    const res = await request(uri, body || {}, createOption({ cookie }, 'xeapi', 'v3'))
    return { ok: true, body: res.body }
  } catch (e) {
    const b = e && e.body ? e.body : null
    return {
      ok: false,
      error: (b && (b.message || b.msg)) || (e && e.message) || 'request failed',
      code: b && b.code,
      body: b,
    }
  }
}

// netease-api 模块调用 (login_* / login_status / 免费听时长)
async function call(fn, payload) {
  try {
    const res = await fn(payload)
    return { ok: true, body: res.body }
  } catch (e) {
    const b = e && e.body ? e.body : null
    return { ok: false, error: (b && (b.message || b.msg)) || (e && e.message) || 'request failed', body: b }
  }
}

async function loginInfo(cookie) {
  const r = await call(api.login_status, { cookie })
  if (!r.ok) return { ok: false, error: r.error }
  const d = (r.body && r.body.data) || r.body || {}
  return { ok: true, account: d.account || null, profile: d.profile || null }
}

function parseJsonField(value) {
  if (value == null) return {}
  if (typeof value === 'object') return value
  if (typeof value !== 'string') return {}
  try {
    const v = JSON.parse(value)
    return v && typeof v === 'object' ? v : {}
  } catch {
    return {}
  }
}

// ---------- 广告 (两个活动共用解析) ----------

// 从广告对象里取领取需要的全部参数。缺 reqUid 直接失败 (服务端必拒)。
function planFromAd(ad, cfg) {
  const ext = parseJsonField(ad.extJson)
  const gri = parseJsonField(ad.generalRightsInfo)
  const contextInfo = ext.contextInfo || ad.adLogId?.contextInfo || null
  const reqUid = contextInfo?.req_id || ad.reqId || ad.adLogId?.requestId || ad.requestId || ''
  if (!reqUid) return { ok: false, error: '广告对象里没有 req_id: keys=' + Object.keys(ad).join(',') }

  const warnings = []
  const creativeType = Number(ad.creativeType ?? gri.creativeType ?? 36)

  let rightsGainMethod = Number(gri.rightsGainMethod)
  if (!Number.isFinite(rightsGainMethod) || rightsGainMethod <= 0) {
    rightsGainMethod = DEFAULT_RIGHTS_GAIN_METHOD
    warnings.push(`广告未下发 rightsGainMethod, 用默认 ${DEFAULT_RIGHTS_GAIN_METHOD}`)
  }

  let clickStayTime = Number(gri.clickStayTime)
  if (!Number.isFinite(clickStayTime) || clickStayTime <= 0) {
    clickStayTime = cfg.stay
    warnings.push(`广告未下发 clickStayTime, 用默认 ${cfg.stay}s`)
  }

  const intOpt = (v) => (v === undefined || v === null || v === '' ? undefined : Number(v))
  return {
    ok: true,
    warnings,
    plan: {
      reqUid,
      contextInfo,
      creativeType,
      rightsGainMethod,
      clickStayTime,
      clickStayTimeExtend: Number(gri.clickStayTimeExtend) || 0,
      source: Number(gri.source ?? cfg.source),
      extraRightsType: Number(gri.extraRightsType) || 0,
      rightsExtJson: typeof gri.rightsExtJson === 'string' ? gri.rightsExtJson : '',
      // 免费听时长那条路走 ad_listening_rights_gain 模块，它要这些权益扩展字段
      extras: {
        extraRightsType: intOpt(gri.extraRightsType),
        extraRightsGainMethod: intOpt(gri.extraRightsGainMethod),
        extraRightsGainDuration: intOpt(gri.extraRightsGainDuration),
        nextRightsGainDuration: intOpt(gri.nextRightsGainDuration),
        rightsGainType: intOpt(gri.rightsGainType),
        rightsGainDuration: intOpt(gri.rightsGainDuration),
        rightsExtJson: gri.rightsExtJson === undefined ? undefined : typeof gri.rightsExtJson === 'string' ? gri.rightsExtJson : JSON.stringify(gri.rightsExtJson),
      },
      generalRightsInfoRaw: typeof ad.generalRightsInfo === 'string' ? ad.generalRightsInfo : JSON.stringify(ad.generalRightsInfo || {}),
      adTitle: ad.adTitle || ad.title || ad.creativeName || ad.subText || '',
    },
  }
}

// feature: 'free' | 'puzzle' —— 决定广告请求要不要带 adextjson、source 用哪个
async function fetchAdPlan(cookie, feature) {
  const cfg = AD_FEATURES[feature]
  if (!cfg) return { ok: false, error: '未知的广告场景: ' + feature }
  const body = { type_ids: AD_TYPE_IDS }
  if (cfg.adextJson) {
    body.adextjson = {
      preExtraInfo: JSON.stringify({ preRights: { rightType: '1', resource: { worth: null } } }),
      source: cfg.source,
    }
  }
  const r = await xe('/api/ad/get', body, cookie)
  if (!r.ok) return { ok: false, error: r.error }
  if (r.body.code !== 200) return { ok: false, error: `ad_get code=${r.body.code} ${r.body.message || ''}` }
  const ads = r.body.ads && typeof r.body.ads === 'object' ? r.body.ads : {}
  const ad = Object.values(ads)[0]
  if (!ad) return { ok: false, error: `广告位 ${AD_POSITION} 没下发广告: ${r.body.message || '(空)'}` }
  return planFromAd(ad, cfg)
}

// ================= 功能 A：免费听时长 =================

function freeView(data) {
  const ms = Number(data.rightsRemainingTime) || 0
  return {
    status: data.status || '',
    remainingMin: Math.round((ms / 60000) * 10) / 10,
    endTime: data.rightsEndTime ? new Date(Number(data.rightsEndTime)) : null,
    upperLimit: Boolean(data.rightsUpperLimit),
  }
}

async function fetchFreeState(cookie) {
  const r = await call(api.ad_listening_rights, { cookie })
  if (!r.ok) return { ok: false, error: r.error }
  if (r.body.code !== 200) return { ok: false, error: `ad_listening_rights code=${r.body.code} ${r.body.message || ''}` }
  return { ok: true, view: freeView(r.body.data || {}) }
}

// 领取一次免费听时长：广告停留够了以后调。成功 gainFlag=true，gainRightsDuration=分钟数。
async function gainFree(cookie, plan, uid, exposureTime) {
  const payload = {
    cookie,
    reqUid: plan.reqUid,
    contextInfo: JSON.stringify(plan.contextInfo || {}),
    creativeType: plan.creativeType,
    generalRightsInfo: plan.generalRightsInfoRaw,
    rightsGainMethod: plan.rightsGainMethod,
    source: plan.source,
    exposureTime,
    clickTime: Date.now(),
  }
  for (const [k, v] of Object.entries(plan.extras || {})) {
    if (v !== undefined) payload[k] = v
  }
  if (uid) payload.uid = uid

  const r = await call(api.ad_listening_rights_gain, payload)
  if (!r.ok) return { ok: false, error: r.error }
  // 模块把接口原始返回放在 body.data 里: { code, message, data }
  const outer = r.body.data || {}
  const inner = outer.data || {}
  return {
    ok: true,
    code: outer.code,
    message: outer.message,
    gainFlag: Boolean(inner.gainFlag),
    gainRightsDuration: inner.gainRightsDuration,
    upperLimit: Boolean(inner.rightsUpperLimit),
    showContent: inner.showContent || '',
    continueContent: inner.continueContent || '',
  }
}

// ================= 功能 B：拼图得全天免费听 =================

// jigsaw/status → {unlockNum, button, title, unlockUrl}
async function fetchJigsaw(cookie) {
  const r = await xe('/api/ad/right/center/jigsaw/status', {}, cookie)
  if (!r.ok) return { ok: false, error: r.error }
  const d = r.body.data || {}
  return {
    ok: true,
    unlockNum: Number(d.unlockNum) || 0,
    button: String(d.button || ''),
    title: d.title || '',
    unlockUrl: d.unlockUrl || '',
  }
}

// listening/rights/info → 全天权益到期时间 rightsEndTime / rightsCoverToday
async function fetchRightsInfo(cookie) {
  const r = await xe('/api/ad/listening/rights/info', {}, cookie)
  if (!r.ok) return { ok: false, error: r.error }
  const d = r.body.data || {}
  return {
    ok: true,
    rightsNum: Number(d.rightsNum) || 0,
    rightsEndTime: Number(d.rightsEndTime) || 0,
    rightsCoverToday: Boolean(d.rightsCoverToday),
    qualified: Boolean(d.qualified),
    rightsUpperLimit: Boolean(d.rightsUpperLimit),
  }
}

// lottery/status 里的 allDayRightsNum: 今天已经发过的全天权益次数 (只做展示，不当闸门)
async function fetchLottery(cookie) {
  const r = await xe('/api/ad/right/center/lottery/status', {}, cookie)
  if (!r.ok) return { ok: false, error: r.error }
  const d = r.body.data || {}
  return {
    ok: true,
    allDayRightsNum: Number(d.allDayRightsNum) || 0,
    rightsNum: Number(d.rightsNum) || 0,
    rewardNum: Number(d.rewardNum) || 0,
    button: String(d.button || ''),
  }
}

// ---------- 每日计数 (本地) ----------

function todayStr(d = new Date()) {
  const y = d.getFullYear()
  const m = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${y}-${m}-${day}`
}

function readDaily() {
  try {
    if (!fs.existsSync(DAILY_FILE)) return null
    const v = JSON.parse(fs.readFileSync(DAILY_FILE, 'utf8'))
    if (!v || v.date !== todayStr()) return null
    return { date: v.date, claims: Number(v.claims) || 0 }
  } catch {
    return null
  }
}

function todayClaims() {
  const d = readDaily()
  return d ? d.claims : 0
}

function noteClaim() {
  const cur = readDaily() || { date: todayStr(), claims: 0 }
  cur.claims += 1
  fs.writeFileSync(DAILY_FILE, JSON.stringify(cur), 'utf8')
  return cur.claims
}

// 三个状态接口合成一个视图。
// 今日完成轮次的判据:
//   - 本地计数 daily.json (最可靠，自己发起的)
//   - jigsaw.button === 'TOMORROW' 说明今天已经领过至少 1 轮 (比如在 App 里手动领过)
//   button 只有 TOMORROW 一个「已领」态，分不出 1 轮还是 2 轮，所以它最多只贡献 1。
async function fetchPuzzleState(cookie) {
  const [jig, lottery, info] = await Promise.all([fetchJigsaw(cookie), fetchLottery(cookie), fetchRightsInfo(cookie)])
  if (!jig.ok) return { ok: false, error: 'jigsaw/status: ' + jig.error }
  if (!lottery.ok) return { ok: false, error: 'lottery/status: ' + lottery.error }
  if (!info.ok) return { ok: false, error: 'rights/info: ' + info.error }
  const local = todayClaims()
  const serverSaysClaimed = jig.button === 'TOMORROW' ? 1 : 0
  const claimsDone = Math.min(PUZZLE_DAILY_LIMIT, Math.max(local, serverSaysClaimed))
  return {
    ok: true,
    jigsaw: jig,
    lottery,
    info,
    localClaims: local,
    claimsDone,
    remainingRounds: Math.max(0, PUZZLE_DAILY_LIMIT - claimsDone),
  }
}

// 提交一次解锁: reqParam 就是抓包里那串。exposureTime = 拉广告的时刻，clickTime = 提交时刻。
async function unlockPiece(cookie, plan, exposureTime) {
  const reqParam = {
    reqUid: plan.reqUid,
    exposureTime,
    clickTime: Date.now(),
    playContinuously: false,
    source: PUZZLE_SOURCE,
    creativeType: plan.creativeType,
    rightsGainMethod: plan.rightsGainMethod,
    generalRightsInfo: plan.generalRightsInfoRaw,
    contextInfo: JSON.stringify(plan.contextInfo || {}),
  }
  if (plan.extraRightsType > 0) reqParam.extraRightsType = plan.extraRightsType
  if (plan.rightsExtJson) reqParam.rightsExtJson = plan.rightsExtJson

  const r = await xe('/api/ad/listening/rights/gain', { reqParam: JSON.stringify(reqParam) }, cookie)
  if (!r.ok) return { ok: false, error: r.error, code: r.code }
  const d = r.body.data || {}
  return {
    ok: true,
    code: r.body.code,
    message: r.body.message || '',
    gainFlag: Boolean(d.gainFlag),
    showContent: d.showContent || '',
    needLink: Boolean(d.needLink),
  }
}

// 拼图集齐后领取 (button === 'GAIN'): 成功判据 data.actionTitle 存在 (组件里的判断也是这个)
async function claimReward(cookie) {
  const r = await xe('/api/ad/right/direct/gain/form', { source: PUZZLE_SOURCE, rightType: 1, reqUid: crypto.randomUUID() }, cookie)
  if (!r.ok) return { ok: false, error: r.error, code: r.code }
  const d = r.body.data || {}
  return {
    ok: true,
    success: r.body.success === true || Boolean(d.actionTitle),
    title: d.rightsEndDialogTitle || '',
    actionTitle: d.actionTitle || '',
    unit: d.rightsDurationUnit || '',
    message: r.body.message || '',
  }
}

// ---------- 一轮：点亮到集齐 → 领取 ----------

// 一轮的完整流程，CLI 直接用，Web 端在浏览器里按同样的顺序调单个接口。
//   点亮阶段: 只看 button。UNLOCK = 还没集齐 → 拉广告 → 停留 → rights/gain → 重读 status;
//     块数不听客户端的，直到 button 变成 GAIN (集齐) 为止，上限 MAX_UNLOCK_ATTEMPTS 防死循环。
//   领取阶段: button === 'GAIN' → gain/form → data.actionTitle。
//   第二轮: 第一轮领完后 status 是 TOMORROW / unlockNum 仍是满的 (服务端不重置拼图)。
//     先直接试 gain/form; 被拒就补一条广告 (ad → 停留 → gain) 再领 —— 实测过的路径。
// opts: { stay: number|null 强制停留秒数, onLog(text), shouldStop() }
async function runPuzzleRound(cookie, opts = {}) {
  const { stay = null, onLog = () => {}, shouldStop = () => false } = opts
  const warnings = []

  let jig = await fetchJigsaw(cookie)
  if (!jig.ok) return { ok: false, error: 'jigsaw/status: ' + jig.error }
  const startUnlock = jig.unlockNum

  const watchAd = async (tag) => {
    const adRes = await fetchAdPlan(cookie, 'puzzle')
    if (!adRes.ok) return { ok: false, error: '拉广告失败: ' + adRes.error }
    for (const w of adRes.warnings) warnings.push(w)
    const plan = adRes.plan
    const staySec = stay !== null ? stay : plan.clickStayTime
    const exposureTime = Date.now()
    onLog(`${tag} 广告 reqUid=${plan.reqUid} creativeType=${plan.creativeType} 停留 ${staySec}s …`)
    await sleep(Math.round(staySec * 1000))
    const g = await unlockPiece(cookie, plan, exposureTime)
    if (!g.ok) return { ok: false, error: '解锁请求失败: ' + g.error, code: g.code }
    if (!g.gainFlag) {
      return { ok: false, error: '解锁未成功: ' + (g.message || g.showContent || 'code ' + g.code), code: g.code }
    }
    return { ok: true, showContent: g.showContent }
  }

  let pieces = 0
  while (jig.button === 'UNLOCK' && pieces < MAX_UNLOCK_ATTEMPTS) {
    if (shouldStop()) return { ok: false, error: '已停止', pieces, startUnlock }
    const w = await watchAd(`  碎片 ${jig.unlockNum + 1}:`)
    if (!w.ok) return { ok: false, error: w.error, code: w.code, pieces, startUnlock }
    pieces += 1
    jig = await fetchJigsaw(cookie)
    if (!jig.ok) return { ok: false, error: 'jigsaw/status: ' + jig.error, pieces, startUnlock }
    onLog(`  ✓ ${w.showContent || '已点亮一块拼图碎片'} (unlockNum=${jig.unlockNum} button=${jig.button})`)
    if (jig.button === 'UNLOCK') await sleep(1500)
  }

  if (jig.button === 'UNLOCK') {
    return {
      ok: false,
      error: `看了 ${pieces} 条广告拼图仍未集齐 (unlockNum=${jig.unlockNum}, button=${jig.button})，已到上限 ${MAX_UNLOCK_ATTEMPTS}`,
      pieces,
      startUnlock,
    }
  }

  let claim = await claimReward(cookie)
  if (!claim.ok) return { ok: false, error: '领取请求失败: ' + claim.error, code: claim.code, pieces, startUnlock }
  if (!claim.success && jig.button === 'TOMORROW') {
    // 第二轮：status 停在 TOMORROW 但还没领够当天的次数 —— 补一条广告再领
    onLog('  领取被拒，补看一条广告再领 …')
    const w = await watchAd('  补看:')
    if (!w.ok) return { ok: false, error: w.error, code: w.code, pieces, startUnlock }
    pieces += 1
    claim = await claimReward(cookie)
    if (!claim.ok) return { ok: false, error: '领取请求失败: ' + claim.error, code: claim.code, pieces, startUnlock }
  }
  if (!claim.success) {
    return { ok: false, error: '领取未成功: ' + (claim.message || 'code ' + claim.code), code: claim.code, pieces, startUnlock }
  }
  noteClaim()
  return {
    ok: true,
    pieces,
    startUnlock,
    warnings,
    claim: { title: claim.title, unit: claim.unit, actionTitle: claim.actionTitle },
  }
}

module.exports = {
  ROOT,
  DATA_DIR,
  TMP_DIR,
  COOKIE_FILE,
  QR_FILE,
  DAILY_FILE,
  records,
  api,
  AD_TYPE_IDS,
  AD_POSITION,
  MAX_UNLOCK_ATTEMPTS,
  PUZZLE_DAILY_LIMIT,
  sleep,
  ensureConfig,
  cleanCookieString,
  loadCookie,
  saveCookie,
  clearCookie,
  hasMusicU,
  call,
  xe,
  loginInfo,
  parseJsonField,
  planFromAd,
  fetchAdPlan,
  freeView,
  fetchFreeState,
  gainFree,
  fetchJigsaw,
  fetchRightsInfo,
  fetchLottery,
  fetchPuzzleState,
  todayStr,
  todayClaims,
  noteClaim,
  unlockPiece,
  claimReward,
  runPuzzleRound,
}
