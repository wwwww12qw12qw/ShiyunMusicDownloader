#!/usr/bin/env node
'use strict'

// 网易云音乐「免费听」两个活动的自动化 —— 命令行版（合并版）。
//   免费听时长：看广告领畅听时长（可反复领，到「今日已达上限」为止）
//   拼图得全天：看广告点亮拼图 → 集齐 → 领全天免费听（每天 2 轮）
// 核心逻辑在 music_listen_core.js，Web 版见 web_server.js。两个功能共用同一份登录 cookie。
//
// 用法:
//   node music_listen.js login                 扫码登录, cookie 写入 data/music-listen.cookie
//   node music_listen.js status                两个活动的状态
//   node music_listen.js ad [free|puzzle]      调试: 拉一条广告并打印解析出的参数
//   node music_listen.js free [--times N] [--target MIN] [--stay SEC]
//                                              免费听时长: 广告 → 停留 → 领取 → 到目标/上限
//   node music_listen.js puzzle [--rounds N] [--stay SEC]
//                                              拼图全天: 解锁到集齐 → 领取 (今日已领则跳过)
//   node music_listen.js records [--limit N]   查看已保存的领取记录
//
// cookie 来源优先级: --cookie 参数 > 环境变量 NETEASE_COOKIE > 文件 data/music-listen.cookie

const fs = require('node:fs')
const {
  QR_FILE,
  COOKIE_FILE,
  PUZZLE_DAILY_LIMIT,
  api,
  sleep,
  ensureConfig,
  cleanCookieString,
  loadCookie,
  saveCookie,
  hasMusicU,
  call,
  loginInfo,
  fetchFreeState,
  fetchPuzzleState,
  fetchAdPlan,
  gainFree,
  runPuzzleRound,
  records,
} = require('./music_listen_core.js')

// 打包成 exe 后 argv[0] 是 exe 本身，提示里跟着换称呼
const SELF = process.pkg ? 'music-listen-cli.exe' : 'node music_listen.js'

// ---------- 公共 ----------

function fmtTime(ms) {
  return ms ? new Date(ms).toLocaleString('zh-CN', { hour12: false }) : '-'
}

async function requireAccount(cookie) {
  const info = await loginInfo(cookie)
  if (!info.ok) return { ok: false, error: `login_status 失败: ${info.error}` }
  if (!info.account || info.account.anonimousUser || !info.profile) {
    return {
      ok: false,
      error: `未登录: 需要本人账号的 MUSIC_U cookie。先运行 \`${SELF} login\` 扫码，或把 cookie 放进 data/music-listen.cookie / NETEASE_COOKIE`,
    }
  }
  return { ok: true, info }
}

async function cmdLogin(timeoutSec) {
  const deadline = Date.now() + timeoutSec * 1000
  let attempt = 0
  while (Date.now() < deadline) {
    attempt += 1
    const keyRes = await call(api.login_qr_key, {})
    if (!keyRes.ok || keyRes.body.code !== 200) {
      console.log(`获取二维码 key 失败: ${keyRes.error || keyRes.body.message}`)
      return 1
    }
    const unikey = keyRes.body.data.unikey
    const qrRes = await call(api.login_qr_create, { key: unikey, qrimg: true })
    if (!qrRes.ok || qrRes.body.code !== 200) {
      console.log(`生成二维码失败: ${qrRes.error || qrRes.body.message}`)
      return 1
    }
    fs.writeFileSync(QR_FILE, Buffer.from(String(qrRes.body.data.qrimg).replace(/^data:image\/png;base64,/, ''), 'base64'))
    console.log(`[${attempt}] 二维码: ${QR_FILE}`)
    console.log(`[${attempt}] 链接: ${qrRes.body.data.qrurl}`)
    console.log(`[${attempt}] 用网易云音乐 App 扫码并在手机上确认登录 …`)

    let lastCode = 0
    let expired = false
    while (Date.now() < deadline) {
      const r = await call(api.login_qr_check, { key: unikey, type: 3 })
      const code = r.ok ? r.body.code : 0
      if (code !== lastCode) {
        lastCode = code
        if (code === 801) console.log('等待扫码')
        if (code === 802) console.log('已扫码，在手机上点确认')
      }
      if (code === 803) {
        const ck = cleanCookieString(r.body.cookie || '')
        if (!hasMusicU(ck)) {
          console.log('扫码成功但回包里没有 MUSIC_U')
          return 1
        }
        saveCookie(ck)
        console.log(`登录成功，cookie 已写入 ${COOKIE_FILE}`)
        return 0
      }
      if (code === 800) {
        expired = true
        console.log('二维码已过期，换一张')
        break
      }
      await sleep(2000)
    }
    if (!expired) break
  }
  console.log('等待超时')
  return 3
}

async function cmdStatus(cookie) {
  const who = await requireAccount(cookie)
  if (!who.ok) {
    console.log(who.error)
    return 2
  }
  console.log(`账号: ${who.info.profile.nickname} (${who.info.account.id})`)

  const free = await fetchFreeState(cookie)
  if (free.ok) {
    const v = free.view
    console.log(
      `[免费听时长] status=${v.status} 剩余=${v.remainingMin} 分钟` +
        (v.endTime ? ` 到 ${fmtTime(v.endTime.getTime())}` : '') +
        ` 今日已达上限=${v.upperLimit}`,
    )
  } else {
    console.log(`[免费听时长] 状态查询失败: ${free.error}`)
  }

  const pz = await fetchPuzzleState(cookie)
  if (pz.ok) {
    console.log(`[拼图全天] 已点亮 ${pz.jigsaw.unlockNum} 块  button=${pz.jigsaw.button}  ${pz.jigsaw.title || ''}`)
    console.log(
      `           今日已领 ${pz.claimsDone}/${PUZZLE_DAILY_LIMIT} 轮 (本地计数 ${pz.localClaims}, 服务端 allDayRightsNum=${pz.lottery.allDayRightsNum})，还可领 ${pz.remainingRounds} 轮`,
    )
    console.log(
      `           全天权益: ${pz.info.rightsCoverToday ? '今日已生效' : '今日未生效'}，到 ${fmtTime(pz.info.rightsEndTime)}`,
    )
  } else {
    console.log(`[拼图全天] 状态查询失败: ${pz.error}`)
  }
  return free.ok || pz.ok ? 0 : 1
}

async function cmdAd(cookie, feature) {
  const r = await fetchAdPlan(cookie, feature)
  if (!r.ok) {
    console.log(`拉广告失败: ${r.error}`)
    return 1
  }
  for (const w of r.warnings) console.log(`[warn] ${w}`)
  const p = r.plan
  console.log(`feature=${feature}`)
  console.log(`reqUid=${p.reqUid}`)
  console.log(
    `creativeType=${p.creativeType} rightsGainMethod=${p.rightsGainMethod} clickStayTime=${p.clickStayTime} (+${p.clickStayTimeExtend}) source=${p.source} extraRightsType=${p.extraRightsType}`,
  )
  console.log(`contextInfo=${JSON.stringify(p.contextInfo).slice(0, 300)}`)
  console.log(`generalRightsInfo=${p.generalRightsInfoRaw.slice(0, 300)}`)
  return 0
}

// ---------- 免费听时长 ----------

async function cmdFree(cookie, opts) {
  const who = await requireAccount(cookie)
  if (!who.ok) {
    console.log(who.error)
    return 2
  }
  console.log(`账号: ${who.info.profile.nickname} (${who.info.account.id})`)
  const uid = who.info.account.id

  const st0 = await fetchFreeState(cookie)
  if (!st0.ok) {
    console.log(`状态查询失败: ${st0.error}`)
    return 1
  }
  console.log(`起始: 剩余 ${st0.view.remainingMin} 分钟, 今日已达上限=${st0.view.upperLimit}`)

  let claimed = 0
  let lastView = st0.view

  while (claimed < opts.times) {
    if (lastView.upperLimit) {
      console.log('今日领取已达上限，停止')
      break
    }
    if (lastView.remainingMin >= opts.target) {
      console.log(`剩余 ${lastView.remainingMin} 分钟已达到目标 ${opts.target} 分钟，停止`)
      break
    }

    const adRes = await fetchAdPlan(cookie, 'free')
    if (!adRes.ok) {
      console.log(`拉广告失败: ${adRes.error}`)
      return claimed > 0 ? 0 : 1
    }
    for (const w of adRes.warnings) console.log(`[warn] ${w}`)
    const plan = adRes.plan
    const exposureTime = Date.now()
    const staySec = opts.stay !== null ? opts.stay : plan.clickStayTime

    console.log(`第 ${claimed + 1} 次: 广告 reqUid=${plan.reqUid} rightsGainMethod=${plan.rightsGainMethod} 停留 ${staySec}s …`)
    await sleep(Math.round(staySec * 1000))

    const g = await gainFree(cookie, plan, uid, exposureTime)
    if (!g.ok) {
      records.append({ src: 'cli', ok: false, text: '领取请求失败：' + g.error })
      console.log(`领取请求失败: ${g.error}`)
      return claimed > 0 ? 0 : 1
    }
    if (!g.gainFlag) {
      const why = g.message || g.showContent || 'code ' + g.code
      records.append({ src: 'cli', ok: false, text: '未领取成功：' + why, code: g.code })
      console.log(`领取未成功: code=${g.code} message=${g.message} upperLimit=${g.upperLimit} ${g.showContent}`)
      break
    }
    claimed += 1
    console.log(`领取成功: +${g.gainRightsDuration} 分钟${g.continueContent ? '（' + g.continueContent + '）' : ''}`)

    const st = await fetchFreeState(cookie)
    if (!st.ok) {
      console.log(`状态查询失败: ${st.error}`)
      break
    }
    lastView = st.view
    records.append({
      src: 'cli',
      ok: true,
      text: '免费听时长：+' + g.gainRightsDuration + ' 分钟，剩余 ' + lastView.remainingMin + ' 分钟',
      minutes: g.gainRightsDuration,
      remain: lastView.remainingMin,
      next: g.continueContent || '',
    })
    console.log(
      `  现在剩余 ${lastView.remainingMin} 分钟, 到 ${lastView.endTime ? fmtTime(lastView.endTime.getTime()) : '-'}, 今日已达上限=${lastView.upperLimit}`,
    )
    if (claimed < opts.times) await sleep(2000)
  }

  console.log(`本轮结束: 领取 ${claimed} 次, 剩余 ${lastView.remainingMin} 分钟`)
  return 0
}

// ---------- 拼图得全天 ----------

async function cmdPuzzle(cookie, opts) {
  const who = await requireAccount(cookie)
  if (!who.ok) {
    console.log(who.error)
    return 2
  }
  console.log(`账号: ${who.info.profile.nickname} (${who.info.account.id})`)

  const st0 = await fetchPuzzleState(cookie)
  if (!st0.ok) {
    console.log(`状态查询失败: ${st0.error}`)
    return 1
  }
  console.log(
    `起始: 拼图已点亮 ${st0.jigsaw.unlockNum} 块 (button=${st0.jigsaw.button})，今日已领 ${st0.claimsDone}/${PUZZLE_DAILY_LIMIT} 轮，全天权益${st0.info.rightsCoverToday ? '已生效' : '未生效'}`,
  )

  if (st0.remainingRounds <= 0) {
    console.log(`今日已领 ${st0.claimsDone}/${PUZZLE_DAILY_LIMIT} 轮，明天再来（0 点后重置）`)
    return 0
  }

  let roundsDone = 0
  let failure = null
  const roundBudget = Math.min(opts.rounds, st0.remainingRounds)

  while (roundsDone < roundBudget) {
    const roundNo = st0.claimsDone + roundsDone + 1
    console.log(`—— 第 ${roundNo} 轮: 点亮拼图 → 领取全天权益 …`)
    const r = await runPuzzleRound(cookie, { stay: opts.stay, onLog: (t) => console.log(t) })
    if (r.warnings) for (const w of r.warnings) console.log(`[warn] ${w}`)
    if (!r.ok) {
      records.append({ src: 'cli', ok: false, text: `拼图全天 第 ${roundNo} 轮: ${r.error}`, code: r.code })
      failure = r.error
      break
    }
    roundsDone += 1
    const st = await fetchPuzzleState(cookie)
    const tail = st.ok ? `全天权益到 ${fmtTime(st.info.rightsEndTime)}` : '（领取后状态查询失败）'
    console.log(
      `  ✓ 领取成功: ${r.claim.title || '全天畅听'}${r.claim.unit ? ' · ' + r.claim.unit : ''} — 本轮看了 ${r.pieces} 条广告，${tail}`,
    )
    records.append({
      src: 'cli',
      ok: true,
      text: `拼图全天：第 ${roundNo} 轮领取成功，看了 ${r.pieces} 条广告，${tail}`,
      round: roundNo,
    })
    if (st.ok && st.remainingRounds <= 0) break
    await sleep(2000)
  }

  if (failure) {
    console.log(`本次结束（失败）: ${failure}`)
    return roundsDone > 0 ? 0 : 1
  }
  console.log(`本次完成 ${roundsDone} 轮`)
  return 0
}

function cmdRecords(limit) {
  const rows = records.recent(limit)
  if (!rows.length) {
    console.log('暂无记录')
    return 0
  }
  for (const r of rows) {
    const mark = r.ok === true ? 'OK ' : r.ok === false ? 'ERR' : '   '
    console.log(`${new Date(r.t).toLocaleString('zh-CN', { hour12: false })}  [${r.src || '-'}] ${mark}  ${r.text}`)
  }
  return 0
}

// ---------- 入口 ----------

function parseArgs(argv) {
  const opts = {
    cmd: argv[0] || 'help',
    times: 8,
    target: 120,
    rounds: PUZZLE_DAILY_LIMIT,
    stay: null,
    cookie: '',
    timeout: 300,
    limit: 50,
    feature: 'free',
  }
  for (let i = 1; i < argv.length; i++) {
    const a = argv[i]
    const next = () => argv[++i]
    if (a === '--times') opts.times = Number(next())
    else if (a === '--target') opts.target = Number(next())
    else if (a === '--rounds') opts.rounds = Number(next())
    else if (a === '--stay') opts.stay = Number(next())
    else if (a === '--cookie') opts.cookie = next()
    else if (a === '--timeout') opts.timeout = Number(next())
    else if (a === '--limit') opts.limit = Number(next())
    else if (a === 'free' || a === 'puzzle') opts.feature = a
    else throw new Error(`未知参数: ${a}`)
  }
  if (!Number.isFinite(opts.times) || opts.times < 1) throw new Error('--times 必须是正整数')
  if (!Number.isFinite(opts.target) || opts.target < 0) throw new Error('--target 必须是非负数')
  if (!Number.isInteger(opts.rounds) || opts.rounds < 1) throw new Error('--rounds 必须是正整数')
  if (opts.stay !== null && (!Number.isFinite(opts.stay) || opts.stay < 0)) throw new Error('--stay 必须是非负数')
  if (!Number.isFinite(opts.timeout) || opts.timeout < 10) throw new Error('--timeout 至少 10 秒')
  if (!Number.isFinite(opts.limit) || opts.limit < 1) throw new Error('--limit 必须是正整数')
  return opts
}

function usage() {
  console.log(
    `用法: ${SELF} <login|status|ad|free|puzzle|records> [--cookie "MUSIC_U=..."] [--times N] [--target MIN] [--rounds N] [--stay SEC] [--limit N]`,
  )
}

async function main() {
  let opts
  try {
    opts = parseArgs(process.argv.slice(2))
  } catch (e) {
    console.log(e.message)
    usage()
    return 2
  }
  if (opts.cmd === 'help' || opts.cmd === '-h' || opts.cmd === '--help') {
    usage()
    return 0
  }
  if (!['login', 'status', 'ad', 'free', 'puzzle', 'records'].includes(opts.cmd)) {
    usage()
    return 2
  }
  if (opts.cmd !== 'records') await ensureConfig()
  const cookie = loadCookie(opts.cookie)
  if (['status', 'ad', 'free', 'puzzle'].includes(opts.cmd) && !cookie) {
    console.log(`没有 cookie: 先运行 \`${SELF} login\` 扫码登录 (或设置 NETEASE_COOKIE)`)
    return 2
  }
  switch (opts.cmd) {
    case 'login':
      return cmdLogin(opts.timeout)
    case 'status':
      return cmdStatus(cookie)
    case 'ad':
      return cmdAd(cookie, opts.feature)
    case 'free':
      return cmdFree(cookie, opts)
    case 'puzzle':
      return cmdPuzzle(cookie, opts)
    case 'records':
      return cmdRecords(opts.limit)
    default:
      usage()
      return 2
  }
}

main()
  .then((code) => process.exit(code))
  .catch((e) => {
    console.error(e && e.stack ? e.stack : e)
    process.exit(1)
  })
