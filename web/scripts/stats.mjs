import fs from 'node:fs'
import {features,run,defaults,csv} from '../src/strategy.js'
const data = features(JSON.parse(fs.readFileSync(new URL('../src/replay.json',import.meta.url))))
const dir = new URL('../../report5/',import.meta.url)
const table = {}
for (const [name,patch] of Object.entries({fusion:{},trend:{mode:'trend'},kit:{mode:'kit'},half:{size:50},free:{cost:0},last:{start:'2026-01-01'},first:{end:'2025-12-31'}})) {
  const r = run(data,{...defaults,...patch})
  const {last:l}=r
  table[name]=[l.ret,l.base,r.mdd,r.bhMdd,r.wins,r.closed.length,r.fees,l.equity,l.shares,r.kitDays,r.newsDays].map(x=>+x.toFixed(4))
  if (name==='fusion') {
    console.log(r.high,r.trough,l.action,l.why,l.score,l.text,r.fills.length)
    console.log(r.fills.map(f=>[f.d,f.type,f.why,f.price,f.pnl?.toFixed(1)].join(' ')).join('\n'))
    fs.writeFileSync(new URL('ledger.csv',dir),csv(r))
  }
}
console.table(table)
fs.writeFileSync(new URL('summary.json',dir),JSON.stringify({defaults,columns:['return_pct','hold_pct','max_drawdown_pct','hold_max_drawdown_pct','wins','closed','cost','equity','shares','kit_days','news_days'],table},null,2))
