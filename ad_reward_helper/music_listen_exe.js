#!/usr/bin/env node
'use strict'

// 单文件 exe 的入口（打出来的 dist\music-listen-cli.exe，桌面外壳把它嵌成 backend.exe）。
//   music-listen-cli.exe                        启动 Web 服务（默认 8787，被占用就往后续，自动开浏览器）
//   music-listen-cli.exe status | free | puzzle | login | ad | records …   命令行版
// 不带参数 / web / --web → Web；其余交给 music_listen.js 的命令行入口。

const CLI_COMMANDS = new Set(['login', 'status', 'ad', 'free', 'puzzle', 'records', 'help', '-h', '--help'])

const first = process.argv[2]

if (first === undefined || first === 'web' || first === '--web') {
  if (first !== undefined) process.argv.splice(2, 1)
  require('./web_server.js')
} else if (CLI_COMMANDS.has(first)) {
  // music_listen.js 读 process.argv.slice(2)：node 下是 [node, 脚本, ...参数]，
  // 打包后是 [exe, ...参数]，少一个下标，这里补成同一形状。
  process.argv = [process.execPath, __filename, ...process.argv.slice(2)]
  require('./music_listen.js')
} else {
  console.log('用法: music-listen-cli.exe [login|status|ad|free|puzzle|records]')
  console.log('  不带参数：启动网页版并自动打开浏览器')
  process.exit(2)
}
