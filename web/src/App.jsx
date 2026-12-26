import Strategy from './Strategy.jsx'
import React, { useCallback, useEffect, useRef, useState } from 'react'
import { echarts, klineOption, compareOption, minuteOption, moneyflowOption, judgeOption } from './charts.js'

async function api (path) {
  const r = await fetch(path)
  if (!r.ok) {
    let msg = ''
    try { msg = (await r.json()).detail } catch (e) { msg = await r.text() }
    throw new Error(msg || ('HTTP ' + r.status))
  }
  return r.json()
}

export default function App () {
  const qs = new URLSearchParams(window.location.search)
  const initCode = /^\d{6}$/.test(qs.get('code') || '') ? qs.get('code') : '600809'
  const initTab = ['kline', 'minute', 'compare', 'money', 'news', 'judge', 'strategy'].includes(qs.get('tab')) ? qs.get('tab') : 'kline'

  const [input, setInput] = useState(initCode)
  const [code, setCode] = useState(initCode)
  const [days, setDays] = useState(250)
  const [tab, setTab] = useState(initTab)
  const replay = tab === 'strategy'
  const [opt, setOpt] = useState({ ma: true, boll: false, rsi: false })
  const [data, setData] = useState(null)
  const [cmp, setCmp] = useState(null)
  const [min, setMin] = useState(null)
  const [mf, setMf] = useState(null)
  const [an, setAn] = useState(null)
  const [bt, setBt] = useState(null)
  const [news, setNews] = useState(null)
  const [kw, setKw] = useState('')
  const [qKw, setQKw] = useState('')
  const [quote, setQuote] = useState(null)
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(false)
  const [sug, setSug] = useState([])

  const holder = useRef(null)
  const chart = useRef(null)

  useEffect(() => {
    if (!holder.current) return
    chart.current = echarts.init(holder.current, null, { renderer: 'canvas' })
    const onResize = () => chart.current && chart.current.resize()
    window.addEventListener('resize', onResize)
    return () => {
      window.removeEventListener('resize', onResize)
      chart.current && chart.current.dispose()
      chart.current = null
    }
  }, [])

  useEffect(() => {
    let alive = true
    setLoading(true)
    setErr('')
    if (replay) { setLoading(false); return }
    const q = `/api/kline?code=${code}&days=${days}`
    api(q)
      .then((d) => { if (alive) setData(d) })
      .catch((e) => { if (alive) { setData(null); setErr(String(e.message || e)) } })
      .finally(() => { if (alive) setLoading(false) })
    api(`/api/quote?code=${code}`)
      .then((d) => { if (alive) setQuote(d) })
      .catch(() => { if (alive) setQuote(null) })
    return () => { alive = false }
  }, [code, days, replay])

  useEffect(() => {
    if (tab !== 'minute') return
    let alive = true
    setLoading(true)
    setErr('')
    api(`/api/minute?code=${code}&period=1`)
      .then((d) => { if (alive) setMin(d) })
      .catch((e) => { if (alive) { setMin(null); setErr(String(e.message || e)) } })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [tab, code])

  useEffect(() => {
    if (tab !== 'money') return
    let alive = true
    setLoading(true)
    setErr('')
    api(`/api/moneyflow?code=${code}`)
      .then((d) => { if (alive) setMf(d) })
      .catch((e) => { if (alive) { setMf(null); setErr(String(e.message || e)) } })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [tab, code])

  useEffect(() => {
    if (tab !== 'compare') return
    let alive = true
    setLoading(true)
    setErr('')
    api(`/api/compare?code=${code}&days=120`)
      .then((d) => { if (alive) setCmp(d) })
      .catch((e) => { if (alive) { setCmp(null); setErr(String(e.message || e)) } })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [tab, code])

  useEffect(() => {
    if (tab !== 'news') return
    let alive = true
    setLoading(true)
    setErr('')
    api(`/api/news?code=${code}&q=${encodeURIComponent(qKw)}&limit=30`)
      .then((d) => { if (alive) setNews(d) })
      .catch((e) => { if (alive) { setNews(null); setErr(String(e.message || e)) } })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [tab, code, qKw])

  useEffect(() => {
    if (tab !== 'judge') return
    let alive = true
    setLoading(true)
    setErr('')
    const load1 = () => api(`/api/analysis?code=${code}&days=120`)
    load1()
      .catch(() => new Promise((res) => setTimeout(res, 4000)).then(load1))
      .then((d) => { if (alive) setAn(d) })
      .catch((e) => { if (alive) { setAn(null); setErr(String(e.message || e)) } })
      .finally(() => { if (alive) setLoading(false) })
    return () => { alive = false }
  }, [tab, code])

  useEffect(() => {
    if (tab !== 'judge') return
    let alive = true
    setBt(null)
    api(`/api/backtest?code=${code}&days=320`)
      .then((d) => { if (alive) setBt(d) })
      .catch(() => { if (alive) setBt(null) })
    return () => { alive = false }
  }, [tab, code])

  useEffect(() => {
    if (!chart.current) return
    if (tab !== 'strategy' && tab !== 'news') chart.current.resize()
    if (tab === 'kline' && data) chart.current.setOption(klineOption(data, opt), true)
    if (tab === 'compare' && cmp) chart.current.setOption(compareOption(cmp), true)
    if (tab === 'minute' && min) chart.current.setOption(minuteOption(min), true)
    if (tab === 'money' && mf) chart.current.setOption(moneyflowOption(mf), true)
    if (tab === 'judge' && an) chart.current.setOption(judgeOption(an), true)
  }, [data, cmp, min, mf, an, opt, tab])

  const onInput = useCallback((v) => {
    setInput(v)
    if (!/^\d{2,6}$/.test(v)) { setSug([]); return }
    clearTimeout(window.__st)
    window.__st = setTimeout(() => {
      api(`/api/search?q=${encodeURIComponent(v)}`).then((d) => setSug(d.items.slice(0, 8))).catch(() => setSug([]))
    }, 260)
  }, [])

  const submit = (c) => {
    const t = (c || input).trim()
    if (!/^\d{6}$/.test(t)) { setErr('请输入 6 位股票代码，例如 600809'); return }
    setSug([])
    setInput(t)
    if (t === code) { setDays((x) => x) } else setCode(t)
  }

  const meta = data && data.meta
  const last = data && data.bars[data.bars.length - 1]
  const ind = data && data.ind
  const tail = (arr) => { const v = arr && arr[arr.length - 1]; return v == null ? '-' : v }
  const fmt = (v, n = 2) => (v == null || v === '-' ? '-' : Number(v).toFixed(n))
  const fmtYi = (v) => (v == null ? '-' : (v / 1e8).toFixed(2))

  const pctCls = quote && quote.pct != null ? (quote.pct >= 0 ? 'up' : 'down') : ''

  return (
    <div className='shell'>
      <div className='topbar'>
        <div className='brand'>
          <div className='mark'>A</div>
          <div>
            <h1>A 股行情分析</h1>
            <span>K 线 · 资讯 · 场内外融合研判 · 策略回测</span>
          </div>
        </div>
        {tab !== 'strategy' && <div className='searchbox'>
          <input
            type='text'
            value={input}
            placeholder='输入股票代码 / 名称'
            onChange={(e) => onInput(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') submit() }}
          />
          <button className='primary' onClick={() => submit()}>加载</button>
          {sug.length > 0 && (
            <div className='suggest'>
              {sug.map((s) => (
                <div key={s.code} onClick={() => { setSug([]); setInput(s.code); setCode(s.code) }}>
                  <b>{s.name}</b><span>{s.code}</span>
                </div>
              ))}
            </div>
          )}
        </div>}
      </div>

      {err && <div className='errors'>{err}</div>}

      {tab !== 'strategy' && <div className='band'>
        <div className='q-item'>
          <div className='q-label'>标的</div>
          <div className='q-name'>{meta ? meta.name : (quote ? quote.name : '-')}</div>
          <div className='q-sub'>{code} · {meta ? meta.adjust : 'qfq'} 前复权</div>
        </div>
        <div className='q-item'>
          <div className='q-label'>最新价</div>
          <div className={`q-price ${pctCls}`}>{quote && quote.price != null ? quote.price : (last ? last.c : '-')}</div>
          <div className={`q-sub ${pctCls}`}>
            {quote && quote.pct != null ? `${quote.pct >= 0 ? '+' : ''}${quote.pct}%` : (meta ? '至 ' + meta.last : '')}
          </div>
        </div>
        <div className='q-item'>
          <div className='q-label'>成交</div>
          <div className='q-value'>{last ? (last.v / 10000).toFixed(2) : '-'}<span className='unit'> 万手</span></div>
          <div className='q-sub'>{last ? (last.a / 1e8).toFixed(2) + ' 亿元' : ''}</div>
        </div>
        <div className='q-item'>
          <div className='q-label'>指标</div>
          <div className='q-value'>RSI {fmt(tail(ind && ind.rsi14), 1)}</div>
          <div className='q-sub'>MACD {fmt(tail(ind && ind.macd))} · MA20 {fmt(tail(ind && ind.ma20))}</div>
        </div>
      </div>}

      <div className='toolbar'>
        <div className='tabs'>
          {[['kline', '日K'], ['minute', '分时'], ['compare', '大盘对比'], ['money', '资金'], ['news', '资讯'], ['judge', '研判'], ['strategy', '策略回测']].map(([k, label]) => (
            <button key={k} className={'tab' + (tab === k ? ' on' : '')} onClick={() => {
              setTab(k)
              const url = new URL(window.location.href)
              url.searchParams.set('tab', k)
              if (k === 'strategy') url.searchParams.delete('code')
              else url.searchParams.set('code', code)
              window.history.replaceState(null, '', url)
            }}>{label}</button>
          ))}
        </div>
        {tab !== 'strategy' && <><select value={days} onChange={(e) => setDays(Number(e.target.value))}>
          <option value={120}>近 120 日</option>
          <option value={250}>近 250 日</option>
          <option value={500}>近 500 日</option>
          <option value={1000}>近 1000 日</option>
        </select>
        <button className={'toggle' + (opt.ma ? ' on' : '')} onClick={() => setOpt({ ...opt, ma: !opt.ma })}>MA</button>
        <button className={'toggle' + (opt.boll ? ' on' : '')} onClick={() => setOpt({ ...opt, boll: !opt.boll })}>BOLL</button>
        <button className={'toggle' + (opt.rsi ? ' on' : '')} onClick={() => setOpt({ ...opt, rsi: !opt.rsi })}>RSI</button></>}
      </div>

      {tab === 'strategy' && <Strategy />}
      <div className={'chart-wrap' + (tab === 'compare' || tab === 'judge' ? ' compact' : '')} style={tab === 'news' || tab === 'strategy' ? { display: 'none' } : undefined}>
        <div ref={holder} style={{ width: '100%', height: '100%' }} />
        {loading && <div className='spin'>数据加载中…</div>}
      </div>

      {tab === 'kline' && data && (
        <div className='sig-list'>
          {data.signals.length === 0 && <span className='chip'>区间内无涨停/跌停/异常放量事件</span>}
          {data.signals.slice(-8).reverse().map((s, i) => (
            <span key={i} className={'chip ' + (s.type === 'limit_up' ? 'lu' : s.type === 'limit_down' ? 'ld' : 'vol')}>
              {s.d} {s.text}
            </span>
          ))}
        </div>
      )}

      {tab === 'compare' && cmp && (
        <div className='sig-list'>
          <span className='chip'>{cmp.meta.name} 区间收益 {cmp.meta.stock_ret}%</span>
          <span className='chip'>沪深300 {cmp.meta.index_ret}%</span>
          <span className='chip'>相关系数 {cmp.meta.corr}</span>
          <span className='chip'>Beta {cmp.meta.beta}</span>
        </div>
      )}

      {tab === 'money' && mf && (
        <div className='sig-list'>
          <span className={'chip ' + (mf.net != null && mf.net >= 0 ? 'lu' : 'ld')}>净额 {fmtYi(mf.net)} 亿</span>
          <span className='chip'>流入 {fmtYi(mf.in_amt)} 亿</span>
          <span className='chip'>流出 {fmtYi(mf.out_amt)} 亿</span>
          <span className='chip'>成交额 {fmtYi(mf.amount)} 亿</span>
          <span className='chip'>换手率 {fmt(mf.turnover)}%</span>
        </div>
      )}

      {tab === 'judge' && an && (
        <div className='judge'>
          <div className='score-row'>
            <div className='score-card main'>
              <div className='score-k'>P_fusion · 20 日上行概率</div>
              <div className={'score-v ' + (an.fusion.P_fusion >= 0.5 ? 'up' : 'down')}>
                {(an.fusion.P_fusion * 100).toFixed(1)}<span className='unit'> %</span>
              </div>
              <div className='score-sub'>sigmoid[{(an.fusion.vol_gate).toFixed(2)}×({an.fusion.Z_in}+{an.fusion.Z_ext})] = {an.fusion.Z}</div>
            </div>
            <div className='score-card'>
              <div className='score-k'>四象限</div>
              <div className='score-v'>{an.fusion.quadrant}</div>
              <div className='score-sub'>{an.quad_text}</div>
            </div>
            <div className='score-card'>
              <div className='score-k'>Z_in 场内</div>
              <div className={'score-v ' + (an.fusion.Z_in >= 0 ? 'up' : 'down')}>{an.fusion.Z_in}</div>
              <div className='score-sub'>t 统计量 {an.fusion.t_stat} · 波动比 {an.fusion.vol_ratio}</div>
            </div>
            <div className='score-card'>
              <div className='score-k'>Z_ext 场外</div>
              <div className={'score-v ' + (an.fusion.Z_ext >= 0 ? 'up' : 'down')}>{an.fusion.Z_ext}</div>
              <div className='score-sub'>S {an.news_feat.S_ext} · I {an.news_feat.I_ext} · D {an.news_feat.D_ext}</div>
            </div>
          </div>

          <div className='block-h'>场内 · {an.paths.N} 条候选路径的五个统计量（L={an.paths.L}）
            <span className={'eng ' + (an.path_engine === 'KiT-284M' ? 'eng-kit' : 'eng-boot')}>
              {an.path_engine === 'KiT-284M'
                ? `KiT-284M 真实生成 · ${an.kit?.k_paths} 路径 / ${an.kit?.steps} 步 / ${an.kit?.precision}`
                : 'bootstrap 替身（该标的不在 KiT 3914 只词表内）'}
            </span>
          </div>
          <div className='kv-row'>
            {[['μ_ret 区间均值', an.paths.mu_ret, 4], ['σ_vol 区间波动', an.paths.sigma_vol, 4],
              ['P_up 上行占比', an.paths.p_up, 3], ['q05 悲观分位', an.paths.q05, 3],
              ['q95 乐观分位', an.paths.q95, 3]].map(([k, v, n]) => (
                <div className='kv' key={k}>
                  <div className='kv-k'>{k}</div>
                  <div className={'kv-v ' + (v >= 0 ? 'up' : 'down')}>{Number(v).toFixed(n)}</div>
                </div>
              ))}
          </div>

          <div className='block-h'>场外 · 窗口特征 u_win（锚点前 5 个交易日，按半衰期衰减）</div>
          <div className='kv-row'>
            {[['S_ext 净极性', an.news_feat.S_ext], ['I_ext 强度', an.news_feat.I_ext],
              ['D_ext 分歧度', an.news_feat.D_ext], ['窗口新闻数', an.news_feat.n],
              ['权重和', an.news_feat.w_sum]].map(([k, v]) => (
                <div className='kv' key={k}>
                  <div className='kv-k'>{k}</div>
                  <div className='kv-v'>{v}</div>
                </div>
              ))}
          </div>

          <div className='judge-two'>
            <div className='debate bull'>
              <div className='debate-h'>多头分析师</div>
              {an.debate.bull.map((t, i) => <div className='debate-li' key={i}>＋ {t}</div>)}
            </div>
            <div className='debate bear'>
              <div className='debate-h'>空头分析师</div>
              {an.debate.bear.map((t, i) => <div className='debate-li' key={i}>－ {t}</div>)}
            </div>
          </div>
          {an.debate.referee && <div className='verdict'>风控裁判 · {an.debate.referee}</div>}

          <div className='block-h'>事件 → 股价异动（锚点对齐 + 盘面 σ 异常）</div>
          <table className='ev-table'>
            <thead>
              <tr>
                <th>交易日</th><th>事件</th><th>标签</th><th>极性</th><th>强度</th>
                <th>半衰期</th><th>当日%</th><th>次日%</th><th>z_gap</th><th>z_body</th><th>z_vol</th><th>命中</th>
              </tr>
            </thead>
            <tbody>
              {an.events.map((e, i) => (
                <tr key={i}>
                  <td className='dim'>{e.d}</td>
                  <td className='ev-title'>{e.url ? <a href={e.url} target='_blank' rel='noreferrer'>{e.title}</a> : e.title}</td>
                  <td className='dim'>{(e.events || []).join('/')}</td>
                  <td className={e.polc >= 0 ? 'up' : 'down'}>{e.polc}</td>
                  <td className='dim'>{e.I}</td>
                  <td className='dim'>{e.hl}日</td>
                  <td className={e.pct == null ? 'dim' : e.pct >= 0 ? 'up' : 'down'}>{e.pct == null ? '-' : e.pct}</td>
                  <td className={e.next_pct == null ? 'dim' : e.next_pct >= 0 ? 'up' : 'down'}>{e.next_pct == null ? '-' : e.next_pct}</td>
                  <td className='dim'>{e.z_gap == null ? '-' : e.z_gap}</td>
                  <td className='dim'>{e.z_body == null ? '-' : e.z_body}</td>
                  <td className='dim'>{e.z_vol == null ? '-' : e.z_vol}</td>
                  <td className='dim'>{e.tag_hit == null || !e.tag_n || e.tag_n < 2 ? '-' : `${(e.tag_hit * 100).toFixed(0)}%/${e.tag_n}`}</td>
                </tr>
              ))}
            </tbody>
          </table>

          <div className='block-h'>对照实验 · 滚动时间切分（只用新闻 / 只用盘面 / 两者都用）</div>
          {bt && bt.result ? (
            <table className='ev-table bt-table'>
              <thead>
                <tr><th>预测窗口</th><th>只用新闻 AUC</th><th>只用盘面 AUC</th><th>两者都用 AUC</th><th>样本</th></tr>
              </thead>
              <tbody>
                {['H1', 'H5', 'H10'].filter((k) => bt.result[k]).map((k) => (
                  <tr key={k}>
                    <td className='dim'>{k.replace('H', '未来 ')} 日</td>
                    <td>{bt.result[k].news_only.auc}</td>
                    <td>{bt.result[k].panel_only.auc}</td>
                    <td className='up'>{bt.result[k].fusion.auc}</td>
                    <td className='dim'>{bt.result[k].fusion.n}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : <div className='kv-sub'>对照实验计算中…（约 2 秒）</div>}
          {bt && bt.news_coverage && (
            <div className='kv-sub'>
              新闻覆盖 {bt.news_coverage.days}/{bt.samples} 个交易日（{bt.news_coverage.ratio * 100}%）·
              事件窗平均绝对日收益 {bt.news_coverage.mean_abs_ret_1d}% ·
              模型 Ridge(λ=1) 逐日重训，特征按训练段标准化
            </div>
          )}

          <div className='block-h'>场内外综合分析（LLM 自动生成）</div>
          <div className='report'>
            {an.report.paragraphs.map((p, i) => <p key={i}>{p}</p>)}
          </div>
          <div className='judge-meta'>
            模型 <b>{an.meta.llm_model}</b> · LLM 调用 <b>{an.meta.llm_calls}</b> 次 ·
            打分 <b>{an.meta.scored}</b> 条（缓存命中 {an.meta.llm_cached}）·
            资讯原始 {an.meta.news_raw} → 去重 {an.meta.news_kept} 条 ·
            锚点 {an.meta.anchor} · 丢弃锚点后 {an.meta.dropped_future} 条 ·
            生成于 {an.meta.as_of}
          </div>
        </div>
      )}      {tab === 'judge' && !an && loading && (
        <div className='sig-list'><span className='chip'>研判生成中（首次约 60--90 秒）...</span></div>
      )}
      {tab === 'judge' && !an && !loading && (
        <div className='sig-list'><span className='chip'>研判生成失败，请稍后重试</span></div>
      )}

      {tab === 'news' && news && (
        <div className='news'>
          <div className='news-search'>
            <input
              type='text'
              value={kw}
              placeholder='按关键词筛选资讯，如 白酒 / 出口 / 高管'
              onChange={(e) => setKw(e.target.value)}
              onKeyDown={(e) => { if (e.key === 'Enter') setQKw(kw.trim()) }}
            />
            <button className='primary' onClick={() => setQKw(kw.trim())}>筛选</button>
          </div>
          <div className='news-meta'>
            源 {Object.entries(news.meta.sources || {}).map(([k, v]) => `${k}(${v}条)`).join(' + ')} ·
            原始 <b>{news.meta.raw}</b> 条 → 完全重复 <b>{news.meta.dup_exact}</b> ·
            近似重复 <b>{news.meta.dup_near}</b> → 去重后 <b>{news.meta.kept}</b> 条
            {news.meta.raw > 0 && <span> · 去重率 <b>{(((news.meta.raw - news.meta.kept) / news.meta.raw) * 100).toFixed(1)}%</b></span>}
            {news.meta.keyword ? <span> · 与「{news.meta.keyword}」相关 {news.meta.rel}/{news.meta.shown}</span> : null}
            <span> · 抓取于 {news.meta.fetched_at}</span>
          </div>
          {news.items.map((n, i) => (
            <div className='news-item' key={i}>
              <div className='news-title'>
                {n.url ? <a href={n.url} target='_blank' rel='noreferrer'>{n.title}</a> : n.title}
              </div>
              <div className='news-sub'>
                {n.pub} · {n.site} · {n.src} · {n.n_chars ? `清洗后 ${n.n_chars} 字` : '正文为表格噪声，已丢弃'}
              </div>
              {n.summary && <div className='news-body'>{n.summary}</div>}
            </div>
          ))}
        </div>
      )}
      {tab === 'news' && !news && !loading && (
        <div className='sig-list'><span className='chip'>暂无资讯，稍后重试</span></div>
      )}

      <div className='foot' style={replay ? {display:'none'} : undefined}>
        <span>数据源 <b>{meta ? meta.source : '—'}</b>（新浪 / 东财双源）</span>
        <span className='sep'>|</span>
        <span>前复权 <b>qfq</b></span>
        <span className='sep'>|</span>
        <span>成交量 <b>手</b></span>
        <span className='sep'>|</span>
        <span>MA 简单均线 · MACD(12,26,9) 柱=2×(DIF−DEA) · RSI14 Wilder · BOLL(20,2)</span>
        <span className='sep'>|</span>
        <span>教学演示，不构成投资建议</span>
      </div>
    </div>
  )
}
