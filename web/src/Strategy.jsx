import React, { useEffect, useMemo, useRef, useState } from 'react'
import * as echarts from 'echarts'
import snapshot from './replay.json'
import { run, features, defaults, signed, csv } from './strategy.js'
import './strategy.css'

const history = features(snapshot)
const pct = x => x.toFixed(2) + '%'
const money = x => x.toLocaleString('zh-CN', {minimumFractionDigits:2, maximumFractionDigits:2})
const modes = {fusion:'均线 + KiT + 新闻',kit:'均线 + KiT',trend:'仅均线'}
const fields = [['entry','买入阈值',1,100],['exit','卖出阈值',0,99],['loss','止损 %',1,99],
  ['profit','止盈 %',1,300],['size','仓位上限 %',1,100],['cost','单边费率 bp',0,100]]
const colors = ['#48d8c1','#a0b2d0','#ff9376','#60a6ff']
const actionColor = a => a === '买入' ? colors[2] : a === '卖出' ? colors[3] : colors[0]
function Curve ({ rows, pick, selected }) {
  const ref = useRef()
  const inst = useRef()
  useEffect(() => {
    const el = ref.current
    const chart = inst.current = echarts.init(el)
    const tradeDots = type => rows.flatMap((b,i)=>b.trade?.type===type ? [[i,b.ret]] : [])
    chart.setOption({
      animation:false, grid:{left:56,right:24,top:17,bottom:35},
      tooltip:{trigger:'axis',confine:true,backgroundColor:'#101b2a',borderColor:'#2a4054',textStyle:{color:'#eaf3fb'},
        formatter: ps => {
          const row = rows[ps[0].dataIndex]
          return row.d + '　收盘 ' + row.c.toFixed(2) + '<br/>策略 ' + signed(row.ret) + '　持有 ' + signed(row.base) +
            '<br/>回撤 ' + pct(row.dd) + (row.trade ? '<br/>开盘' + row.trade.type + ' ' + row.trade.units + ' 股' : '') +
            '<br/>收盘' + row.action + ' · ' + row.score.toFixed(2) + ' 分'
        }},
      xAxis:{type:'category',boundaryGap:false,data:rows.map(b=>b.d),axisLine:{show:false},axisTick:{show:false},
        axisLabel:{color:'#92a6bf',hideOverlap:true,margin:13,formatter:v=>rows.length>65?v.slice(0,7):v.slice(5)}},
      yAxis:{type:'value',axisLabel:{color:'#92a6bf',formatter:'{value}%'},splitNumber:5,splitLine:{lineStyle:{color:'#223043'}}},
      series:[
        {type:'line',name:'策略',data:rows.map(x=>x.ret),showSymbol:false,lineStyle:{width:2.4,color:colors[0]},
          itemStyle:{color:colors[0]},areaStyle:{color:new echarts.graphic.LinearGradient(0,0,0,1,[{offset:0,color:'#23ccb334'},{offset:1,color:'#23ccb300'}])}},
        {type:'line',name:'买入持有',data:rows.map(x=>x.base),showSymbol:false,lineStyle:{width:1.7,color:colors[1],type:'dashed'},itemStyle:{color:colors[1]}},
        ...['买入','卖出'].map((name,i)=>({name,type:'scatter',data:tradeDots(name),symbol:'triangle',symbolRotate:i*180,
          symbolSize:12,z:6,tooltip:{show:false},itemStyle:{color:actionColor(name),opacity:1,borderWidth:1.2,borderColor:'#101929'}}))
      ]
    })
    chart.getZr().on('click', e=>{
      const pt=[e.offsetX,e.offsetY]
      if (chart.containPixel('grid',pt)) pick(chart.convertFromPixel({xAxisIndex:0},pt[0]))
    })
    const ro=new ResizeObserver(()=>chart.resize())
    ro.observe(el)
    return ()=>{ro.disconnect();chart.dispose()}
  },[rows,pick])
  useEffect(()=>{
    inst.current.setOption({series:[{markLine:{silent:true,symbol:'none',label:{show:false},lineStyle:{color:'#7991aa',type:'dotted'},
      data:[{xAxis:selected}]}}]})
  },[rows,selected])
  return <div ref={ref} className="s5curve" aria-label="累计收益率折线图，点击选择交易日" />
}
function Metric ({title,value,note,tint}) {
  return <div><small>{title}</small><strong style={{color:tint}}>{value}</strong><small>{note}</small></div>
}
export default function Strategy ({standalone=false}) {
  const [params,setParams]=useState(defaults)
  const [draft,setDraft]=useState(defaults)
  const [error,setError]=useState('')
  const [cursor,select]=useState(-1)
  const [view,setView]=useState('trades')
  const results=useMemo(()=>Object.fromEntries(Object.keys(modes).map(m=>[m,run(history,{...params,mode:m})])),[params])
  const r=results[params.mode], l=r.last, rows=r.rows
  const index=cursor<0 ? rows.length-1 : Math.min(rows.length-1,Math.max(0,Math.round(cursor)))
  const b=rows[index]
  const change=(k,v)=>setDraft(old=>({...old,[k]:v}))
  const apply=p=>{
    try {run(history,p);setParams({...p});setDraft(p);select(-1);setError('')} catch(e){setError(e.message)}
  }
  const download=()=>{
    const url=URL.createObjectURL(new Blob([csv(r)],{type:'text/csv;charset=utf-8'}))
    const a=document.createElement('a')
    a.href=url
    a.download='600809_'+params.mode+'_'+rows[0].d+'_'+l.d+'.csv'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(url),1000)
  }
  const marker=index>0 && rows[index-1].action==='买入' && !b.trade ? '仓位预算不足一手，买单未成交' : b.trade ? '开盘'+b.trade.type+' '+b.trade.units+' 股 · '+b.trade.price.toFixed(2)+' 元' : '开盘无成交'
  return <main className={'s5'+(standalone?' solo':'')}>
    <header><div><div className="s5kicker">A 股行情分析　/　阶段 05　　历史模拟</div>
      <h1>山西汾酒 <span>600809</span>　策略回测</h1></div>
      <div className="s5meta">{rows[0].d}　—　{l.d}　·　{rows.length} 个交易日<br/>新浪前复权日线　/　初始资金 100,000 元</div>
      <button onClick={download}>导出逐日账本 ↓</button>
    </header>
    <form onSubmit={e=>{e.preventDefault();apply(draft)}}>
      <label>策略模型<select value={draft.mode} onChange={e=>change('mode',e.target.value)}>
        {Object.entries(modes).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
      {['start','end'].map((k,i)=><label key={k}>{i?'结束日期':'开始日期'}<input required type="date" value={draft[k]} min={history[19].d} max={history.at(-1).d} onChange={e=>change(k,e.target.value)}/></label>)}
      {fields.map(([k,title,min,max])=><label key={k}>{title}<input required type="number" min={min} max={max} value={draft[k]} onChange={e=>change(k,e.target.value===''?'':Number(e.target.value))}/></label>)}
      <button type="submit" className="s5run">运行回测</button>
      <button type="button" onClick={()=>apply(defaults)}>重置</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {!error && JSON.stringify(draft)!==JSON.stringify(params) && <p>参数已改动，请运行回测以更新结果。</p>}
    <div className="s5metrics">
      <Metric title="策略累计收益" value={signed(l.ret)} tint={colors[0]} note={'期末 '+money(l.equity)+' 元'}/>
      <Metric title="同期买入持有" value={signed(l.base)} note={'基准回撤 '+pct(r.bhMdd)}/>
      <Metric title="相对基准" value={(l.ret-l.base>0?'+':'')+(l.ret-l.base).toFixed(2)} note="单位为百分点"/>
      <Metric title="最大回撤" value={pct(r.mdd)} tint="#ffb37a" note={r.trough?'谷底 '+r.trough:'区间内无回撤'}/>
      <Metric title="平仓胜率" value={r.closed.length?pct(100*r.wins/r.closed.length):'—'} note={r.wins+' 胜 / '+r.closed.length+' 笔已平仓'}/>
      <Metric title="累计交易费用" value={money(r.fees)} note={r.fills.length+' 次成交 · 单位元'}/>
    </div>
    <div className="s5grid">
      <section><div className="s5top"><h2>累计收益率</h2><div className="s5legend">
        <span>━ {modes[params.mode]}</span><span>┄ 买入持有</span><span>▲ 买入</span><span>▼ 卖出</span></div></div>
        <Curve rows={rows} pick={select} selected={index}/>
        <div className="s5slider"><button aria-label="前一日" disabled={index===0} onClick={()=>select(index-1)}>‹</button>
          <input type="range" aria-label="查看交易日" min={0} max={rows.length-1} value={index} onChange={e=>select(+e.target.value)}/>
          <button aria-label="后一日" disabled={index===rows.length-1} onClick={()=>select(index+1)}>›</button>
          <button onClick={()=>select(-1)}>到期末</button></div>
      </section>
      <section className="s5side">
        <div className="s5top"><h2>收盘决策</h2><span>{b.d}</span></div>
        <div className="s5decision"><strong style={{color:actionColor(b.action)}}>{b.action}</strong><b>{b.score.toFixed(2)} 分</b></div>
        <div className="s5reason">{b.why}</div>
        <dl>
          <dt>均线趋势 · MA5 / MA20</dt><dd>{b.trend.toFixed(2)}</dd>
          <dt>KiT · {b.kd||'无可用预测'}</dt><dd>{params.mode==='trend'?'停用':b.model.toFixed(2)}</dd>
          <dt>新闻 · 近 5 日 {b.count} 条</dt><dd>{params.mode==='fusion'?b.text.toFixed(2):'停用'}</dd>
          <dt>收盘价 / 持股</dt><dd>{b.c.toFixed(2)} / {b.shares} 股</dd>
        </dl>
        <div className="s5hint">{marker}<br/>{b.action==='观望'?'下一交易日无新委托':index===rows.length-1?'区间结束，信号尚未成交':'下个交易日开盘模拟'+b.action}</div>
      </section>
    </div>
    <section className="s5bottom">
      <div className="s5top"><div className="s5switch">{[['trades','成交明细'],['compare','策略对照'],['method','规则与风险']].map(([k,v])=>
        <button key={k} className={view===k?'active':''} onClick={()=>setView(k)}>{v}</button>)}</div>
        <span>可用数据　KiT {r.kitDays} 天　/　新闻 {r.newsDays} 天</span></div>
      {view==='trades' && <div className="s5scroll"><table><thead><tr>{['信号日','成交日','方向','开盘价','股数','费用 / 元','平仓盈亏 / 元','触发理由 · 点击查看信号日'].map(s=><th key={s}>{s}</th>)}</tr></thead>
        <tbody>{r.fills.slice().reverse().map(t=><tr key={t.d} onClick={()=>select(rows.findIndex(x=>x.d===t.signal))}>
          <td><button>{t.signal}</button></td><td>{t.d}</td><td style={{color:actionColor(t.type)}}>{t.type}</td>
          <td>{t.price.toFixed(2)}</td><td>{t.units}</td><td>{money(t.fee)}</td><td>{t.pnl==null?'—':money(t.pnl)}</td><td>{t.why}</td>
        </tr>)}</tbody></table>{!r.fills.length && <p>区间内没有成交。可检查入场阈值与可买手数。</p>}</div>}
      {view==='compare' && <div className="s5scroll"><table><thead><tr><th>相同参数与区间</th><th>累计收益</th><th>最大回撤</th><th>平仓笔数</th><th>交易费用 / 元</th></tr></thead>
        <tbody>{Object.entries(results).map(([m,z])=><tr key={m}><td>{modes[m]}</td><td>{signed(z.last.ret)}</td><td>{pct(z.mdd)}</td><td>{z.closed.length}</td><td>{money(z.fees)}</td></tr>)}
        <tr><td>买入持有</td><td>{signed(l.base)}</td><td>{pct(r.bhMdd)}</td><td>—</td><td>{money(Math.floor(1000/(rows[0].o*(1+params.cost/10000)))*100*rows[0].o*params.cost/10000)}</td></tr></tbody></table>
        <div className="s5hint">移除新闻后累计收益变化 {(results.kit.last.ret-results.fusion.last.ret).toFixed(2)} 个百分点。新闻覆盖稀疏，不能据此推断长期效果。</div></div>}
      {view==='method' && <div className="s5notes">
        <p>总分以 50 分起算，加上 30 × tanh[30 × (MA5 / MA20 − 1)]、30 × (KiT 上涨占比 − 0.5) 和 20 × 新闻加权值，限制在 0 至 100。分数不代表概率。</p>
        <p>空仓达到 {params.entry} 分买入，有仓跌至 {params.exit} 分卖出。相对开仓价收盘下跌 {params.loss}% 或上涨 {params.profit}% 时优先退出。其余时间观望，不加仓，不做空。</p>
        <p>收盘发信号，下一交易日开盘成交。按 100 股整手买入，两边各扣 {params.cost} bp（1 bp = 0.01%）。基准首日开盘买入，期末均按收盘市值计价。忽略滑点、停牌及涨跌停成交限制。</p>
        <p>阶段四的 KiT 预测从 2026-04-15 起使用，每个锚点含当日最多 20 个交易日。7 条新闻按归属日进入近 5 日窗口，按半衰期加权极性与强度的乘积。缺项贡献为零。</p>
        <p>最大回撤从初始资金或此前最高资产算起。止损按日收盘触发，隔夜跳空可能扩大损失。单股历史模拟仅用于课程实验。</p>
      </div>}
    </section>
    <footer>数据快照　2024-11-04 至 2026-12-22　·　前 19 日用于预热　·　末笔持仓按收盘价计值　·　仅供课程复盘</footer>
  </main>
}
