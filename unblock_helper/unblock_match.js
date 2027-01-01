// 本地 VIP 解锁匹配器：只输出候选 URL 的 JSON，下载、标签、歌词仍由 Python 下载器负责。
// 使用 UnblockNeteaseMusic 的多平台匹配（LGPL-3.0-only），不修改网易云客户端。
process.env.ENABLE_FLAC = 'true';
process.env.LOG_LEVEL = process.env.LOG_LEVEL || 'silent';

const match = require('@unblockneteasemusic/server');
const html = (s) => String(s || '').replace(/&amp;/g, '&');

function looksEncrypted(url) {
  const path = String(url || '').split('?')[0].toLowerCase();
  return /\.(mflac|mgg|mmp4|ncm|qmc[0-9a-z]*|kwm|tm[0-9a-z]*)$/.test(path);
}

function rank(c) {
  let br = Number(c.br) || 0;
  const u = String(c.url || '').split('?')[0].toLowerCase();
  if (u.endsWith('.flac') && br < 999000) br = 999000;
  return br || (u.endsWith('.mp3') ? 128000 : 0);
}

(async () => {
  const id = Number(process.argv[2]);
  if (!Number.isInteger(id) || id <= 0) {
    console.log('UNBLOCK_JSON:[]');
    return;
  }
  const sources = ['kuwo', 'migu', 'qq', 'kugou', 'baidu', 'xiami', 'joox'];
  const seen = new Set();
  const candidates = [];
  // 顺序尝试比并发更稳（并发时 JOOX 的搜索接口容易超时）。收集所有可用候选，
  // 由 Python 端下载后校验真实时长/文件头，再按音质排序选用，避免“首来源匹配到错版本”卡死。
  // 加密 .mflac / .mgg 不计入候选。
  for (const source of sources) {
    try {
      const r = await match(id, [source]);
      const url = html(r && r.url).trim();
      if (!/^https?:\/\//i.test(url) || looksEncrypted(url)) continue;
      if (!seen.has(url)) {
        seen.add(url);
        candidates.push({
          source,
          url,
          br: Number(r.br) || (url.split('?')[0].toLowerCase().endsWith('.flac') ? 999000 : 0),
          size: Number(r.size) || 0,
          duration: Number(r.duration) || 0,
        });
      }
    } catch (e) {
      // 单个来源失败不影响继续尝试下一个来源
    }
  }
  candidates.sort((a, b) => rank(b) - rank(a));
  console.log('UNBLOCK_JSON:' + JSON.stringify(candidates));
})().catch((e) => {
  console.error('UNBLOCK_ERROR:' + String(e && e.message ? e.message : e));
  console.log('UNBLOCK_JSON:[]');
});
