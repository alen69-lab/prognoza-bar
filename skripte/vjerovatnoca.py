#!/usr/bin/env python3
"""Vjerovatnoća kiše za Bar: više probabilističkih metoda, njihova kombinacija, suvi prozori i procjena za 3 sata.

Dnevna kiša (Bar + 6 stanica ZHMS za obuku, prognoza za Bar, 1-7 dana unaprijed, 7 determinističkih modela):
  klim    klimatologija iz same arhive (učestalost na toj stanici)
  sirovo  udio modela koji daju >= prag
  elr     proširena logistička regresija (Wilks 2009): logit P(Y<q) = c*sqrt(q) - (b0 + b1*sredina^(1/3) + b2*udio + s_stanica)
  bma     Bayesovo usrednjavanje modela (Sloughter i dr. 2007): mješavina po modelu, vjerovatnoća suvog dana logistički,
          količina (Y^(1/3) - 0,2^(1/3)) gama; težine modela i varijansa EM algoritmom
  idr     izotonična distributivna regresija (Henzi, Ziegel i Gneiting 2021) po sredini modela, bez pretpostavke o raspodjeli
  anen    analogni ansambl (Delle Monache i dr. 2013): K najsličnijih prošlih prognoza i šta je tada izmjereno
  ens     ansambl od 212 članova, beta kalibracija (Kull i dr. 2017); samo Bar, samo prag 1 mm
  trenutno  ansambl sa kalibracijom koju sada koristi stranica (learn.py), za poređenje
  komb    kombinacija: linearni pul raspodjela elr/bma/idr/anen sa težinama iz unakrsne provjere,
          a za šansu >= 1 mm u Baru još i miješanje sa ens
Provjera: obuka samo na danima prije provjeravane sedmice (sedmični pomak), Brierov skor za 0,2/1/5/10 mm, BSS prema
klimatologiji, AUC, pouzdanost i rezolucija (Murphy), približni CRPS, blok-bootstrap po sedmicama za razliku prema
trenutnoj metodi. Kombinacija ide na stranicu tek kad je na nezavisnim danima bolja od trenutne metode
u najmanje 90% bootstrap uzoraka (Bar, 1-3 dana unaprijed, bar 30 provjerenih prognoza i 10 kišnih).

Suvi prozori: kopula ansambla (ECC-Q, Schefzik i dr. 2013). Kalibrisana dnevna raspodjela se raspoređuje po članovima
prema njihovom redoslijedu, satni tok kiše ostaje od člana. Daje šansu za suv radni dan (07-17 h), 24 h i 48 h bez kiše.
Kad se skupi dovoljno slučajeva, te šanse se dodatno kalibrišu prema izmjerenom (Platt).

Kiša u naredna 3 sata (prikaz na stranici, satni posao uzivo.py): logistička regresija na kiši u Baru i obalnim stanicama zadnja 3 sata
i prognozi modela, sa poređenjem prema perzistenciji i samim modelima.

Upotreba: python vjerovatnoca.py [--obuka] [--bez-prognoze] [--min-dana 14]
  obuka se radi jednom dnevno (ili sa --obuka), prognoza pri svakom pokretanju.
Piše docs/data/model/prob.json (stranica), prob_fit.json (parametri), nowcast.json (za uzivo.py)
i dopisuje kombinovanu šansu i suve prozore u snimak proračuna u docs/data/runs.
"""
import argparse, datetime, glob, json, math, os, sys
from zoneinfo import ZoneInfo
import numpy as np
from scipy.optimize import minimize
from scipy.special import expit
from scipy.stats import gamma as gammadist

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from skoro import nc_features, NCF, COAST  # noqa: E402

TZ = ZoneInfo('Europe/Podgorica')
DATA = os.environ.get('PROGNOZA_DATA', 'docs/data')
OUT = os.environ.get('PROGNOZA_OUT', 'izlaz')
ap = argparse.ArgumentParser()
ap.add_argument('--obuka', action='store_true', help='obuka iznova, i ako je danas već rađena')
ap.add_argument('--bez-prognoze', action='store_true')
ap.add_argument('--min-dana', type=int, default=14)
A = ap.parse_args()
NOW = datetime.datetime.now(TZ)
TODAY = NOW.date()
os.makedirs(os.path.join(DATA, 'model'), exist_ok=True)

MODELS = ['ecmwf_ifs', 'icon_eu', 'italia_meteo_arpae_icon_2i', 'dmi_harmonie_arome_europe',
          'meteofrance_arpege_europe', 'ukmo_global_deterministic_10km', 'gfs_global']
PLACES = {'bar': 'Bar', '02VIRP20': 'Virpazar', '02ULCN10': 'Ulcinj', '02BUDV20': 'Budva',
          '02CTNJ10': 'Cetinje', '02PDGR10': 'Podgorica', '02HNOV10': 'Herceg Novi'}
G = np.array([0.2, 0.5, 1, 2, 3, 5, 7.5, 10, 15, 20, 30, 40, 60, 80.])  # thresholds, F = P(Y < q)
_e = np.r_[0.0, G]
GW = np.r_[(_e[2:] - _e[:-2]) / 2, (G[-1] - G[-2]) / 2]  # midpoint widths for the approximate CRPS
J02, J1, J5, J10 = 0, 2, 5, 7
GE = np.array([0.2, 1, 2, 5, 10, 20])  # thresholds used to fit the ELR
CDFM = ['elr', 'bma', 'idr', 'anen']
MN = {'klim': 'Klimatologija iz arhive', 'sirovo': 'Udio modela (sirovo)', 'elr': 'Proširena logistička regresija',
      'bma': 'BMA, Bayesovo usrednjavanje modela', 'idr': 'Izotonična distributivna regresija', 'anen': 'Analogni ansambl',
      'ens': 'Ansambl 212, beta kalibracija', 'trenutno': 'Ansambl 212, trenutna kalibracija', 'komb': 'Kombinacija'}
ORD = lambda s: datetime.date.fromisoformat(s).toordinal()
sp = lambda x: np.logaddexp(0, x)
isp = lambda y: np.log(np.expm1(np.maximum(y, 1e-6)))


def jload(p):
    try:
        return json.load(open(p, encoding='utf-8'))
    except Exception:
        return None


def jdump(obj, p):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(obj, open(p, 'w', encoding='utf-8'), separators=(',', ':'), ensure_ascii=False)


def loaddir(sub):
    out = []
    for f in sorted(glob.glob(os.path.join(DATA, sub, '*.json'))):
        x = jload(f)
        if isinstance(x, dict):
            out.append(x)
    return out


def dsum(a, need=23):
    v = [x for x in (a or []) if x is not None]
    return float(sum(v)) if len(v) >= need else None


def r3(x):
    return None if x is None or (isinstance(x, float) and not math.isfinite(x)) else round(float(x), 3)


# ---------------------------------------------------------------- data
def build_rows(P, RP):
    rows = []
    for p in P:
        y = dsum((p.get('obs') or {}).get('P'))
        if y is None:
            continue
        for L in range(1, 8):
            f = {}
            for m in MODELS:
                a = ((p.get('f') or {}).get(m) or {}).get(f'P{L}')
                v = dsum(a) if a else None
                if v is not None:
                    f[m] = v
            if f:
                rows.append({'pl': 'bar', 'd': p['d'], 'o': ORD(p['d']), 'L': L, 'y': y, 'f': f})
    for rp in RP:
        for c, st in (rp.get('st') or {}).items():
            if c not in PLACES:
                continue
            y = dsum(st.get('obs'))
            if y is None:
                continue
            for L in range(1, 8):
                f = {}
                for m, fm in (st.get('f') or {}).items():
                    a = (fm or {}).get(f'P{L}')
                    if m in MODELS and a and len(a) == 8 and all(x is not None for x in a):
                        f[m] = float(sum(a))
                if f:
                    rows.append({'pl': c, 'd': rp['d'], 'o': ORD(rp['d']), 'L': L, 'y': y, 'f': f})
    return rows


def lead_models(rows, L):
    rl = [r for r in rows if r['L'] == L]
    if not rl:
        return []
    return [m for m in MODELS if sum(1 for r in rl if m in r['f']) >= 0.8 * len(rl)]


def make_X(rows, ms):
    keep = []
    for r in rows:
        v = [r['f'][m] for m in ms if m in r['f']]
        if len(v) >= max(2, math.ceil(0.6 * len(ms))):
            keep.append(r)
    n, k = len(keep), len(ms)
    Fm = np.full((n, k), np.nan)
    for i, r in enumerate(keep):
        for j, m in enumerate(ms):
            if m in r['f']:
                Fm[i, j] = max(0.0, r['f'][m])
    mean = np.nanmean(Fm, 1) if n else np.zeros(0)
    Z = np.cbrt(Fm)
    if n:
        rowm = np.nanmean(Z, 1)
        Z = np.where(np.isnan(Z), rowm[:, None], Z)
    return {'pl': np.array([r['pl'] for r in keep]), 'o': np.array([r['o'] for r in keep], int), 'd': [r['d'] for r in keep],
            'y': np.array([r['y'] for r in keep], float), 'F': Fm, 'mean': mean, 'cr': np.cbrt(mean),
            'pw': np.nanmean(np.where(np.isnan(Fm), np.nan, Fm >= 1), 1) if n else np.zeros(0), 'Z': Z, 'n': n}


def sub(X, m):
    out = {}
    for k, v in X.items():
        if k == 'n':
            continue
        out[k] = [v[i] for i in np.where(m)[0]] if isinstance(v, list) else v[m]
    out['n'] = int(np.sum(m)) if m.dtype == bool else len(m)
    return out


def weights(X, m, target_o, span):
    w = np.where(X['pl'][m] == 'bar', 2.0, 1.0)
    if span >= 300:  # a year of archive: favour the same part of the year
        dd = np.abs(X['o'][m] - target_o) % 365.25
        dd = np.minimum(dd, 365.25 - dd)
        w = w * (0.15 + np.exp(-0.5 * (dd / 45) ** 2))
    return w


def mono(F):
    return np.clip(np.maximum.accumulate(np.clip(F, 0, 1), axis=1), 0, 1)


# ---------------------------------------------------------------- methods
def fit_klim(X, w):
    ind = (X['y'][:, None] < G[None, :]).astype(float)
    allF = (w[:, None] * ind).sum(0) / w.sum()
    per = {}
    for p in np.unique(X['pl']):
        m = X['pl'] == p
        per[p] = ((w[m, None] * ind[m]).sum(0) + 5 * allF) / (w[m].sum() + 5)
    return {'all': allF, 'per': per}


def pred_klim(par, X):
    return np.array([par['per'].get(p, par['all']) for p in X['pl']]).reshape(-1, len(G))


def pred_sirovo(X):
    Fm = X['F']
    cnt = np.sum(~np.isnan(Fm), 1)
    out = np.stack([np.sum(Fm < q, 1) / np.maximum(cnt, 1) for q in G], 1)
    return mono(out)


def fit_elr(X, w, places):
    gq = np.sqrt(GE)
    t = (X['y'][:, None] < GE[None, :]).astype(float)
    S = np.array([[p == c for c in places] for p in X['pl']], float).reshape(len(X['y']), len(places))
    W, N, lam = w.sum(), len(w), 2.0

    def f(th):
        c, b, s = sp(th[0]), th[1:4], th[4:]
        eta = b[0] + b[1] * X['cr'] + b[2] * X['pw'] + S @ s
        p = expit(c * gq[None, :] - eta[:, None])
        loss = -np.sum(w[:, None] * (t * np.log(p + 1e-12) + (1 - t) * np.log(1 - p + 1e-12))) / W + lam * np.sum(s ** 2) / N + 1e-4 * np.sum(b ** 2)
        gz = w[:, None] * (p - t) / W
        geta = -gz.sum(1)
        g = np.r_[np.sum(gz * gq[None, :]) * expit(th[0]),
                  geta.sum() + 2e-4 * b[0], geta @ X['cr'] + 2e-4 * b[1], geta @ X['pw'] + 2e-4 * b[2],
                  S.T @ geta + 2 * lam * s / N]
        return loss, g

    r = minimize(f, np.r_[0.5, -1.0, 1.5, 1.0, np.zeros(len(places))], jac=True, method='L-BFGS-B')
    return {'c': float(sp(r.x[0])), 'b': r.x[1:4].tolist(), 's': {p: float(v) for p, v in zip(places, r.x[4:])}}


def pred_elr(par, X):
    eta = par['b'][0] + par['b'][1] * X['cr'] + par['b'][2] * X['pw'] + np.array([par['s'].get(p, 0.0) for p in X['pl']])
    return mono(expit(par['c'] * np.sqrt(G)[None, :] - eta[:, None]))


C02 = 0.2 ** (1 / 3)


def logit_fit(Xd, yv, w, ridge=1e-2):
    beta = np.zeros(Xd.shape[1])
    for _ in range(50):
        p = expit(Xd @ beta)
        g = Xd.T @ (w * (p - yv)) + ridge * beta
        H = (Xd * (w * p * (1 - p))[:, None]).T @ Xd + ridge * np.eye(len(beta))
        step = np.linalg.solve(H, g)
        beta -= step
        if np.max(np.abs(step)) < 1e-7:
            break
    return beta


def fit_bma(X, w):
    Fm, y = X['F'], X['y']
    n, K = Fm.shape
    ii, kk = np.where(~np.isnan(Fm))
    fv = Fm[ii, kk]
    xr, dl = np.cbrt(fv), (fv < 0.05).astype(float)
    dry = y < 0.2
    v = np.cbrt(np.maximum(y, 0.2)) - C02 + 0.01  # wet amount on the cube-root scale, >0
    Ad = np.c_[np.ones_like(xr), xr, dl]
    a = logit_fit(Ad, dry[ii].astype(float), w[ii])
    wm = ~dry[ii]
    if wm.sum() >= 5:
        Bd = np.c_[np.ones(wm.sum()), xr[wm]]
        ww = w[ii][wm]
        b = np.linalg.lstsq(Bd * np.sqrt(ww)[:, None], v[ii][wm] * np.sqrt(ww), rcond=None)[0]
    else:
        b = np.array([0.5, 0.5])
    P0 = expit(Ad @ a)
    MU = np.maximum(b[0] + b[1] * xr, 0.05)
    wk = np.ones(K) / K
    c = np.array([0.1, 0.005])
    vv = v[ii]
    for it in range(40):
        V = np.maximum(c[0] + c[1] * fv, 1e-3)
        dens = np.where(dry[ii], P0, (1 - P0) * gammadist.pdf(vv, MU ** 2 / V, scale=V / MU))
        Gm = np.zeros((n, K))
        Gm[ii, kk] = wk[kk] * dens
        tot = Gm.sum(1, keepdims=True)
        tot[tot <= 0] = 1e-300
        Zr = Gm / tot
        wk_new = (w[:, None] * Zr).sum(0) / w.sum()
        wk_new = wk_new / wk_new.sum()
        zz = Zr[ii, kk] * w[ii]
        if wm.sum() >= 5:
            def fc(cc):
                Vc = np.maximum(sp(cc[0]) + sp(cc[1]) * fv[wm], 1e-3)
                return -np.sum(zz[wm] * gammadist.logpdf(vv[wm], MU[wm] ** 2 / Vc, scale=Vc / MU[wm]))
            c = sp(minimize(fc, isp(c), method='L-BFGS-B').x)
        done = np.max(np.abs(wk_new - wk)) < 1e-4
        wk = wk_new
        if done and it > 3:
            break
    return {'a': a.tolist(), 'b': b.tolist(), 'c': c.tolist(), 'w': wk.tolist()}


def pred_bma(par, X):
    Fm = X['F']
    a, b, c, wk = np.array(par['a']), np.array(par['b']), np.array(par['c']), np.array(par['w'])
    out = np.zeros((len(Fm), len(G)))
    vq = np.cbrt(G) - C02 + 0.01
    for i in range(len(Fm)):
        av = ~np.isnan(Fm[i])
        f = Fm[i, av]
        wv = wk[av] / wk[av].sum()
        xr = np.cbrt(f)
        P0 = expit(a[0] + a[1] * xr + a[2] * (f < 0.05))
        MU = np.maximum(b[0] + b[1] * xr, 0.05)
        V = np.maximum(c[0] + c[1] * f, 1e-3)
        Fk = P0[:, None] + (1 - P0[:, None]) * gammadist.cdf(vq[None, :], (MU ** 2 / V)[:, None], scale=(V / MU)[:, None])
        Fk[:, 0] = P0
        out[i] = wv @ Fk
    return mono(out)


def pava(yv, wv):
    """Weighted pool-adjacent-violators, non-decreasing fit."""
    vals, wts, cnt = [], [], []
    for y_, w_ in zip(yv, wv):
        vals.append(y_); wts.append(w_); cnt.append(1)
        while len(vals) > 1 and vals[-2] > vals[-1]:
            w2 = wts[-2] + wts[-1]
            v2 = (vals[-2] * wts[-2] + vals[-1] * wts[-1]) / w2
            c2 = cnt[-2] + cnt[-1]
            vals[-2:], wts[-2:], cnt[-2:] = [v2], [w2], [c2]
    return np.repeat(vals, cnt)


def pred_idr(Xtr, w, Xt, clim):
    x = Xtr['mean']
    order = np.argsort(x, kind='stable')
    ux, inv = np.unique(x[order], return_inverse=True)
    W = np.bincount(inv, w[order])
    ys = Xtr['y'][order]
    out = np.zeros((Xt['n'], len(G)))
    for j, q in enumerate(G):
        pe = pava(np.bincount(inv, w[order] * (ys >= q)) / W, W)  # P(Y >= q) non-decreasing in x
        out[:, j] = 1 - np.interp(Xt['mean'], ux, pe)
    al = 10 / (10 + len(x) / 10)  # small-sample shrinkage toward climatology
    return mono((1 - al) * out + al * clim)


def pred_anen(Xtr, w, Xt, clim):
    Z = Xtr['Z']
    sd = np.std(Z, 0) + 0.05
    K = int(np.clip(round(math.sqrt(len(Z))), 8, 30))
    K = min(K, len(Z))
    out = np.zeros((Xt['n'], len(G)))
    for i in range(Xt['n']):
        d = np.sqrt(np.mean(((Z - Xt['Z'][i]) / sd) ** 2, 1)) + 0.25 * (Xtr['pl'] != Xt['pl'][i])
        idx = np.argpartition(d, K - 1)[:K]
        ww = w[idx]
        ind = (Xtr['y'][idx][:, None] < G[None, :]).astype(float)
        out[i] = ((ww[:, None] * ind).sum(0) + 2 * clim[i]) / (ww.sum() + 2)
    return mono(out)


def softmax(z):
    e = np.exp(z - np.max(z))
    return e / e.sum()


def pool_fit(Fs, y, pl):
    """Pool weights minimising the approximate CRPS (Bar rows count 3x), relative to equal weights, shrunk toward equal."""
    t = (y[:, None] < G[None, :]).astype(float)
    k = len(Fs)
    rw = np.where(pl == 'bar', 3.0, 1.0)
    crps = lambda Fp: np.sum(rw * ((Fp - t) ** 2 * GW).sum(1)) / rw.sum()
    base = crps(sum(Fs) / k) or 1.0

    def f(th):
        wv = softmax(np.r_[0.0, th])
        return crps(sum(wv[c] * Fs[c] for c in range(k))) / base + 0.1 * np.sum((wv - 1 / k) ** 2)

    return softmax(np.r_[0.0, minimize(f, np.zeros(k - 1), method='L-BFGS-B').x])


def fit_beta(p, o):
    pc = np.clip(p, 0.005, 0.995)
    l1, l2 = np.log(pc), -np.log(1 - pc)

    def f(th):
        a, b, c = sp(th[0]), sp(th[1]), th[2]
        q = np.clip(expit(a * l1 + b * l2 + c), 1e-9, 1 - 1e-9)
        return -np.sum(o * np.log(q) + (1 - o) * np.log(1 - q)) + 0.5 * ((a - 1) ** 2 + (b - 1) ** 2 + c ** 2)

    th = minimize(f, np.r_[isp(1.0), isp(1.0), 0.0], method='L-BFGS-B').x
    return [float(sp(th[0])), float(sp(th[1])), float(th[2])]


def pred_beta(par, p):
    pc = np.clip(np.asarray(p, float), 0.005, 0.995)
    return expit(par[0] * np.log(pc) - par[1] * np.log(1 - pc) + par[2])


def fit_pav_map(p, o):
    """The calibration map learn.py uses for the page and the messages (bins, shrinkage, PAV)."""
    pts = []
    for lo, hi in ((0, .1), (.1, .3), (.3, .5), (.5, .7), (.7, .9), (.9, 1.01)):
        m = (p >= lo) & (p < hi)
        if m.any():
            x, fo, n = p[m].mean(), o[m].mean(), m.sum()
            pts.append((x, x + (fo - x) * n / (n + 10), n))
    xs = [x for x, _, _ in pts]
    ys = pava([y for _, y, _ in pts], [n for _, _, n in pts]) if pts else []
    return [0.0] + list(xs) + [1.0], [0.0] + list(ys) + [1.0]


def pred_pav(mp, p):
    return np.interp(p, mp[0], mp[1])


# ---------------------------------------------------------------- scores
def auc(p, o):
    o = o.astype(bool)
    n1, n0 = o.sum(), (~o).sum()
    if n1 == 0 or n0 == 0:
        return None
    r = np.argsort(np.argsort(p, kind='stable'), kind='stable').astype(float) + 1
    for v in np.unique(p):  # average ranks for ties
        m = p == v
        if m.sum() > 1:
            r[m] = r[m].mean()
    return float((r[o].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def murphy(p, o, bins=10):
    k = np.minimum((p * bins).astype(int), bins - 1)
    ob = o.mean()
    rel = res = 0.0
    for b in range(bins):
        m = k == b
        if m.any():
            rel += m.sum() * (p[m].mean() - o[m].mean()) ** 2
            res += m.sum() * (o[m].mean() - ob) ** 2
    n = len(p)
    return rel / n, res / n, ob * (1 - ob)


def score_block(Fs, P1, y, m):
    """Fs: method -> CDF (n x G) or None; P1: method -> p1 array. m: rows."""
    if m.sum() == 0:
        return None
    o = (y[m][:, None] >= G[None, :]).astype(float)
    t = 1 - o
    out = {'n': int(m.sum()), 'nk': int(o[:, J1].sum())}
    kl = None
    for meth in list(Fs) + [k for k in P1 if k not in Fs]:
        r = {}
        if Fs.get(meth) is not None:
            F = Fs[meth][m]
            pe = 1 - F
            for nm, j in (('b02', J02), ('b1', J1), ('b5', J5), ('b10', J10)):
                r[nm] = float(np.mean((pe[:, j] - o[:, j]) ** 2))
            r['crps'] = float(np.mean(((F - t) ** 2 * GW).sum(1)))
        p1 = P1[meth][m] if meth in P1 else 1 - Fs[meth][m][:, J1]
        r['b1'] = float(np.mean((p1 - o[:, J1]) ** 2))
        r['auc'] = auc(p1, o[:, J1])
        rel, res, unc = murphy(np.clip(p1, 0, 1), o[:, J1])
        r['rel'], r['res'], r['unc'] = rel, res, unc
        out[meth] = r
        if meth == 'klim':
            kl = r['b1']
    if kl:
        for meth in out:
            if isinstance(out[meth], dict):
                out[meth]['bss'] = 1 - out[meth]['b1'] / kl if kl > 0 else None
    return out


def boot(d, wk, reps=2000, seed=7):
    weeks = np.unique(wk)
    if len(weeks) < 3:
        return None
    rng = np.random.default_rng(seed)
    sums = np.array([d[wk == k].sum() for k in weeks])
    cnts = np.array([(wk == k).sum() for k in weeks])
    idx = rng.integers(0, len(weeks), (reps, len(weeks)))
    means = sums[idx].sum(1) / cnts[idx].sum(1)
    return {'d': float(d.mean()), 'p_bolje': float(np.mean(means < 0)), 'ci': [float(np.percentile(means, 5)), float(np.percentile(means, 95))]}


# ---------------------------------------------------------------- ensemble pairs (Bar)
def ens_pairs(runs):
    out = {}
    for r in sorted(runs, key=lambda x: x.get('gen', '')):
        try:
            gd = datetime.datetime.fromisoformat(r['gen'].replace('Z', '+00:00')).astimezone(TZ).date()
        except Exception:
            continue
        for k, d in enumerate(r.get('date') or []):
            try:
                L = (datetime.date.fromisoformat(d) - gd).days
            except Exception:
                continue
            v = (r.get('pr1') or [None] * 20)[k] if k < len(r.get('pr1') or []) else None
            if 1 <= L <= 7 and v is not None:
                out[(d, L)] = v / 100
    return out


# ---------------------------------------------------------------- training
def train(rows, runs):
    ENS = ens_pairs(runs)
    span = (max(r['o'] for r in rows) - min(r['o'] for r in rows)) if rows else 0
    places = sorted({r['pl'] for r in rows}, key=lambda c: list(PLACES).index(c))
    fit = {'date': TODAY.isoformat(), 'span': int(span), 'leads': {}}
    ver, pooled = {}, {}
    for L in range(1, 8):
        ms = lead_models(rows, L)
        if len(ms) < 2:
            continue
        X = make_X([r for r in rows if r['L'] == L], ms)
        if X['n'] < 20:
            continue
        days = np.unique(X['o'])
        ens = np.array([ENS.get((d, L), np.nan) if p == 'bar' else np.nan for d, p in zip(X['d'], X['pl'])])
        OOS = {k: np.full((X['n'], len(G)), np.nan) for k in ['klim', 'sirovo'] + CDFM}
        P1 = {k: np.full(X['n'], np.nan) for k in ('ens', 'trenutno')}
        starts = list(days[A.min_dana::7]) if len(days) > A.min_dana else []
        blocks = []
        for bi, s in enumerate(starts):
            e = starts[bi + 1] if bi + 1 < len(starts) else days[-1] + 1
            te, tr = (X['o'] >= s) & (X['o'] < e), X['o'] < s
            if not te.any() or len(np.unique(X['o'][tr])) < A.min_dana:
                continue
            w = weights(X, tr, s, span)
            Xtr, Xte = sub(X, tr), sub(X, te)
            kp = fit_klim(Xtr, w)
            cl = pred_klim(kp, Xte)
            OOS['klim'][te] = cl
            OOS['sirovo'][te] = pred_sirovo(Xte)
            OOS['elr'][te] = pred_elr(fit_elr(Xtr, w, places), Xte)
            OOS['bma'][te] = pred_bma(fit_bma(Xtr, w), Xte)
            OOS['idr'][te] = pred_idr(Xtr, w, Xte, cl)
            OOS['anen'][te] = pred_anen(Xtr, w, Xte, cl)
            em = tr & ~np.isnan(ens)
            et = te & ~np.isnan(ens)
            if et.any():
                o_tr = (X['y'][em] >= 1).astype(float)
                P1['ens'][et] = pred_beta(fit_beta(ens[em], o_tr), ens[et]) if em.sum() >= 25 else ens[et]
                P1['trenutno'][et] = pred_pav(fit_pav_map(ens[em], o_tr), ens[et]) if em.sum() >= 40 else ens[et]
            blocks.append((s, e, te))
        # nested pool and mixing with the ensemble: block b uses only out-of-sample results of earlier blocks
        komb = np.full((X['n'], len(G)), np.nan)
        kp1 = np.full(X['n'], np.nan)
        for s, e, te in blocks:
            prior = (X['o'] < s) & ~np.isnan(OOS['elr'][:, 0])
            if len(np.unique(X['o'][prior])) >= 10:
                wv = pool_fit([OOS[c][prior] for c in CDFM], X['y'][prior], X['pl'][prior])
            else:
                wv = np.ones(len(CDFM)) / len(CDFM)
            komb[te] = sum(wv[i] * OOS[c][te] for i, c in enumerate(CDFM))
            pe = prior & ~np.isnan(P1['ens'])
            lam = mix_lambda(1 - komb[pe][:, J1] if pe.any() else None, P1['ens'][pe], X['y'][pe])
            kp1[te] = np.where(np.isnan(P1['ens'][te]), 1 - komb[te][:, J1], (1 - lam) * (1 - komb[te][:, J1]) + lam * P1['ens'][te])
        OOS['komb'] = komb
        pooled[L] = {'X': X, 'OOS': OOS, 'P1': P1, 'kp1': kp1}
        # final parameters from all days, for the operational forecast
        allm = np.ones(X['n'], bool)
        w = weights(X, allm, TODAY.toordinal(), span)
        ok = ~np.isnan(OOS['elr'][:, 0])
        wv = pool_fit([OOS[c][ok] for c in CDFM], X['y'][ok], X['pl'][ok]) if len(np.unique(X['o'][ok])) >= 10 else np.ones(len(CDFM)) / len(CDFM)
        pe = ok & ~np.isnan(P1['ens'])
        lam = mix_lambda(1 - OOS['komb'][pe][:, J1] if pe.any() else None, P1['ens'][pe], X['y'][pe])
        em = ~np.isnan(ens)
        oe = (X['y'][em] >= 1).astype(float)
        fit['leads'][str(L)] = {'ms': ms, 'n': X['n'], 'dana': int(len(days)),
                                'elr': fit_elr(X, w, places), 'bma': fit_bma(X, w),
                                'pool': {c: round(float(v), 4) for c, v in zip(CDFM, wv)}, 'lam': round(lam, 3),
                                'ens': fit_beta(ens[em], oe) if em.sum() >= 25 else None,
                                'trenutno': [list(map(float, z)) for z in fit_pav_map(ens[em], oe)] if em.sum() >= 40 else None}
    # verification tables
    groups = {'1': [1], '2': [2], '3': [3], '1-3': [1, 2, 3], '4-7': [4, 5, 6, 7]}
    for gname, Ls in groups.items():
        Ls = [L for L in Ls if L in pooled]
        if not Ls:
            continue
        cat = lambda f: np.concatenate([f(pooled[L]) for L in Ls])
        y = cat(lambda q: q['X']['y'])
        pl = cat(lambda q: q['X']['pl'])
        Fs = {k: cat(lambda q, k=k: q['OOS'][k]) for k in ['klim', 'sirovo'] + CDFM + ['komb']}
        ok = ~np.isnan(Fs['komb'][:, 0]) & ~np.isnan(Fs['klim'][:, 0])
        ver[gname] = {}
        for pname, pm in (('bar', pl == 'bar'), ('sve', np.ones(len(y), bool))):
            sc = score_block(Fs, {}, y, ok & pm)
            if sc:
                ver[gname][pname] = sc
        e1, t1, k1 = cat(lambda q: q['P1']['ens']), cat(lambda q: q['P1']['trenutno']), cat(lambda q: q['kp1'])
        em = ok & (pl == 'bar') & ~np.isnan(e1) & ~np.isnan(t1)
        if em.sum():
            sc = score_block({'klim': Fs['klim'], 'sirovo': Fs['sirovo']}, {'ens': e1, 'trenutno': t1, 'komb': k1}, y, em)
            ver[gname]['bar_ansambl'] = sc
    # decision: does the combination beat the method in use today (Bar, 1-3 days)?
    dec = {'on': False}
    Ls = [L for L in (1, 2, 3) if L in pooled]
    if Ls:
        cat = lambda f: np.concatenate([f(pooled[L]) for L in Ls])
        y, pl, o = cat(lambda q: q['X']['y']), cat(lambda q: q['X']['pl']), cat(lambda q: q['X']['o'])
        k1, t1 = cat(lambda q: q['kp1']), cat(lambda q: q['P1']['trenutno'])
        m = (pl == 'bar') & ~np.isnan(k1) & ~np.isnan(t1)
        ob = (y >= 1).astype(float)
        n, nk = int(m.sum()), int(ob[m].sum())
        b = boot((k1[m] - ob[m]) ** 2 - (t1[m] - ob[m]) ** 2, o[m] // 7) if n else None
        dec.update({'n': n, 'nk': nk, 'boot': b})
        if n < 30 or nk < 10:
            dec['zasto'] = f'Premalo provjerenih prognoza za Bar s arhiviranim ansamblom ({n} od 30, od toga kišnih {nk} od 10).'
        elif b and b['p_bolje'] >= 0.9:
            dec['on'] = True
            dec['zasto'] = f'Kombinacija je bolja od trenutne metode u {round(100 * b["p_bolje"])}% bootstrap uzoraka.'
        else:
            dec['zasto'] = f'Kombinacija još nije pouzdano bolja od trenutne metode ({round(100 * (b or {}).get("p_bolje", 0))}% uzoraka, treba 90%).'
        mall = ~np.isnan(cat(lambda q: q['OOS']['komb'])[:, 0])
        Fk, Fr = cat(lambda q: q['OOS']['komb']), cat(lambda q: q['OOS']['sirovo'])
        dec['vs_sirovo'] = boot((1 - Fk[mall][:, J1] - ob[mall]) ** 2 - (1 - Fr[mall][:, J1] - ob[mall]) ** 2, o[mall] // 7) if mall.any() else None
    fit['odluka'] = dec
    return fit, ver


def mix_lambda(pk, pe, y):
    if pk is None or len(pe) < 20:
        return 0.5
    o = (y >= 1).astype(float)
    grid = np.linspace(0, 1, 21)
    return float(grid[np.argmin([np.mean(((1 - l) * pk + l * pe - o) ** 2) for l in grid])])


# ---------------------------------------------------------------- live verification of what was actually forecast
def live_ver(runs, P):
    obs = {p['d']: dsum((p.get('obs') or {}).get('P')) for p in P}
    acc = {}
    for r in runs:
        kp = r.get('kp')
        if not isinstance(kp, dict):
            continue
        try:
            gd = datetime.datetime.fromisoformat(r['gen'].replace('Z', '+00:00')).astimezone(TZ).date()
        except Exception:
            continue
        dates = r.get('date') or []
        for d, p in kp.items():
            y = obs.get(d)
            if y is None or p is None:
                continue
            L = (datetime.date.fromisoformat(d) - gd).days
            g = '0-1' if L <= 1 else '2-3' if L <= 3 else '4-7'
            e = (r.get('pr1') or [None] * 20)[dates.index(d)] if d in dates else None
            a = acc.setdefault(g, {'n': 0, 'bk': 0.0, 'be': 0.0, 'ne': 0})
            o = 1.0 if y >= 1 else 0.0
            a['n'] += 1; a['bk'] += (p / 100 - o) ** 2
            if e is not None:
                a['ne'] += 1; a['be'] += (e / 100 - o) ** 2
    return {g: {'n': a['n'], 'brier_komb': a['bk'] / a['n'], 'brier_ansambl': a['be'] / a['ne'] if a['ne'] else None} for g, a in acc.items() if a['n']}


# ---------------------------------------------------------------- windows (ECC)
EVENTS = {'rd': 'suv radni dan 07–17 h', 'd24': '24 h bez kiše', 'd48': '48 h bez kiše'}


def ev_range(ev, k, s):
    end = {'rd': k * 24 + 17, 'd24': (k + 1) * 24 + 7, 'd48': (k + 2) * 24 + 7}[ev]
    return k * 24 + s, end


def quantiles_from_cdf(F, u):
    """F: CDF on G (P(Y<q)); u: levels. Values below P(Y<0.2) are dry (0)."""
    x = np.zeros(len(u))
    for i, uu in enumerate(u):
        if uu <= F[0]:
            x[i] = 0.0
        elif uu > F[-1]:
            x[i] = G[-1]
        else:
            j = int(np.searchsorted(F, uu))
            j = max(1, min(j, len(G) - 1))
            f0, f1 = F[j - 1], F[j]
            x[i] = G[j - 1] + (uu - f0) / (f1 - f0) * (G[j] - G[j - 1]) if f1 > f0 else G[j]
    return x


def ecc_windows(EM, cdf_by_date, gen):
    t0 = EM['t0'][:10]
    Pm = np.array([[np.nan if v is None else v for v in row] for row in EM['P']], float)
    M, H = Pm.shape
    nd = H // 24
    d0 = datetime.date.fromisoformat(t0)
    rng = np.random.default_rng(int(datetime.datetime.fromisoformat(gen.replace('Z', '+00:00')).timestamp()) % 2 ** 31)
    S = np.full_like(Pm, np.nan)
    for k in range(nd):
        hs = slice(k * 24, k * 24 + 24)
        R = Pm[:, hs].sum(1)  # nan if any hour missing
        ok = ~np.isnan(R)
        d = (d0 + datetime.timedelta(days=k)).isoformat()
        F = cdf_by_date.get(d)
        if F is None or ok.sum() < 20:
            S[:, hs] = Pm[:, hs]
            continue
        idx = np.where(ok)[0]
        order = idx[np.lexsort((rng.random(len(idx)), R[idx]))]
        x = quantiles_from_cdf(F, (np.arange(1, len(order) + 1) - 0.5) / len(order))
        wet = [j for j in idx if R[j] >= 0.05]
        for j, xv in zip(order, x):
            h = Pm[j, hs]
            if R[j] >= 0.05:
                S[j, hs] = h * xv / R[j]
            elif xv > 0:  # member was dry but the calibrated share says rain: borrow the timing of a wet member
                if wet:
                    jj = wet[int(rng.integers(len(wet)))]
                    S[j, hs] = Pm[jj, hs] * xv / R[jj]
                else:
                    h0 = int(rng.integers(0, 22)); S[j, hs] = 0.0; S[j, k * 24 + h0:k * 24 + h0 + 3] = xv / 3
            else:
                S[j, hs] = 0.0
    out = {}
    hnow = NOW.hour
    for k in range(nd):
        d = (d0 + datetime.timedelta(days=k)).isoformat()
        if d < TODAY.isoformat():
            continue
        s = max(7, hnow + 1) if d == TODAY.isoformat() else 7
        rec = {'s': s}
        for ev in EVENTS:
            a, b = ev_range(ev, k, s)
            if ev == 'rd' and s >= 17:
                continue
            if b > H or a >= b:
                continue
            raw = Pm[:, a:b].sum(1)
            ecc = S[:, a:b].sum(1)
            mr, me = ~np.isnan(raw), ~np.isnan(ecc)
            if mr.sum() < 20:
                continue
            rec[ev] = [round(100 * float(np.mean(raw[mr] < 0.2))), round(100 * float(np.mean(ecc[me] < 0.2)))] if me.sum() >= 20 else [round(100 * float(np.mean(raw[mr] < 0.2))), None]
        out[d] = rec
    return out


def win_cal(runs, P):
    """Verify archived window chances against the measured hourly rain in Bar; Platt recalibration when enough."""
    obs = {}
    for p in P:
        for h, v in enumerate((p.get('obs') or {}).get('P') or []):
            obs[f"{p['d']}T{h:02d}"] = v
    cases = {ev: [] for ev in EVENTS}
    for r in runs:
        win = r.get('win')
        if not isinstance(win, dict):
            continue
        try:
            gd = datetime.datetime.fromisoformat(r['gen'].replace('Z', '+00:00')).astimezone(TZ).date()
        except Exception:
            continue
        for d, rec in win.items():
            dd = datetime.date.fromisoformat(d)
            for ev in EVENTS:
                if not rec.get(ev):
                    continue
                a, b = ev_range(ev, 0, rec.get('s', 7))
                vals = []
                for hh in range(a, b):
                    day = (dd + datetime.timedelta(days=hh // 24)).isoformat()
                    vals.append(obs.get(f'{day}T{hh % 24:02d}'))
                if any(v is None for v in vals):
                    continue
                cases[ev].append(((dd - gd).days, rec[ev][0], rec[ev][1], 1.0 if sum(vals) < 0.2 else 0.0, dd.toordinal()))
    res = {}
    for ev, cs in cases.items():
        if not cs:
            continue
        o = np.array([c[3] for c in cs])
        raw = np.array([c[1] for c in cs], float) / 100
        ecc = np.array([np.nan if c[2] is None else c[2] for c in cs], float) / 100
        ecc = np.where(np.isnan(ecc), raw, ecc)
        r = {'n': len(cs), 'suvih': int(o.sum()), 'brier_sirovo': float(np.mean((raw - o) ** 2)), 'brier_ecc': float(np.mean((ecc - o) ** 2)), 'on': False}
        if len(cs) >= 60 and 10 <= o.sum() <= len(cs) - 10:
            wk = np.array([c[4] for c in cs]) // 7
            lg = lambda p: np.log(np.clip(p, .01, .99) / (1 - np.clip(p, .01, .99)))
            cvp = np.full(len(cs), np.nan)
            for k in np.unique(wk):  # leave one week out
                tr, te = wk != k, wk == k
                beta = logit_fit(np.c_[np.ones(tr.sum()), lg(ecc[tr])], o[tr], np.ones(tr.sum()), ridge=1.0)
                cvp[te] = expit(beta[0] + beta[1] * lg(ecc[te]))
            r['brier_cal'] = float(np.mean((cvp - o) ** 2))
            beta = logit_fit(np.c_[np.ones(len(cs)), lg(ecc)], o, np.ones(len(cs)), ridge=1.0)
            r['ab'] = [float(beta[0]), float(beta[1])]
            r['on'] = r['brier_cal'] < r['brier_ecc']
        res[ev] = r
    return res


# ---------------------------------------------------------------- nowcast (next 3 hours) training
def hourly_series(P, RP):
    bar, mod, st = {}, {}, {c: {} for c in COAST}
    for p in P:
        for h in range(24):
            k = f"{p['d']}T{h:02d}"
            bar[k] = ((p.get('obs') or {}).get('P') or [None] * 24)[h]
            mod[k] = {m: ((p['f'].get(m) or {}).get('P1') or [None] * 24)[h] for m in MODELS if p['f'].get(m)}
    for rp in RP:
        for c in COAST:
            o = ((rp.get('st') or {}).get(c) or {}).get('obs')
            if o:
                for h in range(24):
                    st[c][f"{rp['d']}T{h:02d}"] = o[h]
    return bar, mod, st


def key_shift(k, dh):
    t = datetime.datetime.fromisoformat(k + ':00') + datetime.timedelta(hours=dh)
    return t.strftime('%Y-%m-%dT%H')


def train_nowcast(P, RP):
    bar, mod, st = hourly_series(P, RP)
    X, y, wk = [], [], []
    for k in sorted(bar):
        past = [bar.get(key_shift(k, -2)), bar.get(key_shift(k, -1)), bar.get(k)]
        fut = [bar.get(key_shift(k, h)) for h in (1, 2, 3)]
        if any(v is None for v in past + fut):
            continue
        nbp = {c: [st[c].get(key_shift(k, -2)), st[c].get(key_shift(k, -1)), st[c].get(k)] for c in COAST}
        mh = [mod.get(key_shift(k, h)) or {} for h in (1, 2, 3)]
        f = nc_features(past, nbp, [[x.get(m) for x in mh] for m in MODELS])
        if f is None:
            continue
        X.append(f); y.append(1.0 if sum(fut) >= 0.2 else 0.0)
        wk.append(datetime.date.fromisoformat(k[:10]).toordinal() // 7)
    res = {'date': TODAY.isoformat(), 'features': NCF, 'on': False, 'n': len(y)}
    if len(y) < 200:
        res['zasto'] = f'Premalo sati u arhivi ({len(y)} od 200).'
        return res
    X, y, wk = np.array(X), np.array(y), np.array(wk)
    weeks = np.unique(wk)
    cvp = {k: np.full(len(y), np.nan) for k in ('nowcast', 'perzistencija', 'modeli', 'klim')}
    for i, k in enumerate(weeks):
        if i < 2:
            continue
        tr, te = wk < k, wk == k
        mu, sd = X[tr].mean(0), X[tr].std(0) + 1e-6
        Xs = lambda Z: np.c_[np.ones(len(Z)), (Z - mu) / sd]
        b = logit_fit(Xs(X[tr]), y[tr], np.ones(tr.sum()), ridge=1.0)
        cvp['nowcast'][te] = expit(Xs(X[te]) @ b)
        bm = logit_fit(Xs(X[tr])[:, [0, 5, 6]], y[tr], np.ones(tr.sum()), ridge=1.0)
        cvp['modeli'][te] = expit(Xs(X[te])[:, [0, 5, 6]] @ bm)
        for v in (0.0, 1.0):
            m_tr = tr & (X[:, 0] == v)
            cvp['perzistencija'][te & (X[:, 0] == v)] = (y[m_tr].sum() + 1) / (m_tr.sum() + 2)
        cvp['klim'][te] = y[tr].mean()
    ok = ~np.isnan(cvp['nowcast'])
    br = {k: float(np.mean((v[ok] - y[ok]) ** 2)) for k, v in cvp.items()} if ok.any() else {}
    mu, sd = X.mean(0), X.std(0) + 1e-6
    b = logit_fit(np.c_[np.ones(len(y)), (X - mu) / sd], y, np.ones(len(y)), ridge=1.0)
    res.update({'coef': b.tolist(), 'mu': mu.tolist(), 'sd': sd.tolist(), 'cv': {'n': int(ok.sum()), 'dogadjaja': int(y[ok].sum()), 'brier': br}})
    if ok.sum() >= 500 and y[ok].sum() >= 40 and br['nowcast'] < min(br['perzistencija'], br['modeli']):
        res['on'] = True
        res['zasto'] = 'Na nezavisnim sedmicama bolja i od perzistencije i od samih modela.'
    else:
        res['zasto'] = f'Još nije pouzdano bolja od perzistencije i modela (provjereno {int(ok.sum())} sati, {int(y[ok].sum())} s kišom; treba 500 i 40).'
    return res


# ---------------------------------------------------------------- prediction
def ens_cdf(D, k):
    """CDF on G from the 212-member ensemble: exceedance chances at 0.2/1/5/10/25 mm and the 10/50/90% amounts."""
    if k is None:
        return None
    pts = {}
    for q, key in ((0.2, 'pr02'), (1, 'pr1'), (5, 'pr5'), (10, 'pr10'), (25, 'pr25')):
        v = (D.get(key) or [None] * (k + 1))[k] if k < len(D.get(key) or []) else None
        if v is not None:
            pts[q] = v / 100
    for key, e in (('p10', 0.9), ('p50', 0.5), ('p90', 0.1)):
        v = (D.get(key) or [None] * (k + 1))[k] if k < len(D.get(key) or []) else None
        if v is not None and v >= 0.2 and not any(abs(v - q) < 1e-9 for q in pts):
            pts[float(v)] = e
    if len(pts) < 2:
        return None
    qs = np.array(sorted(pts))
    ex = np.minimum.accumulate(np.array([pts[q] for q in qs]))
    lq = np.log(qs)
    out = np.interp(np.log(G), lq, ex)
    hi = G > qs[-1]
    out[hi] = ex[-1] * (qs[-1] / G[hi]) ** 2
    return 1 - out


def predict(fit, rows, F, runs_dir_file):
    MD, D = F.get('MD') or {}, F.get('D') or {}
    span = fit.get('span', 0)
    days = []
    cdf_by_date = {}
    for i, d in enumerate(MD.get('date') or []):
        L = (datetime.date.fromisoformat(d) - TODAY).days
        if L < 0 or L > 7:
            continue
        par = fit['leads'].get(str(max(1, L)))
        if not par:
            continue
        ms = par['ms']
        f = {m: v['P'][i] for m, v in (MD.get('m') or {}).items() if m in ms and i < len(v.get('P') or []) and v['P'][i] is not None}
        Xp = make_X([{'pl': 'bar', 'd': d, 'o': ORD(d), 'L': L, 'y': np.nan, 'f': f}], ms)
        if Xp['n'] == 0:
            continue
        Xtr = make_X([r for r in rows if r['L'] == max(1, L)], ms)
        w = weights(Xtr, np.ones(Xtr['n'], bool), TODAY.toordinal(), span)
        cl = pred_klim(fit_klim(Xtr, w), Xp)
        comp = {'elr': pred_elr(par['elr'], Xp), 'bma': pred_bma(par['bma'], Xp),
                'idr': pred_idr(Xtr, w, Xp, cl), 'anen': pred_anen(Xtr, w, Xp, cl)}
        Fp = mono(sum(par['pool'][c] * comp[c] for c in CDFM))[0]
        p1 = 1 - Fp[J1]
        k = (D.get('date') or []).index(d) if d in (D.get('date') or []) else None
        pe = (D['pr1'][k] / 100) if k is not None and D.get('pr1') and D['pr1'][k] is not None else None
        pens = float(pred_beta(par['ens'], [pe])[0]) if (pe is not None and par.get('ens')) else pe
        p1f = (1 - par['lam']) * p1 + par['lam'] * pens if pens is not None else p1
        Fe = ens_cdf(D, k) if pens is not None else None
        if Fe is not None:  # the whole distribution follows the same mix as the 1 mm chance
            Fp = mono(((1 - par['lam']) * Fp + par['lam'] * Fe)[None, :])[0]
        q = quantiles_from_cdf(Fp, [0.1, 0.5, 0.9])
        cdf_by_date[d] = Fp
        ratio = min(1.0, p1f / max(1 - Fp[J1], 1e-6))  # heavier-rain chances scaled with the calibrated 1 mm chance
        days.append({'d': d, 'L': L, 'p1': round(100 * p1f), 'p02': round(100 * max(1 - Fp[J02], p1f)), 'p5': round(100 * (1 - Fp[J5]) * ratio),
                     'p10': round(100 * (1 - Fp[J10]) * ratio), 'q10': round(q[0], 1), 'q50': round(q[1], 1), 'q90': round(q[2], 1),
                     'm': {**{c: round(100 * (1 - comp[c][0][J1])) for c in CDFM}, 'ens': None if pens is None else round(100 * pens),
                           'sirovo': round(100 * (1 - pred_sirovo(Xp)[0][J1])), 'pul': round(100 * p1)}})
    return days, cdf_by_date


def main():
    P, RP, RUNS = loaddir('pairs'), loaddir('rpairs'), loaddir('runs')
    rows = build_rows(P, RP)
    fpath, vpath, npath, opath = (os.path.join(DATA, 'model', n) for n in ('prob_fit.json', 'prob_ver.json', 'nowcast.json', 'prob.json'))
    fit = jload(fpath)
    if A.obuka or not fit or fit.get('date') != TODAY.isoformat():
        if not rows:
            sys.exit('arhiva je prazna')
        fit, ver = train(rows, RUNS)
        jdump(fit, fpath)
        jdump({'date': TODAY.isoformat(), 'ver': ver, 'uzivo': live_ver(RUNS, P), 'prozori': win_cal(RUNS, P)}, vpath)
        jdump(train_nowcast(P, RP), npath)
        print('obuka gotova:', ', '.join(f"dan {L}: {v['dana']} dana, {v['n']} slučajeva" for L, v in fit['leads'].items()))
    else:
        print('obuka je danas već urađena')
    V = jload(vpath) or {}
    NC = jload(npath) or {}
    out = {'updated': NOW.isoformat(timespec='minutes'), 'obuka': fit.get('date'), 'metode': MN, 'dogadjaji': EVENTS,
           'arhiva': {'dana_bar': len({r['d'] for r in rows if r['pl'] == 'bar'}), 'slucajeva': len(rows),
                      'od': min((r['d'] for r in rows), default=None), 'do': max((r['d'] for r in rows), default=None)},
           'odluka': fit.get('odluka'), 'pool': {L: v['pool'] for L, v in fit['leads'].items()},
           'lam': {L: v['lam'] for L, v in fit['leads'].items()}, 'ver': V.get('ver'), 'uzivo': V.get('uzivo'),
           'prozori_ver': V.get('prozori'), 'nowcast': {k: NC.get(k) for k in ('on', 'zasto', 'cv', 'n')}}
    F = jload(os.path.join(DATA, 'forecast', 'latest.json'))
    if F and not A.bez_prognoze:
        days, cdfs = predict(fit, rows, F, None)
        out['fc'] = {'gen': F.get('gen'), 'days': days}
        EM = jload(os.path.join(OUT, 'clanovi.json'))
        win = ecc_windows(EM, cdfs, F['gen']) if EM and EM.get('P') else {}
        cal = V.get('prozori') or {}
        for d, rec in win.items():
            for ev in EVENTS:
                c = cal.get(ev) or {}
                if rec.get(ev) and c.get('on') and rec[ev][1] is not None:
                    pc = min(max(rec[ev][1] / 100, .01), .99)
                    rec[ev].append(round(100 * float(expit(c['ab'][0] + c['ab'][1] * math.log(pc / (1 - pc))))))
        out['win'] = {'gen': F.get('gen'), 'days': win}
        rid = F['gen'][:16].replace(':', '-')
        rp = os.path.join(DATA, 'runs', rid + '.json')
        snap = jload(rp)
        if snap is not None:
            snap['kp'] = {x['d']: x['p1'] for x in days}
            snap['kp5'] = {x['d']: x['p5'] for x in days}
            if win:
                snap['win'] = {d: {k: v for k, v in rec.items()} for d, rec in win.items()}
            jdump(snap, rp)
        print('prognoza:', ' · '.join(f"{x['d'][5:]} {x['p1']}%" for x in days))
        if win:
            print('suvi prozori (sirovo/ECC):', ' · '.join(f"{d[5:]} rd {rec.get('rd')} d24 {rec.get('d24')}" for d, rec in list(win.items())[:4]))
    jdump(out, opath)
    od = fit.get('odluka') or {}
    print('kombinacija u upotrebi:', 'da' if od.get('on') else 'ne', '-', od.get('zasto', ''))


main()
