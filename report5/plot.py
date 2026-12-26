"""Run after node web/scripts/stats.mjs. Requires matplotlib."""
from pathlib import Path
import csv
from datetime import date
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.dates as md
from matplotlib.font_manager import FontProperties

root = Path(__file__).resolve().parent
font = FontProperties(fname=str(root.parents[1]/'北京邮电大学-多模态机器学习-报告模板/SimHei.ttf')) if (root.parents[1]/'北京邮电大学-多模态机器学习-报告模板/SimHei.ttf').exists() else FontProperties(family=['SimHei','Microsoft YaHei','Noto Sans CJK SC'])
with (root/'ledger.csv').open(encoding='utf-8-sig') as f:
    rows=list(csv.DictReader(f))
x=[date.fromisoformat(r['日期']) for r in rows]
def field(k):
    return [float(r[k])/1000-100 for r in rows]
y=field('资产')
fig,ax=plt.subplots(figsize=(9.5,2.7))
ax.axhline(0,c='#9AAFC3',lw=.8)
ax.plot(x,y,c='#007D76',lw=1.6,label='融合策略')
ax.plot(x,field('基准资产'),c='#667D9C',lw=1.3,ls='--',label='买入持有')
for side,c,m in [('买入','#C95332','^'),('卖出','#2555A0','v')]:
    idx=[i for i,r in enumerate(rows) if r['开盘成交']==side]
    ax.scatter([x[i] for i in idx],[y[i] for i in idx],marker=m,s=33,c=c,zorder=3,label=side)
ax.set_ylim(-42,35)
ax.set_xlim(x[0],x[-1])
ax.set_yticks([-40,-20,0,20],['−40%','−20%','0%','20%'])
ax.set_xticks([date(a,b,1) for a in [2025,2026] for b in [2,5,8,11]])
ax.xaxis.set_major_formatter(md.DateFormatter('%Y-%m'))
ax.spines[:].set_visible(False)
ax.grid(axis='y',color='#dce5ea',lw=.7)
ax.tick_params(axis='both',labelsize=10,length=0,pad=5,colors='#324d63')
ax.legend(loc='lower left',prop=font,ncol=4,frameon=False)
fig.tight_layout(pad=.3)
fig.savefig(root/'curve.png',dpi=240)
