import * as echarts from 'echarts'

const UP = '#f0616b'
const DOWN = '#2bbd8f'
const MUTED = '#8592a3'
const GRID = 'rgba(255,255,255,0.06)'
const TIP_BG = 'rgba(18,23,30,0.96)'
const TIP_LINE = 'rgba(255,255,255,0.12)'

function lineSeries(name, data, color, xAxisIndex = 0, yAxisIndex = 0, dash = 'solid', width = 1.2) {
  return {
    name,
    type: 'line',
    xAxisIndex,
    yAxisIndex,
    data,
    showSymbol: false,
    connectNulls: true,
    lineStyle: { color, width, type: dash },
    itemStyle: { color },
    emphasis: { disabled: true },
    z: 3,
  }
}

export function klineOption(d, opt = {}) {
  const bars = d.bars
  const dates = bars.map((b) => b.d)
  const candle = bars.map((b) => [b.o, b.c, b.l, b.h])
  const vol = bars.map((b) => ({
    value: b.v,
    itemStyle: { color: b.c >= b.o ? 'rgba(240,97,107,0.5)' : 'rgba(43,189,143,0.5)' },
  }))
  const vma5 = []
  for (let i = 0; i < bars.length; i++) {
    if (i < 4) { vma5.push(null); continue }
    let s = 0
    for (let k = i - 4; k <= i; k++) s += bars[k].v
    vma5.push(Math.round(s / 5))
  }

  const ind = d.ind
  const maSeries = opt.ma
    ? [
        lineSeries('MA5', ind.ma5, '#e8b45f', 0, 0, 'solid', 1.3),
        lineSeries('MA10', ind.ma10, 'rgba(90,200,216,0.85)', 0, 0, 'solid', 1),
        lineSeries('MA20', ind.ma20, '#7aa2ff', 0, 0, 'solid', 1.15),
        lineSeries('MA60', ind.ma60, 'rgba(150,162,180,0.85)', 0, 0, 'solid', 1),
      ]
    : []
  const bollSeries = opt.boll
    ? [
        lineSeries('BOLL上轨', ind.bollUp, 'rgba(140,160,190,0.5)', 0, 0, 'dashed', 1),
        lineSeries('BOLL下轨', ind.bollLow, 'rgba(140,160,190,0.5)', 0, 0, 'dashed', 1),
      ]
    : []

  const sigColors = { limit_up: UP, limit_down: DOWN, vol_spike: '#e8b45f' }
  const sigSeries = (d.signals || []).length
    ? [{
        name: '事件',
        type: 'scatter',
        xAxisIndex: 0,
        yAxisIndex: 0,
        symbol: 'circle',
        symbolSize: 10,
        z: 10,
        data: (d.signals || []).map((s) => {
          const b = bars[s.i]
          const y = s.type === 'limit_down' ? b.l : s.type === 'limit_up' ? b.h : b.c
          return {
            value: [s.i, y],
            name: s.type,
            text: s.text,
            itemStyle: { color: sigColors[s.type] || MUTED, borderColor: '#fff', borderWidth: 0.8 },
          }
        }),
        label: { show: false },
        emphasis: { label: { show: true, formatter: (p) => p.data.text, position: 'top', color: '#fff', backgroundColor: 'rgba(0,0,0,0.75)', padding: [4, 6], borderRadius: 4, fontSize: 11 } },
      }]
    : []

  const macdSeries = [
    {
      name: 'MACD',
      type: 'bar',
      xAxisIndex: 2,
      yAxisIndex: 2,
      data: ind.macd.map((v) => ({
        value: v,
        itemStyle: { color: v == null ? 'transparent' : v >= 0 ? 'rgba(240,97,107,0.6)' : 'rgba(43,189,143,0.6)' },
      })),
      barWidth: '55%',
    },
    lineSeries('DIF', ind.dif, '#e8b45f', 2, 2),
    lineSeries('DEA', ind.dea, 'rgba(126,186,224,0.95)', 2, 2),
  ]

  const rsiSeries = opt.rsi
    ? [lineSeries('RSI14', ind.rsi14, '#c084fc', 2, 3)]
    : []

  const zoomStart = dates.length > 250 ? 100 - (250 / dates.length) * 100 : 0

  return {
    backgroundColor: 'transparent',
    animation: false,
    textStyle: { color: MUTED, fontSize: 12 },
    legend: {
      top: 0,
      left: 8,
      itemWidth: 12,
      itemHeight: 6,
      textStyle: { color: MUTED, fontSize: 11 },
      data: [...(opt.ma ? ['MA5', 'MA10', 'MA20', 'MA60'] : []), ...(opt.boll ? ['BOLL上轨', 'BOLL下轨'] : []), 'DIF', 'DEA', ...(opt.rsi ? ['RSI14'] : [])],
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross', label: { backgroundColor: '#1b2129' } },
      backgroundColor: TIP_BG,
      borderColor: TIP_LINE,
      textStyle: { color: '#e7ecf3', fontSize: 12 },
      formatter: (params) => {
        const p = params.find((x) => x.seriesType === 'candlestick')
        if (!p) return ''
        const i = p.dataIndex
        const b = bars[i]
        const prev = i > 0 ? bars[i - 1].c : b.o
        const chg = ((b.c / prev - 1) * 100).toFixed(2)
        const color = chg >= 0 ? UP : DOWN
        const ma5 = ind.ma5[i] == null ? '-' : ind.ma5[i]
        const ma20 = ind.ma20[i] == null ? '-' : ind.ma20[i]
        return [
          `<b>${b.d}</b>`,
          `开 ${b.o}　高 ${b.h}`,
          `低 ${b.l}　收 <b style="color:${color}">${b.c}</b>`,
          `<span style="color:${color}">涨跌 ${chg}%</span>`,
          `量 ${(b.v / 10000).toFixed(2)} 万手　额 ${(b.a / 1e8).toFixed(2)} 亿`,
          `MA5 ${ma5}　MA20 ${ma20}`,
        ].join('<br/>')
      },
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: 66, right: 60, top: 30, height: '45%' },
      { left: 66, right: 60, top: '54.5%', height: '11.5%' },
      { left: 66, right: 60, top: '69.5%', height: '14.5%' },
    ],
    graphic: [
      { type: 'text', left: 104, top: '52.1%', style: { text: '成交量（手）', fill: MUTED, font: '11px "PingFang SC", sans-serif' } },
      { type: 'text', left: 104, top: '67.2%', style: { text: 'MACD(12,26,9)', fill: MUTED, font: '11px "PingFang SC", sans-serif' } },
    ],
    xAxis: [0, 1, 2].map((g) => ({
      type: 'category',
      gridIndex: g,
      data: dates,
      boundaryGap: true,
      axisLine: { lineStyle: { color: GRID } },
      axisTick: { show: false },
      splitLine: { show: false },
      axisLabel: {
        show: g === 2,
        color: MUTED,
        fontSize: 10,
        hideOverlap: true,
        formatter: (v) => String(v).slice(5),
      },
    })),
    yAxis: [
      {
        gridIndex: 0, scale: true, splitNumber: 4,
        axisLabel: { color: MUTED, fontSize: 11 },
        splitLine: { lineStyle: { color: GRID } },
        axisLine: { show: false },
      },
      {
        gridIndex: 1, scale: true, splitNumber: 2,
        axisLabel: { color: MUTED, fontSize: 11, formatter: (v) => (v >= 1e4 ? (v / 1e4).toFixed(0) + '万' : v) },
        splitLine: { lineStyle: { color: GRID } },
        axisLine: { show: false },
      },
      {
        gridIndex: 2, scale: true, splitNumber: 2,
        axisLabel: { color: MUTED, fontSize: 11 },
        splitLine: { lineStyle: { color: GRID } },
        axisLine: { show: false },
      },
      {
        gridIndex: 2, min: 0, max: 100, position: 'right', show: !!opt.rsi,
        axisLabel: { show: !!opt.rsi, color: '#c084fc', fontSize: 10 },
        splitLine: { show: false },
        axisLine: { show: false },
      },
    ],
    dataZoom: [
      { type: 'inside', xAxisIndex: [0, 1, 2], start: zoomStart, end: 100 },
      {
        type: 'slider', xAxisIndex: [0, 1, 2], start: zoomStart, end: 100,
        bottom: 6, height: 14, borderColor: 'transparent',
        backgroundColor: 'transparent',
        fillerColor: 'rgba(77,141,255,0.10)',
        handleSize: 14,
        handleStyle: { color: 'rgba(77,141,255,0.5)' },
        moveHandleSize: 4,
        textStyle: { color: MUTED, fontSize: 10 },
        dataBackground: { lineStyle: { color: 'rgba(255,255,255,0.10)' }, areaStyle: { color: 'transparent' } },
        selectedDataBackground: { lineStyle: { color: 'rgba(77,141,255,0.35)' }, areaStyle: { color: 'rgba(77,141,255,0.06)' } },
      },
    ],
    series: [
      {
        name: 'K线',
        type: 'candlestick',
        xAxisIndex: 0,
        yAxisIndex: 0,
        data: candle,
        itemStyle: {
          color: UP, color0: DOWN,
          borderColor: UP, borderColor0: DOWN,
          borderWidth: 1,
        },
        barMaxWidth: 14,
      },
      ...maSeries,
      ...bollSeries,
      ...sigSeries,
      {
        name: '成交量',
        type: 'bar',
        xAxisIndex: 1,
        yAxisIndex: 1,
        data: vol,
        barMaxWidth: 12,
      },
      lineSeries('VOL MA5', vma5, 'rgba(232,180,95,0.9)', 1, 1),
      ...macdSeries,
      ...rsiSeries,
    ],
  }
}

export function compareOption(d) {
  return {
    backgroundColor: 'transparent',
    animation: false,
    textStyle: { color: MUTED, fontSize: 12 },
    legend: { top: 8, right: 12, textStyle: { color: MUTED, fontSize: 11 }, itemWidth: 14, itemHeight: 7 },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      backgroundColor: TIP_BG,
      borderColor: TIP_LINE,
      textStyle: { color: '#e7ecf3', fontSize: 12 },
      valueFormatter: (v) => (v == null ? '-' : v.toFixed(2)),
    },
    grid: { left: 62, right: 32, top: 46, bottom: 74 },
    xAxis: {
      type: 'category',
      data: d.dates,
      boundaryGap: false,
      axisLabel: { color: MUTED, fontSize: 11, hideOverlap: true, formatter: (v) => String(v).slice(5) },
      axisLine: { lineStyle: { color: GRID } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { color: MUTED, fontSize: 11 },
      splitLine: { lineStyle: { color: GRID } },
    },
    dataZoom: [
      { type: 'inside', start: 0, end: 100 },
      { type: 'slider', start: 0, end: 100, bottom: 6, height: 14, borderColor: 'transparent', backgroundColor: 'transparent', fillerColor: 'rgba(77,141,255,0.10)', handleSize: 14, handleStyle: { color: 'rgba(77,141,255,0.5)' }, textStyle: { color: MUTED, fontSize: 10 } },
    ],
    series: [
      { name: `${d.meta.name}(${d.meta.code})`, type: 'line', data: d.stock, showSymbol: false, lineStyle: { color: '#e8b45f', width: 1.6 }, itemStyle: { color: '#e8b45f' }, areaStyle: { color: 'rgba(232,180,95,0.10)' } },
      { name: `${d.meta.symbol}`, type: 'line', data: d.index, showSymbol: false, lineStyle: { color: 'rgba(126,186,224,0.95)', width: 1.4, type: 'dashed' }, itemStyle: { color: 'rgba(126,186,224,0.95)' } },
    ],
  }
}

export function minuteOption(d) {
  const t = d.bars.map((b) => String(b.d).slice(11, 16))
  const price = d.bars.map((b) => b.c)
  const prev = d.bars.length ? d.bars[0].o : 0
  const vol = d.bars.map((b) => ({
    value: b.v,
    itemStyle: { color: b.c >= b.o ? 'rgba(240,97,107,0.5)' : 'rgba(43,189,143,0.5)' },
  }))
  const pct = ((price[price.length - 1] / prev - 1) * 100).toFixed(2)
  return {
    backgroundColor: 'transparent',
    animation: false,
    textStyle: { color: MUTED, fontSize: 12 },
    title: {
      text: `${d.meta.name} 分时（${d.meta.trading_day}）`,
      subtext: `收 ${price[price.length - 1]}　相对开盘 ${pct}%　数据源 ${d.meta.source}`,
      left: 8, top: 0,
      textStyle: { color: '#e7ecf3', fontSize: 15, fontWeight: 600 },
      subtextStyle: { color: MUTED, fontSize: 11 },
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      backgroundColor: TIP_BG,
      borderColor: TIP_LINE,
      textStyle: { color: '#e7ecf3', fontSize: 12 },
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    graphic: [{ type: 'text', left: 106, top: '72.6%', style: { text: '成交量（手）', fill: MUTED, font: '11px "PingFang SC", sans-serif' } }],
    grid: [
      { left: 66, right: 34, top: 56, height: '55%' },
      { left: 66, right: 34, top: '75%', height: '14%' },
    ],
    xAxis: [0, 1].map((g) => ({
      type: 'category', gridIndex: g, data: t, boundaryGap: false,
      axisLabel: { show: g === 1, color: MUTED, fontSize: 11, hideOverlap: true },
      axisLine: { lineStyle: { color: GRID } },
      axisTick: { show: false },
      splitLine: { show: false },
    })),
    yAxis: [
      { gridIndex: 0, scale: true, splitNumber: 4, axisLabel: { color: MUTED, fontSize: 11 }, splitLine: { lineStyle: { color: GRID } }, axisLine: { show: false } },
      { gridIndex: 1, scale: true, splitNumber: 2, axisLabel: { color: MUTED, fontSize: 11 }, splitLine: { lineStyle: { color: GRID } }, axisLine: { show: false } },
    ],
    dataZoom: [{ type: 'inside', xAxisIndex: [0, 1], start: 0, end: 100 }],
    series: [
      {
        name: '价格', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: price,
        showSymbol: false, smooth: false,
        lineStyle: { color: '#4d8dff', width: 1.5 },
        areaStyle: { color: 'rgba(77,141,255,0.14)' },
      },
      { name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: vol, barMaxWidth: 6 },
    ],
  }
}

export function moneyflowOption(d) {
  const yi = (v) => (v == null ? null : +(v / 1e8).toFixed(2))
  const cats = ['流入资金', '流出资金', '净额']
  const vals = [yi(d.in_amt), yi(d.out_amt), yi(d.net)]
  const netColor = d.net == null || d.net >= 0 ? UP : DOWN
  const colors = [UP, DOWN, netColor]
  return {
    backgroundColor: 'transparent',
    animation: false,
    textStyle: { color: MUTED, fontSize: 12 },
    title: {
      text: `${d.meta.name} 当日资金流（亿元）`,
      subtext: `数据源 ${d.meta.source} · ${d.meta.as_of}`,
      left: 8, top: 0,
      textStyle: { color: '#e7ecf3', fontSize: 15, fontWeight: 600 },
      subtextStyle: { color: MUTED, fontSize: 11 },
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'shadow' },
      backgroundColor: TIP_BG,
      borderColor: TIP_LINE,
      textStyle: { color: '#e7ecf3', fontSize: 12 },
      valueFormatter: (v) => (v == null ? '-' : `${v} 亿`),
    },
    grid: { left: 66, right: 32, top: 56, bottom: 40 },
    xAxis: {
      type: 'category',
      data: cats,
      axisLabel: { color: MUTED, fontSize: 11 },
      axisLine: { lineStyle: { color: GRID } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value', scale: true,
      axisLabel: { color: MUTED, fontSize: 11 },
      splitLine: { lineStyle: { color: GRID } },
    },
    series: [{
      name: '资金流',
      type: 'bar',
      barWidth: '38%',
      data: vals.map((v, i) => ({
        value: v,
        itemStyle: { color: colors[i], borderRadius: [4, 4, 0, 0] },
      })),
      label: {
        show: true, position: 'top', color: MUTED, fontSize: 11,
        formatter: (p) => (p.value == null ? '-' : p.value),
      },
    }],
  }
}

/** 场内外时间对齐图：收盘价（左轴）+ 日频文本情绪分（右轴），事件日打标记。 */
export function judgeOption(d) {
  const s = d.series || []
  const h = s.length
  const histDates = s.map((x) => x.d.slice(5))
  const close = s.map((x) => x.c)
  const sent = s.map((x) => (x.n > 0 ? x.sent : null))
  const lastC = h ? close[h - 1] : 1
  const L = (d.paths && d.paths.L) || 20
  const futDates = Array.from({ length: L }, (_, i) => '+' + (i + 1))
  const dates = histDates.concat(futDates)
  const pad = () => new Array(Math.max(0, h - 1)).fill(null)
  const byDate = {}
  ;(d.events || []).forEach((e) => { byDate[e.d] = e })
  const marks = s
    .map((x, i) => ({ i, e: byDate[x.d] }))
    .filter((m) => m.e)
    .map((m) => ({
      coord: [m.i, m.e.score],
      value: m.e.score,
      itemStyle: { color: m.e.pol > 0 ? UP : m.e.pol < 0 ? DOWN : MUTED },
      label: { show: false },
    }))
  const closeLine = close.concat(new Array(L).fill(null))
  const sentLine = sent.concat(new Array(L).fill(null))
  const paths = (d.paths && d.paths.sample) || []
  const pathSeries = paths.map((row, k) => ({
    name: '_p' + k,
    type: 'line',
    yAxisIndex: 0,
    data: pad().concat([lastC]).concat(row.map((g) => +(lastC * g).toFixed(2))),
    showSymbol: false,
    silent: true,
    lineStyle: { color: 'rgba(122,196,255,0.30)', width: 0.9 },
    z: 1,
  }))
  const pUp = d.fusion ? (d.fusion.P_fusion * 100).toFixed(1) + '%' : '-'
  return {
    backgroundColor: 'transparent',
    animation: false,
    textStyle: { color: MUTED, fontSize: 12 },
    title: {
      text: `${d.meta.name} 场内外时间对齐 + ${L} 日候选路径`,
      subtext: `左轴 收盘价（浅蓝细线=候选路径，P_fusion=${pUp}） · 右轴 日频情绪分 · 圆点=事件日`,
      left: 8, top: 0,
      textStyle: { color: '#e7ecf3', fontSize: 15, fontWeight: 600 },
      subtextStyle: { color: MUTED, fontSize: 11 },
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'line', lineStyle: { color: TIP_LINE } },
      backgroundColor: TIP_BG,
      borderColor: TIP_LINE,
      textStyle: { color: '#e7ecf3', fontSize: 12 },
    },
    legend: {
      right: 18, top: 8, itemWidth: 14, itemHeight: 8,
      textStyle: { color: MUTED, fontSize: 11 },
      data: ['收盘价', '情绪分'],
    },
    grid: { left: 62, right: 62, top: 58, bottom: 44 },
    xAxis: {
      type: 'category',
      boundaryGap: false,
      data: dates,
      axisLabel: { color: MUTED, fontSize: 10, interval: Math.max(1, Math.floor(dates.length / 14)) },
      axisLine: { lineStyle: { color: GRID } },
      axisTick: { show: false },
      splitLine: { show: false },
    },
    yAxis: [
      {
        type: 'value', scale: true, name: '价格',
        nameTextStyle: { color: MUTED, fontSize: 10 },
        axisLabel: { color: MUTED, fontSize: 11 },
        splitLine: { lineStyle: { color: GRID } },
      },
      {
        type: 'value', min: -100, max: 100, name: '情绪',
        nameTextStyle: { color: MUTED, fontSize: 10 },
        axisLabel: { color: MUTED, fontSize: 11 },
        splitLine: { show: false },
      },
    ],
    series: [
      ...pathSeries,
      {
        name: '收盘价', type: 'line', yAxisIndex: 0, data: closeLine,
        showSymbol: false, lineStyle: { color: '#7db4ff', width: 1.8 },
        itemStyle: { color: '#7db4ff' }, z: 3,
        markLine: {
          symbol: 'none', silent: true,
          lineStyle: { color: 'rgba(231,236,243,0.35)', type: 'dashed', width: 1 },
          data: [{ xAxis: histDates.length - 1, label: { show: false } }],
        },
      },
      {
        name: '情绪分', type: 'line', yAxisIndex: 1, data: sentLine,
        showSymbol: true, symbolSize: 3, connectNulls: true,
        lineStyle: { color: '#f6c445', width: 1.2, type: 'dashed' },
        itemStyle: { color: '#f6c445' },
        areaStyle: { color: 'rgba(246,196,69,0.08)' },
        z: 2,
        markPoint: {
          symbol: 'circle', symbolSize: 8,
          data: marks,
          label: { show: false },
        },
      },
    ],
  }
}
export { echarts }





