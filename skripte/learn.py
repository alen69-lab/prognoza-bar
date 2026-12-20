#!/usr/bin/env python3
"""Prognoza za Bar - statistics, calibration and weekly report from the archive.

Reads the archive saved by ArtifactData (one JSON file per document):
  pairs/<YYYY-MM-DD>.json  hourly ZHMS Bar observations + each model's forecast issued 1, 2, 3 days earlier
  runs/<id>.json           snapshots of every refresh (ensemble rain chance, daily values per model incl. ZHMS WRF)
  rpairs/<YYYY-MM-DD>.json (optional) hourly rain at 6 neighbouring ZHMS stations + each model's 3-hour rain
                           forecast issued 1-7 days earlier
Writes <PROGNOZA_OUT>/model.json (and report.json on Mondays or with "report") and prints the batch `writes`.

Usage: python3 learn.py PAIRS_DIR RUNS_DIR MODEL_VERSION [report] [RPAIRS_DIR]
"""
import datetime, glob, json, math, os, sys
from zoneinfo import ZoneInfo

pairs_dir, runs_dir, model_ver = sys.argv[1:4]
extra = sys.argv[4:]
force_report = 'report' in extra
rpairs_dir = next((a for a in extra if a != 'report'), None)
TZ = ZoneInfo('Europe/Podgorica')
now = datetime.datetime.now(TZ)
today = now.date()
OUT = os.environ.get('PROGNOZA_OUT', 'izlaz')  # output folder (env PROGNOZA_OUT)
os.makedirs(OUT, exist_ok=True)
HL = 21  # half-life in days for calibration weights

NAMES = {'ecmwf_ifs': 'ECMWF IFS', 'icon_eu': 'ICON-EU', 'italia_meteo_arpae_icon_2i': 'ICON-2I',
         'dmi_harmonie_arome_europe': 'HARMONIE', 'meteofrance_arpege_europe': 'ARPEGE',
         'ukmo_global_deterministic_10km': 'UKMO', 'gfs_global': 'GFS', 'ecmwf_aifs025_single': 'ECMWF AIFS',
         'icon_global': 'ICON global', 'gem_global': 'GEM', 'zhms_wrf_gfs': 'ZHMS WRF·GFS', 'zhms_wrf_ecmwf': 'ZHMS WRF·ECMWF'}
DAYS = ['pon', 'uto', 'sri', 'čet', 'pet', 'sub', 'ned']


def load(dirp, key):
    out = []
    for f in sorted(glob.glob(os.path.join(dirp, '*.json'))):
        try:
            b = json.load(open(f))
        except Exception:
            continue
        if isinstance(b, dict) and key not in b and isinstance(b.get('data'), dict):
            b = b['data']
        if isinstance(b, dict) and b.get(key):
            out.append(b)
    return out


P = sorted(load(pairs_dir, 'd'), key=lambda p: p['d'])
R = load(runs_dir, 'gen')
MODELS = sorted({m for p in P for m in p.get('f', {})})
r1 = lambda x: None if x is None else round(x, 1)
r2 = lambda x: None if x is None else round(x, 2)
ddate = lambda s: datetime.date.fromisoformat(s)
nm = lambda m: NAMES.get(m, m)
fmt = lambda x, k=1: '–' if x is None else (f'{x:.{k}f}').replace('.', ',').replace('-', '−')
sgn = lambda x, k=1: '–' if x is None else ('+' if x > 0 else '') + fmt(x, k)


def dsum(a):
    v = [x for x in (a or []) if x is not None]
    return round(sum(v), 1) if len(v) >= 23 else None


def mm(a):
    v = [x for x in (a or []) if x is not None]
    return (min(v), max(v)) if len(v) >= 20 else (None, None)


OBSD = {p['d']: {'P': dsum(p['obs']['P']), 'Tn': mm(p['obs']['T'])[0], 'Tx': mm(p['obs']['T'])[1]} for p in P}


def win(n, end=None):
    end = end or today
    return [p for p in P if (n is None or 0 < (end - ddate(p['d'])).days <= n) and ddate(p['d']) < end]


def stats(ps, m, L=1):
    tk, pk = f'T{L}', f'P{L}'
    n = sb = sa = nw = sw = nr = sr = 0
    nd = hits = tp = fn = fp = 0
    fs = osum = 0.0
    for p in ps:
        f = p['f'].get(m)
        if not f:
            continue
        o = p['obs']
        for h in range(24):
            ft, ot = (f.get(tk) or [None] * 24)[h], o['T'][h]
            if ft is not None and ot is not None:
                n += 1; sb += ft - ot; sa += abs(ft - ot)
            if L == 1:
                fw, ow = (f.get('W1') or [None] * 24)[h], o['W'][h]
                if fw is not None and ow is not None:
                    nw += 1; sw += fw - ow
                fr, orr = (f.get('RH1') or [None] * 24)[h], o['RH'][h]
                if fr is not None and orr is not None:
                    nr += 1; sr += fr - orr
        fpp, op = dsum(f.get(pk)), dsum(o['P'])
        if fpp is not None and op is not None:
            nd += 1; fs += fpp; osum += op
            fw_, ow_ = fpp >= 1, op >= 1
            hits += fw_ == ow_
            tp += ow_ and fw_; fn += ow_ and not fw_; fp += fw_ and not ow_
    res = {'nT': n, 'Tmae': r1(sa / n) if n else None, 'Tb': r1(sb / n) if n else None, 'nd': nd, 'hits': hits,
           'Pf': r1(fs) if nd else None, 'Po': r1(osum) if nd else None,
           'pod': r2(tp / (tp + fn)) if tp + fn else None, 'far': r2(fp / (tp + fp)) if tp + fp else None}
    if L == 1:
        res['Wb'] = round(sw / nw) if nw else None
        res['RHb'] = round(sr / nr) if nr else None
    return res


WINDOWS = {'7': 7, '30': 30, '90': 90, 'all': None}
W = {k: {m: stats(win(v), m, 1) for m in MODELS} for k, v in WINDOWS.items()}
LEADS = {m: {str(L): stats(win(30), m, L) for L in (1, 2, 3)} for m in MODELS}

# calibration: exponentially weighted temperature bias per 6-hour part of the day, lead 1
CAL = {}
for m in MODELS:
    s4, w4, n4 = [0.0] * 4, [0.0] * 4, [0] * 4
    for p in P:
        age = (today - ddate(p['d'])).days
        wt = 0.5 ** (max(age, 0) / HL)
        f = p['f'].get(m)
        if not f:
            continue
        for h in range(24):
            ft, ot = f['T1'][h], p['obs']['T'][h]
            if ft is None or ot is None:
                continue
            q = h // 6
            s4[q] += wt * (ft - ot); w4[q] += wt; n4[q] += 1
    CAL[m] = {'Tb4': [r1(s4[q] / w4[q]) if w4[q] else None for q in range(4)], 'n4': n4}

# wind regimes from the models' wind direction: bura (NE) and jugo (SE)
def regime(dg):
    if dg is None:
        return None
    return 'bura' if 10 <= dg <= 80 else 'jugo' if 100 <= dg <= 170 else 'ostalo'


REG = {}
for rg in ('bura', 'jugo', 'ostalo'):
    hours = sum(1 for p in P for dg in p.get('Dm', []) if regime(dg) == rg)
    days = [p for p in P if sum(1 for dg in p.get('Dm', []) if regime(dg) == rg) >= 12]
    per = {}
    for m in MODELS:
        n = sb = 0
        for p in P:
            f = p['f'].get(m)
            if not f:
                continue
            for h in range(24):
                if regime((p.get('Dm') or [None] * 24)[h]) != rg:
                    continue
                ft, ot = f['T1'][h], p['obs']['T'][h]
                if ft is not None and ot is not None:
                    n += 1; sb += ft - ot
        st = stats(days, m, 1)
        per[m] = {'n': n, 'Tb': r1(sb / n) if n else None, 'nd': st['nd'], 'hits': st['hits'], 'Pf': st['Pf'], 'Po': st['Po']}
    REG[rg] = {'hours': hours, 'days': len(days), 'm': per}

# ensemble rain chance: reliability and Brier score from run snapshots
ENS = []
for r in R:
    try:
        gd = datetime.datetime.fromisoformat(r['gen'].replace('Z', '+00:00')).astimezone(TZ).date()
    except Exception:
        continue
    for k, dd in enumerate(r.get('date') or []):
        o = OBSD.get(dd)
        pr = (r.get('pr1') or [None] * 20)[k] if k < len(r.get('pr1') or []) else None
        if not o or o['P'] is None or pr is None:
            continue
        L = (ddate(dd) - gd).days
        if L >= 1:
            ENS.append((L, pr / 100, 1 if o['P'] >= 1 else 0))
BRIER = {}
for g, (a, b) in {'1-2': (1, 2), '3-5': (3, 5), '6-9': (6, 9)}.items():
    v = [(p, o) for L, p, o in ENS if a <= L <= b]
    if v:
        c = sum(o for _, o in v) / len(v)
        bs = sum((p - o) ** 2 for p, o in v) / len(v)
        ref = sum((c - o) ** 2 for _, o in v) / len(v)
        BRIER[g] = {'n': len(v), 'bs': round(bs, 3), 'bss': round(1 - bs / ref, 2) if ref > 0 else None}
REL = []
for lo in (0, .2, .4, .6, .8):
    v = [(p, o) for L, p, o in ENS if L <= 5 and lo <= p < lo + .2 + (1e-9 if lo == .8 else 0)]
    REL.append({'lo': lo, 'n': len(v), 'p': r2(sum(p for p, _ in v) / len(v)) if v else None, 'o': r2(sum(o for _, o in v) / len(v)) if v else None})

# ZHMS WRF (and other daily models) from run snapshots, lead 1 day
ZH = {}
lead1 = {}
for r in R:
    try:
        gd = datetime.datetime.fromisoformat(r['gen'].replace('Z', '+00:00')).astimezone(TZ).date()
    except Exception:
        continue
    for k, dd in enumerate(r.get('d') or []):
        if (ddate(dd) - gd).days == 1:
            prev = lead1.get(dd)
            if prev is None or r['gen'] > prev[0]:
                lead1[dd] = (r['gen'], {m: {kk: (v.get(kk) or [None] * 5)[k] for kk in ('P', 'TX', 'TN')} for m, v in (r.get('m') or {}).items()})
for m in ('zhms_wrf_gfs', 'zhms_wrf_ecmwf'):
    nd = hits = 0; fs = osum = 0.0; tx = []; tn = []
    for dd, (_, mv) in lead1.items():
        o = OBSD.get(dd); f = mv.get(m)
        if not o or not f:
            continue
        if f['P'] is not None and o['P'] is not None:
            nd += 1; fs += f['P']; osum += o['P']; hits += (f['P'] >= 1) == (o['P'] >= 1)
        if f['TX'] is not None and o['Tx'] is not None: tx.append(f['TX'] - o['Tx'])
        if f['TN'] is not None and o['Tn'] is not None: tn.append(f['TN'] - o['Tn'])
    ZH[m] = {'nd': nd, 'hits': hits, 'Pf': r1(fs) if nd else None, 'Po': r1(osum) if nd else None,
             'TXb': r1(sum(tx) / len(tx)) if tx else None, 'TNb': r1(sum(tn) / len(tn)) if tn else None}

# ---- rain verdict: which model forecasts rain in Bar best, in percent ----
VWIN = 14


def blocks3(a):
    out = []
    for b in range(8):
        v = (a or [])[b * 3:b * 3 + 3]
        out.append(sum(v) if len(v) == 3 and all(x is not None for x in v) else None)
    return out


EP_WET = 0.5   # mm in 3 hours that counts as raining
EP_MIN = 1.0   # a rain episode needs at least 1 mm in total
TOL = 2        # timing tolerance: +-2 three-hour blocks = +-6 h
WGT = {'ep': 0.4, 'day': 0.3, 'amt': 0.3}


def runs_of(v, gap=1):
    """Rain episodes in a 3-hour series: runs of wet blocks, merged across one dry block, with >= EP_MIN mm."""
    out, cur, dry = [], None, 0
    for i, x in enumerate(v):
        if x is None:
            if cur:
                out.append(tuple(cur))
            cur, dry = None, 0
            continue
        if x >= EP_WET:
            if cur is None:
                cur = [i, i]
            else:
                cur[1] = i
            dry = 0
        elif cur is not None:
            dry += 1
            if dry > gap:
                out.append(tuple(cur)); cur, dry = None, 0
    if cur:
        out.append(tuple(cur))
    return [(a, b) for a, b in out if sum(x or 0 for x in v[a:b + 1]) >= EP_MIN]


def ep_verify(o, f):
    oe, fe = runs_of(o), runs_of(f)
    ov = lambda a, b: a[0] - TOL <= b[1] and b[0] <= a[1] + TOL
    hit = sum(1 for a in oe if any(ov(a, b) for b in fe))
    fa = sum(1 for b in fe if not any(ov(b, a) for a in oe))
    amts, so, sf = [], 0.0, 0.0
    for a in oe:
        lo, hi = max(0, a[0] - TOL), min(len(o) - 1, a[1] + TOL)
        O = sum(x or 0 for x in o[lo:hi + 1]); Fv = sum(x or 0 for x in f[lo:hi + 1])
        amts.append(1 - abs(Fv - O) / (Fv + O) if Fv + O > 0 else 1.0)
        so += O; sf += Fv
    return hit, len(oe) - hit, fa, amts, so, sf


def bar_units(ps):
    us = []
    for p in ps:
        fb = {}
        for m, f in p['f'].items():
            fb[m] = {L: blocks3(f.get(f'P{L}')) for L in range(1, 8) if f.get(f'P{L}')}
        us.append({'d': p['d'], 'o': blocks3(p['obs']['P']), 'od': dsum(p['obs']['P']), 'f': fb})
    return us


def st_units(rps, code):
    us = []
    for rp in rps:
        st = (rp.get('st') or {}).get(code)
        if not st:
            continue
        fb = {m: {int(k[1:]): v for k, v in f.items() if k.startswith('P') and isinstance(v, list) and len(v) == 8} for m, f in (st.get('f') or {}).items()}
        us.append({'d': rp['d'], 'o': blocks3(st.get('obs')), 'od': dsum(st.get('obs')), 'f': fb})
    return us


def rain_score(groups, m, leads, min_nd=5):
    """groups: {place: [units sorted by date]}. Score = 40% rain episodes caught (+-6 h), 30% rainy/dry days, 30% amount per episode."""
    nd = hits = tp = fn = fp = 0
    H = Mi = Fa = 0
    amts, so, sf = [], 0.0, 0.0
    for us in groups.values():
        for L in leads:
            o_s, f_s, prev = [], [], None
            for u in us:
                fbk = (u['f'].get(m) or {}).get(L)
                if not fbk:
                    prev = None
                    continue
                if prev is not None and (ddate(u['d']) - ddate(prev)).days != 1:
                    o_s.append(None); f_s.append(None)
                for x, y in zip(u['o'], fbk):
                    if x is None or y is None:
                        o_s.append(None); f_s.append(None)
                    else:
                        o_s.append(x); f_s.append(y)
                prev = u['d']
                if u['od'] is not None and all(v is not None for v in fbk):
                    fd = sum(fbk)
                    nd += 1
                    fw, ow = fd >= 1, u['od'] >= 1
                    hits += fw == ow; tp += fw and ow; fn += ow and not fw; fp += fw and not ow
            if o_s:
                h, mi, fa, am, a_o, a_f = ep_verify(o_s, f_s)
                H += h; Mi += mi; Fa += fa; amts += am; so += a_o; sf += a_f
    if nd < min_nd:
        return None
    comp = {'day': hits / nd, 'ep': H / (H + Mi + Fa) if H + Mi + Fa else None, 'amt': sum(amts) / len(amts) if amts else None}
    wsum = sum(WGT[k] for k, v in comp.items() if v is not None)
    sc = sum(WGT[k] * v for k, v in comp.items() if v is not None) / wsum
    pc = lambda x: None if x is None else round(100 * x)
    return {'m': m, 'score': round(100 * sc), 'day': pc(comp['day']), 'nd': nd, 'hits': hits,
            'ep': pc(comp['ep']), 'eo': H + Mi, 'eh': H, 'ef': Fa, 'amt': pc(comp['amt']),
            'ratio': r2(sf / so) if so > 0 else None, 'fn': fn, 'fp': fp, 'rainy': tp + fn}


def ranking(groups, leads, models, min_nd=5):
    rs = [x for x in (rain_score(groups, m, leads, min_nd) for m in models) if x]
    return sorted(rs, key=lambda x: (-x['score'], -x['day'], x['fn'] + x['fp']))


# neighbouring ZHMS stations (regional archive)
RP = sorted(load(rpairs_dir, 'd'), key=lambda p: p['d']) if rpairs_dir and os.path.isdir(rpairs_dir) else []
STN = {}
for rp in RP:
    for c, st in (rp.get('st') or {}).items():
        STN.setdefault(c, st.get('n', c))


def groups_for(n, end=None, region=True):
    end = end or today
    keep = lambda d: (n is None or 0 < (end - ddate(d)).days <= n) and ddate(d) < end
    g = {'bar': bar_units([p for p in P if keep(p['d'])])}
    if region:
        rps = [rp for rp in RP if keep(rp['d'])]
        for c in STN:
            us = st_units(rps, c)
            if us:
                g[c] = us
    return g


LONG = [m for m in MODELS if any(any(f'P{L}' in (p['f'].get(m) or {}) for L in (4, 5, 6, 7)) for p in P)]
LONGR = sorted(set(LONG) | {m for rp in RP for st in (rp.get('st') or {}).values() for m, f in (st.get('f') or {}).items() if any(f'P{L}' in f for L in (4, 5, 6, 7))})
vw = win(VWIN)
gb, gr = groups_for(VWIN, region=False), groups_for(VWIN)
RR = {'short': ranking(gb, (1, 2, 3), MODELS), 'long': ranking(gb, (4, 5, 6, 7), LONG)}
RRR = {'short': ranking(gr, (1, 2, 3), MODELS, 10), 'long': ranking(gr, (4, 5, 6, 7), LONGR, 10),
       'stations': [STN[c] for c in STN if c in gr], 'days': len({u['d'] for us in gr.values() for u in us})} if len(gr) > 1 else None
LEADH = []
for k in range(7, 0, -1):
    end = today - datetime.timedelta(days=k - 1)
    rk = ranking(groups_for(VWIN, end, region=False), (1, 2, 3), MODELS)
    if rk:
        LEADH.append({'d': (end - datetime.timedelta(days=1)).isoformat(), 'm': rk[0]['m'], 'score': rk[0]['score']})


def plural(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def amount_phrase(x):
    r = x['ratio']
    if r is None:
        return ''
    if r < 0.25:
        return f'najveći dio kiše je propustio (predvidio {round(r * 100)}% izmjerene količine)'
    if r > 1.25:
        return f'količinu precjenjuje za oko {round((r - 1) * 100)}%'
    if r < 0.8:
        return f'količinu podcjenjuje za oko {round((1 - r) * 100)}%'
    return 'količinu pogađa dobro'


def why_lower(a, top):
    gaps = [((top['day'] - a['day']) * WGT['day'], 'day'), (((top['ep'] or 0) - (a['ep'] or 0)) * WGT['ep'], 'ep'),
            (((top['amt'] or 0) - (a['amt'] or 0)) * WGT['amt'], 'amt')]
    g, k = max(gaps)
    if g < 1.5:
        return 'praktično isti rezultat' if a['score'] >= top['score'] - 1 else 'nešto slabiji u svemu'
    if k == 'day':
        if a['fn'] > top['fn']:
            return f'propustio je kišu u {a["fn"]} od {a["rainy"]} kišnih dana'
        if a['fp'] > top['fp']:
            return f'najavio je kišu koja nije pala u {a["fp"]} dana'
        return f'pogodio je {a["day"]}% kišnih i suvih dana'
    if k == 'ep':
        if a['eh'] < top['eh'] or (a['ep'] or 0) < (top['ep'] or 0) and a['ef'] <= top['ef']:
            pr = plural(a['eo'], 'provjere', 'provjere', 'provjera')
            if not a['eh']:
                return f'nije uhvatio nijednu kišnu epizodu (0 od {a["eo"]} {pr})'
            return f'uhvatio je {round(100 * a["eh"] / a["eo"])}% kišnih epizoda u okviru ±6 sati ({a["eh"]} od {a["eo"]} {pr})'
        if a['ef'] > top['ef']:
            return f'najavio je {a["ef"]} {plural(a["ef"], "epizodu", "epizode", "epizoda")} kiše koje nije bilo'
        return 'rjeđe pogađa kad kiša počinje i prestaje'
    return amount_phrase(a) or 'lošije pogađa količinu'


VERD = []
if RR['short']:
    t = RR['short'][0]
    nobs = sum(1 for p in vw if OBSD[p['d']]['P'] is not None)
    nrain = sum(1 for p in vw if (OBSD[p['d']]['P'] or 0) >= 1)
    bits = [f'pogodio {t["day"]}% kišnih i suvih dana ({t["hits"]} od {t["nd"]} {plural(t["nd"], "provjere", "provjere", "provjera")})']
    if t['eo']:
        bits.append(f'uhvatio {round(100 * t["eh"] / t["eo"])}% kišnih epizoda u okviru ±6 sati ({t["eh"]} od {t["eo"]})'
                    + (f' i najavio {t["ef"]} {plural(t["ef"], "lažnu", "lažne", "lažnih")}' if t['ef'] else ''))
    ap = amount_phrase(t)
    if ap:
        bits.append(ap)
    VERD.append(f'Najtačniji za kišu, 1–3 dana unaprijed: {nm(t["m"])} {t["score"]}% – ' + ', '.join(bits) + '.')
    VERD.append('Ocjene, 1–3 dana unaprijed: ' + ' · '.join(f'{nm(x["m"])} {x["score"]}%' for x in RR['short']) + '.')
    if len(RR['short']) > 1:
        a = RR['short'][1]
        VERD.append(f'Drugi {nm(a["m"])} {a["score"]}%: {why_lower(a, t)}. Najslabiji {nm(RR["short"][-1]["m"])} {RR["short"][-1]["score"]}%: {why_lower(RR["short"][-1], t)}.')
    if RR['long']:
        l = RR['long'][0]
        VERD.append(f'Za 4–7 dana unaprijed najbolji je {nm(l["m"])} {l["score"]}% (pogodio {l["hits"]} od {l["nd"]} {plural(l["nd"], "provjere", "provjere", "provjera")}); za toliko unaprijed ima podataka samo za ' + ', '.join(f'{nm(x["m"])} {x["score"]}%' for x in RR['long']) + '.')
    if RRR and RRR['short']:
        g0 = RRR['short'][0]
        same = g0['m'] == t['m']
        VERD.append(f'Šire područje (Bar i {len(RRR["stations"])} susjednih stanica ZHMS): ' + ' · '.join(f'{nm(x["m"])} {x["score"]}%' for x in RRR['short'][:4]) +
                    ('. Isti model je prvi i u Baru i u okolini, pa je ocjena pouzdanija.' if same else f'. U okolini je prvi {nm(g0["m"])}, pa je razlika u Baru još moguća slučajnost.'))
    if len(LEADH) >= 3:
        cnt = sum(1 for x in LEADH if x['m'] == t['m'])
        VERD.append(f'{nm(t["m"])} je bio prvi {cnt} od zadnjih {len(LEADH)} dana.')
    if nrain < 5:
        VERD.append(f'Uzorak je još mali: kiša je na stanici ZHMS Bar pala u {nrain} od {nobs} dana, pa se poredak može promijeniti.')
    tw = W.get('30') or {}
    tb = sorted([m for m in MODELS if (tw.get(m) or {}).get('Tmae') is not None], key=lambda m: tw[m]['Tmae'])
    if tb:
        VERD.append(f'Temperatura: najtačniji {nm(tb[0])} (prosječna greška {fmt(tw[tb[0]]["Tmae"])} °C).')

# ---- smarter ensemble: calibrated rain chance, model weights, amount factor (switch on automatically) ----
RAINY = sorted(d for d, o in OBSD.items() if o['P'] is not None and o['P'] >= 1)
CP = [(p, o) for L, p, o in ENS if 1 <= L <= 5]


def pav(pts):
    """Pool-adjacent-violators: make the calibrated values non-decreasing (pts: [x, y, n])."""
    st = []
    for x, y, n in pts:
        st.append([x, y, n])
        while len(st) > 1 and st[-2][1] > st[-1][1]:
            b = st.pop(); a = st.pop()
            nn = a[2] + b[2]
            st.append([(a[0] * a[2] + b[0] * b[2]) / nn, (a[1] * a[2] + b[1] * b[2]) / nn, nn])
    return st


cmap = []
for lo, hi in ((0, .1), (.1, .3), (.3, .5), (.5, .7), (.7, .9), (.9, 1.01)):
    v = [(p, o) for p, o in CP if lo <= p < hi]
    if v:
        x = sum(p for p, _ in v) / len(v); fo = sum(o for _, o in v) / len(v); n = len(v)
        cmap.append([x, x + (fo - x) * n / (n + 10), n])
cmap = [[round(100 * x), round(100 * y), n] for x, y, n in pav(cmap)]
ch_on = len(CP) >= 40 and len(RAINY) >= 10

SRC = {'ecmwf_ifs025': 'ecmwf_ifs', 'icon_seamless': 'icon_eu', 'gfs_seamless': 'gfs_global', 'ukmo_global_ensemble_20km': 'ukmo_global_deterministic_10km'}
gall = groups_for(None)
rk_all = {x['m']: x['score'] for x in ranking(gall, (1, 2, 3), MODELS, 10)}
rain_st_days = sum(1 for us in gall.values() for u in us if u['od'] is not None and u['od'] >= 1)
wts = {}
if rk_all:
    base = [rk_all[d] for d in SRC.values() if d in rk_all]
    mean = sum(base) / len(base) if base else None
    for src, det in SRC.items():
        if mean and det in rk_all:
            wts[src] = round(min(1.5, max(0.5, rk_all[det] / mean)), 2)
w_on = rain_st_days >= 20 and len(wts) >= 3

AM = []
for r in R:
    try:
        gd = datetime.datetime.fromisoformat(r['gen'].replace('Z', '+00:00')).astimezone(TZ).date()
    except Exception:
        continue
    for k, dd in enumerate(r.get('date') or []):
        o = OBSD.get(dd)
        p50 = (r.get('p50') or [None] * 20)[k] if k < len(r.get('p50') or []) else None
        if not o or o['P'] is None or p50 is None or not 1 <= (ddate(dd) - gd).days <= 3:
            continue
        if o['P'] >= 1 or p50 >= 1:
            AM.append((p50, o['P']))
af = (sum(o for _, o in AM) + 10) / (sum(p for p, _ in AM) + 10) if AM else 1.0
af = round(min(2.0, max(0.6, af)), 2)
a_on = len(RAINY) >= 15 and len(AM) >= 15
ENSCAL = {'pairs': len(CP), 'rain_days': len(RAINY), 'rain_st_days': rain_st_days,
          'chance': {'on': ch_on, 'map': cmap, 'need': {'pairs': 40, 'rain_days': 10}},
          'weights': {'on': w_on, 'w': wts, 'need': {'rain_st_days': 20}},
          'amount': {'on': a_on, 'f': af, 'n': len(AM), 'need': {'rain_days': 15}}}

last30 = win(30)
DAILY = {'d': [p['d'] for p in last30], 'obsP': [OBSD[p['d']]['P'] for p in last30],
         'obsTx': [OBSD[p['d']]['Tx'] for p in last30], 'obsTn': [OBSD[p['d']]['Tn'] for p in last30],
         'm': {m: [dsum((p['f'].get(m) or {}).get('P1')) for p in last30] for m in MODELS}}

model = {'updated': now.isoformat(timespec='minutes'), 'ndays': len(P), 'first': P[0]['d'] if P else None,
         'last': P[-1]['d'] if P else None, 'hl': HL, 'models': MODELS, 'W': W, 'leads': LEADS, 'calib': CAL,
         'regime': REG, 'ens': {'n': len(ENS), 'brier': BRIER, 'rel': REL}, 'zhms': ZH, 'daily': DAILY,
         'rain_rank': RR, 'rain_rank_region': RRR, 'lead_hist': LEADH, 'ens_cal': ENSCAL,
         'verdict': {'date': today.isoformat(), 'window': VWIN, 'lines': VERD, 'weights': WGT}}
json.dump(model, open(OUT + '/model.json', 'w'), separators=(',', ':'))

writes = [{'op': 'set', 'collection': 'model', 'doc_id': 'latest', 'file_path': OUT + '/model.json'}]
if str(model_ver).strip().lower() not in ('', 'new', 'none', 'null'):
    writes[0]['if_version'] = int(model_ver)

# weekly report (Mondays, or on request): the last 7 complete days
lines = []
if (now.weekday() == 0 or force_report) and P:
    wk = win(7)
    if wk:
        d0, d1 = ddate(wk[0]['d']), ddate(wk[-1]['d'])
        per = f'{d0.day}.{d0.month}.–{d1.day}.{d1.month}.'
        ws = {m: stats(wk, m, 1) for m in MODELS}
        op = [OBSD[p['d']]['P'] for p in wk if OBSD[p['d']]['P'] is not None]
        tx = [OBSD[p['d']]['Tx'] for p in wk if OBSD[p['d']]['Tx'] is not None]
        tn = [OBSD[p['d']]['Tn'] for p in wk if OBSD[p['d']]['Tn'] is not None]
        lines.append(f'Sedmica {per}: na stanici ZHMS Bar palo je ukupno {fmt(sum(op))} mm kiše; kišnih dana (najmanje 1 mm): {sum(1 for x in op if x >= 1)}. '
                     f'Temperatura od {fmt(min(tn) if tn else None)} do {fmt(max(tx) if tx else None)} °C (satne vrijednosti).')
        rk = sorted([m for m in MODELS if ws[m]['Tmae'] is not None], key=lambda m: ws[m]['Tmae'])
        if rk:
            lines.append(f'Temperatura: najtačniji {nm(rk[0])} (greška {fmt(ws[rk[0]]["Tmae"])} °C), najslabiji {nm(rk[-1])} '
                         f'({fmt(ws[rk[-1]]["Tmae"])} °C, pomak {sgn(ws[rk[-1]]["Tb"])} °C).')
        hb = max((ws[m]['hits'] for m in MODELS), default=0)
        nd = max((ws[m]['nd'] for m in MODELS), default=0)
        if nd:
            lines.append(f'Kišni i suvi dani: najbolje {", ".join(nm(m) for m in MODELS if ws[m]["hits"] == hb)} ({hb} od {nd}).')
        miss = []
        for p in wk:
            o = OBSD[p['d']]['P']
            if o is None:
                continue
            wrong = [m for m in MODELS if dsum((p['f'].get(m) or {}).get('P1')) is not None and (dsum(p['f'][m]['P1']) >= 1) != (o >= 1)]
            if len(wrong) * 2 > len(MODELS):
                dt = ddate(p['d'])
                miss.append(f'{DAYS[dt.weekday()]} {dt.day}.{dt.month}. ({"kiša" if o >= 1 else "suvo"}, {fmt(o)} mm)')
        if miss:
            lines.append('Dani kad je većina modela promašila: ' + '; '.join(miss) + '.')
        if rk:
            b = rk[0]; L = LEADS[b]
            if L['1']['Tmae'] is not None and L['3']['Tmae'] is not None:
                lines.append(f'Greška temperature za {nm(b)} po danima unaprijed (zadnjih 30 dana): {fmt(L["1"]["Tmae"])} °C za sutra, {fmt(L["2"]["Tmae"])} °C za 2 dana, {fmt(L["3"]["Tmae"])} °C za 3 dana.')
        good = [x for x in REL if x['n'] >= 5 and x['p'] is not None]
        if good:
            x = max(good, key=lambda x: x['n'])
            lines.append(f'Šansa za kišu iz ansambla: kad je data oko {round(x["p"] * 100)}%, kiša je pala u {round(x["o"] * 100)}% slučajeva (n={x["n"]}).')
        hbm = [m for m in MODELS if ws[m]['nd'] and ws[m]['hits'] == hb]
        if hbm:
            L = LEADS[hbm[0]]
            pc = lambda x: '–' if not x or not x['nd'] else f'{round(100 * x["hits"] / x["nd"])}%'
            lines.append(f'Kišne i suve dane {nm(hbm[0])} je pogađao (zadnjih 30 dana): {pc(L["1"])} za sutra, {pc(L["2"])} za 2 dana, {pc(L["3"])} za 3 dana unaprijed.')
        lines.append(f'Arhiva: {len(P)} dana mjerenja i prognoza (od {P[0]["d"]}).')
        temp = [l for l in lines if l.startswith('Temperatura:') or l.startswith('Greška temperature')]
        lines = [l for l in lines if l not in temp]
        lines = lines[:-1] + temp + lines[-1:]
        rep = {'date': today.isoformat(), 'from': wk[0]['d'], 'to': wk[-1]['d'], 'lines': lines}
        json.dump(rep, open(OUT + '/report.json', 'w'), separators=(',', ':'))
        writes.append({'op': 'set', 'collection': 'reports', 'doc_id': today.isoformat(), 'file_path': OUT + '/report.json'})

print(json.dumps(writes))
for l in lines:
    print('# ' + l, file=sys.stderr)
for l in VERD:
    print('# V ' + l, file=sys.stderr)
print(f'# archive days: {len(P)}, regional days: {len(RP)}, runs: {len(R)}, ensemble pairs: {len(ENS)}; '
      f'calibration chance={ch_on} weights={w_on} amount={a_on} (rainy days {len(RAINY)}, rainy station-days {rain_st_days})', file=sys.stderr)
