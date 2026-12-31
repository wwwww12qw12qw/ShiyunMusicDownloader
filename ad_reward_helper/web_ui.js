'use strict'

// Web 页面模板（苹果风格）：/login 扫码页 与 /app 操作页。
// 页面只和本机服务说话（fetch /api/*），所有网易云请求都在服务端完成。
// 样式对齐 iOS：分组列表底色 + 白卡片、大标题、胶囊按钮、发丝分隔线，浅/深色跟随系统。
//
// /app 是固定一屏的布局：外壳窗口大小就是内容大小，整页 overflow:hidden，
// 两张功能卡并排，记录卡吃掉剩下的高度并在自己内部滚动。改样式时别把总高度撑过 100vh。

const PAGE_CSS = `
:root{
  color-scheme:light dark;
  --bg:#f2f2f7; --card:#ffffff; --text:#000000; --secondary:#6e6e73; --tertiary:#8e8e93;
  --separator:rgba(60,60,67,.12); --fill:rgba(118,118,128,.12); --fill-2:rgba(118,118,128,.2);
  --blue:#007aff; --blue-press:#0066d6; --green:#34c759; --red:#ff3b30; --orange:#ff9500;
  --shadow:0 1px 2px rgba(0,0,0,.04),0 8px 24px rgba(0,0,0,.04);
  --radius:20px;
}
@media (prefers-color-scheme: dark){
  :root{ --bg:#000000; --card:#1c1c1e; --text:#ffffff; --secondary:#98989d; --tertiary:#8e8e93;
    --separator:rgba(84,84,88,.65); --fill:rgba(118,118,128,.24); --fill-2:rgba(118,118,128,.36);
    --blue:#0a84ff; --blue-press:#0071e3; --green:#30d158; --red:#ff453a; --orange:#ff9f0a;
    --shadow:none; }
}
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
html,body{margin:0;background:var(--bg);color:var(--text)}
body{font:17px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text","SF Pro Display","PingFang SC","Helvetica Neue","Microsoft YaHei",sans-serif;-webkit-font-smoothing:antialiased;text-rendering:optimizeLegibility}

/* ---------- 应用页骨架：一屏，不滚动 ---------- */
body.app{height:100vh;overflow:hidden}
.shell{height:100%;max-width:1120px;margin:0 auto;padding:16px 24px 18px;display:flex;flex-direction:column;gap:12px}
.topbar{flex:none;display:flex;align-items:center;gap:12px}
.topbar h1{font-size:28px;line-height:1;font-weight:700;letter-spacing:-.02em;margin:0}
.who{display:flex;align-items:center;gap:10px;margin-left:auto}
#avatar{width:36px;height:36px;border-radius:50%;background:var(--fill);object-fit:cover;flex:none}
.who-name{font-size:15px;font-weight:600;letter-spacing:-.01em;line-height:1.2}
.who-sub{font-size:12px;color:var(--secondary);line-height:1.2;margin-top:1px}
.text-btn{background:none;border:none;color:var(--blue);font:inherit;font-size:14px;cursor:pointer;padding:6px 8px;border-radius:10px}
.text-btn:active{background:var(--fill)}

/* 两张功能卡并排 */
.grid{flex:none;display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:stretch}
.card{background:var(--card);border-radius:var(--radius);box-shadow:var(--shadow);padding:16px 18px}
.card-head{display:flex;align-items:center;justify-content:space-between;gap:12px;margin-bottom:4px}
.card-title{font-size:14px;font-weight:600;color:var(--secondary);letter-spacing:.01em}
.pill{font-size:12px;font-weight:600;padding:4px 10px;border-radius:999px;background:var(--fill);color:var(--secondary);white-space:nowrap}
.pill.ok{background:rgba(52,199,89,.15);color:var(--green)}
.pill.warn{background:rgba(255,149,0,.16);color:var(--orange)}
.pill.blue{background:rgba(0,122,255,.13);color:var(--blue)}

.big{font-size:40px;line-height:1.05;font-weight:700;letter-spacing:-.025em;font-variant-numeric:tabular-nums;margin:2px 0 4px}
.sub{color:var(--secondary);font-size:14px;font-variant-numeric:tabular-nums}

.btnrow{display:flex;gap:10px;margin-top:14px}
.btn{font:inherit;font-size:16px;font-weight:600;letter-spacing:-.01em;height:46px;border:none;border-radius:23px;padding:0 18px;cursor:pointer;
  transition:opacity .15s ease,transform .1s ease,background-color .15s ease;white-space:nowrap}
.btn:active:not(:disabled){transform:scale(.985)}
.btn:disabled{opacity:.36;cursor:not-allowed}
.btn.primary{background:var(--blue);color:#fff;flex:1}
.btn.primary:hover:not(:disabled){background:var(--blue-press)}
.btn.ghost{background:var(--fill);color:var(--blue)}
.btn.ghost:hover:not(:disabled){background:var(--fill-2)}

.progress{height:6px;border-radius:3px;background:var(--fill);overflow:hidden;margin-top:12px}
.progress > i{display:block;height:100%;width:0;background:var(--blue);border-radius:3px;transition:width .15s linear}
.hint{color:var(--tertiary);font-size:12.5px;line-height:1.45;margin:10px 2px 0}

/* 拼图槽位：点亮 = 绿色实心对勾 */
.pieces{display:flex;gap:8px;flex-wrap:wrap;margin:6px 0 10px}
.piece{width:40px;height:40px;border-radius:12px;background:var(--fill);display:flex;align-items:center;justify-content:center;color:var(--tertiary);font-weight:700;font-size:18px}
.piece.on{background:var(--green);color:#fff}
.piece.next{background:none;border:1.5px dashed var(--separator);color:var(--tertiary)}

/* 记录：吃掉剩余高度，列表内部滚动 */
.records{flex:1;min-height:0;display:flex;flex-direction:column;padding:4px 18px 6px;overflow:hidden}
.log-head{flex:none;display:flex;align-items:center;justify-content:space-between;padding:10px 0 6px;border-bottom:.5px solid var(--separator)}
.log{flex:1;min-height:0;list-style:none;margin:0;padding:0;overflow-y:auto;scrollbar-width:thin;scrollbar-color:var(--fill-2) transparent}
.log::-webkit-scrollbar{width:8px}
.log::-webkit-scrollbar-thumb{background:var(--fill-2);border-radius:4px}
.log::-webkit-scrollbar-track{background:transparent}
.log li{display:flex;gap:10px;align-items:baseline;font-size:14px;padding:9px 0;border-bottom:.5px solid var(--separator);color:var(--text)}
.log li:last-child{border-bottom:none}
.log li .t{color:var(--tertiary);font-variant-numeric:tabular-nums;font-size:12px;flex:none;width:58px}
.log li.ok::before{content:"";flex:none;width:7px;height:7px;border-radius:50%;background:var(--green);transform:translateY(-1px)}
.log li.bad::before{content:"";flex:none;width:7px;height:7px;border-radius:50%;background:var(--red);transform:translateY(-1px)}
.log-empty{color:var(--tertiary);font-size:14px;padding:14px 0}

/* 登录页 */
.center{min-height:100vh;min-height:100dvh;display:flex;align-items:center;justify-content:center;padding:24px}
.login-card{text-align:center;width:100%;max-width:400px;padding:36px 28px 32px;margin:0}
.login-card h1{font-size:28px;line-height:1.2;letter-spacing:-.02em;font-weight:700;margin:0 0 6px}
.login-card .sub{margin:0 0 24px}
.qr-wrap{position:relative;width:232px;height:232px;margin:0 auto;background:#fff;border-radius:18px;display:flex;align-items:center;justify-content:center;overflow:hidden;
  box-shadow:0 1px 3px rgba(0,0,0,.06)}
.qr-wrap img{display:block;width:232px;height:232px}
.qr-mask{position:absolute;inset:0;display:flex;align-items:center;justify-content:center;background:var(--fill);color:var(--text);font-size:15px;cursor:pointer}
.qr-hint{min-height:22px;margin:16px 0 4px;color:var(--red);font-size:15px}
.qr-foot{color:var(--tertiary);font-size:13px;margin:6px 0 0}

/* 窄窗口（用户把窗口拖小，或小屏）：两卡改单列，整页允许滚动，记录区给固定高 */
@media (max-width: 860px){
  body.app{height:auto;min-height:100vh;overflow:auto}
  .shell{height:auto;min-height:100vh}
  .grid{grid-template-columns:1fr}
  .records{flex:none;height:240px}
}
`

function loginHtml() {
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#f2f2f7" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#000000" media="(prefers-color-scheme: dark)">
<title>登录 · 网易云音乐免费听</title>
<style>${PAGE_CSS}</style>
</head>
<body class="center">
<main class="card login-card">
  <h1>网易云音乐</h1>
  <p class="sub">免费听 · 扫码登录</p>
  <div class="qr-wrap">
    <img id="qr" alt="登录二维码" width="232" height="232">
    <div id="qr-mask" class="qr-mask">生成中…</div>
  </div>
  <p id="hint" class="qr-hint">正在获取二维码…</p>
  <p class="qr-foot">用网易云音乐 App 扫码，二维码约 5 分钟自动换新</p>
</main>
<script>
let unikey = null, pollTimer = null, newTimer = null;
const $ = (id) => document.getElementById(id);
async function newQr() {
  clearTimeout(newTimer); clearTimeout(pollTimer);
  $('qr-mask').style.display = 'flex'; $('qr-mask').textContent = '生成中…';
  try {
    const r = await fetch('/api/qr/new', { method: 'POST' });
    const d = await r.json();
    if (!d.ok) { $('hint').textContent = '生成失败：' + d.error; $('qr-mask').textContent = '点击重试'; $('qr-mask').onclick = newQr; return; }
    unikey = d.key;
    $('qr').src = d.qrimg;
    $('qr-mask').style.display = 'none';
    $('hint').textContent = '等待扫码…';
    pollTimer = setTimeout(poll, 1500);
    newTimer = setTimeout(newQr, 4 * 60 * 1000);
  } catch (e) { $('hint').textContent = '网络错误：' + e.message; $('qr-mask').textContent = '点击重试'; $('qr-mask').onclick = newQr; }
}
async function poll() {
  if (!unikey) return;
  try {
    const r = await fetch('/api/qr/poll?key=' + encodeURIComponent(unikey));
    const d = await r.json();
    if (d.ok && d.code === 803) { $('hint').textContent = '登录成功，正在进入…'; location.href = '/app'; return; }
    if (d.code === 802) { $('hint').textContent = '已扫码，请在手机上点「确认登录」'; }
    else if (d.code === 801) { $('hint').textContent = '等待扫码…'; }
    else if (d.code === 800 || d.ok === false) { $('hint').textContent = '二维码已过期，正在换新…'; newQr(); return; }
    pollTimer = setTimeout(poll, 2000);
  } catch (e) { pollTimer = setTimeout(poll, 3000); }
}
newQr();
</script>
</body>
</html>`
}

function appHtml() {
  return `<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#f2f2f7" media="(prefers-color-scheme: light)">
<meta name="theme-color" content="#000000" media="(prefers-color-scheme: dark)">
<title>网易云音乐免费听</title>
<style>${PAGE_CSS}</style>
</head>
<body class="app">
<main class="shell">
  <header class="topbar">
    <h1>免费听</h1>
    <div class="who">
      <img id="avatar" alt="">
      <div><div id="nick" class="who-name">…</div><div class="who-sub">网易云音乐</div></div>
      <button id="logout" class="text-btn">退出登录</button>
    </div>
  </header>

  <div class="grid">
    <section class="card">
      <div class="card-head">
        <div class="card-title">免费听时长</div>
        <span id="freePill" class="pill">--</span>
      </div>
      <div id="freeRemain" class="big">--</div>
      <div id="freeEnd" class="sub"></div>
      <div class="progress" id="freeProgWrap" hidden><i id="freeProg"></i></div>
      <div class="btnrow">
        <button id="freeStart" class="btn primary">看广告领时长</button>
        <button id="freeAuto" class="btn ghost">自动连领</button>
      </div>
      <p class="hint">拉广告 → 停留 → 领取。每次领到多少分钟由网易云下发，不固定 30 分钟。</p>
    </section>

    <section class="card">
      <div class="card-head">
        <div class="card-title">拼图得全天畅听</div>
        <span id="puzzlePill" class="pill">--</span>
      </div>
      <div id="pieces" class="pieces"></div>
      <div id="puzzleSub" class="sub"></div>
      <div class="progress" id="puzzleProgWrap" hidden><i id="puzzleProg"></i></div>
      <div class="btnrow">
        <button id="puzzleStart" class="btn primary">开始拼图</button>
      </div>
      <p class="hint">看广告点亮拼图，集齐后领全天免费听。每天 2 轮，第二轮自动补一条广告。</p>
    </section>
  </div>

  <section class="card records">
    <div class="log-head">
      <div class="card-title">最近操作</div>
      <button id="logclear" class="text-btn" style="font-size:13px;padding:4px 8px">清空</button>
    </div>
    <ol id="log" class="log"></ol>
  </section>
</main>
<script>
const $ = (id) => document.getElementById(id);
const LOG_MAX = 200;
let state = null, busyFree = false, busyPuzzle = false, autoStop = false, autoRunning = false;

function addLog(text, cls, t) {
  const li = document.createElement('li');
  const span = document.createElement('span');
  span.className = 't';
  span.textContent = new Date(t || Date.now()).toLocaleTimeString('zh-CN', { hour12: false });
  li.appendChild(span);
  li.appendChild(document.createTextNode(text));
  if (cls) li.className = cls;
  $('log').prepend(li);
  while ($('log').children.length > LOG_MAX) $('log').lastChild.remove();
}
function log(msg, cls) { addLog(msg, cls); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function post(path, body) {
  const r = await fetch(path, body === undefined ? { method: 'POST' } : { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  return r.json();
}

async function loadHistory() {
  try {
    const r = await fetch('/api/records?limit=' + LOG_MAX);
    const d = await r.json();
    if (!d.ok || !d.records.length) return;
    for (const rec of d.records) addLog(rec.text, rec.ok === true ? 'ok' : rec.ok === false ? 'bad' : '', rec.t);
  } catch (e) { /* 历史加载失败不影响使用 */ }
}
$('logclear').onclick = async () => {
  if (!confirm('清空已保存的记录？')) return;
  await fetch('/api/records/clear', { method: 'POST' });
  $('log').innerHTML = '';
};

function fmtRemain(min) {
  const total = Math.max(0, Math.round(min));
  const d = Math.floor(total / 1440), h = Math.floor((total % 1440) / 60), m = total % 60;
  if (d > 0) return d + ' 天 ' + h + ' 小时';
  if (h > 0) return h + ' 小时 ' + m + ' 分';
  return m + ' 分钟';
}

function render(free, puzzle) {
  // 免费听时长
  if (free && free.ok) {
    $('freeRemain').textContent = fmtRemain(free.remainingMin);
    $('freeEnd').textContent = free.endTime ? '有效期至 ' + new Date(free.endTime).toLocaleString('zh-CN', { hour12: false }) : '';
    $('freePill').textContent = free.upperLimit ? '今日已达上限' : (free.status === 'UNLOCK' ? '可领取' : free.status || '--');
    $('freePill').className = 'pill ' + (free.upperLimit ? 'warn' : 'ok');
    $('freeStart').disabled = busyFree || free.upperLimit;
    $('freeAuto').disabled = busyFree || free.upperLimit;
  } else if (free) {
    $('freePill').textContent = '查询失败'; $('freePill').className = 'pill warn';
    $('freeStart').disabled = true; $('freeAuto').disabled = true;
  }
  // 拼图
  if (puzzle && puzzle.ok) {
    const wrap = $('pieces'); wrap.innerHTML = '';
    for (let i = 0; i < puzzle.unlockNum; i++) {
      const el = document.createElement('div'); el.className = 'piece on'; el.textContent = '✓'; wrap.appendChild(el);
    }
    if (puzzle.button === 'UNLOCK') {
      const el = document.createElement('div'); el.className = 'piece next'; el.textContent = '+'; wrap.appendChild(el);
    }
    const st = puzzle.button === 'GAIN' ? '拼图已集齐，可以领全天畅听' : puzzle.button === 'TOMORROW' ? (puzzle.title || '明天再来') : (puzzle.title || '看广告点亮拼图');
    $('puzzleSub').textContent = '已点亮 ' + puzzle.unlockNum + ' 块 · 今日已领 ' + puzzle.claimsDone + '/' + puzzle.dailyLimit + ' 轮 · ' + st;
    $('puzzlePill').textContent = puzzle.remainingRounds <= 0 ? '今日已满' : puzzle.button === 'GAIN' ? '可领取' : puzzle.button === 'UNLOCK' ? '进行中' : '可再来一轮';
    $('puzzlePill').className = 'pill ' + (puzzle.remainingRounds <= 0 ? 'warn' : puzzle.button === 'GAIN' ? 'ok' : 'blue');
    $('puzzleStart').disabled = busyPuzzle || puzzle.remainingRounds <= 0;
  } else if (puzzle) {
    $('puzzlePill').textContent = '查询失败'; $('puzzlePill').className = 'pill warn';
    $('puzzleStart').disabled = true;
  }
}

async function refresh() {
  const r = await fetch('/api/me');
  const d = await r.json();
  if (!d.loggedIn) { location.href = '/login'; return null; }
  $('nick').textContent = d.profile.nickname;
  if (d.profile.avatarUrl) $('avatar').src = d.profile.avatarUrl;
  if (d.state && d.state.ok) { state = d.state; render(state.free, state.puzzle); }
  else if (d.state) { log('状态查询失败：' + d.state.error, 'bad'); }
  return d;
}

// 等广告停留：进度条走完自动返回
async function stay(sec, progId, wrapId) {
  const wrap = $(wrapId), bar = $(progId);
  wrap.hidden = false; bar.style.width = '0%';
  const t0 = Date.now();
  while (Date.now() - t0 < sec * 1000) {
    bar.style.width = Math.min(100, ((Date.now() - t0) / (sec * 1000)) * 100) + '%';
    await sleep(150);
  }
  bar.style.width = '100%';
  wrap.hidden = true;
}

// ---------- 免费听时长 ----------
async function freeOnce() {
  const d = await post('/api/free/ad');
  if (!d.ok) { log('免费听时长：' + d.error, 'bad'); if (d.upperLimit) await refresh(); return false; }
  log('免费听时长：拉到广告' + (d.adTitle ? '「' + d.adTitle + '」' : '') + '，观看 ' + d.staySec + ' 秒…');
  await stay(d.staySec, 'freeProg', 'freeProgWrap');
  const c = await post('/api/free/claim', { id: d.id });
  if (!c.ok) { log('免费听时长：领取失败 — ' + c.error, 'bad'); return false; }
  if (!c.gainFlag) { log('免费听时长：未领取成功 — ' + (c.message || c.showContent || 'code ' + c.code), 'bad'); if (c.state) render(c.state, state && state.puzzle); return false; }
  log('免费听时长：+' + c.gainRightsDuration + ' 分钟' + (c.state && c.state.ok ? '，剩余 ' + fmtRemain(c.state.remainingMin) : '') + (c.continueContent ? '（' + c.continueContent + '）' : ''), 'ok');
  if (state) state.free = c.state;
  render(c.state, state && state.puzzle);
  return !c.upperLimit && !(c.state && c.state.upperLimit);
}
$('freeStart').onclick = async () => {
  if (busyFree) return;
  busyFree = true; render(state && state.free, state && state.puzzle);
  try { await freeOnce(); } finally { busyFree = false; await refresh(); }
};
$('freeAuto').onclick = async () => {
  if (busyFree) { if (autoRunning) autoStop = true; return; }
  busyFree = true; autoRunning = true; autoStop = false;
  $('freeAuto').textContent = '停止';
  render(state && state.free, state && state.puzzle);
  try {
    for (let i = 0; i < 20 && !autoStop; i++) {
      const cont = await freeOnce();
      if (!cont) break;
      await sleep(1200);
    }
  } finally {
    busyFree = false; autoRunning = false; autoStop = false;
    $('freeAuto').textContent = '自动连领';
    await refresh();
  }
};

// ---------- 拼图得全天 ----------
async function puzzleAdAndUnlock() {
  const d = await post('/api/puzzle/ad');
  if (!d.ok) { log('拼图：' + d.error, 'bad'); return false; }
  log('拼图：拉到广告' + (d.adTitle ? '「' + d.adTitle + '」' : '') + '，观看 ' + d.staySec + ' 秒…');
  await stay(d.staySec, 'puzzleProg', 'puzzleProgWrap');
  const g = await post('/api/puzzle/unlock', { id: d.id });
  if (!g.ok) { log('拼图：解锁失败 — ' + g.error, 'bad'); return false; }
  if (!g.gainFlag) { log('拼图：解锁未成功 — ' + (g.message || g.showContent || 'code ' + g.code), 'bad'); return false; }
  log('拼图：' + (g.showContent || '已点亮一块拼图') + '（已点亮 ' + g.unlockNum + ' 块）', 'ok');
  if (state && state.puzzle) { state.puzzle.unlockNum = g.unlockNum; state.puzzle.button = g.button; }
  render(state && state.free, state && state.puzzle);
  return true;
}
async function puzzleClaimOnce() {
  const c = await post('/api/puzzle/claim');
  if (c.ok) {
    log('拼图：领取成功 — ' + (c.title || '全天畅听') + (c.unit ? '（' + c.unit + '）' : ''), 'ok');
    if (state) state.puzzle = c.state;
    render(state && state.free, state && state.puzzle);
  }
  return c;
}
$('puzzleStart').onclick = async () => {
  if (busyPuzzle) return;
  busyPuzzle = true; render(state && state.free, state && state.puzzle);
  try {
    const d0 = await refresh();
    if (!d0 || !d0.state || !d0.state.ok || !d0.state.puzzle.ok) throw new Error('无法读取拼图状态');
    if (d0.state.puzzle.remainingRounds <= 0) { log('拼图：今日 2 轮已领完，明天再来', 'bad'); return; }
    for (let guard = 0; guard < 30; guard++) {
      const pz = state && state.puzzle;
      if (!pz || !pz.ok) break;
      if (pz.remainingRounds <= 0) { log('拼图：今日已完成，明天再来', 'ok'); break; }
      if (pz.button === 'UNLOCK') {
        if (!(await puzzleAdAndUnlock())) break;
        await refresh();
        continue;
      }
      // GAIN：集齐了直接领；TOMORROW：第二轮先试领，被拒补一条广告再领
      const c = await puzzleClaimOnce();
      if (c.ok) { await refresh(); await sleep(1200); continue; }
      if (!pz.button || pz.button === 'TOMORROW') {
        log('拼图：先补一条广告再领…');
        if (!(await puzzleAdAndUnlock())) break;
        const c2 = await puzzleClaimOnce();
        if (c2.ok) { await refresh(); await sleep(1200); continue; }
      }
      break;
    }
  } catch (e) {
    log('拼图：出错 — ' + (e && e.message ? e.message : e), 'bad');
  } finally {
    busyPuzzle = false; await refresh();
  }
};

$('logout').onclick = async () => { await post('/api/logout'); location.href = '/login'; };
refresh();
loadHistory();
setInterval(async () => { if (!busyFree && !busyPuzzle) { await refresh(); } }, 15000);
</script>
</body>
</html>`
}

module.exports = { PAGE_CSS, loginHtml, appHtml }
