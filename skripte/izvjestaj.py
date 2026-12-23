#!/usr/bin/env python3
"""Nedjeljni izvještaj u PDF-u: docs/izvjestaji/izvjestaj-<datum>.pdf i spisak u docs/izvjestaji/index.json.

Čita izlaz/analiza.json (prvo pokrenuti analiza.py), docs/data/projekat.json, docs/data/model/prob_ver.json.
PDF pravi Chromium (Playwright) iz HTML-a; grafikoni su matplotlib.
"""
import base64, datetime, glob, io, json, math, os, sys
from zoneinfo import ZoneInfo
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

TZ = ZoneInfo('Europe/Podgorica')
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.environ.get('PROGNOZA_DATA', 'docs/data')
OUT = os.environ.get('PROGNOZA_OUT', 'izlaz')
REP = os.path.join(os.path.dirname(DATA), 'izvjestaji')
NOW = datetime.datetime.now(TZ)
START = datetime.date(2026, 10, 31)  # first archived day of ZHMS Bar measurements
PLAN_DAYS = 365

A = json.load(open(os.path.join(OUT, 'analiza.json'), encoding='utf-8'))
PJ = json.load(open(os.path.join(DATA, 'projekat.json'), encoding='utf-8')) if os.path.exists(os.path.join(DATA, 'projekat.json')) else {}
PV = json.load(open(os.path.join(DATA, 'model', 'prob_ver.json'), encoding='utf-8')) if os.path.exists(os.path.join(DATA, 'model', 'prob_ver.json')) else {}
NAMES = {'ecmwf_ifs': 'ECMWF IFS', 'ecmwf_aifs025_single': 'ECMWF AIFS', 'icon_eu': 'ICON-EU', 'icon_global': 'ICON global',
         'italia_meteo_arpae_icon_2i': 'ICON-2I', 'dmi_harmonie_arome_europe': 'HARMONIE', 'meteofrance_arpege_europe': 'ARPEGE',
         'ukmo_global_deterministic_10km': 'UKMO', 'gfs_global': 'GFS', 'gem_global': 'GEM', 'sredina': 'Sredina modela',
         'ecmwf_ifs025': 'ECMWF ENS', 'ecmwf_aifs025': 'AIFS ENS', 'icon_seamless': 'ICON EPS', 'gfs_seamless': 'GEFS',
         'ukmo_global_ensemble_20km': 'MOGREPS-G', 'ansambl': 'Ansambl 212'}
ENSN = {'ecmwf_ifs025': 'ECMWF ENS', 'ecmwf_aifs025': 'AIFS ENS', 'icon_seamless': 'ICON EPS', 'gfs_seamless': 'GEFS',
        'ukmo_global_ensemble_20km': 'MOGREPS-G', 'gem_global': 'GEPS'}
LOCN = {'bar': 'Bar', '02VIRP20': 'Virpazar', '02ULCN10': 'Ulcinj', '02BUDV20': 'Budva', '02CTNJ10': 'Cetinje', '02PDGR10': 'Podgorica',
        '02HNOV10': 'Herceg Novi', '02BAR010': 'Bar'}
PAL = ['#257de0', '#f47230', '#00b894', '#f2a600', '#ee7fac', '#008a17']  # validated categorical slots (dataviz reference palette)
INK, MUTED, GRID = '#191919', '#666666', '#d9d9d9'
DAYS = ['pon', 'uto', 'sri', 'čet', 'pet', 'sub', 'ned']
plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 8.5, 'axes.edgecolor': '#999999', 'axes.labelcolor': INK,
                     'xtick.color': MUTED, 'ytick.color': MUTED, 'axes.spines.top': False, 'axes.spines.right': False,
                     'axes.grid': True, 'grid.color': GRID, 'grid.linewidth': 0.6, 'legend.frameon': False})


def nf(x, d=1):
    if x is None or (isinstance(x, float) and not math.isfinite(x)):
        return '–'
    return f'{x:.{d}f}'.replace('.', ',').replace('-', '−')


def pct(x):
    return '–' if x is None else f'{round(100 * x)}%'


def dlab(s):
    d = datetime.date.fromisoformat(s)
    return f'{DAYS[d.weekday()]} {d.day}.{d.month}.'


def esc(s):
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def fig_png(fig):
    b = io.BytesIO()
    fig.savefig(b, format='png', dpi=170, bbox_inches='tight')
    plt.close(fig)
    return 'data:image/png;base64,' + base64.b64encode(b.getvalue()).decode()


def L_items(byL):
    return sorted(((int(L), v) for L, v in (byL or {}).items() if v), key=lambda x: x[0])


def overall(byL, key='mae'):
    vals = [(v[key], v['n']) for _, v in L_items(byL) if v.get(key) is not None]
    n = sum(x[1] for x in vals)
    return sum(a * b for a, b in vals) / n if n else None


def relative(V, m, key):
    """Mean ratio to the multi-model mean at the same leads, so short-range models are not favoured."""
    ref = dict(L_items(V.get('sredina')))
    r = [v[key] / ref[L][key] for L, v in L_items(V[m]) if v.get(key) and L in ref and ref[L].get(key)]
    return float(np.mean(r)) if r else None


def lead_chart(var, key, ylabel, better_low=True, title='', VER=None):
    V = (VER if VER is not None else A['ver']).get(var) or {}
    models = [m for m in V if m != 'sredina' and relative(V, m, key) is not None and sum(v['n'] for _, v in L_items(V[m])) >= 20]
    if not models:
        return None
    rank = sorted(models, key=lambda m: relative(V, m, key) * (1 if better_low else -1))
    top, rest = rank[:5], rank[5:]
    fig, ax = plt.subplots(figsize=(7.2, 3.1))
    for m in rest:
        xs = [(L, v[key]) for L, v in L_items(V[m]) if v.get(key) is not None and v['n'] >= 5]
        if xs:
            ax.plot(*zip(*xs), color='#bdbdbd', lw=1, zorder=1)
    for i, m in enumerate(top):
        xs = [(L, v[key]) for L, v in L_items(V[m]) if v.get(key) is not None and v['n'] >= 5]
        if xs:
            ax.plot(*zip(*xs), color=PAL[i], lw=2, marker='o', ms=3.5, label=NAMES.get(m, m), zorder=3)
    if 'sredina' in V:
        xs = [(L, v[key]) for L, v in L_items(V['sredina']) if v.get(key) is not None and v['n'] >= 5]
        if xs:
            ax.plot(*zip(*xs), color=INK, lw=1.6, ls='--', label='Sredina modela', zorder=4)
    if rest:
        ax.plot([], [], color='#bdbdbd', lw=1, label='ostali modeli')
    ax.set_xlabel('dana unaprijed (proračun od 00 UTC)')
    ax.set_ylabel(ylabel)
    ax.set_xticks(range(0, 16))
    ax.legend(ncol=4, fontsize=7.5, loc='upper left', bbox_to_anchor=(0, -0.2))
    if title:
        ax.set_title(title, loc='left', fontsize=9.5, color=INK)
    return fig_png(fig)


def ens_chart(src=None):
    src = src or A
    E = ((src.get('ver_ansambl') or {}).get('ansambl') or {}).get('P') or {}
    S = ((src.get('ver_ansambl') or {}).get('ansambl_stari') or {}).get('P') or {}
    if not E and not S:
        return None
    lines = []
    for i, (part, lab) in enumerate(((E, 'Ansambl 212, arhiva po članovima'), (S, 'Ansambl 212, stari snimci (od 6.11.)'))):
        xs = [(L, v['brier']) for L, v in L_items(part) if v.get('brier') is not None and v['n'] >= 5]
        if xs:
            lines.append((xs, PAL[i], 'o', lab))
    cal = src.get('kalibracija', {}).get('P') or {}
    xs = [(int(L), v['brier_model_bar']) for L, v in cal.items() if v.get('brier_model_bar') is not None and v.get('cv_n', 0) >= 10]
    if xs:
        lines.append((sorted(xs), PAL[2], 's', 'Model za Bar, statistički (provjera)'))
    if not lines:  # nothing with enough days yet: no empty chart
        return None
    fig, ax = plt.subplots(figsize=(7.2, 2.6))
    for xs, col, mk, lab in lines:
        ax.plot(*zip(*xs), color=col, lw=2, marker=mk, ms=3.5, label=lab)
    ax.set_xlabel('dana unaprijed')
    ax.set_ylabel('Brierov skor, kiša ≥1 mm')
    ax.set_xticks(range(0, 16))
    ax.set_ylim(bottom=0)
    ax.legend(fontsize=7.5, loc='upper left', bbox_to_anchor=(0, -0.22), ncol=2)
    return fig_png(fig)


def evo_chart(var):
    EV = A.get('promjena') or {}
    days = [d for d in A.get('sedmica') or [] if d in EV]
    if not days:
        return None
    fig, axs = plt.subplots(1, len(days), figsize=(7.4, 2.3), sharey=True)
    axs = np.atleast_1d(axs)
    ymax = 1
    for ax, d in zip(axs, days):
        r = EV[d]
        for m, byL in (r.get('modeli') or {}).items():
            xs = [(int(L), v.get(var)) for L, v in byL.items() if v.get(var) is not None]
            if xs:
                ax.scatter(*zip(*xs), s=5, color='#bdbdbd', zorder=1, linewidths=0)
                ymax = max(ymax, max(y for _, y in xs))
        en = sorted((int(L), v) for L, v in (r.get('ansambl') or {}).items())
        k = 'p50' if var == 'P' else 'tx50'
        xs = [(L, v.get(k)) for L, v in en if v.get(k) is not None]
        if xs:
            ax.plot(*zip(*xs), color=PAL[0], lw=1.8, zorder=3)
            ymax = max(ymax, max(y for _, y in xs))
        if var == 'P':
            band = [(L, v['p10'], v['p90']) for L, v in en if v.get('p10') is not None]
            if band:
                ax.fill_between([b[0] for b in band], [b[1] for b in band], [b[2] for b in band], color=PAL[0], alpha=0.15, lw=0, zorder=2)
                ymax = max(ymax, max(b[2] for b in band))
        o = (r.get('obs') or {}).get(var)
        if o is not None:
            ax.axhline(o, color=PAL[1], lw=1.6, zorder=4)
            ymax = max(ymax, o)
        ax.set_xlim(15.5, -0.5)
        ax.set_xticks([15, 10, 5, 0])
        ax.tick_params(labelsize=6.5)
        ax.set_title(dlab(d) + (f'\nizmj. {nf(o, 1)}' if o is not None else '\nnema mjer.'), fontsize=7.5, color=INK)
    for ax in axs:
        ax.set_ylim(0 if var == 'P' else None, ymax * 1.08 if var == 'P' else None)
    axs[0].set_ylabel('mm/dan' if var == 'P' else '°C')
    fig.supxlabel('dana unaprijed (lijevo 15, desno isti dan)', fontsize=7.5, color=MUTED)
    fig.legend(handles=[plt.Line2D([], [], color=PAL[0], lw=1.8, label='ansambl, medijan' + (' i 10–90%' if var == 'P' else '')),
                        plt.Line2D([], [], color='#bdbdbd', marker='o', lw=0, ms=3, label='pojedinačni modeli'),
                        plt.Line2D([], [], color=PAL[1], lw=1.6, label='izmjereno ZHMS Bar')],
               loc='lower center', ncol=3, fontsize=7, bbox_to_anchor=(0.5, -0.12))
    fig.tight_layout()
    return fig_png(fig)


def jump_chart():
    J = (A.get('skakanje') or {}).get('TX') or {}
    if not J:
        return None
    longr = [m for m in J if sum(1 for v in J[m].values() if v.get('n', 0) >= 5) >= 8]  # colour the models that reach a week or more
    rank = sorted(longr, key=lambda m: np.mean([v['skok'] for v in J[m].values() if v.get('skok') is not None]))
    rank += [m for m in J if m not in longr]
    fig, ax = plt.subplots(figsize=(7.2, 2.5))
    drawn = 0
    for i, m in enumerate(rank[:min(5, len(longr))]):
        xs = [(int(L), v['skok']) for L, v in J[m].items() if v.get('skok') is not None and v['n'] >= 5]
        if xs:
            ax.plot(*zip(*sorted(xs)), color=PAL[i], lw=2, marker='o', ms=3, label=NAMES.get(m, m)); drawn += 1
    for m in rank[min(5, len(longr)):]:
        xs = [(int(L), v['skok']) for L, v in J[m].items() if v.get('skok') is not None and v['n'] >= 5]
        if xs:
            ax.plot(*zip(*sorted(xs)), color='#bdbdbd', lw=1); drawn += 1
    if not drawn:
        plt.close(fig)
        return None
    ax.set_xlabel('dana unaprijed')
    ax.set_ylabel('promjena Tmax od juče, °C')
    ax.set_xticks(range(0, 15))
    if longr:
        ax.legend(ncol=5, fontsize=7.5, loc='upper left', bbox_to_anchor=(0, -0.22))
    return fig_png(fig)


def best_table(g):
    rows = []
    for var, lab, unit in (('TX', 'najvišu temperaturu', '°C'), ('TN', 'najnižu temperaturu', '°C'), ('P', 'količinu kiše', 'mm')):
        for grp, r in (g.get(var) or {}).items():
            if r.get('najbolji'):
                rows.append([lab, grp, NAMES.get(r['najbolji'], r['najbolji']), f'{nf(r.get("mae_najbolji"), 2)} {unit}', f'{nf(r.get("mae_sredina"), 2)} {unit}'])
    return table(['Za', 'Dana unaprijed', 'Najtačniji model', 'Njegova greška', 'Sredina modela'], rows) if rows else '<p>Još nema dovoljno parova prognoza i mjerenja.</p>'


def cal_table(g):
    rows = []
    for var, lab in (('TX', 'Max temperatura'), ('TN', 'Min temperatura')):
        for grp, r in (g.get(var) or {}).items():
            if r.get('mae_model_bar') is None:
                continue
            ml = (r.get('ml') or {}).get('mae')
            cands = {'najbolji model': r.get('mae_najbolji_cv'), 'pomak': r.get('mae_pomak_cv'), 'sredina': r.get('mae_sredina_cv'), 'model Bar': r.get('mae_model_bar'), 'ML': ml}
            win = min((k for k, v in cands.items() if v is not None), key=lambda k: cands[k])
            rows.append([lab, grp, str(r.get('cv_n')), nf(r.get('mae_najbolji_cv'), 2), nf(r.get('mae_pomak_cv'), 2), nf(r.get('mae_sredina_cv'), 2),
                         f'<b>{nf(r.get("mae_model_bar"), 2)}</b>', nf(ml, 2), win])
    for grp, r in (g.get('P') or {}).items():
        if r.get('brier_model_bar') is None:
            continue
        ml = (r.get('ml') or {}).get('brier')
        cands = {'udio modela': r.get('brier_udio_modela_cv'), 'ansambl': r.get('brier_ansambl_cv'), 'model Bar': r.get('brier_model_bar_ens_dani') if r.get('brier_ansambl_cv') is not None else r.get('brier_model_bar'), 'ML': ml}
        win = min((k for k, v in cands.items() if v is not None), key=lambda k: cands[k])
        rows.append(['Kiša ≥1 mm (Brier)', grp, str(r.get('cv_n')), nf(r.get('brier_udio_modela_cv'), 3), '–', nf(r.get('brier_ansambl_cv'), 3),
                     f'<b>{nf(r.get("brier_model_bar"), 3)}</b>', nf(ml, 3), win])
    return table(['Veličina', 'Dana unaprijed', 'Provjereno dana', 'Najbolji model', 'Najbolji + pomak', 'Sredina / ansambl', 'Model za Bar', 'Model za Bar, ML', 'Najbolje'], rows) if rows else ''


def table(head, rows, cls=''):
    h = ''.join(f'<th>{c}</th>' for c in head)
    b = ''.join('<tr>' + ''.join(f'<td>{c}</td>' for c in r) + '</tr>' for r in rows)
    return f'<table class="{cls}"><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table>'


def pl(n, one, few, many):
    """1 dan, 2 dana, 5 dana."""
    a, b = n % 10, n % 100
    return f"{n} {one if a == 1 and b != 11 else few if 2 <= a <= 4 and not 12 <= b <= 14 else many}"


def zakljucak(week, idx, fc_days):
    """Conclusion written only from this report's numbers. Returns (html, key figures kept for the next report)."""
    N = lambda m: NAMES.get(m, m)
    EV, out, key = A.get('promjena') or {}, [], {}
    g, gS = A.get('grupe') or {}, (A.get('synop') or {}).get('grupe') or {}
    prev = next((x for x in idx if x.get('kljucno') and x.get('do') and week and x['do'] < week[0]), None)
    pk = (prev or {}).get('kljucno') or {}
    med = lambda v: sorted(v)[len(v) // 2] if len(v) % 2 else (sorted(v)[len(v) // 2 - 1] + sorted(v)[len(v) // 2]) / 2

    # 1. how the forecasts did this week, one day ahead
    obs = {d: ((EV.get(d) or {}).get('obs') or {}).get('P') for d in week}
    days = [d for d in week if obs.get(d) is not None]
    fc = lambda d, L: {m: r[str(L)]['P'] for m, r in ((EV.get(d) or {}).get('modeli') or {}).items() if (r.get(str(L)) or {}).get('P') is not None}
    hit, bad, err = 0, [], {}
    for d in days:
        f = fc(d, 1)
        if len(f) < 3:
            continue
        wet = sum(v >= 1 for v in f.values()) * 2 > len(f)
        if wet == (obs[d] >= 1):
            hit += 1
        else:
            bad.append((d, wet))
        for m, v in f.items():
            err.setdefault(m, []).append(abs(v - obs[d]))
    n = hit + len(bad)
    if n:
        t = f'Dan ranije je većina modela tačno rekla hoće li pasti bar 1 mm u {hit} od {n} dana.'
        if bad:
            t += ' Pogrešno: ' + ', '.join(f'{dlab(d)} ({"najavljena kiša, a palo je " + nf(obs[d], 1) + " mm" if w else "najavljeno suvo, a palo je " + nf(obs[d], 1) + " mm"})' for d, w in bad) + '.'
        full = {m: sum(v) / len(v) for m, v in err.items() if len(v) == n}
        if full and max(obs[d] for d in days) >= 1:
            b = min(full, key=full.get)
            t += f' Količinu je najbolje pogodio {N(b)}, sa prosječnom greškom {nf(full[b], 1)} mm na dan.'
        out.append(('Ova sedmica', t))
    if days and max(obs[d] for d in days) >= 5:
        d = max(days, key=lambda x: obs[x])
        early = 0
        for L in range(1, 16):
            f = fc(d, L)
            if len(f) < 3 or sum(v >= 1 for v in f.values()) * 2 <= len(f):
                break
            early = L
        f1 = list(fc(d, 1).values())
        t = f'Najviše kiše je palo {dlab(d)}: {nf(obs[d], 1)} mm.'
        t += f' Većina modela je kišu za taj dan najavljivala bez prekida od {early} dana ranije.' if early else ' Dan ranije je većina modela nije najavila.'
        if len(f1) >= 3:
            t += f' Za količinu su dan ranije davali od {nf(min(f1), 0)} do {nf(max(f1), 0)} mm, u sredini {nf(med(f1), 0)} mm.'
            if max(f1) < obs[d]:
                t += ' Nijedan nije dao dovoljno.'
        out.append(('Najkišniji dan', t))

    # 2. what holds so far: only what both measurements of the station agree on
    lab = {'TX': 'najvišu temperaturu', 'TN': 'najnižu temperaturu', 'P': 'količinu kiše'}
    same, diff = [], []
    for v in ('TX', 'TN', 'P'):
        a, b = (((G.get(v) or {}).get('0–2') or {}).get('najbolji') for G in (g, gS))
        if a and a == b:
            same.append((a, lab[v]))
        elif a and b:
            diff.append(lab[v])
    if same:
        by = {}
        for m, l in same:
            by.setdefault(m, []).append(l)
        t = 'Za naredna 2 dana prema oba mjerenja u Baru najtačniji je ' + '; '.join(f'{N(m)} za {", ".join(l[:-1]) + " i " + l[-1] if len(l) > 1 else l[0]}' for m, l in by.items()) + '.'
        if diff:
            t += f' Za {" i ".join(diff)} se dva mjerenja ne slažu ko je najbolji.'
        out.append(('Najbolji model do sada', t))
    # the Bar model against every simpler choice, in the same group of days ahead, by both measurements
    def beats(G, v, k):
        r = (G.get(v) or {}).get(k) or {}
        c = [r.get(x) for x in ('mae_najbolji_cv', 'mae_pomak_cv', 'mae_sredina_cv') if r.get(x) is not None]
        return None if r.get('mae_model_bar') is None or not c or (r.get('cv_n') or 0) < 15 else r['mae_model_bar'] < min(c)
    yes, no, cnt = [], [], 0
    for v in ('TX', 'TN'):
        for k in ('0–2', '3–6', '7–10', '11–15'):
            r = [beats(g, v, k), beats(gS, v, k)]
            if None in r:
                continue
            cnt += 1
            if all(r):
                yes.append(f'{lab[v]} {k.replace("–", " do ")} dana unaprijed')
            elif not any(r):
                no.append(k)
    if cnt:
        t = (f'Bolji je od najboljeg modela, i ispravljenog i neispravljenog, i od sredine svih modela za {", ".join(yes)}. To važi prema oba mjerenja.' if yes
             else 'Još nigdje nije bolji od svih jednostavnijih izbora prema oba mjerenja.')
        rest = cnt - len(yes)
        if yes and rest:
            t += f' U ostalih {rest} od {cnt} poređenja prednost nije potvrđena.'
        key['bar_bolji'], key['bar_od'] = len(yes), cnt
        if pk.get('bar_od'):
            t += f' U izvještaju br. {prev["br"]} je bilo {pk["bar_bolji"]} od {pk["bar_od"]}.'
        out.append(('Model za Bar', t))

    # 3. data quality this week
    PT = PJ.get('potpunost') or {}
    warn = []
    if PT.get('ansambl') and week:
        want = [f'{d}T{h}' for d in week for h in ('00', '12') if f'{d}T{h}' >= '2026-12-20T12']
        if want:
            sh = {m: sum(R not in v['fali'] for R in want) for m, v in PT['ansambl'].items()}
            tot, W = sum(sh.values()), len(want) * len(sh)
            pc = round(100 * tot / W)
            key['ansambli_pct'] = pc
            t = f'Od proračuna ansambala ove sedmice sačuvano je {tot} od {W} ({pc}%).'
            if pk.get('ansambli_pct') is not None:
                q = pk['ansambli_pct']
                t += f' Prošli put je bilo {q}%.'
            low = min(sh, key=sh.get)
            if sh[low] < max(sh.values()):
                t += f' Najviše fali {ENSN.get(low, low)}: sačuvano {sh[low]} od {len(want)}.'
            ms_ = list((PT.get('mjerenja') or {}).values())
            if ms_:
                a, b = sum(v['ima'] for v in ms_), sum(v['ocekivano'] for v in ms_)
                t += f' Satna mjerenja ZHMS su sačuvana {nf(math.floor(1000 * a / b) / 10, 1)}%.'
                if a / b < .98:
                    warn.append('u satnim mjerenjima ZHMS-a ima rupa, a ZHMS ih čuva samo 12 dana')
            out.append(('Podaci', t))
            if pc < 80:
                warn.append(f'sačuvano je samo {pc}% ansambala, a oni se ne mogu skinuti naknadno')
    if (A.get('sat_zhms') or {}).get('ok') is False:
        warn.append('promijenilo se vrijeme uz mjerenja ZHMS-a, pa satne provjere ne važe dok se to ne ispravi')
    if n < len(week) and week:
        warn.append(f'za {pl(len(week) - n, "dan", "dana", "dana")} ove sedmice nema i mjerenja i prognoze, pa nisu provjereni')
    if warn:
        out.append(('Treba pogledati', '; '.join(warn)[0].upper() + '; '.join(warn)[1:] + '.'))

    # 4. how far this can be trusted
    key['dana'] = fc_days
    t = f'Zaključci se oslanjaju na {pl(fc_days, "dan", "dana", "dana")} sa prognozom i mjerenjem'
    t += f', {pl(fc_days - pk["dana"], "dan", "dana", "dana")} više nego u izvještaju br. {prev["br"]}.' if pk.get('dana') and fc_days > pk['dana'] else '.'
    if fc_days < 120:
        t += ' To je malo: poredak modela se još može promijeniti, a proljeće i ljeto nisu uopšte provjereni.' if NOW.month in (11, 12, 1, 2) else ' To je malo i poredak modela se još može promijeniti.'
    elif fc_days < 365:
        t += ' Poredak je pouzdaniji nego na početku, ali važi samo za godišnja doba koja su do sada prošla.'
    else:
        t += ' Provjera pokriva cijelu godinu.'
    out.append(('Koliko tome vjerovati', t))
    return ''.join(f'<p><b>{esc(a)}.</b> {esc(b)}</p>' for a, b in out), key


def main():
    os.makedirs(REP, exist_ok=True)
    idx_p = os.path.join(REP, 'index.json')
    idx = json.load(open(idx_p, encoding='utf-8')) if os.path.exists(idx_p) else []
    week = A.get('sedmica') or []
    n_rep = len([x for x in idx if x.get('datum') != NOW.date().isoformat()]) + 1
    day_no = (NOW.date() - START).days
    M = A.get('mjerenja') or {}
    g = A.get('grupe') or {}

    # --- section: the week in measurements
    obs = A.get('obs_sedmica') or {}
    so = (A.get('synop') or {}).get('obs_sedmica') or {}
    rows, gx_syn = [], False
    for d in week:
        o = dict((obs.get('bar') or {}).get(d) or {})
        if o.get('GX') is None and (so.get(d) or {}).get('GX') is not None:  # gusts: SYNOP when the hourly ZHMS readings are missing
            o['GX'], gx_syn = f"{so[d]['GX']:.0f}*", True
        rain_st = ' · '.join(f'{LOCN[c][:3]} {nf((obs.get(c) or {}).get(d, {}).get("P") if (obs.get(c) or {}).get(d) else None, 1)}'
                             for c in ('02BUDV20', '02ULCN10', '02VIRP20', '02CTNJ10'))
        rows.append([dlab(d), nf(o.get('P'), 1), nf(o.get('TX'), 1), nf(o.get('TN'), 1), nf(o.get('RH'), 0), nf(o.get('W'), 0),
                     o['GX'] if isinstance(o.get('GX'), str) else nf(o.get('GX'), 0), rain_st])
    t_week = table(['Dan', 'Kiša mm', 'Max °C', 'Min °C', 'Vlažnost %', 'Vjetar km/h', 'Udar km/h', 'Kiša na stanicama, mm (Budva, Ulcinj, Virpazar, Cetinje)'], rows)
    tot = [(obs.get('bar') or {}).get(d, {}).get('P') for d in week]
    tot = [x for x in tot if x is not None]
    wsum = f'U Baru je ove sedmice izmjereno {nf(sum(tot), 1)} mm kiše u {sum(1 for x in tot if x >= 1)} kišnih dana (≥1 mm), od {len(tot)} dana sa kompletnim mjerenjem.' if tot else 'Ove sedmice nema kompletnih dnevnih mjerenja kiše za Bar.'

    # --- section: data collection
    R = PJ.get('runovi') or {}
    wk0 = week[0] if week else NOW.date().isoformat()
    rows = []
    for m, info in sorted(R.items(), key=lambda x: NAMES.get(x[0], x[0])):
        files = glob.glob(os.path.join(ROOT, 'arhiva', 'runovi', m, '*', '*.json.gz'))
        this = sum(1 for f in files if os.path.basename(f)[:10] >= wk0)
        rows.append([NAMES.get(m, m), str(this), str(info.get('n')), (info.get('prvi') or '')[:10], (info.get('posljednji') or '').replace('T', ' ') + ' UTC'])
    t_runs = table(['Model', 'Runova ove sedmice', 'Ukupno', 'Prvi run', 'Posljednji run'], rows) if rows else '<p>Arhiva runova je još prazna.</p>'
    E = PJ.get('ansambl') or {}
    ens_line = ' · '.join(f'{ENSN.get(m, m)} {n}' for m, n in sorted(E.items())) or 'još nema'
    obs_rows = []
    for c, o in sorted((PJ.get('mjerenja') or {}).items()):
        obs_rows.append([LOCN.get(c, c), str(o.get('sati')), (o.get('od') or '')[:10], (o.get('do') or '')[:16].replace('T', ' '), str(o.get('qc'))])
    t_obs = table(['Stanica', 'Sati u arhivi', 'Od', 'Do (UTC)', 'Označeno kontrolom'], obs_rows) if obs_rows else '<p>Satna arhiva mjerenja još nije počela.</p>'
    nk = PJ.get('naknadno') or {}
    PT, pt_html = PJ.get('potpunost') or {}, ''
    if PT.get('ocekivano'):
        W, pc = PT['ocekivano'], lambda i, n: f'{i} od {n} ({nf(math.floor(1000 * i / n) / 10, 1) if n > 100 else round(100 * i / n)}%)' if n else '–'
        rw = [['Ansambl ' + ENSN.get(m, m), pc(v['ima'], W)] for m, v in PT['ansambl'].items()]
        md = [v['ima'] for v in PT['modeli'].values()]
        rw.append(['Modeli, svih 10 zajedno', pc(sum(md), W * len(md))])
        ms_ = list(PT['mjerenja'].values())
        rw.append(['Satna mjerenja ZHMS, svih 7 stanica', pc(sum(v['ima'] for v in ms_), sum(v['ocekivano'] for v in ms_))])
        u = PT.get('udari_sati') or {}
        rw.append(['Očitavanja udara vjetra u Baru, po satu', pc(min(u.get('ima', 0), u.get('ocekivano', 0)), u.get('ocekivano', 0))])
        pt_html = (f'<h3>Potpunost arhive</h3><p>Koliko je od proračuna od 00 i 12 UTC sačuvano od 20.12.2026. u 12 UTC do danas. '
                   'Modeli se mogu dopuniti kasnije, a ansambli i udari ne mogu.</p>' + table(['Šta', 'Sačuvano'], rw))
    SZ = A.get('sat_zhms') or {}
    sz = ', '.join(f"{ {'13461': 'Bar', '13463': 'Podgorica'}.get(k, k)} {v['pomak']} h" for k, v in (SZ.get('stanice') or {}).items())
    if SZ.get('ok') is False:
        pt_html += (f'<div class="box"><b>Upozorenje: vrijeme uz mjerenja ZHMS-a se promijenilo.</b> Očekivani pomak je {SZ["ocekivano"]} h, '
                    f'a zadnjih {SZ["dana"]} dana pokazuje: {esc(sz)}. Dok se to ne ispravi, satne provjere nisu pouzdane.</div>')
    elif sz:
        pt_html += f'<p class="muted">Kontrola sata: oznake ZHMS-a su i dalje {SZ["ocekivano"]} h ispred stvarnog vremena u UTC, prema SYNOP-u ({esc(sz)}). To je uračunato.</p>'
    nd = PJ.get('nedostaje') or {}

    # --- section: accuracy by lead
    ch_tx = lead_chart('TX', 'mae', 'prosječna greška, °C', title='Najviša dnevna temperatura u Baru')
    ch_tn = lead_chart('TN', 'mae', 'prosječna greška, °C', title='Najniža dnevna temperatura u Baru')
    ch_p = lead_chart('P', 'tacno', 'tačno kiša/suvo (≥1 mm)', better_low=False, title='Kiša ili suvo u Baru (dan sa ≥1 mm)')
    ch_pm = lead_chart('P', 'mae', 'prosječna greška, mm/dan', title='Količina kiše u Baru')
    ch_e = ens_chart()
    t_best = best_table(g)

    # --- section: how forecasts changed
    ch_evp, ch_evt, ch_j = evo_chart('P'), evo_chart('TX'), jump_chart()

    # --- section: calibration and the Bar model
    t_cal = cal_table(g)
    S = A.get('synop') or {}
    gS = S.get('grupe') or {}
    ch_s = {k: lead_chart(v, key, lab, better_low=bl, title=t, VER=S.get('ver') or {}) for k, v, key, lab, bl, t in (
        ('tx', 'TX', 'mae', 'prosječna greška, °C', True, 'Najviša temperatura 06–18 UTC, SYNOP Bar'),
        ('tn', 'TN', 'mae', 'prosječna greška, °C', True, 'Najniža temperatura 18–06 UTC, SYNOP Bar'),
        ('p', 'P', 'tacno', 'tačno kiša/suvo (≥1 mm)', False, 'Kiša ili suvo, dan 06–06 UTC, SYNOP Bar'),
        ('pm', 'P', 'mae', 'prosječna greška, mm/dan', True, 'Količina kiše, dan 06–06 UTC, SYNOP Bar'))}
    ch_es = ens_chart(S) if S else None
    t_best_s, t_cal_s = best_table(gS), cal_table(gS)
    CAL = A.get('kalibracija') or {}
    cal_days = max((v.get('dana', 0) for var in CAL.values() for v in var.values()), default=0)
    ML = A.get('ml') or {}
    MLS = S.get('ml') or {}
    if (MLS.get('dana') or 0) > (ML.get('dana') or 0):
        ML = MLS
    pv = (PV.get('ver') or {}).get('1-3') or {}
    ba = pv.get('bar_ansambl') or {}
    pv_line = ''
    if ba.get('komb') and ba.get('trenutno'):
        pv_line = (f'Metode vjerovatnoće za 1–3 dana (Bar, {ba.get("n")} provjerenih prognoza): kombinacija Brier {nf(ba["komb"]["b1"], 3)}, '
                   f'ansambl sa dosadašnjom kalibracijom {nf(ba["trenutno"]["b1"], 3)}.')

    # --- phases
    obs_days = max(M.get('bar_dana') or 0, S.get('dana') or 0)
    fc_days = max(A.get('dana_s_prognozom') or 0, S.get('dana_s_prognozom') or 0)
    prog = lambda have, need: f'{have} dana, uslov ispunjen' if have >= need else f'{have} od {need} dana'
    gx_note = ('<p class="muted">* Udar iz SYNOP izvještaja stanice Bar (najjači od 06 do 06 UTC), jer trenutna očitavanja ZHMS '
               'za taj dan nisu sačuvana.</p>') if gx_syn else ''
    phases = [('Faza 1 · prikupljanje i verifikacija', 'traje od početka', min(1, day_no / PLAN_DAYS), f'dan {day_no} od {PLAN_DAYS}'),
              ('Faza 2 · kalibracija po danu unaprijed', 'uslov: 30 dana s prognozom i mjerenjem', min(1, fc_days / 30), prog(fc_days, 30)),
              ('Faza 3 · model za Bar, mašinsko učenje', f'uslov: {ML.get("potrebno", 120)} dana', min(1, (ML.get('dana') or 0) / (ML.get('potrebno') or 120)), prog(ML.get('dana') or 0, ML.get('potrebno') or 120)),
              ('Cilj · godina dana, sva godišnja doba', '365 dana s prognozom i mjerenjem', min(1, fc_days / 365), prog(fc_days, 365))]
    ph_html = ''.join(f'<div class="ph"><div class="ph-t"><b>{esc(a)}</b><span>{esc(c)}</span></div><div class="bar"><span style="width:{round(100 * p)}%"></span></div><small>{esc(b)}</small></div>' for a, b, p, c in phases)

    zk_html, zk_key = zakljucak(week, idx, fc_days)
    img = lambda src, alt: f'<img src="{src}" alt="{esc(alt)}">' if src else '<p class="muted">Grafikon će se pojaviti kad bude dovoljno podataka.</p>'
    period = f'{dlab(week[0])} – {dlab(week[-1])}{datetime.date.fromisoformat(week[-1]).year}.' if week else ''
    html = f"""<!doctype html><html lang="sr-ME"><head><meta charset="utf-8"><title>Prognoza za Bar · izvještaj {n_rep}</title>
<style>
@page{{size:A4;margin:16mm 15mm 16mm 15mm}}
body{{font-family:'DejaVu Sans',Arial,sans-serif;color:{INK};font-size:9.6pt;line-height:1.42}}
h1{{font-size:20pt;margin:0 0 2px;letter-spacing:-.01em}} h2{{font-size:13pt;margin:20px 0 6px;border-bottom:1.5px solid {INK};padding-bottom:3px;break-after:avoid}}
h3{{font-size:10.5pt;margin:12px 0 4px;break-after:avoid}}
.sub{{color:{MUTED};margin:0 0 12px}} .muted{{color:{MUTED}}} p{{margin:4px 0 8px;max-width:170mm}}
table{{border-collapse:collapse;width:100%;font-size:8.2pt;margin:6px 0 10px;break-inside:avoid}}
th{{text-align:left;font-weight:600;color:{MUTED};border-bottom:1px solid #999;padding:3px 4px}} td{{border-bottom:1px solid #e3e3e3;padding:3px 4px;font-variant-numeric:tabular-nums}}
img{{width:100%;break-inside:avoid;page-break-inside:avoid;margin:4px 0;display:block}}
.ph{{margin:6px 0}} .ph-t{{display:flex;justify-content:space-between}} .ph-t span{{color:{MUTED}}}
.bar{{height:7px;background:#eceff1;border-radius:4px;overflow:hidden;margin:2px 0}} .bar span{{display:block;height:100%;background:{PAL[0]}}}
.ph small{{color:{MUTED}}} .box{{border:1px solid #d0d6db;border-radius:6px;padding:8px 10px;margin:8px 0;break-inside:avoid}}
.k{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin:10px 0}} .k div{{border:1px solid #d0d6db;border-radius:6px;padding:6px 8px}}
.k b{{display:block;font-size:14pt}} .k span{{color:{MUTED};font-size:8pt}} .pb{{break-before:page}}
</style></head><body>
{'<p style="border:2px solid #ec4647;color:#ec4647;padding:6px 10px;font-weight:600">PRIMJER IZGLEDA. Brojevi su iz simuliranih podataka, ovo nije stvarna analiza.</p>' if os.environ.get('PROGNOZA_PRIMJER') else ''}
<h1>Prognoza za Bar · izvještaj br. {n_rep}</h1>
<p class="sub">Sedmica {period} · napravljeno {NOW.strftime('%d.%m.%Y. u %H:%M')} · dan {day_no} projekta (arhiva mjerenja od 31.10.2026.)</p>
<div class="k">
 <div><b>{obs_days}</b><span>dana mjerenja u Baru</span></div>
 <div><b>{sum((v or {}).get('n', 0) for v in R.values())}</b><span>arhiviranih runova modela</span></div>
 <div><b>{sum(E.values()) if E else 0}</b><span>runova ansambla po članovima</span></div>
 <div><b>{nf(PJ.get('mb'), 0)} MB</b><span>veličina arhive</span></div>
</div>
{ph_html}

<h2>1. Sedmica u mjerenjima</h2>
<p>{esc(wsum)}</p>
{t_week}
{gx_note}

<h2>2. Prikupljanje podataka</h2>
<p>Svaki proračun svakog modela čuva se jednom, za Bar i 6 stanica, po satu prva 3 dana i u blokovima od 3 h do 15–16 dana. Ansambl se čuva po članovima, proračuni od 00 i 12 UTC. Stari proračuni od 00 i 12 UTC dopunjuju se iz arhive Open-Meteo: {esc(nk.get('stanje') or 'nema podataka')}{'; ne postoji u arhivi: ' + esc(', '.join(f'{NAMES.get(m, m)} {n}' for m, n in nd.items())) if nd else ''}.</p>
{t_runs}
<p>Ansambl, broj arhiviranih proračuna: {esc(ens_line)}.</p>
{t_obs}
<p class="muted">Kontrola kvaliteta ne briše vrijednosti, samo ih označava (van opsega, skok veći od 8 °C za sat, ista temperatura 12 h). Označene vrijednosti se ne koriste u provjeri. Ukupno označeno: {M.get('qc_oznaceno', 0)}.</p>
{pt_html}

<h2>3. Tačnost po danu unaprijed</h2>
<p>Svaki model je upoređen sa mjerenjem stanice ZHMS Bar za svaki dan unaprijed, od istog dana do 15 dana ranije. Uzet je proračun od 00 UTC izdat toliko dana prije. U boji je pet modela koji su, u odnosu na sredinu svih modela na istim danima unaprijed, bili najbolji. Ostali su sivi, a crtkana linija je sredina svih modela. Modeli visoke rezolucije (ICON-2I, HARMONIE, ICON-EU, ARPEGE) idu samo 2–5 dana unaprijed.</p>
{img(ch_tx, 'Greška najviše temperature po danu unaprijed')}
{img(ch_tn, 'Greška najniže temperature po danu unaprijed')}
{img(ch_p, 'Tačnost kiša/suvo po danu unaprijed')}
{img(ch_pm, 'Greška količine kiše po danu unaprijed')}
<h3>Ansambl: šansa za kišu</h3>
<p>Brierov skor je prosječna kvadratna greška šanse za dan sa ≥1 mm: 0 je savršeno, 0,25 je koliko vrijedi stalno reći 50%.</p>
{img(ch_e, 'Brierov skor ansambla po danu unaprijed')}
{t_best}

<h2>3b. Tačnost prema SYNOP izvještajima stanice Bar (13461)</h2>
<p>Isti proračuni, upoređeni sa SYNOP izvještajima koje ZHMS šalje Svjetskoj meteorološkoj organizaciji (preuzeti preko OGIMET-a). Dan je klimatološki, od 06 do 06 UTC, jer Bar tako javlja kišu (12 h u 06 i 18 UTC, 24 h u 06 UTC). Prognoza se sabira za isti period. Arhiva SYNOP: {esc(S.get('od') or '–')} do {esc(S.get('do') or '–')}, {S.get('dana', 0)} dana, od toga {S.get('dana_s_prognozom', 0)} sa arhiviranom prognozom.</p>
{img(ch_s['tx'], 'Greška najviše temperature, SYNOP')}
{img(ch_s['tn'], 'Greška najniže temperature, SYNOP')}
{img(ch_s['p'], 'Tačnost kiša/suvo, SYNOP')}
{img(ch_s['pm'], 'Greška količine kiše, SYNOP')}
{img(ch_es, 'Brierov skor ansambla, SYNOP')}
{t_best_s}

<h2>4. Kako se prognoza mijenjala</h2>
<p>Za svaki dan prošle sedmice: šta su modeli i ansambl prognozirali 15, 14, … 0 dana ranije, i šta je izmjereno. Lijevo je najranija prognoza, desno ona sa istog dana.</p>
<h3>Kiša</h3>
{img(ch_evp, 'Promjena prognoze kiše')}
<h3>Najviša temperatura</h3>
{img(ch_evt, 'Promjena prognoze temperature')}
<h3>Koliko prognoza skače od proračuna do proračuna</h3>
<p>Prosječna promjena prognoze najviše temperature za isti dan, između proračuna od 00 UTC u dva uzastopna dana. U boji su globalni modeli koji idu nedjelju dana i više, sivo su modeli kraćeg dometa. Manje znači mirniju prognozu, što nije isto što i tačnija.</p>
{img(ch_j, 'Skakanje prognoze između proračuna')}

<h2>5. Kalibracija i model za Bar</h2>
<p>Model za Bar, statistički: za temperaturu je to višemodelska regresija na svim modelima, sredini ansambla i dijelu godine. Za kišu je logistička regresija na udjelu modela, sredini količine i šansi ansambla. Za svaki dan unaprijed obučava se posebno, i to samo na danima prije provjeravane sedmice. „Najbolji + pomak“ znači da se modelu koji je bio najbolji na danima obuke oduzme prosječna greška iz zadnjih 30 dana. Kalibracija za neki dan unaprijed važi tek od 30 dana podataka. Sada ih ima najviše {cal_days}.</p>
<h3>Prema satnim mjerenjima ZHMS (lokalni dan)</h3>
{t_cal or '<p class="muted">Tabela se puni kad za neki dan unaprijed bude više od 30 dana sa prognozom i mjerenjem.</p>'}
<h3>Prema SYNOP stanici Bar (dan 06–06 UTC)</h3>
{t_cal_s or '<p class="muted">Tabela se puni kad za neki dan unaprijed bude više od 30 dana sa prognozom i SYNOP mjerenjem.</p>'}
<div class="box"><b>Model za Bar, mašinsko učenje.</b> {esc(ML.get('zasto') or 'Aktivno: gradient boosting na svim modelima, svim veličinama, šansi ansambla, danu unaprijed i dijelu godine; provjera po mjesecima, obuka samo na ranijim mjesecima.')}</div>
<p>{esc(pv_line)}</p>

<h2>6. Šta slijedi</h2>
<p>Prikupljanje ide dalje svaka 3 sata za prognoze i svaki sat za mjerenja. Pojedine faze se uključuju same kad podaci dostignu uslove iz zaglavlja. Pravi sud o tome koji je model najbolji za Bar daje tek arhiva koja pokriva sva godišnja doba, jer se greške modela ljeti i zimi razlikuju.</p>

<h2 class="pb">7. Zaključak</h2>
{zk_html}

<h2>Pojmovi</h2>
<p><b>Dan unaprijed</b>: razlika između ciljanog dana i datuma proračuna od 00 UTC (0 = prognoza za isti dan). <b>Prosječna greška</b>: srednja apsolutna razlika prognoze i mjerenja. <b>Tačno kiša/suvo</b>: udio dana u kojima je prognoza tačno rekla da li će pasti ≥1 mm. <b>Brierov skor</b>: srednja kvadratna greška šanse. <b>Provjera</b>: metoda se ocjenjuje samo na danima koje u obuci nije vidjela.</p>
<p class="muted">Izvori: mjerenja ZHMS (meteo.co.me) i SYNOP izvještaji ZHMS-a preko OGIMET-a (ogimet.com); modeli i ansambli preko Open-Meteo (CC BY 4.0): ECMWF, DWD, Arpae, DMI, Météo-France, Met Office, NOAA, ECCC.</p>
<p class="muted">Privatni istraživački projekat, a ne službena prognoza ni upozorenje, i nije povezan sa ZHMS-om. Rezultati mogu biti netačni i ne smiju biti jedini osnov za odluke o bezbjednosti ili izvođenju radova. Koristi se na sopstvenu odgovornost. © {NOW.year} Alen Demirović, CC BY-NC 4.0.</p>
</body></html>"""
    hp = os.path.join(OUT, 'izvjestaj.html')
    open(hp, 'w', encoding='utf-8').write(html)
    name = f'izvjestaj-{NOW.date().isoformat()}.pdf'
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page()
        pg.set_content(html, wait_until='load')
        pg.pdf(path=os.path.join(REP, name), format='A4', print_background=True,
               display_header_footer=True, header_template='<span></span>',
               footer_template='<div style="font-size:7pt;color:#888;width:100%;text-align:center">Prognoza za Bar · izvještaj ' + str(n_rep) + ' · strana <span class="pageNumber"></span> od <span class="totalPages"></span></div>',
               margin={'top': '16mm', 'bottom': '16mm', 'left': '15mm', 'right': '15mm'})
        b.close()
    idx = [x for x in idx if x.get('datum') != NOW.date().isoformat()]
    idx.insert(0, {'datum': NOW.date().isoformat(), 'fajl': name, 'br': n_rep, 'od': week[0] if week else None, 'do': week[-1] if week else None, 'kljucno': zk_key})
    json.dump(idx, open(idx_p, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('izvještaj:', os.path.join(REP, name))


main()
