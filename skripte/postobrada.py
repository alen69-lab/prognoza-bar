#!/usr/bin/env python3
"""Naknadna obrada prognoza za Bar i susjedne stanice ZHMS.

Metode:
  Temperatura (Bar, satno, 1-3 dana unaprijed; 7 modela za 1 dan, 6 za 2 i 3 dana jer HARMONIE ide samo 1 dan)
    - pomak po dijelu dana (postojeći sistem, poluživot 21 dan)
    - regresioni MOS po modelu: T_obs = b0 + b1*T_model + dnevni hod (sin, cos) + bura + jugo [+ vjetar modela za 1 dan]
    - višemodelski MOS: isto, sa temperaturama svih 7 modela kao prediktorima
    - EMOS (Gneiting i dr. 2005): N(mu, c^2 + d^2*varijansa modela), mu iz višemodelskog MOS-a,
      c i d minimumom CRPS-a na greškama unakrsne provjere po danima
  Padavine (Bar + 6 stanica, dnevno, 1-6 dana unaprijed)
    - EMOS sa cenzurisanom, pomjerenom gama raspodjelom (Scheuerer i Hamill 2015), minimum CRPS:
        mu = softplus(a0 + (a1 + s_st)*sredina), sigma = softplus(b0 + b1*MD + b2*sredina), pomak = -softplus(c0)
        (sredina i srednja apsolutna razlika MD prognoza modela; s_st je dodatak nagibu za svaku stanicu,
         sa kaznom lambda*sum(s_st^2), ostali parametri su zajednički za sve stanice)
  Verifikacija: MAE, CRPS, Brierov skor, pokrivenost intervala, dijagrami pouzdanosti po stanici.

Svaka metoda se provjerava na nezavisnim danima: za dan D parametri se računaju samo iz dana prije D.
Na kraju se parametri računaju iz svih dana i snimaju u koeficijenti.json, za operativnu upotrebu.

Upotreba:
  python3 postobrada.py --pairs DIR --rpairs DIR --izlaz DIR [--runs DIR]
                        [--min-dana 14] [--prozor 0] [--poluzivot 0] [--sezona 0] [--lambda 1.0]
  --prozor N     obuka samo na zadnjih N dana (0 = svi raniji dani)
  --poluzivot H  noviji dani imaju veću težinu, sa poluživotom H dana (0 = jednake težine)
  --sezona S     obuka samo na danima unutar +-S dana istog dijela godine (za višegodišnju arhivu; 0 = isključeno)
Potrebno: Python 3.9+, numpy, scipy, matplotlib.
"""
import argparse, csv, datetime, glob, json, math, os
import numpy as np
from scipy.optimize import minimize
from scipy.special import gammainc, beta as betafn
from scipy.stats import norm, gamma as gammadist

ap = argparse.ArgumentParser()
ap.add_argument('--pairs', required=True)
ap.add_argument('--rpairs')
ap.add_argument('--runs')
ap.add_argument('--izlaz', default='izlaz_postobrada')
ap.add_argument('--min-dana', type=int, default=14)
ap.add_argument('--prozor', type=int, default=0)
ap.add_argument('--poluzivot', type=float, default=0)
ap.add_argument('--sezona', type=int, default=0)
ap.add_argument('--lambda', dest='lam', type=float, default=1.0)
A = ap.parse_args()
OUT = A.izlaz
os.makedirs(os.path.join(OUT, 'slike'), exist_ok=True)

MODELS = ['ecmwf_ifs', 'icon_eu', 'italia_meteo_arpae_icon_2i', 'dmi_harmonie_arome_europe',
          'meteofrance_arpege_europe', 'ukmo_global_deterministic_10km', 'gfs_global']
NAMES = {'ecmwf_ifs': 'ECMWF IFS', 'icon_eu': 'ICON-EU', 'italia_meteo_arpae_icon_2i': 'ICON-2I',
         'dmi_harmonie_arome_europe': 'HARMONIE', 'meteofrance_arpege_europe': 'ARPEGE',
         'ukmo_global_deterministic_10km': 'UKMO', 'gfs_global': 'GFS'}
STN = {'bar': 'Bar', '02VIRP20': 'Virpazar', '02ULCN10': 'Ulcinj', '02BUDV20': 'Budva',
       '02CTNJ10': 'Cetinje', '02PDGR10': 'Podgorica', '02HNOV10': 'Herceg Novi'}
ORD = lambda s: datetime.date.fromisoformat(s).toordinal()


def load(d):
    out = []
    for f in sorted(glob.glob(os.path.join(d, '*.json'))):
        x = json.load(open(f, encoding='utf-8'))
        out.append(x.get('data', x) if isinstance(x.get('data'), dict) else x)
    return out


def regime(dg):
    if dg is None:
        return 'ostalo'
    return 'bura' if 10 <= dg <= 80 else 'jugo' if 100 <= dg <= 170 else 'ostalo'


def train_weights(days, d):
    """Mask and weights of training rows for test day d (ordinal)."""
    m = days < d
    if A.prozor:
        m &= days >= d - A.prozor
    if A.sezona:
        doy = np.array([datetime.date.fromordinal(int(x)).timetuple().tm_yday for x in days])
        dd = datetime.date.fromordinal(int(d)).timetuple().tm_yday
        diff = np.minimum(abs(doy - dd), 365 - abs(doy - dd))
        m &= diff <= A.sezona
    w = np.where(m, 0.5 ** ((d - days) / A.poluzivot) if A.poluzivot else 1.0, 0.0)
    return m, w


def ridge(X, y, w, lam):
    """Weighted ridge with standardised predictors; column 0 is the intercept (not penalised)."""
    mu = np.average(X[:, 1:], axis=0, weights=w)
    sd = np.sqrt(np.average((X[:, 1:] - mu) ** 2, axis=0, weights=w))
    sd[sd < 1e-9] = 1
    Z = np.column_stack([np.ones(len(X)), (X[:, 1:] - mu) / sd])
    P = np.eye(Z.shape[1]) * lam
    P[0, 0] = 0
    b = np.linalg.solve(Z.T @ (Z * w[:, None]) + P, Z.T @ (w * y))
    return {'mu': mu, 'sd': sd, 'b': b}


def ridge_pred(fit, X):
    return np.column_stack([np.ones(len(X)), (X[:, 1:] - fit['mu']) / fit['sd']]) @ fit['b']


def crps_norm(m, s, y):
    z = (y - m) / s
    return s * (z * (2 * norm.cdf(z) - 1) + 2 * norm.pdf(z) - 1 / math.sqrt(math.pi))


def crps_ens(E, y):
    """Empirical CRPS of an ensemble (rows = cases, columns = members)."""
    return np.mean(abs(E - y[:, None]), axis=1) - 0.5 * np.mean(abs(E[:, :, None] - E[:, None, :]), axis=(1, 2))


def crps_csg(y, k, th, d):
    """CRPS of the censored, shifted gamma distribution (Scheuerer and Hamill 2015)."""
    yt = (y - d) / th
    ct = -d / th
    F = lambda a, x: gammainc(a, np.maximum(x, 0))
    return (th * yt * (2 * F(k, yt) - 1) - th * ct * F(k, ct) ** 2
            + th * k * (1 + 2 * F(k, ct) * F(k + 1, ct) - F(k, ct) ** 2 - 2 * F(k + 1, yt))
            - th * k / math.pi * betafn(0.5, k + 0.5) * (1 - F(2 * k, 2 * ct)))


sp = lambda x: np.logaddexp(0, x)


def w_csv(name, header, rows):
    with open(os.path.join(OUT, name), 'w', newline='', encoding='utf-8-sig') as f:
        c = csv.writer(f)
        c.writerow(header)
        for r in rows:
            c.writerow(['' if v is None else (round(v, 3) if isinstance(v, float) else v) for v in r])


P = sorted(load(A.pairs), key=lambda p: p['d'])
RP = sorted(load(A.rpairs), key=lambda p: p['d']) if A.rpairs and os.path.isdir(A.rpairs) else []
RUNS = sorted(load(A.runs), key=lambda r: r['gen']) if A.runs and os.path.isdir(A.runs) else []
COEF = {'opis': 'Parametri izračunati iz svih dana arhive; formule su u zaglavlju postobrada.py.',
        'arhiva': {'od': P[0]['d'], 'do': P[-1]['d']}, 'temperatura': {}, 'padavine': {}}

# ======================= TEMPERATURE =======================
TR, TREG, TPRED, TWIN = [], [], [], []
for L in (1, 2, 3):
    # models that give temperature this many days ahead (HARMONIE has only 1 day)
    msT = [m for m in MODELS if sum(1 for p in P for h in range(24) if p['f'].get(m) and p['f'][m].get(f'T{L}')
                                    and p['f'][m][f'T{L}'][h] is not None) >= 0.8 * 24 * len(P)]
    K = len(msT)
    rows = []
    for p in P:
        o = p['obs']
        for h in range(24):
            ot = o['T'][h]
            T = [p['f'][m][f'T{L}'][h] if p['f'].get(m) and p['f'][m].get(f'T{L}') else None for m in msT]
            if ot is None or any(t is None for t in T):
                continue
            W = [(p['f'][m].get('W1') or [None] * 24)[h] for m in msT] if L == 1 else [0] * K
            rg = regime((p.get('Dm') or [None] * 24)[h])
            rows.append((ORD(p['d']), p['d'], h, ot, T, [0 if x is None else x for x in W], rg))
    if not rows:
        continue
    days = np.array([r[0] for r in rows])
    y = np.array([r[3] for r in rows])
    Tm = np.array([r[4] for r in rows])
    Wm = np.array([r[5] for r in rows])
    hrs = np.array([r[2] for r in rows])
    s, c = np.sin(2 * np.pi * hrs / 24), np.cos(2 * np.pi * hrs / 24)
    bura = np.array([r[6] == 'bura' for r in rows], float)
    jugo = np.array([r[6] == 'jugo' for r in rows], float)
    quarter = hrs // 6

    def X_model(j):
        cols = [np.ones(len(y)), Tm[:, j], s, c, bura, jugo] + ([Wm[:, j]] if L == 1 else [])
        return np.column_stack(cols)

    X_multi = np.column_stack([np.ones(len(y)), Tm, s, c, bura, jugo])

    def emos_fit(mask, w):
        """EMOS (Gneiting i dr. 2005): sredina iz višemodelskog MOS-a, sigma^2 = c^2 + d^2 * varijansa modela.
        c i d se biraju minimumom CRPS-a na greškama unakrsne provjere po danima (5 grupa), da raspodjela
        ne bude preuska: greške na danima koje model nije vidio veće su od grešaka na danima obuke."""
        rf = ridge(X_multi[mask], y[mask], w[mask], A.lam)
        idx = np.where(mask)[0]
        ud = np.unique(days[idx])
        fold = {d_: i % 5 for i, d_ in enumerate(ud)}
        fid = np.array([fold[d_] for d_ in days[idx]])
        res = np.zeros(len(idx))
        for k_ in range(5):
            tr_, te_ = idx[fid != k_], idx[fid == k_]
            if len(te_) == 0 or len(np.unique(days[tr_])) < 5:
                continue
            res[fid == k_] = y[te_] - ridge_pred(ridge(X_multi[tr_], y[tr_], w[tr_], A.lam), X_multi[te_])
        vr, ww = Tm[idx].var(1), w[idx] / w[idx].sum()
        f = lambda q: np.sum(ww * crps_norm(0.0, np.sqrt(q[0] ** 2 + q[1] ** 2 * vr) + 1e-6, res))
        q = minimize(f, np.array([max(res.std(), 0.3), 0.5]), method='L-BFGS-B').x
        return {'mu': rf['mu'], 'sd': rf['sd'], 'b': rf['b'], 'c': abs(q[0]), 'd': abs(q[1])}

    def emos_pred(fit, idx):
        Z = np.column_stack([np.ones(idx.sum()), (X_multi[idx, 1:] - fit['mu']) / fit['sd']])
        return Z @ fit['b'], np.sqrt(fit['c'] ** 2 + fit['d'] ** 2 * Tm[idx].var(1))

    test_days = [d for d in np.unique(days) if len(np.unique(days[days < d])) >= A.min_dana]
    pred = {k: np.full(len(y), np.nan) for k in ('sirovo', 'pomak', 'mos_model', 'mos_vise', 'ngr')}
    ngr_sd = np.full(len(y), np.nan)
    for d in test_days:
        te = days == d
        m, w = train_weights(days, d)
        if len(np.unique(days[m])) < A.min_dana:
            continue
        pred['sirovo'][te] = np.median(Tm[te], 1)
        # current system: bias per 6-hour quarter, half-life 21 days
        hw = 0.5 ** ((d - days) / 21.0)
        cor = Tm[te].copy()
        for j in range(K):
            for q in range(4):
                mq = m & (quarter == q)
                if mq.sum() >= 24:
                    cor[quarter[te] == q, j] -= np.average(Tm[mq, j] - y[mq], weights=hw[mq])
        pred['pomak'][te] = np.median(cor, 1)
        pm = []
        for j in range(K):
            X = X_model(j)
            pm.append(ridge_pred(ridge(X[m], y[m], w[m], A.lam), X[te]))
        pred['mos_model'][te] = np.median(np.array(pm), 0)
        pred['mos_vise'][te] = ridge_pred(ridge(X_multi[m], y[m], w[m], A.lam), X_multi[te])
        pred['ngr'][te], ngr_sd[te] = emos_pred(emos_fit(m, w), te)
    ev = ~np.isnan(pred['ngr'])
    crps_raw = crps_ens(Tm[ev], y[ev]).mean()
    crps_ngr = crps_norm(pred['ngr'][ev], ngr_sd[ev], y[ev]).mean()
    z90 = norm.ppf(0.9)
    cover = np.mean(abs(y[ev] - pred['ngr'][ev]) <= z90 * ngr_sd[ev])
    lab = {'sirovo': f'medijan {K} modela, bez korekcije', 'pomak': 'pomak po dijelu dana (postojeći sistem)',
           'mos_model': 'MOS po modelu, medijan', 'mos_vise': 'višemodelski MOS', 'ngr': 'EMOS, sredina raspodjele'}
    for k in pred:
        e = pred[k][ev] - y[ev]
        TR.append([L, lab[k], float(np.mean(abs(e))), float(np.mean(e)), float(np.sqrt(np.mean(e ** 2))),
                   float(crps_raw) if k == 'sirovo' else float(crps_ngr) if k == 'ngr' else None,
                   float(cover) if k == 'ngr' else None, int(ev.sum()), len(test_days)])
        for rg in ('bura', 'jugo', 'ostalo'):
            mr = ev & np.array([r[6] == rg for r in rows])
            if mr.sum():
                TREG.append([L, lab[k], rg, float(np.mean(abs(pred[k][mr] - y[mr]))), int(mr.sum())])
    for i in np.where(ev)[0]:
        r = rows[i]
        TPRED.append([r[1], f'{r[2]:02d}:00', L, r[6], r[3]] + [float(pred[k][i]) for k in pred] + [float(ngr_sd[i])])
    # sensitivity of the multi-model MOS to the training window (lead 1)
    if L == 1:
        for win in (14, 21, 28, 0):
            err = []
            for d in test_days:
                te = days == d
                m = (days < d) & ((days >= d - win) if win else True)
                if len(np.unique(days[m])) < min(A.min_dana, win or A.min_dana):
                    continue
                err.append(abs(ridge_pred(ridge(X_multi[m], y[m], np.ones(m.sum()), A.lam), X_multi[te]) - y[te]))
            TWIN.append(['svi raniji dani' if not win else f'zadnjih {win} dana', float(np.mean(np.concatenate(err))), int(sum(len(e) for e in err))])
    # final parameters from all days, for operational use
    allm, allw = np.ones(len(y), bool), np.ones(len(y))
    fit = ridge(X_multi, y, allw, A.lam)
    ef = emos_fit(allm, allw)
    COEF['temperatura'][f'dan_{L}'] = {
        'visemodelski_MOS': {'prediktori': [f'T {NAMES[m]}' for m in msT] + ['sin(2pi h/24)', 'cos(2pi h/24)', 'bura', 'jugo'],
                             'sredina': fit['mu'].round(4).tolist(), 'std': fit['sd'].round(4).tolist(), 'koef_standardizovani': fit['b'].round(4).tolist(),
                             'lambda': A.lam},
        'EMOS': {'koef_standardizovani': np.round(ef['b'], 4).tolist(), 'sredina': ef['mu'].round(4).tolist(), 'std': ef['sd'].round(4).tolist(),
                 'c': round(float(ef['c']), 4), 'd': round(float(ef['d']), 4),
                 'formula': 'N(mu, c^2 + d^2*varijansa modela); mu = koef . [1, (prediktori - sredina)/std], prediktori kao kod višemodelskog MOS-a'}}

w_csv('temperatura_rezultati.csv', ['dana_unaprijed', 'metoda', 'MAE_C', 'pomak_C', 'RMSE_C', 'CRPS_C', 'pokrivenost_80pct_intervala', 'broj_sati', 'broj_dana_provjere'], TR)
w_csv('temperatura_po_rezimu.csv', ['dana_unaprijed', 'metoda', 'rezim_vjetra', 'MAE_C', 'broj_sati'], TREG)
w_csv('temperatura_duzina_obuke.csv', ['prozor_obuke', 'MAE_C_visemodelski_MOS_1_dan', 'broj_sati'], TWIN)
w_csv('temperatura_prognoze.csv', ['datum', 'sat', 'dana_unaprijed', 'rezim', 'izmjereno', 'sirovo', 'pomak', 'mos_model', 'mos_vise', 'emos_sredina', 'emos_sigma'], TPRED)
print('temperatura gotova')


# ======================= PRECIPITATION =======================
def dsum(a, need=23):
    v = [x for x in (a or []) if x is not None]
    return sum(v) if len(v) >= need else None


def model_daily_bar(f, L):
    a = f.get(f'P{L}')
    return dsum(a) if a else None


prow = []  # (station, day, L, obs, [model totals], {model: total})
for p in P:
    o = dsum(p['obs']['P'])
    if o is None:
        continue
    for L in range(1, 8):
        tot = {m: model_daily_bar(p['f'][m], L) for m in MODELS if p['f'].get(m) and p['f'][m].get(f'P{L}')}
        prow.append(('bar', p['d'], L, o, {m: v for m, v in tot.items() if v is not None}))
for rp in RP:
    for c, st in rp['st'].items():
        o = dsum(st['obs'])
        if o is None:
            continue
        for L in range(1, 8):
            tot = {}
            for m, f in (st.get('f') or {}).items():
                a = f.get(f'P{L}')
                if a and len(a) == 8 and all(x is not None for x in a):
                    tot[m] = sum(a)
            prow.append((c, rp['d'], L, o, tot))

# Bar 212-member ensemble chance from the refresh snapshots (latest run issued L days earlier)
ENS212 = {}
for r in RUNS:
    gd = (datetime.datetime.fromisoformat(r['gen'].replace('Z', '+00:00')) + datetime.timedelta(hours=1)).date()
    for k, d in enumerate(r['date']):
        L = (datetime.date.fromisoformat(d) - gd).days
        if 1 <= L <= 7 and r['pr1'][k] is not None:
            ENS212[(d, L)] = r['pr1'][k] / 100

PRES, PPRED, REL = [], [], []
for L in range(1, 7):
    ms = [m for m in MODELS if sum(1 for r in prow if r[2] == L and m in r[4]) > 0.8 * sum(1 for r in prow if r[2] == L)]
    if len(ms) < 3:
        continue
    rows = [r for r in prow if r[2] == L and all(m in r[4] for m in ms)]
    if not rows:
        continue
    days = np.array([ORD(r[1]) for r in rows])
    y = np.array([r[3] for r in rows], float)
    E = np.array([[r[4][m] for m in ms] for r in rows], float)
    mn = E.mean(1)
    md = np.mean(abs(E[:, :, None] - E[:, None, :]), axis=(1, 2))

    STS = [c for c in STN if any(r[0] == c for r in prow)]
    S = np.array([[r[0] == c for c in STS] for r in rows], float)
    NP = 6 + len(STS)

    def params(q, idx):
        mu = sp(q[0] + (q[1] + S[idx] @ q[6:]) * mn[idx]) + 1e-3
        sg = sp(q[2] + q[3] * md[idx] + q[4] * mn[idx]) + 1e-3
        dl = -sp(q[5])
        return (mu / sg) ** 2, sg ** 2 / mu, dl

    def fit_csg(mask, w):
        ww = w[mask] / w[mask].sum()
        f = lambda q: np.sum(ww * crps_csg(y[mask], *params(q, mask))) + A.lam * np.sum(q[6:] ** 2) / mask.sum()
        best = None
        for x0 in ([0.0, 1.0, 0.0, 1.0, 0.3, 0.0], [0.5, 0.6, 0.5, 0.5, 0.5, -1.0]):
            r = minimize(f, np.array(x0 + [0.0] * len(STS)), method='L-BFGS-B')
            if best is None or r.fun < best.fun:
                best = r
        return best.x

    test_days = [d for d in np.unique(days) if len(np.unique(days[days < d])) >= A.min_dana]
    out = {k: np.full(len(y), np.nan) for k in ('p1', 'p10', 'q50', 'q10', 'q90', 'crps', 'k', 'th', 'dl')}
    for d in test_days:
        te = days == d
        m, w = train_weights(days, d)
        if len(np.unique(days[m])) < A.min_dana:
            continue
        q = fit_csg(m, w)
        k, th, dl = params(q, te)
        out['k'][te], out['th'][te], out['dl'][te] = k, th, dl
        out['p1'][te] = 1 - gammadist.cdf(1 - dl, k, scale=th)
        out['p10'][te] = 1 - gammadist.cdf(10 - dl, k, scale=th)
        for nm, pq in (('q10', .1), ('q50', .5), ('q90', .9)):
            out[nm][te] = np.maximum(0, gammadist.ppf(pq, k, scale=th) + dl)
        out['crps'][te] = crps_csg(y[te], k, th, dl)
    ev = ~np.isnan(out['crps'])
    raw_p1 = np.mean(E >= 1, 1)
    raw_p10 = np.mean(E >= 10, 1)
    raw_crps = crps_ens(E, y)
    o1, o10 = (y >= 1).astype(float), (y >= 10).astype(float)
    stations = ['sve'] + sorted({r[0] for r in rows}, key=lambda c: list(STN).index(c))
    for st in stations:
        sm = ev & (np.array([r[0] == st for r in rows]) if st != 'sve' else True)
        if not sm.any():
            continue
        nm = 'Bar i 6 stanica' if st == 'sve' else STN[st]
        PRES.append([L, nm, f'sirovo ({len(ms)} modela)', float(raw_crps[sm].mean()), float(np.mean((raw_p1[sm] - o1[sm]) ** 2)),
                     float(np.mean((raw_p10[sm] - o10[sm]) ** 2)), float(np.mean(abs(np.median(E[sm], 1) - y[sm]))), int(sm.sum()), int(o1[sm].sum())])
        PRES.append([L, nm, 'EMOS (CSGD)', float(out['crps'][sm].mean()), float(np.mean((out['p1'][sm] - o1[sm]) ** 2)),
                     float(np.mean((out['p10'][sm] - o10[sm]) ** 2)), float(np.mean(abs(out['q50'][sm] - y[sm]))), int(sm.sum()), int(o1[sm].sum())])
        if st == 'bar':
            ek = [(i, ENS212.get((rows[i][1], L))) for i in np.where(sm)[0]]
            ek = [(i, v) for i, v in ek if v is not None]
            if ek:
                ii = np.array([i for i, _ in ek]); pv = np.array([v for _, v in ek])
                PRES.append([L, nm, 'ansambl 212 članova, sirovo', None, float(np.mean((pv - o1[ii]) ** 2)), None, None, len(ek), int(o1[ii].sum())])
                PRES.append([L, nm, 'EMOS na istim danima', None, float(np.mean((out['p1'][ii] - o1[ii]) ** 2)), None, None, len(ek), int(o1[ii].sum())])
    for i in np.where(ev)[0]:
        r = rows[i]
        PPRED.append([STN[r[0]], r[1], L, r[3], float(mn[i]), float(raw_p1[i]), float(out['p1'][i]), float(out['p10'][i]),
                      float(out['q10'][i]), float(out['q50'][i]), float(out['q90'][i]), float(out['k'][i]), float(out['th'][i]), float(out['dl'][i])])
    if L <= 3:
        for i in np.where(ev)[0]:
            REL.append((rows[i][0], 'EMOS', out['p1'][i], o1[i]))
            REL.append((rows[i][0], 'sirovo', raw_p1[i], o1[i]))
            if rows[i][0] == 'bar' and (rows[i][1], L) in ENS212:
                REL.append(('bar', 'ansambl212', ENS212[(rows[i][1], L)], o1[i]))
    q = fit_csg(np.ones(len(y), bool), np.ones(len(y)))
    COEF['padavine'][f'dan_{L}'] = {'modeli': [NAMES[m] for m in ms], 'q': np.round(q[:6], 4).tolist(),
                                   'dodatak_nagibu_po_stanici': {STN[c]: round(float(v), 4) for c, v in zip(STS, q[6:])},
                                   'formula': 'mu=softplus(q0+(q1+s_stanica)*sredina); sigma=softplus(q2+q3*MD+q4*sredina); pomak=-softplus(q5); k=(mu/sigma)^2; theta=sigma^2/mu; Y=max(0, Gamma(k,theta)+pomak)',
                                   'broj_slucajeva': len(y)}

w_csv('padavine_rezultati.csv', ['dana_unaprijed', 'stanica', 'metoda', 'CRPS_mm', 'Brier_1mm', 'Brier_10mm', 'MAE_medijana_mm', 'broj_dana', 'kisnih_dana'], PRES)
w_csv('padavine_prognoze.csv', ['stanica', 'datum', 'dana_unaprijed', 'izmjereno_mm', 'sredina_modela_mm', 'sansa_1mm_sirovo', 'sansa_1mm_EMOS',
                                'sansa_10mm_EMOS', 'q10_mm', 'medijan_mm', 'q90_mm', 'gama_k', 'gama_theta', 'pomak_mm'], PPRED)
print('padavine gotove')

# ======================= RELIABILITY (per station, leads 1-3 pooled) =======================
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

BINS = [0, .1, .3, .5, .7, .9, 1.0001]
rel_rows = []
order = [c for c in STN if any(r[0] == c for r in REL)]
fig, axs = plt.subplots(2, 4, figsize=(11, 5.8), sharex=True, sharey=True)
COL = {'EMOS': '#1f5f8b', 'sirovo': '#c46a2b', 'ansambl212': '#6a8f3a'}
LAB = {'EMOS': 'EMOS', 'sirovo': 'sirovo (udio modela)', 'ansambl212': 'ansambl 212 članova'}
for ax, st in zip(axs.flat, order + ['sve']):
    ax.plot([0, 1], [0, 1], color='#999', lw=0.8, ls='--')
    for meth in ('sirovo', 'ansambl212', 'EMOS'):
        v = [(p, o) for s, mth, p, o in REL if mth == meth and (st == 'sve' or s == st)]
        if not v:
            continue
        xs, ys, ns = [], [], []
        for lo, hi in zip(BINS, BINS[1:]):
            b = [(p, o) for p, o in v if lo <= p < hi]
            if b:
                xs.append(np.mean([p for p, _ in b])); ys.append(np.mean([o for _, o in b])); ns.append(len(b))
                rel_rows.append(['Bar i 6 stanica' if st == 'sve' else STN[st], LAB[meth], f'{int(lo * 100)}-{int(min(hi, 1) * 100)}', float(xs[-1]), float(ys[-1]), len(b)])
        ax.plot(xs, ys, marker='o', color=COL[meth], lw=1.4, ms=4, label=LAB[meth])
        if meth == 'EMOS':
            for x_, y_, n_ in zip(xs, ys, ns):
                ax.annotate(str(n_), (x_, y_), textcoords='offset points', xytext=(3, -9), fontsize=6.5, color=COL[meth])
    ax.set_title('Bar i 6 stanica' if st == 'sve' else STN[st], fontsize=9)
    ax.set_xlim(0, 1); ax.set_ylim(0, 1); ax.tick_params(labelsize=7); ax.grid(alpha=.25)
for ax in axs[-1]:
    ax.set_xlabel('prognozirana šansa ≥1 mm', fontsize=8)
for ax in axs[:, 0]:
    ax.set_ylabel('izmjerena učestalost', fontsize=8)
h, l = axs.flat[0].get_legend_handles_labels()
fig.legend(h, l, loc='lower center', ncol=3, fontsize=8, frameon=False)
fig.suptitle('Dijagrami pouzdanosti, šansa za ≥1 mm dnevno, 1–3 dana unaprijed (provjera na nezavisnim danima)', fontsize=10)
fig.tight_layout(rect=(0, 0.05, 1, 0.95))
fig.savefig(os.path.join(OUT, 'slike', 'pouzdanost_padavine_po_stanici.png'), dpi=150)
plt.close(fig)
w_csv('pouzdanost_po_stanici.csv', ['stanica', 'metoda', 'razred_pct', 'prosjecna_sansa', 'izmjerena_ucestalost', 'broj'], rel_rows)

# PIT histogram of the temperature NGR, lead 1
tp = [r for r in TPRED if r[2] == 1]
if tp:
    pit = norm.cdf((np.array([r[4] for r in tp]) - np.array([r[9] for r in tp])) / np.array([r[10] for r in tp]))
    fig, ax = plt.subplots(figsize=(5, 3))
    ax.hist(pit, bins=10, range=(0, 1), color='#1f5f8b', edgecolor='white')
    ax.axhline(len(pit) / 10, color='#999', ls='--', lw=0.8)
    ax.set_xlabel('PIT', fontsize=8); ax.set_ylabel('broj sati', fontsize=8); ax.tick_params(labelsize=7)
    ax.set_title('EMOS temperatura, 1 dan unaprijed: PIT histogram', fontsize=9)
    fig.tight_layout(); fig.savefig(os.path.join(OUT, 'slike', 'pit_temperatura_emos.png'), dpi=150); plt.close(fig)

COEF['postavke'] = {'min_dana': A.min_dana, 'prozor': A.prozor, 'poluzivot': A.poluzivot, 'sezona': A.sezona, 'lambda': A.lam}
json.dump(COEF, open(os.path.join(OUT, 'koeficijenti.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('gotovo:', OUT)
