#!/usr/bin/env python3
"""Vrijeme uz satne vrijednosti ZHMS-a (aws-graph.php): pravilo, ispravka starih parova i stalna kontrola.

Pravilo: oznaka S uz satnu vrijednost je KRAJ sata u UTC+2, iako je izvor daje kao da je UTC. Stvarni kraj sata je
S - 2 h (UTC). Utvrđeno 23.12.2026. poređenjem sa SYNOP izvještajima (Bar 13461, Podgorica 13463) za temperaturu i kišu
i sa trenutnim očitavanjima aws_m.php. Isto važi za sve dane od 31.10.2026. Do 23.12.2026. računato je S - 1 h, pa su
mjerenja kasnila 1 h prema modelima.

Sirova arhiva (arhiva/mjerenja) čuva oznake onako kako ih ZHMS daje i nikad se ne mijenja.
Ključ sata u obradi je kraj sata po lokalnom vremenu, isto kao kiša kod Open-Meteo (zbir prethodnog sata).

  python skripte/zhms_sat.py    ispravi stare parove (oni bez polja "sat") i ispiše kontrolu
"""
import datetime, glob, json, os, statistics, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
ROOT = os.path.dirname(HERE)
ARH = os.environ.get('PROGNOZA_ARHIVA', os.path.join(ROOT, 'arhiva'))
DATA = os.environ.get('PROGNOZA_DATA', 'docs/data')
UTC = datetime.timezone.utc
POMAK = 2  # sati: oznaka ZHMS minus stvarni kraj sata (UTC); isti broj je u refresh.js i uzivo.js (ZSAT)
SER = {'T': ('G1.T', 1, 1), 'RH': ('G1.H', 1, 0), 'P': ('G1.RR', 1, 1), 'W': ('G2.BRV', 3.6, 0)}


def jload(p):
    try:
        return json.load(open(p, encoding='utf-8'))
    except Exception:
        return None


def raw(code, var):
    """Raw series by its original stamp: {'YYYY-MM-DDTHH': value}."""
    key, mul, nd = SER[var]
    out = {}
    for f in glob.glob(os.path.join(ARH, 'mjerenja', code, '*.json')):
        j = jload(f) or {}
        t0 = datetime.datetime.fromisoformat(j['t0'].replace('Z', '+00:00'))
        for i, x in enumerate((j.get('serije') or {}).get(key) or []):
            if x is not None:
                v = round(x * mul, nd)
                out[(t0 + datetime.timedelta(hours=i)).strftime('%Y-%m-%dT%H')] = int(v) if nd == 0 else v
    return out


def ispravi():
    """Pairs written before 23.12.2026.: hour h takes the value stored under h + 1 (the last hour from the next day)."""
    n, prazno = 0, 0
    cache = {}

    def last(code, var, day, nxt):
        nonlocal prazno
        if nxt is not None:
            return nxt
        if (code, var) not in cache:
            cache[(code, var)] = raw(code, var)
        d1 = (datetime.date.fromisoformat(day) + datetime.timedelta(days=1)).isoformat()
        v = cache[(code, var)].get(d1 + 'T00')
        prazno += v is None
        return v

    for sub in ('pairs', 'rpairs'):
        recs = {}
        for f in sorted(glob.glob(os.path.join(DATA, sub, '*.json'))):
            r = jload(f)
            if r and r.get('sat') != POMAK:
                recs[r['d']] = (f, r)
        orig = {}
        for d, (f, r) in recs.items():
            orig[d] = {('02BAR010', v): list(a) for v, a in r['obs'].items()} if sub == 'pairs' else \
                      {(c, 'P'): list(s.get('obs') or [None] * 24) for c, s in r['st'].items()}
        for d, (f, r) in recs.items():
            nd = (datetime.date.fromisoformat(d) + datetime.timedelta(days=1)).isoformat()
            for (c, v), a in orig[d].items():
                nx = (orig.get(nd) or {}).get((c, v))
                b = a[1:24] + [last(c, v, d, nx[0] if nx else None)]
                if sub == 'pairs':
                    r['obs'][v] = b
                else:
                    r['st'][c]['obs'] = b
            r['sat'] = POMAK
            json.dump(r, open(f, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)
            n += 1
    return n, prazno


def kontrola(dana=14):
    """Which whole-hour shift fits SYNOP temperature best over the last days. Warns when it is no longer POMAK
    (for example if ZHMS changes the stamp with summer time on 28.3.2027.)."""
    import synop
    kraj = datetime.datetime.now(UTC).date()
    rep = synop.ucitaj((kraj - datetime.timedelta(days=dana)).isoformat(), (kraj + datetime.timedelta(days=1)).isoformat())
    out = {'ocekivano': POMAK, 'dana': dana, 'stanice': {}}
    for st, code in (('13461', '02BAR010'), ('13463', '02PDGR10')):
        z, sd = raw(code, 'T'), {}
        for lag in range(-1, 6):
            e = []
            for t, r in (rep.get(st) or {}).items():
                x = z.get((t + datetime.timedelta(hours=lag)).strftime('%Y-%m-%dT%H'))
                if x is not None and r.get('T') is not None:
                    e.append(x - r['T'])
            if len(e) >= 40:
                sd[lag] = (round(statistics.pstdev(e), 2), len(e))
        if sd:
            best = min(sd, key=lambda k: sd[k][0])
            out['stanice'][st] = {'pomak': best, 'sd': sd[best][0], 'n': sd[best][1]}
    p = [s['pomak'] for s in out['stanice'].values()]
    out['ok'] = all(x == POMAK for x in p) if p else None
    return out


if __name__ == '__main__':
    print('ispravljeno fajlova %d, zadnji sat bez vrijednosti %d' % ispravi())
    print(json.dumps(kontrola(), ensure_ascii=False))
