"""Only export data observable at the close. Run with Python 3 from any directory."""
import csv
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / 'kit/kitdata'
source = json.loads((DATA / '600809_kline.json').read_text(encoding='utf8'))
bars = [{k: row[k] for k in ('d', 'o', 'c')} for row in source['bars']]
assert len(bars) == 520 and all(a['d'] < b['d'] for a, b in zip(bars, bars[1:]))
assert all(x['o'] > 0 and x['c'] > 0 for x in bars)
kit = {}
with (DATA / 'kit_vs_bootstrap_600809.csv').open(encoding='utf-8-sig') as f:
    for r in csv.DictReader(f):
        # Exclude anchors before the train260410 checkpoint cutoff. Never read actual returns.
        if r['date'] > '2026-04-10':
            kit[r['date']] = float(r['kit_p_up'])
live = json.loads((ROOT / 'server/data/kit_cache/600809.json').read_text(encoding='utf8'))
assert live['anchor'] == bars[-1]['d'] and live['code'] == '600809.SH'
kit[live['anchor']] = live['stats']['p_up']
# Table 5 of the existing walkthrough lists aligned trading days (not raw publication dates).
events = []
for line in (ROOT / 'report4/detail_kit.tex').read_text(encoding='utf8').splitlines():
    if line.strip().startswith('2026-12-') and line.count(' & ') == 10:
        d, title, _, polarity, intensity, half, *_ = line.strip().split(' & ')
        events.append(dict(d=d, title=title.replace(r'\%', '%'), p=float(polarity),
                           intensity=float(intensity), half=int(half)))
assert len(events) == 7 and len(kit) == 9
assert set(kit).union(e['d'] for e in events) <= {b['d'] for b in bars}
out = ROOT / 'web/src/replay.json'
out.write_text(json.dumps(dict(meta=source['meta'], bars=bars, kit=kit, events=events),
                          ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf8')
print(out, 'bars:', len(bars), 'anchors:', len(kit), 'events:', len(events))
