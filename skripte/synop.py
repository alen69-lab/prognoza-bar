#!/usr/bin/env python3
"""SYNOP izvještaji crnogorskih stanica SMO (blok 134, Bar je 13461) preko OGIMET-a.

  python synop.py      preuzme zadnja 3 dana i dopuni stare dane unazad (PROGNOZA_SYNOP_DANA po pokretanju, 60),
                       do 1.1.2024. Čuva izvorne poruke, jedan fajl po danu:
                       arhiva/synop/<godina>/<YYYY-MM-DD>.txt  (redovi kako ih daje OGIMET:
                       stanica,godina,mjesec,dan,sat,minut,poruka)

Kao modul: dekodiraj(red), ucitaj() i dnevno(...) koristi analiza.py. Dnevne vrijednosti su za klimatološki dan
06-06 UTC (07-07 h po zimskom vremenu), kako Bar izvještava: kiša za 12 h u 06 i 18 UTC i za 24 h u 06 UTC,
Tx u 18 UTC, Tn u 06 UTC. Dekodiranje je po WMO FM 12 SYNOP:
  odjeljak 1: iRixhVV, Nddff (00fff), 1sTTT, 2sTdTdTd ili 29UUU, 3PPPP, 4PPPP, 5appp, 6RRRtR, 7wwW1W2, 8NhCLCMCH
  odjeljak 3: 1snTxTxTx, 2snTnTnTn, 6RRRtR, 7R24R24R24R24, 910ff i 911ff (udari)
Kiša RRR: 001-988 mm, 990 tragovi (0), 991-999 = 0,1-0,9 mm; tR: 1=6 h, 2=12 h, 3=18 h, 4=24 h, 5=1 h, 6=2 h,
7=3 h, 8=9 h, 9=15 h. iR=3 znači da kiše nije bilo. Brzina vjetra u m/s ili čvorovima prema iw.
"""
import datetime, glob, json, math, os, re, sys, time, urllib.error, urllib.request

UTC = datetime.timezone.utc
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARH = os.environ.get('PROGNOZA_ARHIVA', os.path.join(ROOT, 'arhiva'))
SDIR = os.path.join(ARH, 'synop')
OLDEST = datetime.date(2026, 10, 31)  # početak projekta: unazad se ne ide (odluka 23.12.2026.)
BACK_ST = ('13461', '13463')  # backfill: Bar and Podgorica-Grad, the stations the analysis uses
LINE = re.compile(r'^(\d{5}),(\d{4}),(\d\d),(\d\d),(\d\d),(\d\d),(.*)$')
TR = {1: 6, 2: 12, 3: 18, 4: 24, 5: 1, 6: 2, 7: 3, 8: 9, 9: 15}
KT = 0.514444


# ---------------------------------------------------------------- decoding
def _num(s):
    return None if '/' in s or not s.isdigit() else int(s)


def _temp(g):
    s, v = g[1], g[2:5]
    if s not in '01' or _num(v) is None:
        return None
    return round((-1 if s == '1' else 1) * _num(v) / 10, 1)


def _press(g):
    v = _num(g[1:5])
    if v is None:
        return None
    v = v / 10
    return round(v + 1000 if v < 500 else v, 1)


def _rain(g):
    rrr, t = _num(g[1:4]), _num(g[4])
    if rrr is None:
        return None
    mm = 0.0 if rrr == 990 else (rrr - 990) / 10 if rrr > 990 else float(rrr)
    return [round(mm, 1), TR.get(t)]


def dekodiraj(red):
    """One OGIMET line -> dict (UTC time 't', station 'st', decoded fields). NIL reports -> {'nil': True}."""
    m = LINE.match(red.strip())
    if not m:
        return None
    st, y, mo, d, h, mi, msg = m.groups()
    t = datetime.datetime(int(y), int(mo), int(d), int(h), int(mi), tzinfo=UTC)
    out = {'st': st, 't': t}
    g = msg.replace('=', ' ').split()
    if len(g) < 4 or g[0] != 'AAXX':
        out['nil'] = True
        return out
    iw = _num(g[1][4]) if len(g[1]) == 5 else None
    unit = KT if iw in (3, 4) else 1.0
    if g[3] == 'NIL':
        out['nil'] = True
        return out
    i = 3
    try:
        ir = _num(g[i][0]); out['iR'] = ir
        i += 1
        nddff = g[i]; i += 1
        out['N'] = _num(nddff[0])
        dd, ff = _num(nddff[1:3]), _num(nddff[3:5])
        if ff == 99 and i < len(g) and g[i].startswith('00'):
            ff = _num(g[i][2:5]); i += 1
        out['dd'] = dd * 10 if dd is not None and dd <= 36 else None
        out['ff'] = round(ff * unit, 1) if ff is not None else None
    except IndexError:
        return out
    sec, last5 = 1, False
    rains = []
    while i < len(g):
        x = g[i]; i += 1
        if x in ('333', '222', '444', '555') or (len(x) == 5 and x.startswith('222')):
            sec = int(x[0]) if x[0] in '345' else 2
            last5 = False
            if sec in (2, 4, 5):
                break
            continue
        if len(x) != 5:
            continue
        k = x[0]
        if sec == 1:
            if k == '1':
                out['T'] = _temp(x)
            elif k == '2':
                if x[1] == '9':
                    out['RH'] = _num(x[2:5])
                else:
                    out['Td'] = _temp(x)
            elif k == '3':
                out['Pst'] = _press(x)
            elif k == '4':
                out['Pmsl'] = _press(x)
            elif k == '6':
                r = _rain(x)
                if r:
                    rains.append(r + [1])
            elif k == '7':
                out['ww'] = _num(x[1:3])
        elif sec == 3:
            if k == '5':
                last5 = True  # 5-groups may be followed by radiation groups starting with 0-6
                continue
            if last5 and k in '01234':
                continue
            if k == '1' and not last5:
                out['Tx'] = _temp(x)
            elif k == '2' and not last5:
                out['Tn'] = _temp(x)
            elif k == '6':
                r = _rain(x)
                if r:
                    rains.append(r + [3])
            elif k == '7':
                v = _num(x[1:5])
                if v is not None:
                    out['R24'] = 0.0 if v == 9999 else round(v / 10, 1)
            elif k == '9':
                code, ff = x[1:3], _num(x[3:5])
                if ff == 99 and i < len(g) and g[i].startswith('00'):
                    ff = _num(g[i][2:5]); i += 1
                if code in ('10', '11') and ff is not None:
                    out['g' + code] = round(ff * unit, 1)
    if rains:
        out['RR'] = rains
    if out.get('T') is not None and out.get('Td') is not None and 'RH' not in out:
        a, b = 17.625, 243.04
        out['RH'] = round(100 * math.exp(a * out['Td'] / (b + out['Td'])) / math.exp(a * out['T'] / (b + out['T'])))
    return out


def ucitaj(od=None, do=None):
    """All archived reports -> {station: {UTC datetime: decoded}} (the last line for a time wins)."""
    res = {}
    for f in sorted(glob.glob(os.path.join(SDIR, '*', '*.txt'))):
        d = os.path.basename(f)[:10]
        if (od and d < od) or (do and d > do):
            continue
        for red in open(f, encoding='utf-8', errors='replace'):
            r = dekodiraj(red)
            if r and not r.get('nil'):
                res.setdefault(r['st'], {})[r['t']] = r
    return res


def intervali(rep):
    """Rain intervals (start, end, mm) from all reports: 6RRRtR in sections 1 and 3, 7R24 (24 h),
    and iR=3 at main hours (no rain: 12 h at 06 and 18 UTC, 6 h at 00 and 12 UTC, as in Region VI)."""
    iv = {}
    for t, r in rep.items():
        for mm, hrs, sec in r.get('RR') or []:
            if hrs:
                key = (t - datetime.timedelta(hours=hrs), t)
                if key not in iv or sec == 1:
                    iv[key] = mm
        if r.get('R24') is not None:
            iv.setdefault((t - datetime.timedelta(hours=24), t), r['R24'])
        if r.get('iR') == 3 and not r.get('RR') and t.minute == 0 and t.hour % 6 == 0:
            iv.setdefault((t - datetime.timedelta(hours=12 if t.hour in (6, 18) else 6), t), 0.0)
    return iv


def kisa(iv, start, end):
    """Rain from start to end by tiling reported intervals (longest first); None if the period is not covered."""
    by_start = {}
    for (a, b), mm in iv.items():
        by_start.setdefault(a, []).append((b, mm))
    cur, tot = start, 0.0
    while cur < end:
        c = [(b, mm) for b, mm in by_start.get(cur, []) if b <= end]
        if not c:
            return None
        b, mm = max(c)
        tot += mm
        cur = b
    return round(tot, 1)


def dnevno(rep):
    """Daily values for the climatological day D: 06 UTC on D to 06 UTC on D+1 (07-07 h in winter).
    P: rain in that period (24-hour group, or 12-hour and 6-hour totals that cover it exactly);
    TX: maximum 06-18 UTC on D (Tx at 18 UTC, else hourly T); TN: minimum from 18 UTC on D-1 to 06 UTC on D
    (Tn at 06 UTC, else hourly T); RH and W: means of the reports in the period; GX: strongest gust (910, 911)."""
    iv = intervali(rep)
    days = sorted({t.date() for t in rep})
    out = {}
    for d in days:
        s = datetime.datetime(d.year, d.month, d.day, 6, tzinfo=UTC)
        e = s + datetime.timedelta(days=1)
        rec = {'P': kisa(iv, s, e)}
        if rec['P'] is not None and rec['P'] > 400:
            rec['P'] = None
        r18 = rep.get(s + datetime.timedelta(hours=12)) or {}
        r06 = rep.get(s) or {}
        dayT = [r['T'] for t, r in rep.items() if r.get('T') is not None and s <= t <= s + datetime.timedelta(hours=12)]
        nightT = [r['T'] for t, r in rep.items() if r.get('T') is not None and s - datetime.timedelta(hours=12) <= t <= s]
        rec['TX'] = r18.get('Tx') if r18.get('Tx') is not None else (max(dayT) if len(dayT) >= 11 else None)
        rec['TN'] = r06.get('Tn') if r06.get('Tn') is not None else (min(nightT) if len(nightT) >= 11 else None)
        per = [r for t, r in rep.items() if s < t <= e]
        RH = [r['RH'] for r in per if r.get('RH') is not None and 0 < r['RH'] <= 100]
        W = [r['ff'] * 3.6 for r in per if r.get('ff') is not None and r['ff'] < 60]
        G = [max(r.get('g10') or 0, r.get('g11') or 0) * 3.6 for r in per if (r.get('g10') or r.get('g11'))]
        G = [g for g in G if g <= 162]  # above 45 m/s is treated as a coding error
        rec['RH'] = round(sum(RH) / len(RH)) if len(RH) >= 12 else None
        rec['W'] = round(sum(W) / len(W)) if len(W) >= 12 else None
        rec['GX'] = round(max(G)) if G else None
        out[d.isoformat()] = rec
    return out


# ---------------------------------------------------------------- download
_LAST = [0.0]
GAP_S = 21  # OGIMET allows one slow query per IP every 20 s (HTTP 501 "quota limit for slow queries")


def fetch(begin, end, block='134'):
    wait = _LAST[0] + GAP_S - time.time()
    if wait > 0:
        time.sleep(wait)
    _LAST[0] = time.time()
    url = f'https://www.ogimet.com/cgi-bin/getsynop?block={block}&begin={begin:%Y%m%d%H%M}&end={end:%Y%m%d%H%M}'
    req = urllib.request.Request(url, headers={'User-Agent': 'prognoza-bar (GitHub Actions, nekomercijalni projekat)'})
    with urllib.request.urlopen(req, timeout=150) as r:
        txt = r.read().decode('utf-8', 'replace')
    rows = [ln.strip() for ln in txt.splitlines() if LINE.match(ln.strip())]
    if not rows and txt.strip():
        raise RuntimeError('OGIMET: ' + txt.strip()[:160])
    return rows


def save_days(rows):
    by = {}
    for ln in rows:
        m = LINE.match(ln)
        by.setdefault(f'{m.group(2)}-{m.group(3)}-{m.group(4)}', {})[ln.split(',', 6)[0] + ln[5:22]] = ln
    changed = 0
    for d, lines in by.items():
        p = os.path.join(SDIR, d[:4], d + '.txt')
        old = {}
        if os.path.exists(p):
            for ln in open(p, encoding='utf-8'):
                ln = ln.strip()
                if LINE.match(ln):
                    old[ln.split(',', 6)[0] + ln[5:22]] = ln
        new = {**old, **lines}
        if new != old:
            os.makedirs(os.path.dirname(p), exist_ok=True)
            open(p, 'w', encoding='utf-8').write('\n'.join(new[k] for k in sorted(new)) + '\n')
            changed += 1
    return changed


def main():
    now = datetime.datetime.now(UTC).replace(minute=0, second=0, microsecond=0)
    log = []
    try:
        ch = save_days(fetch(now - datetime.timedelta(days=3), now))
        log.append(f'zadnja 3 dana: {ch} dana izmijenjeno')
    except Exception as e:
        log.append(f'zadnja 3 dana: greška {e}')
    budget = int(os.environ.get('PROGNOZA_SYNOP_DANA') or 60)
    rok = int(os.environ.get('PROGNOZA_SYNOP_ROK_S') or 300)  # time limit, so the job always reaches the commit step
    t0 = time.time()
    sp = os.path.join(ARH, '_stanje_synop.json')
    try:
        st = json.load(open(sp, encoding='utf-8'))
    except Exception:
        st = {}
    have = sorted(os.path.basename(f)[:10] for f in glob.glob(os.path.join(SDIR, '*', '*.txt')))
    # backfill goes backwards from the oldest day already fetched (file or recorded state)
    cand = [datetime.date.fromisoformat(x) for x in have[:1]]
    if st.get('najstariji'):
        cand.append(datetime.date.fromisoformat(st['najstariji']))
    first = min(cand) if cand else now.date()
    empty = st.get('prazno') or []
    done = 0
    # Backfill: only the stations used in the analysis, one request each; OGIMET is slow for long spans, so the span adapts:
    # halved after a timeout or error (and the same period retried), lengthened while requests are quick.
    span_days = int(st.get('raspon') or 10)
    secs, errs, quota = [], [], 0

    def get_span(a, b):
        n = 0
        for code in BACK_ST:
            t1 = time.time()
            rows = fetch(datetime.datetime(a.year, a.month, a.day, tzinfo=UTC),
                         datetime.datetime(b.year, b.month, b.day, tzinfo=UTC) - datetime.timedelta(minutes=1), block=code)
            secs.append(round(time.time() - t1))
            save_days(rows)
            n += len(rows)
        return n

    while budget > 0 and first > OLDEST:
        if time.time() - t0 > rok:
            log.append(f'zaustavljeno poslije {rok // 60} min (ograničenje vremena)')
            break
        span = min(budget, span_days, (first - OLDEST).days)
        start = first - datetime.timedelta(days=span)
        try:
            n = get_span(start, first)
        except Exception as e:
            errs.append(f'{start} ({span} d): {str(e)[:160]}')
            if 'quota' in str(e) and quota < 3:  # too soon after the previous query: same period again, after a pause
                quota += 1
                time.sleep(GAP_S)
                continue
            if span_days > 2:
                span_days = max(2, span_days // 2)
                time.sleep(15)
                continue
            log.append(f'dopuna od {start}: greška {e}')
            break
        quota = 0
        if secs and max(secs[-len(BACK_ST):]) < 40:
            span_days = min(20, span_days + 2)
        if not n:
            empty.append([start.isoformat(), first.isoformat()])
        first, budget, done = start, budget - span, done + span
    if first <= OLDEST and budget > 0 and empty:  # retry empty spans once, after the backfill reached the start
        a, b = empty.pop(0)
        try:
            get_span(datetime.date.fromisoformat(a), datetime.date.fromisoformat(b))
        except Exception as e:
            empty.insert(0, [a, b])
            log.append(f'ponovo {a}: greška {e}')
    st['raspon'] = span_days
    st['zadnje'] = {'vrijeme': now.isoformat(timespec='minutes'), 'dana': done, 'sekunde_po_upitu': secs, 'greske': errs[-5:]}
    st.update({'najstariji': first.isoformat(), 'prazno': empty})
    os.makedirs(ARH, exist_ok=True)
    json.dump(st, open(sp, 'w', encoding='utf-8'), indent=1)
    have = sorted(os.path.basename(f)[:10] for f in glob.glob(os.path.join(SDIR, '*', '*.txt')))
    log.append(f'{round(time.time() - t0)} s; dopuna unazad: {done} dana; arhiva SYNOP {have[0] if have else "-"} do {have[-1] if have else "-"}, {len(have)} dana')
    print(' · '.join(log))


if __name__ == '__main__':
    main()
