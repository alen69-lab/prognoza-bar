#!/usr/bin/env python3
"""Analiza dugoročne arhive: tačnost 0-15 dana unaprijed, promjena prognoze iz dana u dan, kalibracija i model za Bar.

Ulaz:  arhiva/runovi (svaki proračun svakog modela), arhiva/ansambl (svi članovi), arhiva/mjerenja i arhiva/zivo (ZHMS),
       docs/data/pairs i rpairs (mjerenja od 31.10.2026), docs/data/runs (stari snimci ansambla),
       arhiva/synop (SYNOP Bar 13461 i Podgorica 13463, od 2024).
Sve se radi dva puta: prema satnim mjerenjima ZHMS (lokalni dan 00-24 h) i prema SYNOP izvještajima
(klimatološki dan 06-06 UTC, prognoza se sabira za isti period iz satnih i 3-satnih vrijednosti proračuna).
Izlaz: izlaz/analiza.json (sve za nedjeljni izvještaj), docs/data/model/analiza.json (sažetak za stranicu).

Dan unaprijed L: proračun od 00 UTC izdat L dana prije ciljanog dana (0 = isti dan). Dnevne vrijednosti su po
lokalnom danu: kiša 00-24 h, najviša i najniža temperatura, srednja vlažnost, srednji vjetar, najjači udar.
Kalibracija i model za Bar se provjeravaju samo na danima koje u obuci nisu vidjeli (obuka na danima prije
provjeravane sedmice). Uključuju se sami:
  kalibracija (pomak po modelu, višemodelska regresija, logistička regresija za kišu): od 30 dana za taj dan unaprijed
  model za Bar, mašinsko učenje (gradient boosting na svim modelima i veličinama): od 120 dana mjerenja s prognozama
"""
import datetime, glob, gzip, json, math, os, sys
from zoneinfo import ZoneInfo
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import synop  # noqa: E402
import zhms_sat  # noqa: E402

TZ = ZoneInfo('Europe/Podgorica')
UTC = datetime.timezone.utc
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARH = os.environ.get('PROGNOZA_ARHIVA', os.path.join(ROOT, 'arhiva'))
DATA = os.environ.get('PROGNOZA_DATA', 'docs/data')
OUT = os.environ.get('PROGNOZA_OUT', 'izlaz')
NOW = datetime.datetime.now(TZ)
TODAY = NOW.date()
os.makedirs(OUT, exist_ok=True)

MODELS = ['ecmwf_ifs', 'ecmwf_aifs025_single', 'icon_eu', 'icon_global', 'italia_meteo_arpae_icon_2i', 'dmi_harmonie_arome_europe',
          'meteofrance_arpege_europe', 'ukmo_global_deterministic_10km', 'gfs_global', 'gem_global']
NAMES = {'ecmwf_ifs': 'ECMWF IFS', 'ecmwf_aifs025_single': 'ECMWF AIFS', 'icon_eu': 'ICON-EU', 'icon_global': 'ICON global',
         'italia_meteo_arpae_icon_2i': 'ICON-2I', 'dmi_harmonie_arome_europe': 'HARMONIE', 'meteofrance_arpege_europe': 'ARPEGE',
         'ukmo_global_deterministic_10km': 'UKMO', 'gfs_global': 'GFS', 'gem_global': 'GEM', 'sredina': 'Sredina modela',
         'ansambl': 'Ansambl 212', 'ansambl_stari': 'Ansambl (stari snimci)'}
ENSM = ['ecmwf_ifs025', 'ecmwf_aifs025', 'icon_seamless', 'gfs_seamless', 'ukmo_global_ensemble_20km', 'gem_global']
LOCS = {'bar': 'Bar', '02VIRP20': 'Virpazar', '02ULCN10': 'Ulcinj', '02BUDV20': 'Budva', '02CTNJ10': 'Cetinje',
        '02PDGR10': 'Podgorica', '02HNOV10': 'Herceg Novi'}
CODE2LOC = {'02BAR010': 'bar', **{c: c for c in LOCS if c != 'bar'}}
VARS = ['P', 'TX', 'TN', 'RH', 'W', 'GX']
VNAME = {'P': 'kiša, mm/dan', 'TX': 'najviša temperatura, °C', 'TN': 'najniža temperatura, °C', 'RH': 'srednja vlažnost, %',
         'W': 'srednji vjetar, km/h', 'GX': 'najjači udar, km/h'}
LEADS = list(range(16))
GROUPS = {'0–2': [0, 1, 2], '3–6': [3, 4, 5, 6], '7–10': [7, 8, 9, 10], '11–15': [11, 12, 13, 14, 15]}
MIN_CAL, MIN_ML = 30, 120


def jload(p):
    try:
        return json.load(open(p, encoding='utf-8'))
    except Exception:
        return None


def gzload(p):
    try:
        return json.loads(gzip.decompress(open(p, 'rb').read()).decode('utf-8'))
    except Exception:
        return None


def jdump(obj, p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(obj, open(p, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False, default=lambda x: None if isinstance(x, float) and not math.isfinite(x) else float(x))


def fin(x):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), 4)


# ---------------------------------------------------------------- observations
def load_obs():
    hourly = {loc: {} for loc in LOCS}
    for f in glob.glob(os.path.join(DATA, 'pairs', '*.json')):
        p = jload(f) or {}
        o = p.get('obs') or {}
        for h in range(24):
            k = f"{p.get('d')}T{h:02d}"
            for v in ('T', 'RH', 'P', 'W'):
                x = (o.get(v) or [None] * 24)[h]
                if x is not None:
                    hourly['bar'].setdefault(k, {})[v] = x
    for f in glob.glob(os.path.join(DATA, 'rpairs', '*.json')):
        rp = jload(f) or {}
        for c, st in (rp.get('st') or {}).items():
            if c in hourly:
                for h, x in enumerate(st.get('obs') or []):
                    if x is not None:
                        hourly[c].setdefault(f"{rp['d']}T{h:02d}", {})['P'] = x
    cnt_qc = 0
    for f in glob.glob(os.path.join(ARH, 'mjerenja', '*', '*.json')):
        j = jload(f) or {}
        loc = CODE2LOC.get(j.get('stanica'))
        if not loc:
            continue
        t0 = datetime.datetime.fromisoformat(j['t0'].replace('Z', '+00:00'))
        qc = j.get('qc') or {}
        for key, var, mul in (('G1.T', 'T', 1), ('G1.H', 'RH', 1), ('G1.RR', 'P', 1), ('G2.BRV', 'W', 3.6)):
            vals = (j.get('serije') or {}).get(key) or []
            bad = qc.get(key) or {}
            cnt_qc += len(bad)
            for i, x in enumerate(vals):
                if x is None or str(i) in bad:
                    continue
                k = (t0 + datetime.timedelta(hours=i - zhms_sat.POMAK)).astimezone(TZ).strftime('%Y-%m-%dT%H')
                hourly[loc].setdefault(k, {})[var] = round(x * mul, 1)
    gust = {loc: {} for loc in LOCS}
    for f in glob.glob(os.path.join(ARH, 'zivo', '*', '*.json')):
        j = jload(f) or {}
        for c, rows in (j.get('st') or {}).items():
            loc = CODE2LOC.get(c)
            if not loc:
                continue
            for ts, row in rows.items():
                t = None
                for fmt in ('%d.%m.%Y %H:%M', '%d.%m.%Y. %H:%M', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M', '%d.%m.%Y %H:%M:%S'):
                    try:
                        t = datetime.datetime.strptime(ts.strip(), fmt)
                        break
                    except ValueError:
                        pass
                try:
                    g = float(row[7]) * 3.6 if len(row) > 7 and row[7] not in (None, '') else None
                except (TypeError, ValueError):
                    g = None
                if t and g is not None and 0 <= g < 250:
                    gust[loc].setdefault(t.date().isoformat(), {})[t.hour] = g
    OBS, cover = {loc: {} for loc in LOCS}, {}
    for loc, hh in hourly.items():
        days = {}
        for k, v in hh.items():
            days.setdefault(k[:10], []).append(v)
        for d, lst in days.items():
            if d >= NOW.astimezone(TZ).date().isoformat():
                continue  # the current day is not finished: no daily maximum, minimum or sum yet
            rec = {}
            P = [x['P'] for x in lst if 'P' in x]
            T = [x['T'] for x in lst if 'T' in x]
            R = [x['RH'] for x in lst if 'RH' in x]
            W = [x['W'] for x in lst if 'W' in x]
            rec['P'] = round(sum(P), 1) if len(P) >= 23 else None
            rec['TX'] = max(T) if len(T) >= 20 else None
            rec['TN'] = min(T) if len(T) >= 20 else None
            rec['RH'] = round(sum(R) / len(R)) if len(R) >= 18 else None
            rec['W'] = round(sum(W) / len(W)) if len(W) >= 18 else None
            g = gust[loc].get(d) or {}
            rec['GX'] = round(max(g.values())) if len(g) >= 12 else None
            OBS[loc][d] = rec
        cover[loc] = {'sati': len(hh), 'dana_kisa': sum(1 for r in OBS[loc].values() if r['P'] is not None)}
    return OBS, cover, cnt_qc


# ---------------------------------------------------------------- forecasts
def load_det():
    """DET[m][loc][date][run] = {var: value}"""
    DET, info = {}, {}
    for f in sorted(glob.glob(os.path.join(ARH, 'runovi', '*', '*', '*.json.gz'))):
        rec = gzload(f)
        if not rec:
            continue
        m, R = rec['model'], rec['run']
        i = info.setdefault(m, {'n': 0, 'uzivo': 0, 'arhiva': 0})
        i['n'] += 1
        i['arhiva' if rec.get('izvor') == 'open-meteo-arhiva' else 'uzivo'] += 1
        for loc, dn in (rec.get('dan') or {}).items():
            for k, d in enumerate(dn.get('d') or []):
                DET.setdefault(m, {}).setdefault(loc, {}).setdefault(d, {})[R] = {v: (dn.get(v) or [None] * 99)[k] for v in VARS if v in dn}
    return DET, info


def load_ens():
    """GR[run_date][target_date] = {var: members list} from the 00 UTC runs of all ensembles."""
    GR, info = {}, {}
    for f in sorted(glob.glob(os.path.join(ARH, 'ansambl', '*', '*', '*.json.gz'))):
        rec = gzload(f)
        if not rec:
            continue
        m, R = rec['model'], rec['run']
        info[m] = info.get(m, 0) + 1
        if R[11:13] != '00':
            continue
        dn = rec.get('dan') or {}
        for k, d in enumerate(dn.get('d') or []):
            for v in ('P', 'TX', 'TN', 'GX'):
                rows = dn.get(v) or []
                vals = [row[k] for row in rows if k < len(row) and row[k] is not None]
                if vals:
                    GR.setdefault(R[:10], {}).setdefault(d, {}).setdefault(v, []).extend(vals)
    old = {}
    for f in glob.glob(os.path.join(DATA, 'runs', '*.json')):
        r = jload(f) or {}
        try:
            g = datetime.datetime.fromisoformat(r['gen'].replace('Z', '+00:00')).astimezone(TZ)
        except Exception:
            continue
        for k, d in enumerate(r.get('date') or []):
            L = (datetime.date.fromisoformat(d) - g.date()).days
            pr = (r.get('pr1') or [None] * 99)[k] if k < len(r.get('pr1') or []) else None
            p50 = (r.get('p50') or [None] * 99)[k] if k < len(r.get('p50') or []) else None
            if 0 <= L <= 15 and pr is not None:
                key = (d, L)
                if key not in old or abs(g.hour - 8) < abs(old[key][2] - 8):
                    old[key] = (pr / 100, p50, g.hour)
    return GR, info, old


def run_lead(R, d):
    return (datetime.date.fromisoformat(d) - datetime.date.fromisoformat(R[:10])).days


# ---------------------------------------------------------------- SYNOP (06-06 UTC days)
SYNOP_LOC = {'13461': 'bar', '13463': '02PDGR10'}


def load_synop_obs():
    rep = synop.ucitaj(synop.OLDEST.isoformat())  # the project uses only days since its start
    OBS = {loc: {} for loc in LOCS}
    for st, loc in SYNOP_LOC.items():
        OBS[loc] = synop.dnevno(rep.get(st) or {})
    return OBS, {st: len(v) for st, v in rep.items()}


def _pt(s):
    return datetime.datetime.fromisoformat(s.replace('Z', '+00:00'))


def climat_days(times, P, T, RH, W, G, hours):
    """Forecast values for 06-06 UTC days from samples: times, P/G covering `hours` before each time."""
    out = {}
    if not times:
        return out
    d0 = (times[0] - datetime.timedelta(hours=6)).date()
    d1 = (times[-1] - datetime.timedelta(hours=6)).date()
    d = d0
    while d <= d1:
        S = datetime.datetime(d.year, d.month, d.day, 6, tzinfo=UTC)
        E = S + datetime.timedelta(days=1)
        cov, ps, g, ok = 0, 0.0, [], True
        tx, tn, rh, w = [], [], [], []
        for i, t in enumerate(times):
            if S < t <= E and t - datetime.timedelta(hours=hours[i]) >= S:
                if P[i] is None:
                    ok = False
                else:
                    ps += P[i]; cov += hours[i]
                if G[i] is not None:
                    g.append(G[i])
                if RH[i] is not None:
                    rh.append(RH[i])
                if W[i] is not None:
                    w.append(W[i])
            if T[i] is not None and S <= t <= S + datetime.timedelta(hours=12):
                tx.append(T[i])
            if T[i] is not None and S - datetime.timedelta(hours=12) <= t <= S:
                tn.append(T[i])
        rec = {'P': round(ps, 1) if ok and cov == 24 else None, 'TX': max(tx) if len(tx) >= 5 else None,
               'TN': min(tn) if len(tn) >= 5 else None, 'RH': round(sum(rh) / len(rh)) if len(rh) >= 8 else None,
               'W': round(sum(w) / len(w)) if len(w) >= 8 else None, 'GX': max(g) if g and cov == 24 else None}
        if any(v is not None for v in rec.values()):
            out[d.isoformat()] = rec
        d += datetime.timedelta(days=1)
    return out


def run_climat(rec, loc):
    lk = (rec.get('lok') or {}).get(loc)
    if not lk or not rec.get('sati'):
        return {}
    t0, n = _pt(rec['sati']['t0']), rec['sati']['n']
    times, hrs = [t0 + datetime.timedelta(hours=i) for i in range(n)], [1] * n
    col = lambda k, kk: (lk.get(k) or [None] * n)[:n] + (lk.get(kk) or [])
    bl = rec.get('blok') or {}
    if bl.get('t0') and bl.get('n'):
        b0 = _pt(bl['t0'])
        times += [b0 + datetime.timedelta(hours=3 * j) for j in range(bl['n'])]
        hrs += [3] * bl['n']
    L = len(times)
    fix = lambda a: (a + [None] * L)[:L]
    return climat_days(times, fix(col('P', 'P3')), fix(col('T', 'T3')), fix(col('RH', 'RH3')), fix(col('W', 'W3')), fix(col('G', 'G3')), hrs)


def load_det_synop():
    DET = {}
    for f in sorted(glob.glob(os.path.join(ARH, 'runovi', '*', '*', '*.json.gz'))):
        if os.path.basename(f)[11:13] not in ('00', '12'):
            continue
        rec = gzload(f)
        if not rec:
            continue
        for loc in set(SYNOP_LOC.values()):
            for d, v in run_climat(rec, loc).items():
                DET.setdefault(rec['model'], {}).setdefault(loc, {}).setdefault(d, {})[rec['run']] = v
    return DET


def load_ens_synop():
    """GR[run_date][day] = {'P': members} for 06-06 UTC days, from the 3-hour member rain (first 7 days)."""
    GR = {}
    for f in sorted(glob.glob(os.path.join(ARH, 'ansambl', '*', '*', '*.json.gz'))):
        if os.path.basename(f)[11:13] != '00':
            continue
        rec = gzload(f)
        if not rec or not (rec.get('blok') or {}).get('t0'):
            continue
        b0 = _pt(rec['blok']['t0'])
        for row in rec.get('P3') or []:
            times = [b0 + datetime.timedelta(hours=3 * j) for j in range(len(row))]
            for d, v in climat_days(times, row, [None] * len(row), [None] * len(row), [None] * len(row), [None] * len(row), [3] * len(row)).items():
                if v['P'] is not None:
                    GR.setdefault(rec['run'][:10], {}).setdefault(d, {}).setdefault('P', []).append(v['P'])
    return GR


# ---------------------------------------------------------------- verification
def pairs_det(DET, OBS, var, loc='bar'):
    """{m: {L: [(d, f, o)]}} for 00 UTC runs, plus the multi-model mean."""
    out = {}
    per_dL = {}
    for m in MODELS:
        for d, runs in (DET.get(m, {}).get(loc) or {}).items():
            o = (OBS[loc].get(d) or {}).get(var)
            for R, vals in runs.items():
                if R[11:13] != '00':
                    continue
                L = run_lead(R, d)
                f = vals.get(var)
                if 0 <= L <= 15 and f is not None:
                    per_dL.setdefault((d, L), {})[m] = f
                    if o is not None:
                        out.setdefault(m, {}).setdefault(L, []).append((d, f, o))
    for (d, L), fs in per_dL.items():
        o = (OBS[loc].get(d) or {}).get(var)
        if o is not None and len(fs) >= 3:
            out.setdefault('sredina', {}).setdefault(L, []).append((d, float(np.mean(list(fs.values()))), o))
    return out, per_dL


def metrics(lst, var):
    if not lst:
        return None
    f = np.array([x[1] for x in lst], float)
    o = np.array([x[2] for x in lst], float)
    r = {'n': len(lst), 'mae': fin(np.mean(np.abs(f - o))), 'bias': fin(np.mean(f - o))}
    if var == 'P':
        fw, ow = f >= 1, o >= 1
        r['tacno'] = fin(np.mean(fw == ow))
        r['pod'] = fin(np.mean(fw[ow])) if ow.any() else None
        r['far'] = fin(np.mean(~ow[fw])) if fw.any() else None
        r['kisnih'] = int(ow.sum())
    return r


def crps_members(m, o):
    m = np.asarray(m, float)
    return float(np.mean(np.abs(m - o)) - 0.5 * np.mean(np.abs(m[:, None] - m[None, :])))


def ver_ens(GR, old, OBS, loc='bar'):
    out = {'ansambl': {}, 'ansambl_stari': {}}
    for rd, tg in GR.items():
        for d, vs in tg.items():
            L = (datetime.date.fromisoformat(d) - datetime.date.fromisoformat(rd)).days
            o = OBS[loc].get(d) or {}
            if not 0 <= L <= 15:
                continue
            for var in ('P', 'TX', 'TN'):
                mem = vs.get(var)
                if not mem or o.get(var) is None or len(mem) < 20:
                    continue
                c = out['ansambl'].setdefault(var, {}).setdefault(L, [])
                c.append((d, float(np.median(mem)), o[var], float(np.mean(np.array(mem) >= 1)) if var == 'P' else None, crps_members(mem, o[var])))
    for (d, L), (pr, p50, _) in old.items():
        o = (OBS[loc].get(d) or {}).get('P')
        if o is not None:
            out['ansambl_stari'].setdefault('P', {}).setdefault(L, []).append((d, p50 if p50 is not None else np.nan, o, pr, None))
    res = {}
    for src, byv in out.items():
        for var, byL in byv.items():
            for L, lst in byL.items():
                f = np.array([x[1] for x in lst], float)
                ob = np.array([x[2] for x in lst], float)
                r = {'n': len(lst), 'mae': fin(np.nanmean(np.abs(f - ob))) if np.isfinite(f).any() else None}
                if var == 'P':
                    pr = np.array([x[3] for x in lst], float)
                    r['brier'] = fin(np.mean((pr - (ob >= 1)) ** 2))
                    r['tacno'] = fin(np.mean((pr >= 0.5) == (ob >= 1)))
                    r['kisnih'] = int((ob >= 1).sum())
                cr = [x[4] for x in lst if x[4] is not None]
                if cr:
                    r['crps'] = fin(np.mean(cr))
                res.setdefault(src, {}).setdefault(var, {})[L] = r
    return res, out


def jumpiness(DET, var, loc='bar'):
    """Mean |f(d, L) - f(d, L+1)| between the 00 UTC runs one day apart."""
    out = {}
    for m in MODELS:
        acc = {}
        for d, runs in (DET.get(m, {}).get(loc) or {}).items():
            byL = {run_lead(R, d): v.get(var) for R, v in runs.items() if R[11:13] == '00'}
            for L, f in byL.items():
                g = byL.get(L + 1)
                if f is not None and g is not None and 0 <= L <= 14:
                    acc.setdefault(L, []).append(abs(f - g))
        if acc:
            out[m] = {L: {'n': len(v), 'skok': fin(np.mean(v))} for L, v in sorted(acc.items())}
    return out


def evolution(DET, GR, old, OBS, days, loc='bar'):
    out = {}
    for d in days:
        rec = {'obs': OBS[loc].get(d), 'modeli': {}, 'ansambl': {}}
        for m in MODELS:
            runs = (DET.get(m, {}).get(loc) or {}).get(d) or {}
            s = {run_lead(R, d): v for R, v in runs.items() if R[11:13] == '00'}
            if s:
                rec['modeli'][m] = {L: {'P': v.get('P'), 'TX': v.get('TX')} for L, v in sorted(s.items()) if 0 <= L <= 15}
        for rd, tg in GR.items():
            L = (datetime.date.fromisoformat(d) - datetime.date.fromisoformat(rd)).days
            vs = tg.get(d)
            if vs and 0 <= L <= 15 and vs.get('P'):
                P = np.array(vs['P'])
                rec['ansambl'][L] = {'p10': fin(np.percentile(P, 10)), 'p50': fin(np.median(P)), 'p90': fin(np.percentile(P, 90)),
                                     'pr1': fin(np.mean(P >= 1)), 'tx50': fin(np.median(vs['TX'])) if vs.get('TX') else None}
        for L in range(16):
            if L not in rec['ansambl'] and (d, L) in old:
                pr, p50, _ = old[(d, L)]
                rec['ansambl'][L] = {'p50': p50, 'pr1': pr, 'stari': True}
        out[d] = rec
    return out


# ---------------------------------------------------------------- calibration and the Bar model
def season(d):
    a = 2 * math.pi * datetime.date.fromisoformat(d).timetuple().tm_yday / 365.25
    return math.sin(a), math.cos(a)


def ridge(X, y, lam=1.0):
    mu, sd = X.mean(0), X.std(0) + 1e-6
    Z = np.c_[np.ones(len(X)), (X - mu) / sd]
    b = np.linalg.solve(Z.T @ Z + lam * np.diag([0] + [1] * X.shape[1]), Z.T @ y)
    return lambda Xn: np.c_[np.ones(len(Xn)), (Xn - mu) / sd] @ b


def logit_fit(X, y, lam=1.0):
    mu, sd = X.mean(0), X.std(0) + 1e-6
    Z = np.c_[np.ones(len(X)), (X - mu) / sd]
    b = np.zeros(Z.shape[1])
    for _ in range(50):
        p = 1 / (1 + np.exp(-Z @ b))
        g = Z.T @ (p - y) + lam * np.r_[0, b[1:]]
        H = (Z * (p * (1 - p))[:, None]).T @ Z + lam * np.diag([0] + [1] * X.shape[1])
        step = np.linalg.solve(H, g)
        b -= step
        if np.max(np.abs(step)) < 1e-7:
            break
    return lambda Xn: 1 / (1 + np.exp(-np.c_[np.ones(len(Xn)), (Xn - mu) / sd] @ b))


def lead_table(per_dL, OBS, var, L, GRs, loc='bar'):
    """Rows for one lead: days, matrix of model forecasts (nan where missing), ensemble stats, obs."""
    days = sorted(d for (d, LL), fs in per_dL.items() if LL == L and (OBS[loc].get(d) or {}).get(var) is not None and len(fs) >= 3)
    X = np.array([[per_dL[(d, L)].get(m, np.nan) for m in MODELS] for d in days], float).reshape(len(days), len(MODELS))
    y = np.array([OBS[loc][d][var] for d in days], float)
    E = np.array([GRs.get((d, L), np.nan) for d in days], float)
    return days, X, y, E


def blocks_cv(days, min_days):
    """Weekly blocks; each block is tested with training on all earlier days."""
    if len(days) <= min_days:
        return []
    o = np.array([datetime.date.fromisoformat(d).toordinal() for d in days])
    starts = sorted(set(o))[min_days::7]
    out = []
    for i, s in enumerate(starts):
        e = starts[i + 1] if i + 1 < len(starts) else o.max() + 1
        te, tr = (o >= s) & (o < e), o < s
        if te.any() and len(set(o[tr])) >= min_days:
            out.append((tr, te))
    return out


def calibrate(DET, GR, OBS):
    """Per lead: raw best model, bias-corrected best, multi-model regression (temperature) or logistic (rain) = model za Bar v1."""
    res = {}
    GRs = {}
    for rd, tg in GR.items():
        for d, vs in tg.items():
            L = (datetime.date.fromisoformat(d) - datetime.date.fromisoformat(rd)).days
            if vs.get('P'):
                GRs.setdefault('P', {})[(d, L)] = float(np.mean(np.array(vs['P']) >= 1))
            for v in ('TX', 'TN'):
                if vs.get(v):
                    GRs.setdefault(v, {})[(d, L)] = float(np.mean(vs[v]))
    for var in ('TX', 'TN', 'P'):
        _, per_dL = pairs_det(DET, OBS, var)
        rv = {}
        for L in LEADS:
            days, X, y, E = lead_table(per_dL, OBS, var, L, GRs.get(var, {}))
            ndays = len(days)
            r = {'dana': ndays, 'potrebno': MIN_CAL, 'aktivno': ndays > MIN_CAL}
            if ndays < 8:
                rv[L] = r
                continue
            fill = np.where(np.isnan(X), np.nanmean(X, 1, keepdims=True), X)
            S = np.array([season(d) for d in days])
            cvs = blocks_cv(days, MIN_CAL)
            if var == 'P':
                ow = (y >= 1).astype(float)
                frac = np.nanmean(np.where(np.isnan(X), np.nan, X >= 1), 1)
                mean = np.cbrt(np.maximum(np.nanmean(X, 1), 0))
                pe = np.where(np.isnan(E), frac, E)
                r['brier_udio_modela'] = fin(np.mean((frac - ow) ** 2))
                if (~np.isnan(E)).any():
                    m_ = ~np.isnan(E)
                    r['brier_ansambl'] = fin(np.mean((E[m_] - ow[m_]) ** 2))
                if cvs:
                    pv = np.full(ndays, np.nan)
                    F = np.c_[frac, mean, np.log(np.clip(pe, .02, .98) / (1 - np.clip(pe, .02, .98)))]
                    for tr, te in cvs:
                        pv[te] = logit_fit(F[tr], ow[tr])(F[te])
                    ok = ~np.isnan(pv)
                    r['cv_n'] = int(ok.sum())
                    r['brier_model_bar'] = fin(np.mean((pv[ok] - ow[ok]) ** 2))
                    r['brier_udio_modela_cv'] = fin(np.mean((frac[ok] - ow[ok]) ** 2))
                    if (~np.isnan(E[ok])).any():
                        m_ = ok & ~np.isnan(E)
                        r['brier_ansambl_cv'] = fin(np.mean((E[m_] - ow[m_]) ** 2))
                        r['brier_model_bar_na_ansambl_danima'] = fin(np.mean((pv[m_] - ow[m_]) ** 2))
            else:
                mae = {m: float(np.nanmean(np.abs(X[:, j] - y))) for j, m in enumerate(MODELS) if (~np.isnan(X[:, j])).sum() >= 5}
                if mae:
                    best = min(mae, key=mae.get)
                    r['najbolji'] = best
                    r['mae_najbolji'] = fin(mae[best])
                r['mae_sredina'] = fin(np.mean(np.abs(fill.mean(1) - y)))
                if cvs:
                    pv = np.full(ndays, np.nan)
                    bc = np.full(ndays, np.nan)
                    rawb = np.full(ndays, np.nan)
                    F = np.c_[fill, np.where(np.isnan(E), fill.mean(1), E), S]
                    for tr, te in cvs:
                        pv[te] = ridge(F[tr], y[tr], lam=3.0)(F[te])
                        # bias correction of the model that was best on the training days, from the last 30 training days
                        mae_tr = {j: np.nanmean(np.abs(X[tr, j] - y[tr])) for j in range(len(MODELS)) if (~np.isnan(X[tr, j])).sum() >= 10}
                        if mae_tr:
                            j = min(mae_tr, key=mae_tr.get)
                            last = np.where(tr)[0][-30:]
                            b = np.nanmean(X[last, j] - y[last])
                            bc[te] = X[te, j] - b
                            rawb[te] = X[te, j]
                    ok = ~np.isnan(pv)
                    okb = ok & ~np.isnan(bc)
                    r['cv_n'] = int(ok.sum())
                    r['mae_model_bar'] = fin(np.mean(np.abs(pv[ok] - y[ok])))
                    r['mae_sredina_cv'] = fin(np.mean(np.abs(fill[ok].mean(1) - y[ok])))
                    if okb.any():
                        r['mae_najbolji_cv'] = fin(np.mean(np.abs(rawb[okb] - y[okb])))
                        r['mae_pomak_cv'] = fin(np.mean(np.abs(bc[okb] - y[okb])))
            rv[L] = r
        res[var] = rv
    return res, GRs


def ml_model(DET, GRs, OBS):
    """Model za Bar v2: gradient boosting on all models and variables, leads pooled (lead is a feature)."""
    days_obs = sorted(d for d, o in OBS['bar'].items() if o.get('P') is not None or o.get('TX') is not None)
    with_fc = [d for d in days_obs if any((DET.get(m, {}).get('bar') or {}).get(d) for m in MODELS)]
    st = {'dana': len(with_fc), 'potrebno': MIN_ML, 'aktivno': len(with_fc) >= MIN_ML}
    if not st['aktivno']:
        st['zasto'] = f'Mašinsko učenje se uključuje od {MIN_ML} dana mjerenja s arhiviranim prognozama (sada {len(with_fc)}).'
        return st
    try:
        from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
    except Exception as e:
        st['zasto'] = f'scikit-learn nije instaliran ({e})'
        return st
    rows = []
    for d in with_fc:
        o = OBS['bar'][d]
        for L in LEADS:
            feats, have = [], 0
            for m in MODELS:
                runs = (DET.get(m, {}).get('bar') or {}).get(d) or {}
                v = next((vals for R, vals in runs.items() if R[11:13] == '00' and run_lead(R, d) == L), None)
                have += v is not None
                feats += [(v or {}).get(k, np.nan) if v else np.nan for k in VARS]
            if have < 2:
                continue
            s1, s2 = season(d)
            feats += [GRs.get('P', {}).get((d, L), np.nan), GRs.get('TX', {}).get((d, L), np.nan), L, s1, s2]
            rows.append((d, L, feats, o))
    if not rows:
        st['zasto'] = 'nema redova'
        return st
    X = np.array([r[2] for r in rows], float)
    Ls = np.array([r[1] for r in rows])
    od = np.array([datetime.date.fromisoformat(r[0]).toordinal() for r in rows])
    months = sorted(set(o // 30 for o in od))
    out = {}
    for var in ('TX', 'TN', 'P'):
        y = np.array([r[3].get(var) if r[3].get(var) is not None else np.nan for r in rows], float)
        ok = ~np.isnan(y)
        pred = np.full(len(y), np.nan)
        for k in months[3:]:  # train on all earlier months, test on this one
            tr, te = ok & (od // 30 < k), ok & (od // 30 == k)
            if tr.sum() < 200 or not te.any():
                continue
            if var == 'P':
                mdl = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, l2_regularization=1.0)
                mdl.fit(X[tr], (y[tr] >= 1).astype(int))
                pred[te] = mdl.predict_proba(X[te])[:, 1]
            else:
                mdl = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, l2_regularization=1.0, loss='absolute_error')
                mdl.fit(X[tr], y[tr])
                pred[te] = mdl.predict(X[te])
        res = {}
        for g, Lg in GROUPS.items():
            m = ~np.isnan(pred) & np.isin(Ls, Lg)
            if m.sum() < 20:
                continue
            if var == 'P':
                res[g] = {'n': int(m.sum()), 'brier': fin(np.mean((pred[m] - (y[m] >= 1)) ** 2))}
            else:
                res[g] = {'n': int(m.sum()), 'mae': fin(np.mean(np.abs(pred[m] - y[m])))}
        out[var] = res
    st['rezultati'] = out
    return st


def group_summary(VER, ENSV, CAL, ML):
    """Per element and lead group: best single model, ensemble, model za Bar v1 and v2 (lower is better)."""
    out = {}
    for var in ('TX', 'TN', 'P'):
        rows = {}
        for g, Lg in GROUPS.items():
            r = {}
            cands = {}
            for m, byL in (VER.get(var) or {}).items():
                vals = [(byL[L]['mae'], byL[L]['n']) for L in Lg if L in byL and byL[L] and byL[L]['mae'] is not None]
                if vals and sum(n for _, n in vals) >= 10:
                    cands[m] = sum(a * n for a, n in vals) / sum(n for _, n in vals)
            if cands:
                b = min((m for m in cands if m != 'sredina'), key=cands.get, default=None)
                if b:
                    r['najbolji'] = b
                    r['mae_najbolji'] = fin(cands[b])
                if 'sredina' in cands:
                    r['mae_sredina'] = fin(cands['sredina'])
            if var == 'P':
                e = ((ENSV.get('ansambl') or {}).get('P') or {})
                ev = [(e[L]['brier'], e[L]['n']) for L in Lg if L in e and e[L].get('brier') is not None]
                if ev:
                    r['brier_ansambl'] = fin(sum(a * n for a, n in ev) / sum(n for _, n in ev))
                # same days for every method: the days of the out-of-sample check
                cv = [(CAL['P'][L].get('brier_model_bar'), CAL['P'][L].get('cv_n', 0), CAL['P'][L].get('brier_udio_modela_cv'), CAL['P'][L].get('brier_ansambl_cv'),
                       CAL['P'][L].get('brier_model_bar_na_ansambl_danima')) for L in Lg if L in CAL['P']]
                cv = [x for x in cv if x[0] is not None and x[1]]
                if cv:
                    n = sum(x[1] for x in cv)
                    r['cv_n'] = n
                    r['brier_model_bar'] = fin(sum(x[0] * x[1] for x in cv) / n)
                    r['brier_udio_modela_cv'] = fin(sum(x[2] * x[1] for x in cv) / n)
                    if all(x[3] is not None and x[4] is not None for x in cv):
                        r['brier_ansambl_cv'] = fin(sum(x[3] * x[1] for x in cv) / n)
                        r['brier_model_bar_ens_dani'] = fin(sum(x[4] * x[1] for x in cv) / n)
            else:
                cv = [(CAL[var][L].get('mae_model_bar'), CAL[var][L].get('cv_n', 0), CAL[var][L].get('mae_najbolji_cv'), CAL[var][L].get('mae_pomak_cv'))
                      for L in Lg if L in CAL[var]]
                cv = [x for x in cv if x[0] is not None and x[1]]
                if cv:
                    n = sum(x[1] for x in cv)
                    r['cv_n'] = n
                    r['mae_model_bar'] = fin(sum(x[0] * x[1] for x in cv) / n)
                    sc = [CAL[var][L].get('mae_sredina_cv') for L in Lg if L in CAL[var] and CAL[var][L].get('cv_n')]
                    if sc and all(x is not None for x in sc):
                        r['mae_sredina_cv'] = fin(sum(a * x[1] for a, x in zip(sc, cv)) / n)
                    if all(x[2] is not None for x in cv):
                        r['mae_najbolji_cv'] = fin(sum(x[2] * x[1] for x in cv) / n)
                    if all(x[3] is not None for x in cv):
                        r['mae_pomak_cv'] = fin(sum(x[3] * x[1] for x in cv) / n)
            mlr = ((ML.get('rezultati') or {}).get(var) or {}).get(g)
            if mlr:
                r['ml'] = mlr
            rows[g] = r
        out[var] = rows
    return out


def main():
    OBS, cover, nqc = load_obs()
    DET, dinfo = load_det()
    GR, einfo, old = load_ens()
    VER, PDL = {}, {}
    for var in VARS:
        p, per_dL = pairs_det(DET, OBS, var)
        VER[var] = {m: {L: metrics(lst, var) for L, lst in sorted(byL.items())} for m, byL in p.items()}
        PDL[var] = per_dL
    VERST = {}
    for loc in LOCS:
        if loc == 'bar':
            continue
        p, _ = pairs_det(DET, OBS, 'P', loc)
        VERST[loc] = {m: {L: metrics(lst, 'P') for L, lst in sorted(byL.items())} for m, byL in p.items()}
    ENSV, _ = ver_ens(GR, old, OBS)
    JUMP = {var: jumpiness(DET, var) for var in ('P', 'TX')}
    wk_end = TODAY - datetime.timedelta(days=1)
    week = [(wk_end - datetime.timedelta(days=k)).isoformat() for k in range(6, -1, -1)]
    EVO = evolution(DET, GR, old, OBS, week)
    CAL, GRs = calibrate(DET, GR, OBS)
    ML = ml_model(DET, GRs, OBS)
    SUM = group_summary(VER, ENSV, CAL, ML)
    # second pass against SYNOP Bar 13461 (06-06 UTC days)
    OBS_S, syn_counts = load_synop_obs()
    DET_S = load_det_synop()
    GR_S = load_ens_synop()
    VER_S = {}
    for var in VARS:
        p, _ = pairs_det(DET_S, OBS_S, var)
        VER_S[var] = {m: {L: metrics(lst, var) for L, lst in sorted(byL.items())} for m, byL in p.items()}
    ENSV_S, _ = ver_ens(GR_S, {}, OBS_S)
    CAL_S, GRs_S = calibrate(DET_S, GR_S, OBS_S)
    ML_S = ml_model(DET_S, GRs_S, OBS_S)
    SUM_S = group_summary(VER_S, ENSV_S, CAL_S, ML_S)
    syn_days = sorted(d for d, o in OBS_S['bar'].items() if o.get('P') is not None or o.get('TX') is not None)
    syn_fc = sorted({d for m in DET_S for d in (DET_S[m].get('bar') or {}) if d in OBS_S['bar']})
    for d, rec in EVO.items():  # SYNOP as the measured value where ZHMS has none (06-06 UTC day)
        if not rec.get('obs') or rec['obs'].get('P') is None:
            o = OBS_S['bar'].get(d)
            if o:
                rec['obs'] = {**o, 'izvor': 'SYNOP 06-06 UTC'}
    obs_days = sorted(d for d, o in OBS['bar'].items() if o.get('P') is not None)
    det_days = sorted({d for m in DET for d in (DET[m].get('bar') or {}) if d in OBS['bar']})
    full = {'updated': NOW.isoformat(timespec='minutes'), 'sedmica': week, 'mjerenja': {'bar_dana': len(obs_days), 'od': obs_days[0] if obs_days else None,
            'do': obs_days[-1] if obs_days else None, 'pokrivenost': cover, 'qc_oznaceno': nqc},
            'obs_sedmica': {loc: {d: OBS[loc].get(d) for d in week} for loc in LOCS},
            'sat_zhms': zhms_sat.kontrola(), 'runovi': dinfo, 'ansambl_runova': einfo, 'ver': VER, 'ver_stanice': VERST, 'ver_ansambl': ENSV, 'skakanje': JUMP,
            'promjena': EVO, 'kalibracija': CAL, 'ml': ML, 'grupe': SUM, 'dana_s_prognozom': len(det_days),
            'synop': {'stanice': syn_counts, 'dana': len(syn_days), 'od': syn_days[0] if syn_days else None, 'do': syn_days[-1] if syn_days else None,
                      'dana_s_prognozom': len(syn_fc), 'ver': VER_S, 'ver_ansambl': ENSV_S, 'kalibracija': CAL_S, 'ml': ML_S, 'grupe': SUM_S,
                      'obs_sedmica': {d: OBS_S['bar'].get(d) for d in week}}}
    jdump(full, os.path.join(OUT, 'analiza.json'))
    page = {'updated': full['updated'], 'mjerenja': full['mjerenja'], 'dana_s_prognozom': len(det_days), 'grupe': SUM, 'sat_zhms': full['sat_zhms'],
            'kalibracija_aktivna': {var: sum(1 for r in CAL[var].values() if r.get('aktivno')) for var in CAL},
            'ml': {k: ML.get(k) for k in ('dana', 'potrebno', 'aktivno', 'zasto')},
            'synop': {'dana': len(syn_days), 'od': syn_days[0] if syn_days else None, 'dana_s_prognozom': len(syn_fc), 'grupe': SUM_S,
                      'ml': {k: ML_S.get(k) for k in ('dana', 'potrebno', 'aktivno', 'zasto')}}}
    jdump(page, os.path.join(DATA, 'model', 'analiza.json'))
    print(f"analiza: {len(obs_days)} dana mjerenja u Baru, {len(det_days)} s arhiviranim prognozama, "
          f"{sum(i['n'] for i in dinfo.values())} runova modela, {sum(einfo.values())} runova ansambla; ML: {ML.get('zasto') or 'aktivno'}; "
          f"SYNOP: {len(syn_days)} dana ({syn_days[0] if syn_days else '-'} do {syn_days[-1] if syn_days else '-'}), {len(syn_fc)} s prognozom, ML: {ML_S.get('zasto') or 'aktivno'}")


main()
