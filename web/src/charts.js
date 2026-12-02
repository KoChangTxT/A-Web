import * as echarts from 'echarts'

const UP = '#e5484d'
const DOWN = '#16b57f'
const MUTED = '#8b95a3'
const GRID = 'rgba(255,255,255,0.05)'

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
    itemStyle: { color: b.c >= b.o ? 'rgba(229,72,77,0.55)' : 'rgba(22,181,127,0.55)' },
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
        lineSeries('MA5', ind.ma5, '#d8b467'),
        lineSeries('MA10', ind.ma10, '#6fa8dc'),
        lineSeries('MA20', ind.ma20, '#c084fc'),
        lineSeries('MA60', ind.ma60, MUTED),
      ]
    : []
  const bollSeries = opt.boll
    ? [
        lineSeries('BOLL上轨', ind.bollUp, 'rgba(140,155,180,0.85)', 0, 0, 'dashed'),
        lineSeries('BOLL下轨', ind.bollLow, 'rgba(140,155,180,0.85)', 0, 0, 'dashed'),
      ]
    : []

  const sigColors = { limit_up: UP, limit_down: DOWN, vol_spike: '#d8b467' }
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
        itemStyle: { color: v == null ? 'transparent' : v >= 0 ? 'rgba(229,72,77,0.75)' : 'rgba(22,181,127,0.75)' },
      })),
      barWidth: '55%',
    },
    lineSeries('DIF', ind.dif, '#e8c46a', 2, 2),
    lineSeries('DEA', ind.dea, '#6fa8dc', 2, 2),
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
      backgroundColor: 'rgba(15,19,24,0.94)',
      borderColor: '#2a323d',
      textStyle: { color: '#e6e9ee', fontSize: 12 },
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
      { left: 62, right: 58, top: 26, height: '46%' },
      { left: 62, right: 58, top: '55%', height: '12%' },
      { left: 62, right: 58, top: '70%', height: '15%' },
    ],
    graphic: [
      { type: 'text', left: 100, top: '52.4%', style: { text: '成交量（手）', fill: MUTED, font: '11px "PingFang SC", sans-serif' } },
      { type: 'text', left: 100, top: '67.6%', style: { text: 'MACD(12,26,9)', fill: MUTED, font: '11px "PingFang SC", sans-serif' } },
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
        axisLabel: { color: MUTED, fontSize: 10 },
        splitLine: { lineStyle: { color: GRID } },
        axisLine: { show: false },
      },
      {
        gridIndex: 1, scale: true, splitNumber: 2,
        axisLabel: { color: MUTED, fontSize: 10, formatter: (v) => (v >= 1e4 ? (v / 1e4).toFixed(0) + '万' : v) },
        splitLine: { lineStyle: { color: GRID } },
        axisLine: { show: false },
      },
      {
        gridIndex: 2, scale: true, splitNumber: 2,
        axisLabel: { color: MUTED, fontSize: 10 },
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
        bottom: 8, height: 18, borderColor: 'transparent',
        backgroundColor: 'rgba(255,255,255,0.04)',
        fillerColor: 'rgba(91,143,201,0.18)',
        handleStyle: { color: '#5b8fc9' },
        textStyle: { color: MUTED, fontSize: 10 },
        dataBackground: { lineStyle: { color: '#2a323d' }, areaStyle: { color: 'rgba(255,255,255,0.03)' } },
        selectedDataBackground: { lineStyle: { color: '#3f6a94' }, areaStyle: { color: 'rgba(91,143,201,0.12)' } },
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
      lineSeries('VOL MA5', vma5, '#d8b467', 1, 1),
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
      backgroundColor: 'rgba(15,19,24,0.94)',
      borderColor: '#2a323d',
      textStyle: { color: '#e6e9ee', fontSize: 12 },
      valueFormatter: (v) => (v == null ? '-' : v.toFixed(2)),
    },
    grid: { left: 58, right: 30, top: 44, bottom: 42 },
    xAxis: {
      type: 'category',
      data: d.dates,
      boundaryGap: false,
      axisLabel: { color: MUTED, fontSize: 10, hideOverlap: true, formatter: (v) => String(v).slice(5) },
      axisLine: { lineStyle: { color: GRID } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { color: MUTED, fontSize: 10 },
      splitLine: { lineStyle: { color: GRID } },
    },
    dataZoom: [
      { type: 'inside', start: 0, end: 100 },
      { type: 'slider', start: 0, end: 100, bottom: 8, height: 16, borderColor: 'transparent', backgroundColor: 'rgba(255,255,255,0.04)', fillerColor: 'rgba(91,143,201,0.18)', handleStyle: { color: '#5b8fc9' }, textStyle: { color: MUTED, fontSize: 10 } },
    ],
    series: [
      { name: `${d.meta.name}(${d.meta.code})`, type: 'line', data: d.stock, showSymbol: false, lineStyle: { color: '#e8c46a', width: 1.8 }, areaStyle: { color: 'rgba(232,196,106,0.08)' } },
      { name: `${d.meta.symbol}`, type: 'line', data: d.index, showSymbol: false, lineStyle: { color: '#5b8fc9', width: 1.4, type: 'dashed' } },
    ],
  }
}

export function minuteOption(d) {
  const t = d.bars.map((b) => String(b.d).slice(11, 16))
  const price = d.bars.map((b) => b.c)
  const prev = d.bars.length ? d.bars[0].o : 0
  const vol = d.bars.map((b) => ({
    value: b.v,
    itemStyle: { color: b.c >= b.o ? 'rgba(229,72,77,0.55)' : 'rgba(22,181,127,0.55)' },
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
      textStyle: { color: '#e6e9ee', fontSize: 14, fontWeight: 600 },
      subtextStyle: { color: MUTED, fontSize: 11 },
    },
    tooltip: {
      trigger: 'axis',
      axisPointer: { type: 'cross' },
      backgroundColor: 'rgba(15,19,24,0.94)',
      borderColor: '#2a323d',
      textStyle: { color: '#e6e9ee', fontSize: 12 },
    },
    axisPointer: { link: [{ xAxisIndex: 'all' }] },
    grid: [
      { left: 62, right: 30, top: 56, height: '56%' },
      { left: 62, right: 30, top: '76%', height: '16%' },
    ],
    xAxis: [0, 1].map((g) => ({
      type: 'category', gridIndex: g, data: t, boundaryGap: false,
      axisLabel: { show: g === 1, color: MUTED, fontSize: 10, hideOverlap: true },
      axisLine: { lineStyle: { color: GRID } },
      axisTick: { show: false },
      splitLine: { show: false },
    })),
    yAxis: [
      { gridIndex: 0, scale: true, splitNumber: 4, axisLabel: { color: MUTED, fontSize: 10 }, splitLine: { lineStyle: { color: GRID } }, axisLine: { show: false } },
      { gridIndex: 1, scale: true, splitNumber: 2, axisLabel: { color: MUTED, fontSize: 10 }, splitLine: { lineStyle: { color: GRID } }, axisLine: { show: false }, name: '成交量(手)', nameTextStyle: { color: MUTED, fontSize: 10, align: 'left' } },
    ],
    dataZoom: [{ type: 'inside', xAxisIndex: [0, 1], start: 0, end: 100 }],
    series: [
      {
        name: '价格', type: 'line', xAxisIndex: 0, yAxisIndex: 0, data: price,
        showSymbol: false, smooth: false,
        lineStyle: { color: '#5b8fc9', width: 1.4 },
        areaStyle: { color: 'rgba(91,143,201,0.16)' },
      },
      { name: '成交量', type: 'bar', xAxisIndex: 1, yAxisIndex: 1, data: vol, barMaxWidth: 6 },
    ],
  }
}

export { echarts }
