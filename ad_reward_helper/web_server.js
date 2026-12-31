#!/usr/bin/env node
'use strict'

// 网易云音乐「免费听」Web 服务（合并版：免费听时长 + 拼图得全天畅听）：
//   node web_server.js            (默认 http://127.0.0.1:8787)
//   PORT=9000 node web_server.js
//
// 流程：未登录 → /login 显示二维码（服务端用 netease-api 的 login_qr_* 接口生成，
// 每 1.5s 轮询）→ 扫码确认后 cookie 写入 data/music-listen.cookie 并建立浏览器会话
// → /app 一个页面两个功能卡片：
//   免费听时长：看广告 → 停留 clickStayTime 秒 → 领取分钟数（可反复领到服务端上限）
//   拼图得全天：看广告 → 停留 → 点亮一块拼图；拼图集齐（button=GAIN）就领全天畅听；
//               每天 2 轮，第二轮 status 停在 TOMORROW 时先试领、被拒就补一条广告再领
//
// 所有网易云请求都在服务端完成（xeapi v3 加密），浏览器只跟本机服务打交道。

const http = require('node:http')
const crypto = require('node:crypto')
const { spawn } = require('node:child_process')
const {
  COOKIE_FILE,
  PUZZLE_DAILY_LIMIT,
  api,
  ensureConfig,
  cleanCookieString,
  loadCookie,
  saveCookie,
  clearCookie,
  hasMusicU,
  call,
  loginInfo,
  fetchFreeState,
  fetchPuzzleState,
  fetchAdPlan,
  fetchJigsaw,
  gainFree,
  unlockPiece,
  claimReward,
  noteClaim,
  records,
} = require('./music_listen_core.js')

function record(ok, text, extra) {
  return records.append({ src: 'web', ok, text, ...(extra || {}) })
}

const HOST = process.env.HOST || '127.0.0.1'

// ---------- 内存状态 ----------

const sessions = new Map() // token → { createdAt }
const qrTickets = new Map() // unikey → { createdAt }
const adSessions = new Map() // id → { kind, plan, uid, exposureTime, staySec, createdAt }

const QR_TTL_MS = 5 * 60 * 1000
const AD_SESSION_TTL_MS = 10 * 60 * 1000
const SESSION_TTL_MS = 24 * 60 * 60 * 1000

function sweep() {
  const now = Date.now()
  for (const [k, v] of qrTickets) if (now - v.createdAt > QR_TTL_MS) qrTickets.delete(k)
  for (const [k, v] of adSessions) if (now - v.createdAt > AD_SESSION_TTL_MS) adSessions.delete(k)
  for (const [k, v] of sessions) if (now - v.createdAt > SESSION_TTL_MS) sessions.delete(k)
}
setInterval(sweep, 60 * 1000).unref()

const COOKIE_NAME = 'mlid'

function parseCookies(req) {
  const out = {}
  const raw = req.headers.cookie || ''
  for (const part of raw.split(';')) {
    const eq = part.indexOf('=')
    if (eq <= 0) continue
    out[part.slice(0, eq).trim()] = decodeURIComponent(part.slice(eq + 1).trim())
  }
  return out
}

function currentSession(req) {
  const token = parseCookies(req)[COOKIE_NAME]
  if (!token) return null
  const s = sessions.get(token)
  return s ? { token, ...s } : null
}

function newSession(res) {
  const token = crypto.randomBytes(24).toString('hex')
  sessions.set(token, { createdAt: Date.now() })
  res.setHeader('Set-Cookie', `${COOKIE_NAME}=${token}; HttpOnly; SameSite=Lax; Path=/; Max-Age=86400`)
  return token
}

function cookie() {
  return loadCookie('')
}

// 会话只在内存里：服务重启后只要 data/music-listen.cookie 还有效，就直接复用这份登录态，
// 不必重新扫码。每次复活都向上游确认一次登录态，cookie 过期时回 false → 页面回到二维码。
async function restoreSession(req, res) {
  const s = currentSession(req)
  if (s) return s
  const ck = cookie()
  if (!hasMusicU(ck)) return null
  const info = await loginInfo(ck)
  const logged = Boolean(info.ok && info.account && !info.account.anonimousUser && info.profile)
  if (!logged) return null
  const token = newSession(res)
  return { token, createdAt: Date.now() }
}

function freeJson(st) {
  if (!st.ok) return { ok: false, error: st.error }
  const v = st.view
  return {
    ok: true,
    status: v.status,
    remainingMin: v.remainingMin,
    endTime: v.endTime ? v.endTime.toISOString() : null,
    upperLimit: v.upperLimit,
  }
}

function puzzleJson(st) {
  if (!st.ok) return { ok: false, error: st.error }
  return {
    ok: true,
    unlockNum: st.jigsaw.unlockNum,
    button: st.jigsaw.button,
    title: st.jigsaw.title,
    claimsDone: st.claimsDone,
    remainingRounds: st.remainingRounds,
    dailyLimit: PUZZLE_DAILY_LIMIT,
    rightsCoverToday: st.info.rightsCoverToday,
    rightsEndTime: st.info.rightsEndTime ? new Date(st.info.rightsEndTime).toISOString() : null,
    allDayRightsNum: st.lottery.allDayRightsNum,
  }
}

async function fullState(ck) {
  const [free, puzzle] = await Promise.all([fetchFreeState(ck), fetchPuzzleState(ck)])
  if (!free.ok && !puzzle.ok) return { ok: false, error: free.error || puzzle.error }
  return { ok: true, free: freeJson(free), puzzle: puzzleJson(puzzle) }
}

async function sessionView(s) {
  if (!s) return { loggedIn: false }
  const ck = cookie()
  const info = await loginInfo(ck)
  if (!info.ok) return { loggedIn: false, error: info.error }
  const logged = Boolean(info.account && !info.account.anonimousUser && info.profile && hasMusicU(ck))
  if (!logged) return { loggedIn: false }
  const st = await fullState(ck)
  return {
    loggedIn: true,
    userId: info.account.id,
    profile: { nickname: info.profile.nickname, avatarUrl: info.profile.avatarUrl || '' },
    state: st,
  }
}

// ---------- HTTP 小工具 ----------

function sendJson(res, status, obj) {
  res.writeHead(status, { 'Content-Type': 'application/json; charset=utf-8', 'Cache-Control': 'no-store' })
  res.end(JSON.stringify(obj))
}

function sendHtml(res, html) {
  res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' })
  res.end(html)
}

function redirect(res, to) {
  res.writeHead(302, { Location: to, 'Cache-Control': 'no-store' })
  res.end()
}

function readJson(req) {
  return new Promise((resolve, reject) => {
    let size = 0
    const chunks = []
    req.on('data', (c) => {
      size += c.length
      if (size > 64 * 1024) {
        reject(new Error('body too large'))
        req.destroy()
        return
      }
      chunks.push(c)
    })
    req.on('end', () => {
      if (chunks.length === 0) return resolve({})
      try {
        const v = JSON.parse(Buffer.concat(chunks).toString('utf8'))
        resolve(v && typeof v === 'object' ? v : {})
      } catch {
        reject(new Error('invalid json'))
      }
    })
    req.on('error', reject)
  })
}

// ---------- 广告会话 ----------

async function startAd(ck, kind, uid) {
  if (kind === 'free') {
    const st = await fetchFreeState(ck)
    if (st.ok && st.view.upperLimit) return { ok: false, error: '今日领取已达上限', upperLimit: true }
  } else {
    const st = await fetchPuzzleState(ck)
    if (st.ok && st.remainingRounds <= 0) {
      return { ok: false, error: `今日已领 ${st.claimsDone}/${PUZZLE_DAILY_LIMIT} 轮，明天再来`, noRounds: true }
    }
  }
  const adRes = await fetchAdPlan(ck, kind)
  if (!adRes.ok) return { ok: false, error: adRes.error }
  const plan = adRes.plan
  const id = crypto.randomBytes(12).toString('hex')
  adSessions.set(id, { kind, plan, uid, exposureTime: Date.now(), staySec: plan.clickStayTime, createdAt: Date.now() })
  return { ok: true, id, staySec: plan.clickStayTime, adTitle: plan.adTitle, warnings: adRes.warnings }
}

// 取出广告会话并检查停留时长；失败返回 { ok:false, ... } 且会话保留（还没到点还能再试）
function takeAdSession(id, kind) {
  const ad = adSessions.get(id)
  if (!ad || ad.kind !== kind) return { ok: false, error: '广告会话不存在或已过期，请重新拉取' }
  const elapsedMs = Date.now() - ad.exposureTime
  if (elapsedMs < ad.staySec * 1000) {
    return { ok: false, error: `还没看完广告，需再等 ${Math.ceil((ad.staySec * 1000 - elapsedMs) / 1000)} 秒` }
  }
  adSessions.delete(id)
  return { ok: true, ad }
}

// ---------- 路由 ----------

async function handle(req, res) {
  const url = new URL(req.url, `http://${req.headers.host || '127.0.0.1'}`)
  const p = url.pathname

  if (req.method === 'GET' && p === '/') {
    return redirect(res, (await restoreSession(req, res)) ? '/app' : '/login')
  }
  if (req.method === 'GET' && p === '/login') {
    if (await restoreSession(req, res)) return redirect(res, '/app')
    return sendHtml(res, loginHtml())
  }
  if (req.method === 'GET' && p === '/app') {
    if (!(await restoreSession(req, res))) return redirect(res, '/login')
    return sendHtml(res, appHtml())
  }

  if (req.method === 'POST' && p === '/api/qr/new') {
    const keyRes = await call(api.login_qr_key, { cookie: '' })
    if (!keyRes.ok || keyRes.body.code !== 200) {
      return sendJson(res, 200, { ok: false, error: keyRes.error || keyRes.body.message || 'login_qr_key 失败' })
    }
    const unikey = keyRes.body.data.unikey
    const qrRes = await call(api.login_qr_create, { cookie: '', key: unikey, qrimg: true })
    if (!qrRes.ok || qrRes.body.code !== 200) {
      return sendJson(res, 200, { ok: false, error: qrRes.error || qrRes.body.message || 'login_qr_create 失败' })
    }
    qrTickets.set(unikey, { createdAt: Date.now() })
    return sendJson(res, 200, { ok: true, key: unikey, qrimg: qrRes.body.data.qrimg, qrurl: qrRes.body.data.qrurl })
  }

  if (req.method === 'GET' && p === '/api/qr/poll') {
    const key = url.searchParams.get('key') || ''
    if (!qrTickets.has(key)) return sendJson(res, 200, { ok: false, code: 800, error: '二维码已失效，请刷新' })
    const r = await call(api.login_qr_check, { cookie: '', key, type: 3 })
    const code = r.ok ? r.body.code : 0
    if (code === 803) {
      const ck = cleanCookieString(r.body.cookie || '')
      if (!hasMusicU(ck)) return sendJson(res, 200, { ok: false, code: 803, error: '扫码成功但回包里没有 MUSIC_U' })
      saveCookie(ck)
      qrTickets.delete(key)
      newSession(res)
      return sendJson(res, 200, { ok: true, code: 803 })
    }
    if (code === 800) qrTickets.delete(key)
    return sendJson(res, 200, { ok: true, code: code || 801 })
  }

  if (req.method === 'GET' && p === '/api/ping') {
    return sendJson(res, 200, { ok: true, app: 'music-listen' })
  }

  if (req.method === 'GET' && p === '/api/me') {
    const s = await restoreSession(req, res)
    return sendJson(res, 200, await sessionView(s))
  }

  if (req.method === 'POST' && p === '/api/logout') {
    const s = currentSession(req)
    if (s) sessions.delete(s.token)
    clearCookie()
    res.setHeader('Set-Cookie', `${COOKIE_NAME}=; HttpOnly; SameSite=Lax; Path=/; Max-Age=0`)
    return sendJson(res, 200, { ok: true })
  }

  // ---- 以下接口都要求已登录 ----
  const s = await restoreSession(req, res)
  if (!s) return sendJson(res, 401, { ok: false, error: '未登录' })

  if (req.method === 'GET' && p === '/api/records') {
    const limit = url.searchParams.get('limit')
    return sendJson(res, 200, { ok: true, records: records.recent(limit || undefined) })
  }

  if (req.method === 'POST' && p === '/api/records/clear') {
    records.clear()
    return sendJson(res, 200, { ok: true })
  }

  if (req.method === 'GET' && p === '/api/state') {
    return sendJson(res, 200, await fullState(cookie()))
  }

  // ---- 免费听时长 ----

  if (req.method === 'POST' && p === '/api/free/ad') {
    const ck = cookie()
    const info = await loginInfo(ck)
    if (!info.ok || !info.account || info.account.anonimousUser || !info.profile) {
      return sendJson(res, 200, { ok: false, error: '登录已失效，请重新扫码登录' })
    }
    const r = await startAd(ck, 'free', info.account.id)
    if (!r.ok) {
      if (r.upperLimit) record(false, '免费听时长：今日领取已达上限')
      else record(false, '免费听时长：拉广告失败 — ' + r.error)
      return sendJson(res, 200, r)
    }
    return sendJson(res, 200, r)
  }

  if (req.method === 'POST' && p === '/api/free/claim') {
    const payload = await readJson(req).catch(() => ({}))
    const t = takeAdSession(payload.id, 'free')
    if (!t.ok) return sendJson(res, 200, t)
    const ad = t.ad
    const g = await gainFree(cookie(), ad.plan, ad.uid, ad.exposureTime)
    if (!g.ok) {
      record(false, '免费听时长：领取请求失败 — ' + g.error)
      return sendJson(res, 200, { ok: false, error: g.error })
    }
    const st = await fetchFreeState(cookie())
    if (!g.gainFlag) {
      record(false, '免费听时长：未领取成功 — ' + (g.message || g.showContent || 'code ' + g.code), { code: g.code })
    } else {
      record(true, '免费听时长：+' + g.gainRightsDuration + ' 分钟' + (st.ok ? '，剩余 ' + st.view.remainingMin + ' 分钟' : ''), {
        minutes: g.gainRightsDuration,
      })
    }
    return sendJson(res, 200, {
      ok: true,
      gainFlag: g.gainFlag,
      gainRightsDuration: g.gainRightsDuration,
      upperLimit: g.upperLimit,
      code: g.code,
      message: g.message || '',
      showContent: g.showContent,
      continueContent: g.continueContent || '',
      state: freeJson(st),
    })
  }

  // ---- 拼图得全天 ----

  if (req.method === 'POST' && p === '/api/puzzle/ad') {
    const ck = cookie()
    const info = await loginInfo(ck)
    if (!info.ok || !info.account || info.account.anonimousUser || !info.profile) {
      return sendJson(res, 200, { ok: false, error: '登录已失效，请重新扫码登录' })
    }
    const r = await startAd(ck, 'puzzle', info.account.id)
    if (!r.ok) {
      record(false, '拼图全天：' + r.error)
      return sendJson(res, 200, r)
    }
    return sendJson(res, 200, r)
  }

  if (req.method === 'POST' && p === '/api/puzzle/unlock') {
    const payload = await readJson(req).catch(() => ({}))
    const t = takeAdSession(payload.id, 'puzzle')
    if (!t.ok) return sendJson(res, 200, t)
    const ad = t.ad
    const g = await unlockPiece(cookie(), ad.plan, ad.exposureTime)
    if (!g.ok) {
      record(false, '拼图全天：解锁请求失败 — ' + g.error)
      return sendJson(res, 200, { ok: false, error: g.error })
    }
    const jig = await fetchJigsaw(cookie())
    if (!g.gainFlag) record(false, '拼图全天：解锁未成功 — ' + (g.message || g.showContent || 'code ' + g.code), { code: g.code })
    return sendJson(res, 200, {
      ok: true,
      gainFlag: g.gainFlag,
      showContent: g.showContent,
      message: g.message || '',
      code: g.code,
      unlockNum: jig.ok ? jig.unlockNum : null,
      button: jig.ok ? jig.button : '',
    })
  }

  if (req.method === 'POST' && p === '/api/puzzle/claim') {
    const c = await claimReward(cookie())
    if (!c.ok) {
      record(false, '拼图全天：领取请求失败 — ' + c.error)
      return sendJson(res, 200, { ok: false, error: c.error })
    }
    if (!c.success) {
      const why = c.message || 'code ' + c.code
      record(false, '拼图全天：领取未成功 — ' + why, { code: c.code })
      return sendJson(res, 200, { ok: false, error: why, notYet: true })
    }
    noteClaim()
    const st = await fetchPuzzleState(cookie())
    record(true, '拼图全天：领取成功 — ' + (c.title || '全天畅听') + (c.unit ? '（' + c.unit + '）' : ''))
    return sendJson(res, 200, {
      ok: true,
      title: c.title,
      unit: c.unit,
      actionTitle: c.actionTitle,
      state: puzzleJson(st),
    })
  }

  return sendJson(res, 404, { ok: false, error: 'not found' })
}

const server = http.createServer((req, res) => {
  handle(req, res).catch((e) => {
    console.error(e && e.stack ? e.stack : e)
    if (!res.headersSent) sendJson(res, 500, { ok: false, error: 'internal error' })
    else res.end()
  })
})

// ---------- 页面（模板在 web_ui.js）----------

const { loginHtml, appHtml } = require('./web_ui.js')

// ---------- 启动 ----------

const APP_MARK = 'music-listen'

// 已有实例在跑时（比如 exe 被双击第二次）直接开浏览器，不再抢端口
function probeExisting(port) {
  return new Promise((resolve) => {
    const req = http.get({ host: HOST, port, path: '/api/ping', timeout: 1200 }, (res) => {
      let body = ''
      res.on('data', (c) => (body += c))
      res.on('end', () => {
        try {
          resolve(JSON.parse(body).app === APP_MARK)
        } catch {
          resolve(false)
        }
      })
    })
    req.on('error', () => resolve(false))
    req.on('timeout', () => {
      req.destroy()
      resolve(false)
    })
  })
}

function openBrowser(url) {
  const cmd =
    process.platform === 'win32'
      ? ['cmd', ['/c', 'start', '', url]]
      : [process.platform === 'darwin' ? 'open' : 'xdg-open', [url]]
  try {
    const child = spawn(cmd[0], cmd[1], { stdio: 'ignore', detached: true, windowsHide: true })
    child.on('error', () => {})
    child.unref()
  } catch {}
}

function listenOn(port) {
  return new Promise((resolve) => {
    const onError = (e) => {
      server.removeListener('listening', onListening)
      resolve(e)
    }
    const onListening = () => {
      server.removeListener('error', onError)
      resolve(null)
    }
    server.once('error', onError)
    server.once('listening', onListening)
    server.listen(port, HOST)
  })
}

async function main() {
  await ensureConfig()
  // 端口：PORT 环境变量指定就只用它；否则从 8787 往后找，最多试到 8797。
  // 打包后的 exe 双击运行时会自动开浏览器；PORT 显式指定（docker / 服务方式）不开。
  const fixed = Number(process.env.PORT) || 0
  const wantOpen = Boolean(process.pkg) && !fixed && !process.env.MUSIC_LISTEN_NO_OPEN
  const candidates = fixed ? [fixed] : Array.from({ length: 11 }, (_, i) => 8787 + i)
  let port = 0
  for (const p of candidates) {
    const err = await listenOn(p)
    if (!err) {
      port = p
      break
    }
    if (err.code === 'EADDRINUSE' && !fixed && (await probeExisting(p))) {
      const url = `http://${HOST}:${p}/`
      console.log(`已有实例在运行: ${url}`)
      if (wantOpen) openBrowser(url)
      return
    }
    if (err.code !== 'EADDRINUSE' && err.code !== 'EACCES') {
      console.error(`监听失败: ${err.message}`)
      process.exit(1)
    }
  }
  if (!port) {
    console.error(`监听失败: ${candidates[0]}–${candidates[candidates.length - 1]} 都被占用`)
    process.exit(1)
  }
  const url = `http://${HOST}:${port}/`
  console.log(`免费听 Web 服务已启动: ${url}`)
  console.log(`cookie 文件: ${COOKIE_FILE}`)
  console.log('关掉这个窗口即停止服务。')
  if (wantOpen) openBrowser(url)
}

main().catch((e) => {
  console.error(e && e.stack ? e.stack : e)
  process.exit(1)
})
