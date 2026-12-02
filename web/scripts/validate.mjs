// 离线校验：用真实 API 数据 + ECharts SSR 渲染，确认 option 结构无错、能出图
import * as echarts from 'echarts'
import { klineOption, compareOption, minuteOption } from '../src/charts.js'
import { writeFileSync } from 'node:fs'

const BASE = process.env.API_BASE || 'http://123.56.133.42:8080'

async function get (p) {
  const r = await fetch(BASE + p)
  if (!r.ok) throw new Error(p + ' -> ' + r.status)
  return r.json()
}

function render (option, w, h) {
  const chart = echarts.init(null, null, { ssr: true, renderer: 'svg', width: w, height: h })
  chart.setOption(option)
  const svg = chart.renderToSVGString()
  chart.dispose()
  return svg
}

const k = await get('/api/kline?code=600519&days=250')
const svg1 = render(klineOption(k, { ma: true, boll: true, rsi: true }), 1200, 620)
console.log('kline SVG bytes:', svg1.length, '| 含K线路径:', svg1.includes('<path'), '| 含图例文字:', svg1.includes('MA20'))
writeFileSync('validate-kline.svg', svg1)

const c = await get('/api/compare?code=600519&days=120')
const svg2 = render(compareOption(c), 1200, 460)
console.log('compare SVG bytes:', svg2.length, '| corr:', c.meta.corr, 'beta:', c.meta.beta)

try {
  const m = await get('/api/minute?code=600519&period=1')
  const svg3 = render(minuteOption(m), 1200, 520)
  console.log('minute SVG bytes:', svg3.length, '| bars:', m.bars.length, '| day:', m.meta.trading_day)
} catch (e) {
  console.log('minute skipped:', e.message)
}
