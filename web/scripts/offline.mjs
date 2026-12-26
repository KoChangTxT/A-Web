import { build } from 'esbuild'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
const root=fileURLToPath(new URL('../',import.meta.url))
const result=await build({stdin:{contents:`
  import React from 'react'
  import {createRoot} from 'react-dom/client'
  import Strategy from './src/Strategy'
  createRoot(document.getElementById('app')).render(<Strategy standalone />)
`,loader:'jsx',resolveDir:root},bundle:true,minify:true,define:{'process.env.NODE_ENV':'"production"'},
  outfile:path.join(root,'dist','standalone.js'),write:false})
const get=ext=>result.outputFiles.find(f=>f.path.endsWith(ext)).text
const html=`<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>阶段五 · 山西汾酒策略回测</title>
<style>*{box-sizing:border-box}body{margin:0;background:#0c121c}${get('.css')}</style>
<div id="app"></div><script>${get('.js').replace(/<\/script/gi,'<\\/script')}</script></html>`
fs.writeFileSync(new URL('../../report5/回测演示.html',import.meta.url),html)
