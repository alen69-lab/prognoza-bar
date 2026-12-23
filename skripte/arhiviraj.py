#!/usr/bin/env python3
"""Trajna arhiva prognoza za projekat „Prognoza za Bar“.

Svaki proračun (run) svakog modela čuva se jednom, pod svojim vremenom proračuna, za Bar i 6 stanica ZHMS:
  arhiva/runovi/<model>/<godina>/<YYYY-MM-DDTHH>.json.gz
      prvih 72 h po satu, dalje u blokovima od 3 h do kraja (15-16 dana), i dnevne vrijednosti po lokalnom danu
      (kiša, max/min temperatura, srednja vlažnost, srednji vjetar, najjači udar) izračunate iz satnih podataka.
      Bar: temperatura, vlažnost, kiša, vjetar, smjer, udari, pritisak, oblačnost; stanice: temperatura, vlažnost,
      kiša, vjetar, udari. Vremena su u UTC.
  arhiva/ansambl/<ansambl>/<godina>/<YYYY-MM-DDTHH>.json.gz
      proračuni od 00 i 12 UTC, svi članovi za Bar: kiša u blokovima od 3 h za 7 dana i dnevne vrijednosti po članu za 15-16 dana
  arhiva/zhms_wrf/, arhiva/zhms_tekst/, arhiva/sezonsko/
      ZHMS WRF (GFS i ECMWF), službena prognoza i upozorenja, EC46 i SEAS5 (iz izlaz/sirovo.json)

Dopuna: proračuni od 00 i 12 UTC za dane prije početka arhive dopunjuju se iz Open-Meteo Single Runs API
(ECMWF IFS od 14.3.2024, ostali modeli od 2.4.2026), najnoviji prvi, najviše PROGNOZA_NAKNADNO po pokretanju (150).
Početak dopune je 16 dana prije najstarijeg mjerenja u arhivi (ZHMS ili SYNOP).
Isti run se nikad ne preuzima dvaput. Na kraju se piše docs/data/projekat.json za stranicu.
"""
import concurrent.futures, datetime, glob, gzip, importlib.util, json, math, os, sys, time, urllib.error, urllib.parse, urllib.request
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Europe/Podgorica')
UTC = datetime.timezone.utc
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARH = os.environ.get('PROGNOZA_ARHIVA', os.path.join(ROOT, 'arhiva'))
DATA = os.environ.get('PROGNOZA_DATA', 'docs/data')
OUT = os.environ.get('PROGNOZA_OUT', 'izlaz')
BUDGET = int(os.environ.get('PROGNOZA_NAKNADNO') or 150)
# Wall-clock limit for the backfill, so the job always reaches the commit step (GitHub stops a job at its timeout
# and then nothing is written). Unfinished runs continue next time.
ROK_S = int(os.environ.get('PROGNOZA_ROK_S') or 900)
T_START = time.time()
POCETAK = datetime.date(2026, 10, 31)  # prvi dan mjerenja u projektu; stariji dani se ne dopunjuju (odluka 23.12.2026.)
POCETAK_ANS = '2026-12-20T12'          # prvi run od kojeg se broji potpunost arhive
NOW = datetime.datetime.now(UTC)

LOC = [('bar', 'Bar', 42.1056, 19.0896), ('02VIRP20', 'Virpazar', 42.23941, 19.08301), ('02ULCN10', 'Ulcinj', 41.9166, 19.25293),
       ('02BUDV20', 'Budva', 42.29074, 18.83844), ('02CTNJ10', 'Cetinje', 42.38416, 18.92517), ('02PDGR10', 'Podgorica', 42.43648, 19.27199),
       ('02HNOV10', 'Herceg Novi', 42.45971, 18.50927)]
DET = {'ecmwf_ifs': 'ecmwf_ifs', 'ecmwf_aifs025_single': 'ecmwf_aifs025_single', 'icon_eu': 'dwd_icon_eu', 'icon_global': 'dwd_icon',
       'italia_meteo_arpae_icon_2i': 'italia_meteo_arpae_icon_2i', 'dmi_harmonie_arome_europe': 'dmi_harmonie_arome_europe',
       'meteofrance_arpege_europe': 'meteofrance_arpege_europe', 'ukmo_global_deterministic_10km': 'ukmo_global_deterministic_10km',
       'gfs_global': 'ncep_gfs013', 'gem_global': 'cmc_gem_gdps'}
ENS = {'ecmwf_ifs025': 'ecmwf_ifs025_ensemble', 'ecmwf_aifs025': 'ecmwf_aifs025_ensemble', 'icon_seamless': 'dwd_icon_eps',
       'gfs_seamless': 'ncep_gefs025', 'ukmo_global_ensemble_20km': 'ukmo_global_ensemble_20km', 'gem_global': 'cmc_gem_geps'}
SINGLE_FROM = {'ecmwf_ifs': datetime.date(2024, 3, 14)}
SINGLE_DEFAULT = datetime.date(2026, 4, 2)
VAR = {'temperature_2m': 'T', 'relative_humidity_2m': 'RH', 'precipitation': 'P', 'wind_speed_10m': 'W', 'wind_direction_10m': 'D',
       'wind_gusts_10m': 'G', 'pressure_msl': 'MSL', 'cloud_cover': 'CC'}
VB = list(VAR)
VS = ['temperature_2m', 'relative_humidity_2m', 'precipitation', 'wind_speed_10m', 'wind_gusts_10m']
VSB = ['temperature_2m', 'precipitation']  # stations in the backfill (keeps the Open-Meteo budget low)
VE = ['precipitation', 'temperature_2m', 'wind_gusts_10m', 'relative_humidity_2m', 'wind_speed_10m']
RND = {'T': 1, 'RH': 0, 'P': 1, 'W': 0, 'D': 0, 'G': 0, 'MSL': 0, 'CC': 0}
NH = 73  # hourly part: run time .. +72 h


class RateLimited(Exception):
    pass


def _http(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'prognoza-bar (GitHub Actions, nekomercijalni projekat)'})
    minute = 0
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                return json.loads(r.read().decode('utf-8'))
        except urllib.error.HTTPError as e:
            body = e.read().decode('utf-8', 'replace')
            if e.code == 429:
                # the per-minute limit clears in a minute; the hourly and daily ones (shared runner IPs) do not
                if 'inute' in body and minute < 2:
                    minute += 1
                    time.sleep(65)
                    continue
                raise RateLimited(body[:200])
            if e.code == 400:
                try:
                    return json.loads(body)
                except Exception:
                    return {'error': True, 'reason': body[:200]}
            if attempt == 2:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt == 2:
                raise
        time.sleep(5 * (attempt + 1))


GET = _http
if os.environ.get('PROGNOZA_MOCK'):  # tests: a module with get(url)
    spec = importlib.util.spec_from_file_location('mock', os.environ['PROGNOZA_MOCK'])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    GET = mod.get


def q(base, **kw):
    return base + '?' + urllib.parse.urlencode({k: v for k, v in kw.items() if v is not None}, safe=',:')


def rkey(dt):
    return dt.strftime('%Y-%m-%dT%H')


def path_run(kind, model, R):
    return os.path.join(ARH, kind, model, R[:4], R + '.json.gz')


def save_gz(obj, p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, 'wb') as f:
        f.write(gzip.compress(json.dumps(obj, separators=(',', ':'), ensure_ascii=False).encode('utf-8'), 9))


def jload(p):
    try:
        return json.load(open(p, encoding='utf-8'))
    except Exception:
        return None


def jdump(obj, p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(obj, open(p, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)


def rnd(v, k):
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return None
    return round(v, RND.get(k, 1)) if RND.get(k, 1) else int(round(v))


def ptime(s):
    return datetime.datetime.fromisoformat(s).replace(tzinfo=UTC)


def daily(times, series):
    """Local-day aggregates from hourly UTC series {code: list}. Days need 23 hours."""
    by = {}
    for i, t in enumerate(times):
        by.setdefault(t.astimezone(TZ).date().isoformat(), []).append(i)
    out = {'d': []}
    agg = {'P': ('P', sum), 'TX': ('T', max), 'TN': ('T', min), 'RH': ('RH', 'mean'), 'W': ('W', 'mean'), 'GX': ('G', max)}
    for k in agg:
        if agg[k][0] in series:
            out[k] = []
    for d, idx in sorted(by.items()):
        T = series.get('T') or []
        if sum(1 for i in idx if i < len(T) and T[i] is not None) < 23 and sum(1 for i in idx if (series.get('P') or [None] * (i + 1))[i] is not None) < 23:
            continue
        out['d'].append(d)
        for k, (src, fn) in agg.items():
            if src not in series:
                continue
            v = [series[src][i] for i in idx if i < len(series[src]) and series[src][i] is not None]
            need = 23 if k in ('P', 'TX', 'TN') else 18
            if len(v) < need:
                out[k].append(None)
            elif fn == 'mean':
                out[k].append(rnd(sum(v) / len(v), 'RH' if k == 'RH' else 'W'))
            else:
                out[k].append(rnd(fn(v), 'P' if k == 'P' else 'T' if k in ('TX', 'TN') else 'G'))
    return out


def reduce(times, series, i0):
    """Hourly part (73 values from the run time) and 3-hour blocks after it."""
    hs = {k: [rnd(x, k) for x in v[i0:i0 + NH]] for k, v in series.items()}
    blk, bt = {k: [] for k in series}, []
    e = i0 + NH + 2
    while e < len(times):
        idx = [e - 2, e - 1, e]
        bt.append(times[e])
        for k, v in series.items():
            vals = [v[i] for i in idx]
            if k == 'P':
                blk[k].append(None if any(x is None for x in vals) else rnd(sum(vals), k))
            elif k == 'G':
                blk[k].append(None if any(x is None for x in vals) else rnd(max(vals), k))
            else:
                blk[k].append(rnd(v[e], k))
        e += 3
    return hs, blk, bt


def det_record(model, R, resp_by_loc, izvor):
    """resp_by_loc: {loc: hourly dict from Open-Meteo (timezone GMT), keys '<var>_<model>' or '<var>'}."""
    Rdt = datetime.datetime.strptime(R, '%Y-%m-%dT%H').replace(tzinfo=UTC)
    rec = {'v': 1, 'model': model, 'run': R, 'izvor': izvor, 'preuzeto': NOW.isoformat(timespec='minutes'), 'lok': {}, 'dan': {}}
    for loc, hh in resp_by_loc.items():
        if not hh or not hh.get('time'):
            continue
        times = [ptime(t) for t in hh['time']]
        i0 = next((i for i, t in enumerate(times) if t >= Rdt), None)
        if i0 is None:
            continue
        series = {}
        for var, code in VAR.items():
            v = hh.get(f'{var}_{model}', hh.get(var))
            if v is not None:
                series[code] = v
        if not series or not any(x is not None for x in (series.get('T') or series.get('P') or [])[i0:]):
            continue
        hs, blk, bt = reduce(times, series, i0)
        rec['sati'] = {'t0': times[i0].strftime('%Y-%m-%dT%H:%MZ'), 'n': len(next(iter(hs.values())))}
        rec['blok'] = {'t0': bt[0].strftime('%Y-%m-%dT%H:%MZ') if bt else None, 'n': len(bt)}
        rec['lok'][loc] = {**hs, **{k + '3': v for k, v in blk.items()}}
        rec['dan'][loc] = daily(times[i0:], {k: v[i0:] for k, v in series.items()})
    return rec if rec['lok'].get('bar') else None


def ens_record(model, R, hh):
    times = [ptime(t) for t in hh['time']]
    Rdt = datetime.datetime.strptime(R, '%Y-%m-%dT%H').replace(tzinfo=UTC)
    i0 = next((i for i, t in enumerate(times) if t >= Rdt), 0)
    mem = sorted({k[len('precipitation'):] for k in hh if k == 'precipitation' or k.startswith('precipitation_member')})
    P3, DN = [], {k: [] for k in ('P', 'TX', 'TN', 'GX', 'RH', 'W')}
    dates = None
    for s in mem:
        ser = {c: hh.get(v + s) for v, c in (('precipitation', 'P'), ('temperature_2m', 'T'), ('wind_gusts_10m', 'G'),
                                               ('relative_humidity_2m', 'RH'), ('wind_speed_10m', 'W')) if hh.get(v + s)}
        if not ser.get('P') or not any(x is not None for x in ser['P'][i0:]):
            continue
        p = ser['P']
        blocks = []
        e = i0 + 3
        while e < len(times) and len(blocks) < 56:  # 3-hour rain for 7 days; daily values for the whole range
            vals = p[e - 2:e + 1]
            blocks.append(None if any(x is None for x in vals) else round(sum(vals), 1))
            e += 3
        P3.append(blocks)
        dn = daily(times[i0:], {k: v[i0:] for k, v in ser.items()})
        dates = dates or dn['d']
        for k in DN:
            DN[k].append(dn[k] if dn.get(k) is not None and dn['d'] == dates else [None] * len(dates))
    if not P3:
        return None
    return {'v': 1, 'model': model, 'run': R, 'izvor': 'uzivo', 'preuzeto': NOW.isoformat(timespec='minutes'), 'clanova': len(P3),
            'blok': {'t0': times[i0 + 3].strftime('%Y-%m-%dT%H:%MZ') if i0 + 3 < len(times) else None, 'n': len(P3[0])},
            'P3': P3, 'dan': {'d': dates, **{k: v for k, v in DN.items() if any(any(x is not None for x in row) for row in v)}}}


def meta_run(ds):
    try:
        j = GET(f'https://api.open-meteo.com/data/{ds}/static/meta.json')
        t = j.get('last_run_initialisation_time')
        if not t:
            return None
        dt = datetime.datetime.fromtimestamp(t, UTC)
        if NOW - dt > datetime.timedelta(hours=36):  # stale meta.json (seen for GEM): treat the run as unknown
            return None
        return rkey(dt)
    except RateLimited:
        raise
    except Exception:
        return None


def split_locs(j, codes):
    arr = j if isinstance(j, list) else [j]
    return {c: (a.get('hourly') if isinstance(a, dict) else None) for c, a in zip(codes, arr)}


def est_run(delay_h):
    t = NOW - datetime.timedelta(hours=delay_h)
    return rkey(t.replace(hour=t.hour - t.hour % 6, minute=0, second=0, microsecond=0))


def capture_live(state):
    runs = {m: meta_run(ds) for m, ds in DET.items()}
    eruns = {m: meta_run(ds) for m, ds in ENS.items()}
    guessed = {m for m, R in list(runs.items()) + [('ens:' + k, v) for k, v in eruns.items()] if not R}
    runs = {m: R or est_run(5) for m, R in runs.items()}  # no meta.json: the run is estimated and marked in the file
    eruns = {m: R or est_run(7) for m, R in eruns.items()}
    saved, skipped = [], []
    todo = {m: R for m, R in runs.items() if R and not os.path.exists(path_run('runovi', m, R))}
    if todo:
        ms = ','.join(todo)
        bar = GET(q('https://api.open-meteo.com/v1/forecast', latitude=LOC[0][2], longitude=LOC[0][3], hourly=','.join(VB), models=ms,
                    timezone='GMT', past_days=1, forecast_days=16))
        st = GET(q('https://api.open-meteo.com/v1/forecast', latitude=','.join(str(l[2]) for l in LOC[1:]),
                   longitude=','.join(str(l[3]) for l in LOC[1:]), hourly=','.join(VS), models=ms, timezone='GMT', past_days=1, forecast_days=16))
        if isinstance(bar, dict) and bar.get('error'):
            raise RuntimeError('Open-Meteo: ' + str(bar.get('reason')))
        locs = {'bar': bar.get('hourly'), **(split_locs(st, [l[0] for l in LOC[1:]]) if not (isinstance(st, dict) and st.get('error')) else {})}
        for m, R in todo.items():
            rec = det_record(m, R, locs, 'uzivo')
            if rec and m in guessed:
                rec['run_procijenjen'] = True
            if rec:
                save_gz(rec, path_run('runovi', m, R)); saved.append(f'{m} {R}')
            else:
                skipped.append(m)
    for m, R in eruns.items():
        if not R or R[11:13] not in ('00', '12') or os.path.exists(path_run('ansambl', m, R)):
            continue  # ensembles: the 00 and 12 UTC runs (storage)
        try:
            j = GET(q('https://ensemble-api.open-meteo.com/v1/ensemble', latitude=LOC[0][2], longitude=LOC[0][3], hourly=','.join(VE),
                      models=m, timezone='GMT', forecast_days=16))
            rec = ens_record(m, R, j['hourly']) if j.get('hourly') else None
            if rec and 'ens:' + m in guessed:
                rec['run_procijenjen'] = True
        except RateLimited:
            raise
        except Exception as e:
            rec = None
            skipped.append(f'ansambl {m}: {e}')
        if rec:
            save_gz(rec, path_run('ansambl', m, R)); saved.append(f'ansambl {m} {R} ({rec["clanova"]} članova)')
    state['meta'] = {'det': runs, 'ens': eruns, 'vrijeme': NOW.isoformat(timespec='minutes')}
    return saved, skipped


def archive_start():
    days = [os.path.basename(f)[:10] for f in glob.glob(os.path.join(DATA, 'pairs', '*.json'))]
    days += [os.path.basename(f)[:10] for f in glob.glob(os.path.join(ARH, 'synop', '*', '*.txt')) if os.path.getsize(f) > 0]
    for f in glob.glob(os.path.join(ARH, 'mjerenja', '*', '*.json')):
        m = jload(f)
        if m and m.get('prvi'):
            days.append(m['prvi'][:10])
    return max(POCETAK, datetime.date.fromisoformat(min(days))) if days else NOW.date()


def fetch_single(m, R):
    """One archived run from the single-runs API: ('ok', record) or ('nema', None). RateLimited and network errors propagate."""
    run = R[:10] + f'T{R[11:13]}:00'
    bar = GET(q('https://single-runs-api.open-meteo.com/v1/forecast', latitude=LOC[0][2], longitude=LOC[0][3], hourly=','.join(VB),
                models=m, run=run, timezone='GMT', forecast_days=16))
    if isinstance(bar, dict) and bar.get('error'):
        return 'nema', None
    st = GET(q('https://single-runs-api.open-meteo.com/v1/forecast', latitude=','.join(str(l[2]) for l in LOC[1:]),
               longitude=','.join(str(l[3]) for l in LOC[1:]), hourly=','.join(VSB), models=m, run=run, timezone='GMT', forecast_days=16))
    locs = {'bar': bar.get('hourly'), **(split_locs(st, [l[0] for l in LOC[1:]]) if not (isinstance(st, dict) and st.get('error')) else {})}
    rec = det_record(m, R, locs, 'open-meteo-arhiva')
    return ('ok', rec) if rec else ('nema', None)


def backfill(state, budget):
    """Archived 00/12 UTC runs, newest first, a few requests in parallel (PROGNOZA_PARALELNO, default 4).
    Stops at the budget, at the time limit ROK_S, on HTTP 429 or on a network error; the rest continues next time."""
    if budget <= 0:
        return [], 'isključeno'
    miss = state.setdefault('nedostaje', {})
    start = archive_start() - datetime.timedelta(days=16)
    items = []
    d = NOW.date() - datetime.timedelta(days=1)
    while d >= start:
        for hh in (12, 0):
            R = f'{d.isoformat()}T{hh:02d}'
            for m in DET:
                if d < SINGLE_FROM.get(m, SINGLE_DEFAULT) or R in miss.get(m, []) or os.path.exists(path_run('runovi', m, R)):
                    continue
                items.append((m, R))
        d -= datetime.timedelta(days=1)
    workers = max(1, int(os.environ.get('PROGNOZA_PARALELNO') or 4))
    done, failed, stop = [], 0, None
    t0 = time.time()
    queue = iter(items[:budget])
    with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
        running = {}

        def submit():
            if stop or time.time() - t0 > ROK_S:
                return False
            nxt = next(queue, None)
            if nxt is None:
                return False
            running[ex.submit(fetch_single, *nxt)] = nxt
            return True

        for _ in range(workers):
            submit()
        while running:
            fin, _ = concurrent.futures.wait(running, return_when=concurrent.futures.FIRST_COMPLETED)
            for f in fin:
                m, R = running.pop(f)
                try:
                    kind, rec = f.result()
                    if kind == 'ok':
                        save_gz(rec, path_run('runovi', m, R)); done.append(f'{m} {R}')
                    else:
                        miss.setdefault(m, []).append(R); failed += 1
                except RateLimited as e:
                    stop = stop or f'Open-Meteo traži pauzu (429: {str(e)[:120]}); nastavak u sljedećem pokretanju'
                except Exception as e:
                    stop = stop or f'prekinuto: {e}'
                submit()
    left = max(0, len(items) - len(done) - failed)
    if stop:
        note = f'{stop}; preostalo još oko {left} runova'
    elif left and time.time() - t0 > ROK_S:
        note = f'zaustavljeno poslije {ROK_S // 60} min (ograničenje vremena), preostalo još oko {left} runova'
    else:
        note = f'preostalo još oko {left} runova' if left else 'dopuna završena do početka arhive'
    return done, note + (f'; {failed} ne postoji u arhivi Open-Meteo' if failed else '')


def from_zhms(state):
    """ZHMS WRF, official text and warnings, extended-range and seasonal anomalies, from this run's izlaz/sirovo.json."""
    d = jload(os.path.join(OUT, 'sirovo.json'))
    if not d:
        return 'nema izlaz/sirovo.json (ZHMS dio preskočen)'
    day = NOW.astimezone(TZ).date().isoformat()
    notes = []
    MD, H, Z = d.get('MD') or {}, d.get('H') or {}, d.get('Z') or {}
    w = {k: MD['m'][k] for k in ('zhms_wrf_gfs', 'zhms_wrf_ecmwf') if k in (MD.get('m') or {})}
    if w:
        rec = {'preuzeto': NOW.isoformat(timespec='minutes'), 'd': MD.get('date'), 'dnevno': w,
               'sati': {'t': H.get('time'), **{k: v for k, v in (H.get('z') or {}).items()}}}
        p = os.path.join(ARH, 'zhms_wrf', day[:4], day + '.json')
        old = jload(p)
        if old is None:
            jdump(rec, p); notes.append('WRF')
        elif old.get('dnevno') != rec['dnevno']:
            jdump(rec, p.replace('.json', NOW.astimezone(TZ).strftime('_%H%M') + '.json')); notes.append('WRF nova verzija')
    if Z.get('fc') or Z.get('alarm'):
        p = os.path.join(ARH, 'zhms_tekst', day[:4], day + '.json')
        vers = jload(p) or []
        cur = {'fc': Z.get('fc'), 'alarm': Z.get('alarm')}
        if not vers or {'fc': vers[-1].get('fc'), 'alarm': vers[-1].get('alarm')} != cur:
            vers.append({'preuzeto': NOW.isoformat(timespec='minutes'), **cur})
            jdump(vers, p); notes.append('tekst ZHMS')
    p = os.path.join(ARH, 'sezonsko', day[:4], day + '.json')
    if (d.get('W') or d.get('M')) and not os.path.exists(p):
        jdump({'preuzeto': NOW.isoformat(timespec='minutes'), 'ec46': d.get('W'), 'seas5': d.get('M'), 'normale': d.get('N')}, p)
        notes.append('EC46/SEAS5')
    return ', '.join(notes) or 'bez promjena'


def potpunost():
    """How complete the archive is since it started: 00/12 UTC runs per model and per ensemble, hours per ZHMS station."""
    a = datetime.datetime.fromisoformat(POCETAK_ANS + ':00+00:00')
    kraj = NOW - datetime.timedelta(hours=14)  # newer runs may still arrive
    want = []
    while a <= kraj:
        want.append(a.strftime('%Y-%m-%dT%H'))
        a += datetime.timedelta(hours=12)
    out = {'od': POCETAK_ANS + ' UTC', 'ocekivano': len(want), 'ansambl': {}, 'modeli': {}, 'mjerenja': {}, 'udari_sati': {}}
    for m in ENS:
        fali = [R for R in want if not os.path.exists(path_run('ansambl', m, R))]
        out['ansambl'][m] = {'ima': len(want) - len(fali), 'fali': fali[-60:]}
    for m in DET:
        out['modeli'][m] = {'ima': sum(os.path.exists(path_run('runovi', m, R)) for R in want)}
    for c in sorted(os.listdir(os.path.join(ARH, 'mjerenja'))) if os.path.isdir(os.path.join(ARH, 'mjerenja')) else []:
        T, od = {}, None
        for f in glob.glob(os.path.join(ARH, 'mjerenja', c, '*.json')):
            j = jload(f) or {}
            t0 = datetime.datetime.fromisoformat(j['t0'].replace('Z', '+00:00'))
            for i, v in enumerate((j.get('serije') or {}).get('G1.RR') or []):
                if v is not None:
                    T[t0 + datetime.timedelta(hours=i)] = 1
        if T:
            n = int((max(T) - min(T)).total_seconds() // 3600) + 1
            out['mjerenja'][c] = {'ima': len(T), 'ocekivano': n}
    g = 0
    for f in glob.glob(os.path.join(ARH, 'zivo', '*', '*.json')):
        g += len({k[:13] for k in ((jload(f) or {}).get('st') or {}).get('02BAR010', {})})
    out['udari_sati'] = {'ima': g, 'ocekivano': int((NOW - datetime.datetime(2026, 12, 20, 21, tzinfo=UTC)).total_seconds() // 3600)}
    return out


def summary(state, log):
    runs = {}
    for f in glob.glob(os.path.join(ARH, 'runovi', '*', '*', '*.json.gz')):
        m = f.split(os.sep)[-3]
        r = runs.setdefault(m, {'n': 0, 'posljednji': None, 'prvi': None})
        R = os.path.basename(f)[:13]
        r['n'] += 1
        r['posljednji'] = max(r['posljednji'] or R, R)
        r['prvi'] = min(r['prvi'] or R, R)
    ens = {}
    for f in glob.glob(os.path.join(ARH, 'ansambl', '*', '*', '*.json.gz')):
        m = f.split(os.sep)[-3]
        ens[m] = ens.get(m, 0) + 1
    obs = {}
    for f in glob.glob(os.path.join(ARH, 'mjerenja', '*', '*.json')):
        j = jload(f) or {}
        c = j.get('stanica')
        if not c:
            continue
        o = obs.setdefault(c, {'n': j.get('naziv'), 'sati': 0, 'qc': 0, 'od': None, 'do': None})
        T = (j.get('serije') or {}).get('G1.RR') or next(iter((j.get('serije') or {}).values()), [])
        o['sati'] += sum(1 for v in T if v is not None)
        o['qc'] += sum(len(v) for v in (j.get('qc') or {}).values())
        o['od'] = min(o['od'] or j.get('prvi') or '9', j.get('prvi') or '9')
        o['do'] = max(o['do'] or '', j.get('posljednji') or '')
    sdays = sorted(os.path.basename(f)[:10] for f in glob.glob(os.path.join(ARH, 'synop', '*', '*.txt')) if os.path.getsize(f) > 0)
    syn = {'dana': len(sdays), 'od': sdays[0] if sdays else None, 'do': sdays[-1] if sdays else None}
    size = sum(os.path.getsize(f) for f in glob.glob(os.path.join(ARH, '**', '*'), recursive=True) if os.path.isfile(f))
    rep = jload(os.path.join(os.path.dirname(DATA), 'izvjestaji', 'index.json')) or []
    jdump({'updated': NOW.isoformat(timespec='minutes'), 'start': state.get('start'), 'runovi': runs, 'ansambl': ens, 'mjerenja': obs,
           'naknadno': state.get('naknadno'), 'nedostaje': {m: len(v) for m, v in (state.get('nedostaje') or {}).items()},
           'synop': syn, 'potpunost': potpunost(), 'mb': round(size / 1e6, 1), 'izvjestaji': rep[:12], 'zadnje': log}, os.path.join(DATA, 'projekat.json'))


def main():
    sp = os.path.join(ARH, '_stanje_prognoze.json')
    state = jload(sp) or {}
    if '--sazetak' in sys.argv:  # only refresh docs/data/projekat.json (weekly report)
        summary(state, (jload(os.path.join(DATA, 'projekat.json')) or {}).get('zadnje'))
        return
    if '--uzivo' in sys.argv:  # hourly job: only runs not archived yet; the state file and the summary belong to the full run
        try:
            print(json.dumps(capture_live(state), ensure_ascii=False))
        except RateLimited as e:
            print('Open-Meteo traži pauzu:', e)
        return
    state.setdefault('start', NOW.date().isoformat())
    log = {'vrijeme': NOW.isoformat(timespec='minutes')}
    t = time.time()
    try:
        saved, skipped = capture_live(state)
        log['uzivo'] = saved
        log['preskoceno'] = skipped
    except RateLimited as e:
        log['uzivo'] = f'Open-Meteo traži pauzu: {e}'
    except Exception as e:
        log['uzivo'] = f'greška: {e}'
    log['trajanje_s'] = {'uzivo': round(time.time() - t)}
    t = time.time()
    try:
        done, note = backfill(state, BUDGET)
        state['naknadno'] = {'zadnje': len(done), 'ukupno': (state.get('naknadno') or {}).get('ukupno', 0) + len(done), 'stanje': note}
        log['naknadno'] = f'{len(done)} runova; {note}'
    except Exception as e:
        log['naknadno'] = f'greška: {e}'
    log['trajanje_s']['naknadno'] = round(time.time() - t)
    try:
        log['zhms'] = from_zhms(state)
    except Exception as e:
        log['zhms'] = f'greška: {e}'
    jdump(state, sp)
    summary(state, log)
    print(json.dumps(log, ensure_ascii=False))
    if isinstance(log.get('uzivo'), str) and log['uzivo'].startswith('greška') and not glob.glob(os.path.join(ARH, 'runovi', '*', '*', '*.json.gz')):
        sys.exit('arhiva prognoza nije uspjela')


main()
