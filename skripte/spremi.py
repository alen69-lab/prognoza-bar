#!/usr/bin/env python3
"""Arhiva: razvrstava izlaz/sirovo.json u docs/data.

  docs/data/forecast/latest.json   trenutna prognoza (stranica je čita)
  docs/data/runs/<vrijeme>.json    snimak proračuna (šanse ansambla za 0,2/1/5/10 mm, dnevne vrijednosti modela;
                                   vjerovatnoca.py dopisuje kombinovanu šansu i suve prozore)
  docs/data/pairs/<dan>.json       novi kompletni dani za Bar (mjerenja + prognoze), postojeći se ne mijenjaju
  docs/data/rpairs/<dan>.json      novi dani za 6 susjednih stanica (padavine)
  docs/data/index/runs.json        zadnjih 8 snimaka, za stranicu
"""
import glob, json, os

OUT = os.environ.get('PROGNOZA_OUT', 'izlaz')
DATA = os.environ.get('PROGNOZA_DATA', 'docs/data')
for sub in ('forecast', 'runs', 'pairs', 'rpairs', 'index'):
    os.makedirs(os.path.join(DATA, sub), exist_ok=True)

d = json.loads(open(os.path.join(OUT, 'sirovo.json'), encoding='utf-8').read())
assert d.get('gen') and d.get('H') and d.get('D'), 'neispravan rezultat preuzimanja'
Z = d.get('Z') or {}
pairs = Z.pop('pairs', None) or {}
rpairs = Z.pop('rpairs', None) or {}
dump = lambda obj, path: json.dump(obj, open(path, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
# meteo.co.me did not answer: keep the ZHMS part of the previous page data (verification, warnings, official text),
# marked with the time it came from. Measurements carry their own times and the page shows only fresh ones.
if not (Z.get('obs') or Z.get('now') or Z.get('fc')):
    try:
        old = json.load(open(os.path.join(DATA, 'forecast', 'latest.json'), encoding='utf-8'))
        oz = {k: v for k, v in (old.get('Z') or {}).items() if k not in ('pairs', 'rpairs')}
        if oz:
            oz['iz'] = oz.get('iz') or old.get('gen')
            Z = d['Z'] = {**oz, **Z}
            for k in ('zhms_wrf_gfs', 'zhms_wrf_ecmwf'):  # WRF columns are aligned to the old hours: dropped
                (d.get('H') or {}).get('z', {}).pop(k, None)
    except Exception:
        pass

dump(d, os.path.join(DATA, 'forecast', 'latest.json'))

MD, D = d['MD'], d['D']
snap = {'gen': d['gen'], 'date': D['date'][:10], 'pr1': D['pr1'][:10], 'p50': D['p50'][:10], 'd': MD['date'][1:6],
        **{k: D[k][:10] for k in ('pr02', 'pr5', 'pr10', 'p90', 'mean') if isinstance(D.get(k), list)},
        'm': {m: {'P': v['P'][1:6], 'TX': v['TX'][1:6], 'TN': v['TN'][1:6]} for m, v in MD['m'].items()}}
if isinstance(D.get('src'), dict):
    snap['src'] = {k: v.get('pr1', [])[:10] for k, v in D['src'].items() if isinstance(v, dict)}
rid = d['gen'][:16].replace(':', '-')
dump(snap, os.path.join(DATA, 'runs', rid + '.json'))

# pairs written with the old hour rule (no "sat" field) are corrected once
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import zhms_sat
zhms_sat.ispravi()

new = []
for day, rec in sorted(pairs.items()):
    p = os.path.join(DATA, 'pairs', day + '.json')
    if not os.path.exists(p):
        dump(rec, p); new.append(day)
rnew = []
last = max(rpairs) if rpairs else None
for day, rec in sorted(rpairs.items()):
    p = os.path.join(DATA, 'rpairs', day + '.json')
    # dan se upisuje kad ga imaju svih 6 stanica, ili kad više nije najnoviji
    if not os.path.exists(p) and (len(rec.get('st', {})) >= 6 or day < last):
        dump(rec, p); rnew.append(day)

runs = []
for f in glob.glob(os.path.join(DATA, 'runs', '*.json')):
    try:
        runs.append(json.load(open(f, encoding='utf-8')))
    except Exception:
        pass
runs.sort(key=lambda r: r.get('gen', ''), reverse=True)
dump(runs[:8], os.path.join(DATA, 'index', 'runs.json'))
print(f'proračun {rid}; novi dani Bar: {", ".join(new) or "nema"}; novi dani stanice: {", ".join(rnew) or "nema"}; '
      f'arhiva {len(glob.glob(os.path.join(DATA, "pairs", "*.json")))} dana')
