'use strict'

// 「记录」持久化：append-only JSONL，落在 DATA_DIR/records.jsonl。
// 容器里 DATA_DIR 是挂载卷 /app/data，重启/重建容器后记录还在。
// 每行一条: {"t":1766000000000,"src":"web","ok":true,"text":"领取成功：+10 分钟"}
const fs = require('node:fs')
const path = require('node:path')

// 文件有上界：超过 MAX_BYTES 时只保留最后 KEEP_LINES 行再继续追加
const MAX_BYTES = 512 * 1024
const KEEP_LINES = 500
const DEFAULT_LIMIT = 60
const MAX_LIMIT = 500

function createRecordStore(file) {
  fs.mkdirSync(path.dirname(file), { recursive: true })

  function readLines() {
    if (!fs.existsSync(file)) return []
    return fs.readFileSync(file, 'utf8').split('\n').filter((l) => l.trim() !== '')
  }

  // 写记录失败不该打断领取流程，但也别装作没发生
  function append(rec) {
    const entry = { t: Date.now(), src: 'web', ok: null, ...rec }
    try {
      if (fs.existsSync(file) && fs.statSync(file).size > MAX_BYTES) {
        const keep = readLines().slice(-KEEP_LINES)
        fs.writeFileSync(file, keep.length ? keep.join('\n') + '\n' : '', 'utf8')
      }
      fs.appendFileSync(file, JSON.stringify(entry) + '\n', 'utf8')
    } catch (e) {
      console.error(`写记录失败 (${file}): ${e.message}`)
    }
    return entry
  }

  // 返回最近 n 条（旧→新）。文件是边界输入：坏行（半截写入、手改坏了）跳过，不让它毁掉整份记录
  function recent(limit = DEFAULT_LIMIT) {
    const n = Math.min(Math.max(Math.floor(Number(limit)) || DEFAULT_LIMIT, 1), MAX_LIMIT)
    const out = []
    for (const line of readLines().slice(-n)) {
      try {
        const v = JSON.parse(line)
        if (v && typeof v === 'object' && typeof v.text === 'string') out.push(v)
      } catch {
        continue
      }
    }
    return out
  }

  function clear() {
    fs.writeFileSync(file, '', 'utf8')
  }

  return { file, append, recent, clear }
}

module.exports = { createRecordStore }
