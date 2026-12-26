// A signal is formed after the close. Only yesterday's signal can change today's position.
export const initial = 100000
export const defaults = {
  start: '2025-01-02', end: '2026-12-22', entry: 60, exit: 40, loss: 8, profit: 20,
  size: 100, cost: 10, mode: 'fusion'
}
export const signed = x => (x > 0 ? '+' : '') + x.toFixed(2) + '%'
const mean = a => a.reduce((s, x) => s + x.c, 0) / a.length
export function features ({ bars, kit, events }) {
  let anchor = -100
  const recent = []
  return bars.map((b, i) => {
    if (kit[b.d] != null) anchor = i
    for (const e of events) if (e.d === b.d) recent.push({ ...e, i })
    while (recent.length && i - recent[0].i >= 5) recent.shift()
    let sum = 0, weight = 0
    for (const e of recent) {
      const w = 2 ** (-(i - e.i) / e.half)
      sum += w * e.p * e.intensity
      weight += w
    }
    const m5 = mean(bars.slice(Math.max(0, i - 4), i + 1))
    const m20 = mean(bars.slice(Math.max(0, i - 19), i + 1))
    const kd = i - anchor < 20 ? bars[anchor].d : null
    return { ...b, m5, m20, trend: 30 * Math.tanh(30 * (m5 / m20 - 1)),
      kd, prob: kd ? kit[kd] : null, news: weight ? sum / weight : 0, count: recent.length,
      ready: i >= 19 }
  })
}
export function validate (data, p) {
  if (!data.some(r => r.ready && r.d >= p.start && r.d <= p.end) || !p.start || !p.end ||
      p.start < data[19].d || p.end > data.at(-1).d) throw Error('请在预热期之后选择有效交易区间。')
  for (const [key, lo, hi] of [['entry', 1, 100], ['exit', 0, 99], ['loss', 1, 99],
    ['profit', 1, 300], ['size', 1, 100], ['cost', 0, 100]]) {
    if (!Number.isInteger(p[key]) || p[key] < lo || p[key] > hi) throw Error('参数超出范围，请检查输入。')
  }
  if (p.entry <= p.exit) throw Error('买入阈值必须高于卖出阈值。')
  if (!['fusion', 'trend', 'kit'].includes(p.mode)) throw Error('策略类型无效。')
}
export function run (data, p = defaults) {
  validate(data, p)
  const span = data.filter(r => r.d >= p.start && r.d <= p.end)
  if (span.length < 2) throw Error('区间至少应包含两个交易日。')
  const rate = p.cost / 10000
  const lots = (cash, price) => Math.floor(cash / (price * (1 + rate) * 100)) * 100
  const bh = lots(initial, span[0].o)
  const rest = initial - bh * span[0].o * (1 + rate)
  const rows = [], fills = [], closed = []
  let cash = initial, shares = 0, basis = 0, buy = 0, fees = 0, peak = initial, bhPeak = initial
  let mdd = 0, bhMdd = 0, peakDate = span[0].d, trough = '', high = ''
  for (const bar of span) {
    const { d, o, c, trend, prob, news } = bar
    const prev = rows.at(-1)
    let trade = null
    if (prev && prev.action !== '观望') {
      const entering = prev.action === '买入'
      const units = entering ? lots(cash * p.size / 100, o) : shares
      if (units) {
        const fee = units * o * rate
        fees += fee
        trade = { signal: prev.d, d, type: prev.action, price: o, units, fee, why: prev.why, score: prev.score }
        if (entering) {
          shares = units
          buy = o
          basis = units * o + fee
          cash -= basis
        } else {
          cash += units * o - fee
          trade.pnl = units * o - fee - basis
          closed.push(trade.pnl)
          shares = 0
        }
        fills.push(trade)
      }
    }
    const equity = cash + shares * c, bench = rest + bh * c
    if (equity > peak) { peak = equity; peakDate = d }
    bhPeak = Math.max(bhPeak, bench)
    const dd = (1 - equity / peak) * 100
    if (dd > mdd) { mdd = dd; high = peakDate; trough = d }
    bhMdd = Math.max(bhMdd, (1 - bench / bhPeak) * 100)
    const model = p.mode !== 'trend' && prob != null ? 30 * (prob - 0.5) : 0
    const text = p.mode === 'fusion' ? 20 * news : 0
    const score = Math.max(0, Math.min(100, 50 + trend + model + text))
    const change = shares ? 100 * (c / buy - 1) : 0
    const label = '评分 ' + score.toFixed(2)
    let action = '观望', why
    if (!shares) {
      if (score >= p.entry) {
        action = '买入'; why = label + ' ≥ ' + p.entry + '，空仓触发入场'
      } else why = label + ' < ' + p.entry + '，空仓等待'
    } else if (change <= -p.loss || change >= p.profit) {
      action = '卖出'
      why = change < 0 ? '持仓 ' + signed(change) + '，触发 ' + p.loss + '% 止损'
        : '持仓 ' + signed(change) + '，触发 ' + p.profit + '% 止盈'
    } else if (score <= p.exit) {
      action = '卖出'; why = label + ' ≤ ' + p.exit + '，趋势转弱'
    } else why = label + ' > ' + p.exit + '，持仓未触发止盈止损'
    rows.push({ ...bar, action, why, trade, shares, equity, bench, score, text, model, change, dd,
      ret: 100 * (equity / initial - 1), base: 100 * (bench / initial - 1) })
  }
  const last = rows.at(-1)
  return { rows, fills, closed, fees, mdd, bhMdd, high, trough, last,
    wins: closed.filter(x => x > 0).length, kitDays: rows.filter(x => x.kd).length,
    newsDays: rows.filter(x => x.count).length }
}
export function csv (r) {
  const lines = [['日期','开盘','收盘','MA5','MA20','KiT日期','上涨占比','窗口新闻数','文本极性强度','评分','收盘信号','理由','成交依据日','开盘成交','成交股数','费用','平仓盈亏','持股','资产','基准资产','回撤%']]
  for (const b of r.rows) lines.push([b.d,b.o,b.c,b.m5,b.m20,b.kd,b.prob,b.count,b.news,b.score,b.action,b.why,
    b.trade?.signal,b.trade?.type,b.trade?.units,b.trade?.fee,b.trade?.pnl,b.shares,b.equity,b.bench,b.dd])
  return '\ufeff' + lines.map(row => row.map(x => typeof x === 'number' ? +x.toFixed(8) : x).join(',')).join('\r\n')
}
