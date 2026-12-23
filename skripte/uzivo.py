#!/usr/bin/env python3
"""Satni posao, poslije preuzmi.py uzivo. Ništa ne šalje na telefon.

  arhiva/zivo/<godina>/<dan>.json        posljednja mjerenja ZHMS za Bar i 6 stanica, redovi kakve daje aws_m.php
                                         (vrijeme, temperatura, kiša, vjetar, smjer, udar); svaki sat
  arhiva/mjerenja/<stanica>/<mjesec>.json  sve satne serije koje ZHMS daje za stanicu (temperatura, vlažnost, kiša,
                                         vjetar i ostalo), vremena u UTC kako ih ZHMS daje; spaja se najviše svakih
                                         6 sati jer ZHMS drži 12 dana unazad. Vrijednosti se ne brišu: kontrola
                                         kvaliteta samo označava sumnjive (qc), a izmjene ZHMS-a se broje.
  docs/data/now.json                     stanje sada za stranicu i procjena kiše u Baru za naredna 3 sata
"""
import datetime, json, math, os, sys
from zoneinfo import ZoneInfo

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from skoro import nc_features, COAST

TZ = ZoneInfo('Europe/Podgorica')
UTC = datetime.timezone.utc
ROOT = os.path.dirname(HERE)
ARH = os.environ.get('PROGNOZA_ARHIVA', os.path.join(ROOT, 'arhiva'))
OUT = os.environ.get('PROGNOZA_OUT', 'izlaz')
DATA = os.environ.get('PROGNOZA_DATA', 'docs/data')
now = datetime.datetime.now(TZ)
ST = {'02BAR010': 'Bar', '02VIRP20': 'Virpazar', '02ULCN10': 'Ulcinj', '02BUDV20': 'Budva', '02CTNJ10': 'Cetinje',
      '02PDGR10': 'Podgorica', '02HNOV10': 'Herceg Novi'}
MODELS = ['ecmwf_ifs', 'icon_eu', 'italia_meteo_arpae_icon_2i', 'dmi_harmonie_arome_europe',
          'meteofrance_arpege_europe', 'ukmo_global_deterministic_10km', 'gfs_global']
QC = {'T': (-25, 45, 8), 'H': (1, 100, None), 'RR': (0, 100, None), 'BRV': (0, 60, None)}  # min, max, largest jump per hour


def jload(p):
    try:
        return json.load(open(p, encoding='utf-8'))
    except Exception:
        return None


def jdump(obj, p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(obj, open(p, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)


def num(x):
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


U = jload(os.path.join(OUT, 'uzivo.json'))
if not U:
    sys.exit('nema izlaz/uzivo.json')
S = U.get('st') or {}

# 1) latest readings, every hour
rows = [r for rr in (U.get('pos') or {}).values() for r in (rr or []) if isinstance(r, list) and r and r[0] in ST]
lp = os.path.join(ARH, 'zivo', now.strftime('%Y'), now.date().isoformat() + '.json')
arch = jload(lp) or {'d': now.date().isoformat(), 'kolone': 'red iz aws_m.php bez šifre: naziv, ..., vrijeme, T °C, kiša mm, vjetar m/s, smjer (1/32 kruga), udar m/s, ...', 'st': {}}
for r in rows:
    if len(r) > 3 and r[3]:
        arch['st'].setdefault(r[0], {})[str(r[3])] = r[1:]
jdump(arch, lp)


# 2) hourly series into the monthly archive (at most every 6 hours, ZHMS keeps 12 days)
def qc_flags(key, vals):
    base = key.split('.')[-1]
    if base not in QC:
        return {}
    lo, hi, jump = QC[base]
    fl, prev, run = {}, None, 0
    for i, v in enumerate(vals):
        if v is None:
            prev, run = None, 0
            continue
        if v < lo or v > hi:
            fl[str(i)] = 'van opsega'
        elif jump and prev is not None and abs(v - prev) > jump:
            fl[str(i)] = 'skok'
        run = run + 1 if prev is not None and v == prev else 0
        if base == 'T' and run >= 12:
            fl[str(i)] = 'ista vrijednost 12 h'
        prev = v
    return fl


def merge_obs():
    files, changed = {}, 0
    for c, s in S.items():
        if c not in ST:
            continue
        for g, keys in (s.get('raw') or {}).items():
            for k, arr in keys.items():
                for ms, v in arr:
                    t = datetime.datetime.fromtimestamp(ms / 1000, UTC)
                    mk = t.strftime('%Y-%m')
                    fp = os.path.join(ARH, 'mjerenja', c, mk + '.json')
                    if fp not in files:
                        t0 = t.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                        files[fp] = jload(fp) or {'stanica': c, 'naziv': ST[c], 'mjesec': mk, 't0': t0.strftime('%Y-%m-%dT%H:%MZ'),
                                                  'vrijeme': 'UTC, vrijeme kako ga ZHMS daje uz vrijednost (aws-graph.php); stvarni kraj sata je 2 h ranije, vidi skripte/zhms_sat.py',
                                                  'serije': {}, 'qc': {}, 'izmjene': 0}
                    f = files[fp]
                    t0 = datetime.datetime.fromisoformat(f['t0'].replace('Z', '+00:00'))
                    i = int(round((t - t0).total_seconds() / 3600))
                    ser = f['serije'].setdefault(f'{g}.{k}', [None] * 745)
                    if i < 0 or i >= len(ser) or v is None:
                        continue
                    if ser[i] is None:
                        ser[i] = v
                    elif ser[i] != v:
                        ser[i] = v
                        f['izmjene'] += 1
                        changed += 1
    for fp, f in files.items():
        t0 = datetime.datetime.fromisoformat(f['t0'].replace('Z', '+00:00'))
        f['qc'] = {k: fl for k, v in f['serije'].items() if (fl := qc_flags(k, v))}
        idx = sorted({i for v in f['serije'].values() for i, x in enumerate(v) if x is not None})
        if idx:
            f['prvi'] = (t0 + datetime.timedelta(hours=idx[0])).strftime('%Y-%m-%dT%H:%MZ')
            f['posljednji'] = (t0 + datetime.timedelta(hours=idx[-1])).strftime('%Y-%m-%dT%H:%MZ')
        jdump(f, fp)
    return len(files), changed


sp = os.path.join(ARH, '_stanje_mjerenja.json')
st = jload(sp) or {}
last = st.get('spojeno')
due = not last or (datetime.datetime.now(UTC) - datetime.datetime.fromisoformat(last)).total_seconds() > 5.5 * 3600 or os.environ.get('PROGNOZA_SPOJI')
merged = None
if due and S:
    merged = merge_obs()
    st['spojeno'] = datetime.datetime.now(UTC).isoformat(timespec='minutes')
    jdump(st, sp)


# 3) state now and rain in the next 3 hours (shown on the page only)
def series(c):
    s = S.get(c) or {}
    return dict(zip(s.get('time') or [], s.get('P') or []))


def sums(c, keys):
    p = series(c)
    v = [p.get(k) for k in keys]
    return None if any(x is None for x in v) else round(sum(v), 1)


def shift(k, h):
    return (datetime.datetime.fromisoformat(k) + datetime.timedelta(hours=h)).strftime('%Y-%m-%dT%H:00')


bar = S.get('02BAR010') or {}
bt = [k for k, v in zip(bar.get('time') or [], bar.get('P') or []) if v is not None]
t = bt[-1] if bt else None
out = {'gen': U.get('gen'), 't': t, 'errs': U.get('errs') or []}
pos = next((r for r in rows if r[0] == '02BAR010'), None)
if pos:
    out['bar_sada'] = {'t': pos[3] if len(pos) > 3 else None, 'T': num(pos[4]) if len(pos) > 4 else None,
                       'RR': num(pos[5]) if len(pos) > 5 else None,
                       'W': round(num(pos[6]) * 3.6) if len(pos) > 6 and num(pos[6]) is not None else None,
                       'D': (round(num(pos[7]) * 11.25) % 360) if len(pos) > 7 and num(pos[7]) is not None else None,
                       'G': round(num(pos[8]) * 3.6) if len(pos) > 8 and num(pos[8]) is not None else None}
nb = []
for c, n in ST.items():
    s = S.get(c) or {}
    ks = [k for k, v in zip(s.get('time') or [], s.get('P') or []) if v is not None]
    if not ks:
        continue
    lk = ks[-1]
    nb.append({'c': c, 'n': n, 'last': lk, 'p1': sums(c, [lk]), 'p3': sums(c, [shift(lk, -2), shift(lk, -1), lk]),
               'p24': sums(c, [shift(lk, -h) for h in range(23, -1, -1)])})
out['st'] = nb
# Bar today (local day): rain measured so far and per 3-hour block (ZHMS stamp h = rain in the hour ending at h, so the
# block 00-03 h holds the stamps 01, 02 and 03, and the block 21-24 h ends with the next day's 00:00), for the page.
if t:
    day = datetime.date.fromisoformat(t[:10]) if t[11:13] != '00' else datetime.date.fromisoformat(t[:10]) - datetime.timedelta(days=1)
    pb = series('02BAR010')
    d0 = datetime.datetime(day.year, day.month, day.day)
    keys = [(d0 + datetime.timedelta(hours=h)).strftime('%Y-%m-%dT%H:00') for h in range(1, 25)]
    upto = [k for k in keys if k <= t]
    got = [pb.get(k) for k in upto]
    b3 = []
    for b in range(8):
        ks = keys[3 * b:3 * b + 3]
        v = [pb.get(k) for k in ks]
        b3.append(round(sum(v), 1) if ks[-1] <= t and all(x is not None for x in v) else None)
    out['bar_dan'] = {'d': day.isoformat(), 'do': t, 'mm': round(sum(x for x in got if x is not None), 1),
                      'nedostaje': sum(1 for x in got if x is None), 'b3': b3}
F = jload(os.path.join(DATA, 'forecast', 'latest.json')) or {}
NC = jload(os.path.join(DATA, 'model', 'nowcast.json')) or {}
H = F.get('H') or {}
sk = None
fresh = t is not None and (now.replace(tzinfo=None) - datetime.datetime.fromisoformat(t)).total_seconds() <= 3 * 3600
if t and fresh and H.get('time'):
    keys = [shift(t, -2), shift(t, -1), t]
    past = [series('02BAR010').get(k) for k in keys]
    nbp = {c: [series(c).get(k) for k in keys] for c in COAST}
    hi = {k: i for i, k in enumerate(H['time'])}
    fut = [hi.get(shift(t, h)) for h in (1, 2, 3)]
    modf = [[((H.get('m') or {}).get(m) or {}).get('P', [None] * 999)[i] if i is not None else None for i in fut] for m in MODELS if m in (H.get('m') or {})]
    f = nc_features(past, nbp, modf) if all(v is not None for v in past) else None
    if f is not None:
        if NC.get('coef'):
            z = NC['coef'][0] + sum(b * (x - mu) / sd for b, x, mu, sd in zip(NC['coef'][1:], f, NC['mu'], NC['sd']))
            p, met = 1 / (1 + math.exp(-z)), 'logistička regresija na mjerenjima i modelima'
        else:
            p, met = f[4], 'udio modela (metoda još nije obučena)'
        wet = [sum(v) for v in modf if all(x is not None for x in v)]
        sk = {'p': round(100 * p), 'metoda': met, 'on': bool(NC.get('on')), 'zasto': NC.get('zasto'),
              'modeli': [sum(1 for x in wet if x >= 0.2), len(wet)], 'kisa_sad': f[0] > 0}
out['skoro'] = sk
jdump(out, os.path.join(DATA, 'now.json'))
print(json.dumps({'t': t, 'skoro': sk, 'stanica': len(nb), 'redova_zivo': len(rows),
                  'mjerenja': f'{merged[0]} mjesečnih fajlova, {merged[1]} izmjena' if merged else 'nije na redu'}, ensure_ascii=False))
