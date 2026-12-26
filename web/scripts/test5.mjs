import test from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import {run,features,defaults,initial,csv} from '../src/strategy.js'
const src=JSON.parse(fs.readFileSync(new URL('../src/replay.json',import.meta.url)))
const data=features(src), sim=run(data)
const near=(a,b)=>assert.ok(Math.abs(a-b)<1e-6, a+' != '+b)
test('冻结样本与数据覆盖',()=>{
  assert.deepEqual([src.bars.length,sim.rows.length,sim.kitDays,sim.newsDays],[520,478,161,9])
  for(const b of data) if(b.kd) assert.ok(b.kd<='2026-12-22' && b.kd>'2026-04-10' && b.kd<=b.d)
  assert.equal(data.at(-1).count,6)
})
test('截断未来行情、新闻、模型后，前缀信号和成交不变',()=>{
  for(const i of [25,112,309,440,470,476]) {
    const end=sim.rows[i].d
    const cut=features({bars:src.bars.filter(x=>x.d<=end),events:src.events.filter(x=>x.d<=end),
      kit:Object.fromEntries(Object.entries(src.kit).filter(([k])=>k<=end))})
    assert.deepEqual(run(cut,{...defaults,end}).rows,sim.rows.slice(0,i+1))
  }
})
test('次日开盘执行，整手，现金与股数独立对账',()=>{
  let cash=initial,n=0,peak=initial,dd=0
  for (const [i,b] of sim.rows.entries()) {
    const t=b.trade
    if(t){
      assert.equal(t.type,sim.rows[i-1].action)
      assert.equal(t.signal,sim.rows[i-1].d)
      assert.ok(t.signal<t.d && t.price===b.o && t.units%100===0)
      const delta=(t.type==='买入'?1:-1)*t.units
      n+=delta
      cash-=delta*b.o+Math.abs(delta)*b.o*.001
    }
    assert.ok(cash>=-1e-7 && n>=0)
    near(cash+n*b.c,b.equity)
    peak=Math.max(peak,b.equity)
    dd=Math.max(dd,100*(peak-b.equity)/peak)
  }
  near(dd,sim.mdd)
  near(sim.last.equity,116474.683)
  assert.equal(csv(sim).split('\r\n').length,479)
})
test('止损、止盈与尾日未成交',()=>{
  for(const [d,why] of [['2026-02-24','止损'],['2026-12-07','止盈']]){
    const r=run(data,{...defaults,end:d})
    assert.equal(r.last.action,'卖出')
    assert.ok(r.last.why.includes(why) && r.last.shares>0 && !r.last.trade)
  }
})
test('无交易时不虚报胜率，过低仓位不会融资买入',()=>{
  for(const cfg of [{entry:100},{size:1}]){
    const r=run(data,{...defaults,...cfg})
    assert.equal(r.closed.length,0)
    assert.equal(r.last.equity,initial)
    assert.equal(r.fees,0)
  }
})
test('成本扣除、基准和消融',()=>{
  const free=run(data,{...defaults,cost:0})
  assert.ok(free.last.ret>sim.last.ret)
  near(sim.last.bench,initial+500*(151.8-168.46*1.001))
  const kit=run(data,{...defaults,mode:'kit'})
  assert.deepEqual(kit.fills.map(t=>t.d),sim.fills.map(t=>t.d))
  assert.notEqual(kit.last.score,sim.last.score)
})
test('输入边界',()=>{
  for(const cfg of [{entry:40},{cost:-1},{loss:0},{start:'2024-11-05'},{start:'2026-12-22'},{end:'2024-12-01'}])
    assert.throws(()=>run(data,{...defaults,...cfg}))
})
