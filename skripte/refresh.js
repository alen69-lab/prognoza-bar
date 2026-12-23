(async () => {
const LAT = 42.1056, LON = 19.0896, TZ = 'Europe/Podgorica';
const Q = `latitude=${LAT}&longitude=${LON}&timezone=${encodeURIComponent(TZ)}`;
const errs = [];
const J = async (u) => { const r = await fetch(u); const j = await r.json(); if (j.error) throw new Error(j.reason); return j; };
const T = async (u, label) => { try { return await J(u); } catch (e) { errs.push(label + ': ' + e.message); return null; } };
const r1 = x => (x == null || isNaN(x)) ? null : Math.round(x * 10) / 10;
const r0 = x => (x == null || isNaN(x)) ? null : Math.round(x);
const qt = (arr, p) => { const a = arr.filter(v => v != null && !isNaN(v)).sort((x, y) => x - y); if (!a.length) return null; const i = (a.length - 1) * p, lo = Math.floor(i), hi = Math.ceil(i); return a[lo] + (a[hi] - a[lo]) * (i - lo); };
const med = a => qt(a, .5);
const NH = 72, PH = 24;
// days of ZHMS hourly history to read (ZHMS keeps 12; more only for a one-off archive backfill) and the matching previous-runs window
const ND = Math.max(12, Math.min(800, +(window.__barDays || 12)));
const isoD = ms => new Date(ms).toISOString().slice(0, 10);
const PRW = ND <= 12 ? 'past_days=13&forecast_days=1' : `start_date=${isoD(Date.now() - (ND + 1) * 864e5)}&end_date=${isoD(Date.now() + 864e5)}`;

// 1) hourly, deterministic models, 24 h back + 72 h ahead
const DET = ['ecmwf_ifs', 'icon_eu', 'italia_meteo_arpae_icon_2i', 'dmi_harmonie_arome_europe', 'meteofrance_arpege_europe', 'ukmo_global_deterministic_10km', 'gfs_global'];
const HV = ['temperature_2m', 'relative_humidity_2m', 'precipitation', 'wind_gusts_10m', 'wind_direction_10m', 'wind_speed_10m', 'cloud_cover', 'weather_code'];
const h = await J(`https://api.open-meteo.com/v1/forecast?${Q}&hourly=${HV.join(',')}&models=${DET.join(',')}&forecast_hours=${NH}&past_hours=${PH}`);
const hh = h.hourly, g = (k, m) => hh[`${k}_${m}`] || [];
const H = { time: hh.time.slice(PH, PH + NH), m: {} };
const past = {};
for (const m of DET) {
  const t = g('temperature_2m', m).slice(PH, PH + NH);
  if (t.filter(v => v != null).length < 12) { errs.push('hourly ' + m + ': no data'); continue; }
  const s = k => g(k, m).slice(PH, PH + NH);
  H.m[m] = {
    T: t.map(r1), RH: s('relative_humidity_2m').map(r0), P: s('precipitation').map(r1),
    G: s('wind_gusts_10m').map(r0), D: s('wind_direction_10m').map(v => v == null ? null : Math.round(v / 10) * 10)
  };
  const pp = g('precipitation', m).slice(0, PH);
  if (pp.some(v => v != null)) past[m] = r1(pp.reduce((a, b) => a + (b || 0), 0));
}
const ms = Object.keys(H.m);
const col = (k, i) => ms.map(m => g(k, m)[PH + i]);
H.W = [...Array(NH)].map((_, i) => r0(med(col('wind_speed_10m', i))));
H.CC = [...Array(NH)].map((_, i) => r0(med(col('cloud_cover', i))));
H.TS = [...Array(NH)].map((_, i) => col('weather_code', i).filter(c => c >= 95).length);
let lastWet = null;
for (let i = PH - 1; i >= 0; i--) { const v = med(ms.map(m => g('precipitation', m)[i])); if (v != null && v >= 0.1) { lastWet = PH - i; break; } }
H.past24 = past; H.lastWetH = lastWet;

// 2) ensembles, hourly members, 16 days from local midnight
const ENS = ['ecmwf_ifs025', 'ecmwf_aifs025', 'icon_seamless', 'gfs_seamless', 'ukmo_global_ensemble_20km', 'gem_global'];
const members = [];
let eTime = null; const eInfo = {};
for (const m of ENS) {
  const j = await T(`https://ensemble-api.open-meteo.com/v1/ensemble?${Q}&hourly=precipitation,temperature_2m,wind_gusts_10m&models=${m}&forecast_days=16`, 'ens ' + m);
  if (!j) continue;
  eTime = eTime || j.hourly.time;
  const keys = Object.keys(j.hourly).filter(k => k === 'precipitation' || k.startsWith('precipitation_member'));
  let n = 0;
  for (const k of keys) {
    const suf = k.slice('precipitation'.length);
    const P = j.hourly[k], Tm = j.hourly['temperature_2m' + suf] || [], Gm = j.hourly['wind_gusts_10m' + suf] || [];
    if (!P || !P.some(v => v != null)) continue;
    members.push({ m, P, T: Tm, G: Gm }); n++;
  }
  eInfo[m] = n;
}
const dates = []; for (let i = 0; i < eTime.length; i += 24) dates.push(eTime[i].slice(0, 10));
window.__barEM = JSON.stringify({ t0: eTime[0], src: members.map(mb => mb.m), P: members.map(mb => mb.P.slice(0, 192).map(v => v == null ? null : Math.round(v * 100) / 100)) });
const D = { date: dates, n: [], p10: [], p50: [], p90: [], pr02: [], pr1: [], pr5: [], pr10: [], pr25: [], mean: [], tx10: [], tx50: [], tx90: [], tn10: [], tn50: [], tn90: [], gx50: [], gx90: [] };
D.src = {}; for (const m of Object.keys(eInfo)) D.src[m] = { pr1: [], p50: [], p90: [] };
dates.forEach((d, di) => {
  const S = [], TX = [], TN = [], GX = [];
  for (const mb of members) {
    const P = mb.P.slice(di * 24, di * 24 + 24), Tt = mb.T.slice(di * 24, di * 24 + 24), Gg = mb.G.slice(di * 24, di * 24 + 24);
    if (P.filter(v => v != null).length < 22) continue;
    S.push(P.reduce((a, b) => a + (b || 0), 0));
    const tv = Tt.filter(v => v != null); if (tv.length >= 22) { TX.push(Math.max(...tv)); TN.push(Math.min(...tv)); }
    const gv = Gg.filter(v => v != null); if (gv.length >= 22) GX.push(Math.max(...gv));
  }
  const pct = th => S.length ? Math.round(100 * S.filter(v => v >= th).length / S.length) : null;
  D.n.push(S.length); D.p10.push(r1(qt(S, .1))); D.p50.push(r1(qt(S, .5))); D.p90.push(r1(qt(S, .9)));
  D.pr02.push(pct(0.2)); D.pr1.push(pct(1)); D.pr5.push(pct(5)); D.pr10.push(pct(10)); D.pr25.push(pct(25)); D.mean.push(S.length ? r1(S.reduce((a, b) => a + b, 0) / S.length) : null);
  D.tx10.push(r1(qt(TX, .1))); D.tx50.push(r1(qt(TX, .5))); D.tx90.push(r1(qt(TX, .9)));
  D.tn10.push(r1(qt(TN, .1))); D.tn50.push(r1(qt(TN, .5))); D.tn90.push(r1(qt(TN, .9)));
  D.gx50.push(r0(qt(GX, .5))); D.gx90.push(r0(qt(GX, .9)));
  for (const src of Object.keys(D.src)) {
    const SS = [];
    for (const mb of members) { if (mb.m !== src) continue; const P = mb.P.slice(di * 24, di * 24 + 24); if (P.filter(v => v != null).length < 22) continue; SS.push(P.reduce((a, b) => a + (b || 0), 0)); }
    D.src[src].pr1.push(SS.length ? Math.round(100 * SS.filter(v => v >= 1).length / SS.length) : null); D.src[src].p50.push(r1(qt(SS, .5))); D.src[src].p90.push(r1(qt(SS, .9)));
  }
});
// 3-hour rain blocks for the next 72 h
const i0 = eTime.indexOf(H.time[0]);
const B = { start: [], n: [], pr02: [], pr2: [], pr10: [], p50: [], p90: [] };
for (let b = 0; b < NH / 3; b++) {
  const a = i0 + b * 3, sums = [];
  for (const mb of members) { const s = mb.P.slice(a, a + 3); if (s.length === 3 && s.every(v => v != null)) sums.push(s[0] + s[1] + s[2]); }
  const pct = th => sums.length ? Math.round(100 * sums.filter(v => v >= th).length / sums.length) : null;
  B.start.push(eTime[a]); B.n.push(sums.length); B.pr02.push(pct(0.2)); B.pr2.push(pct(2)); B.pr10.push(pct(10)); B.p50.push(r1(qt(sums, .5))); B.p90.push(r1(qt(sums, .9)));
}

// 8 days of 3-hour blocks aligned to local midnight today (rain week view and notifications)
const B7 = { start: [], n: [], pr02: [], pr2: [], p50: [], p90: [] };
for (let b = 0; b < 64; b++) {
  const a = b * 3, sums = [];
  if (a + 3 > eTime.length) break;
  for (const mb of members) { const s = mb.P.slice(a, a + 3); if (s.length === 3 && s.every(v => v != null)) sums.push(s[0] + s[1] + s[2]); }
  if (sums.length < 20) break;
  const pct = th => Math.round(100 * sums.filter(v => v >= th).length / sums.length);
  B7.start.push(eTime[a]); B7.n.push(sums.length); B7.pr02.push(pct(0.2)); B7.pr2.push(pct(2)); B7.p50.push(r1(qt(sums, .5))); B7.p90.push(r1(qt(sums, .9)));
}

// 3) daily per deterministic model, 16 days
const DD = ['ecmwf_ifs', 'ecmwf_aifs025_single', 'icon_eu', 'italia_meteo_arpae_icon_2i', 'dmi_harmonie_arome_europe', 'meteofrance_arpege_europe', 'ukmo_global_deterministic_10km', 'icon_global', 'gfs_global', 'gem_global'];
const dv = ['precipitation_sum', 'precipitation_hours', 'temperature_2m_max', 'temperature_2m_min', 'wind_gusts_10m_max'];
const dj = await J(`https://api.open-meteo.com/v1/forecast?${Q}&daily=${dv.join(',')}&models=${DD.join(',')}&forecast_days=16`);
const MD = { date: dj.daily.time, m: {} };
for (const m of DD) {
  const k = v => (dj.daily[`${v}_${m}`] || []);
  const P = k('precipitation_sum');
  if (!P.some(v => v != null)) continue;
  MD.m[m] = { P: P.map(r1), PH: k('precipitation_hours').map(r0), TX: k('temperature_2m_max').map(r1), TN: k('temperature_2m_min').map(r1), GX: k('wind_gusts_10m_max').map(r0) };
}

// 4) extended range (EC46 weekly) and seasonal (SEAS5 monthly) anomalies
const w = await T(`https://seasonal-api.open-meteo.com/v1/seasonal?${Q}&weekly=temperature_2m_anomaly,precipitation_anomaly,temperature_2m_anomaly_gt0,precipitation_anomaly_gt0&models=ecmwf_ec46`, 'ec46');
const W = w ? { start: [], ta: [], pa: [], tg: [], pg: [] } : null;
if (w) w.weekly.time.forEach((t, i) => { if (w.weekly.temperature_2m_anomaly[i] == null) return; W.start.push(t); W.ta.push(r1(w.weekly.temperature_2m_anomaly[i])); W.pa.push(r1(w.weekly.precipitation_anomaly[i])); W.tg.push(w.weekly.temperature_2m_anomaly_gt0[i]); W.pg.push(w.weekly.precipitation_anomaly_gt0[i]); });
const mo = await T(`https://seasonal-api.open-meteo.com/v1/seasonal?${Q}&monthly=temperature_2m_anomaly,precipitation_anomaly&models=ecmwf_seas5&forecast_days=210`, 'seas5');
const M = mo ? { start: [], ta: [], pa: [] } : null;
if (mo) mo.monthly.time.forEach((t, i) => { if (mo.monthly.temperature_2m_anomaly[i] == null) return; M.start.push(t); M.ta.push(r1(mo.monthly.temperature_2m_anomaly[i])); M.pa.push(r1(mo.monthly.precipitation_anomaly[i])); });

// 5) climate normals 1991-2020 (reanalysis) for the forecast days, weeks and months
const N = {};
const ar = window.__barNormals || await T(`https://archive-api.open-meteo.com/v1/archive?${Q}&start_date=1991-01-01&end_date=2020-12-31&daily=temperature_2m_max,temperature_2m_min,precipitation_sum`, 'normals');
if (ar && !window.__barNormals) window.__barNormRaw = JSON.stringify({ daily: ar.daily });
if (ar) {
  const a = ar.daily, doy = s => { const d = new Date(s + 'T12:00:00Z'); const y0 = Date.UTC(d.getUTCFullYear(), 0, 1); return Math.floor((d - y0) / 864e5); };
  const byDoy = [...Array(366)].map(() => ({ tx: [], tn: [], p: [] }));
  a.time.forEach((t, i) => { const k = Math.min(doy(t), 364); byDoy[k].tx.push(a.temperature_2m_max[i]); byDoy[k].tn.push(a.temperature_2m_min[i]); byDoy[k].p.push(a.precipitation_sum[i]); });
  const win = (d0, half) => { const o = { tx: [], tn: [], p: [] }; for (let k = -half; k <= half; k++) { const b = byDoy[(d0 + k + 365) % 365]; o.tx.push(...b.tx); o.tn.push(...b.tn); o.p.push(...b.p); } return o; };
  const mean = x => { const v = x.filter(z => z != null); return v.length ? v.reduce((s, z) => s + z, 0) / v.length : null; };
  N.day = { tx: [], tn: [], p: [], f1: [] };
  dates.forEach(d => { const o = win(doy(d), 7); N.day.tx.push(r1(mean(o.tx))); N.day.tn.push(r1(mean(o.tn))); N.day.p.push(r1(mean(o.p))); N.day.f1.push(r0(100 * o.p.filter(v => v >= 1).length / o.p.filter(v => v != null).length)); });
  if (W) { N.week = { p: [], t: [] }; W.start.forEach(s => { const o = win(doy(s) + 3, 3); N.week.p.push(r0(mean(o.p) * 7)); N.week.t.push(r1((mean(o.tx) + mean(o.tn)) / 2)); }); }
  if (M) { N.month = { p: [], t: [] }; M.start.forEach(s => { const mm = +s.slice(5, 7); const tx = [], tn = [], p = []; a.time.forEach((t, i) => { if (+t.slice(5, 7) === mm) { tx.push(a.temperature_2m_max[i]); tn.push(a.temperature_2m_min[i]); p.push(a.precipitation_sum[i]); } }); N.month.p.push(r0(p.reduce((s2, v) => s2 + (v || 0), 0) / 30)); N.month.t.push(r1((mean(tx) + mean(tn)) / 2)); }); }
}

// 6) model run times
const META = { ecmwf_ifs: 'ecmwf_ifs', icon_eu: 'dwd_icon_eu', italia_meteo_arpae_icon_2i: 'italia_meteo_arpae_icon_2i', dmi_harmonie_arome_europe: 'dmi_harmonie_arome_europe', meteofrance_arpege_europe: 'meteofrance_arpege_europe', ukmo_global_deterministic_10km: 'ukmo_global_deterministic_10km', gfs_global: 'ncep_gfs013', ecmwf_ens: 'ecmwf_ifs025_ensemble' };
const run = {};
for (const [k, p] of Object.entries(META)) { try { const r = await fetch(`https://api.open-meteo.com/data/${p}/static/meta.json`); if (r.ok) { const j = await r.json(); run[k] = new Date(j.last_run_initialisation_time * 1000).toISOString().slice(0, 13) + 'Z'; } } catch (e) { } }

// 7) ZHMS (meteo.co.me): measured data for station Bar 02BAR010, WRF runs, warnings, official text. Runs same-origin in a meteo.co.me tab.
const Z = {};
const ZOK = location.hostname.endsWith('meteo.co.me');
const TXT = async p => { if (!ZOK) throw new Error('meteo.co.me nije dostupan'); const r = await fetch(p, { cache: 'no-store' }); if (!r.ok) throw new Error(p + ' ' + r.status); return r.text(); };
const tzf = new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', hourCycle: 'h23' });
const locKey = ms => { const p = {}; tzf.formatToParts(new Date(ms)).forEach(x => p[x.type] = x.value); return `${p.year}-${p.month}-${p.day}T${String(+p.hour % 24).padStart(2, '0')}:00`; };
try {
  const aws = await TXT('/Meteorologija/aws_m.php');
  const mm = aws.match(/var posljednje\s*=\s*(\{[\s\S]*?\]\s*\})\s*;/);
  const pos = Function('return ' + mm[1])();
  const b = (pos.glavna || []).find(r => r[0] === '02BAR010');
  if (b) Z.now = { t: b[3], T: r1(parseFloat(b[4])), RR: r1(parseFloat(b[5])), W: r0(parseFloat(b[6]) * 3.6), D: b[7] === '' ? null : Math.round(+b[7] * 11.25) % 360, G: b[8] === '' ? null : r0(parseFloat(b[8]) * 3.6) };
} catch (e) { errs.push('zhms now: ' + e.message); }
const ZSAT = 2 * 36e5; // oznaka ZHMS je kraj sata u UTC+2 (skripte/zhms_sat.py)
const OBS = {};
try {
  const gt = await TXT(`/Meteorologija/aws-graph.php?s=02BAR010&name=Bar&d=${ND}d`);
  const m = gt.match(/var DataAll\s*=\s*(\{[\s\S]*?\});\s*(var|function|\/\/)/);
  const A = Function('return ' + m[1])();
  const put = (arr, k, f) => (arr || []).forEach(([ms, v]) => { const key = locKey(ms - ZSAT); const x = (v === null || v === '') ? null : parseFloat(v); (OBS[key] = OBS[key] || {})[k] = (x == null || isNaN(x)) ? null : f(x); });
  put(A.G1 && A.G1.T, 'T', r1); put(A.G1 && A.G1.H, 'RH', r0); put(A.G1 && A.G1.RR, 'P', r1); put(A.G2 && A.G2.BRV, 'W', x => r0(x * 3.6));
  const keys = Object.keys(OBS).sort();
  Z.obs = { time: keys, T: keys.map(k => OBS[k].T ?? null), RH: keys.map(k => OBS[k].RH ?? null), P: keys.map(k => OBS[k].P ?? null), W: keys.map(k => OBS[k].W ?? null) };
} catch (e) { errs.push('zhms obs: ' + e.message); }
try {
  if (!Z.obs || !Z.obs.time.length) throw new Error('no obs');
  const PV = ['temperature_2m_previous_day1', 'precipitation_previous_day1', 'wind_speed_10m_previous_day1', 'relative_humidity_2m_previous_day1', 'wind_direction_10m_previous_day1', 'temperature_2m_previous_day2', 'precipitation_previous_day2', 'temperature_2m_previous_day3', 'precipitation_previous_day3', 'precipitation_previous_day4', 'precipitation_previous_day5', 'precipitation_previous_day6', 'precipitation_previous_day7'];
  const pr = await J(`https://previous-runs-api.open-meteo.com/v1/forecast?${Q}&hourly=${PV.join(',')}&models=${DET.join(',')}&${PRW}`);
  const ph = pr.hourly, idx = {}; ph.time.forEach((t, i) => idx[t] = i);
  const days = [...new Set(Z.obs.time.map(t => t.slice(0, 10)))].filter(d => Z.obs.time.filter(t => t.startsWith(d) && OBS[t].P != null).length >= 23);
  const V = { days, obsP: [], obsTx: [], obsTn: [], m: {} };
  days.forEach(d => { const ks = Z.obs.time.filter(t => t.startsWith(d)); V.obsP.push(r1(ks.reduce((s, k) => s + (OBS[k].P || 0), 0))); const tv = ks.map(k => OBS[k].T).filter(v => v != null); V.obsTx.push(tv.length ? r1(Math.max(...tv)) : null); V.obsTn.push(tv.length ? r1(Math.min(...tv)) : null); });
  for (const m of DET) {
    const g2 = v => ph[`${v}_previous_day1_${m}`] || [];
    const Tf = g2('temperature_2m'), Pf = g2('precipitation'), Wf = g2('wind_speed_10m'), Rf = g2('relative_humidity_2m');
    let n = 0, sb = 0, sa = 0, nw = 0, sw = 0, nr = 0, sr = 0; const sb4 = [0, 0, 0, 0], n4 = [0, 0, 0, 0];
    for (const t of Z.obs.time) { const i = idx[t]; if (i == null) continue; const o = OBS[t];
      if (o.T != null && Tf[i] != null) { n++; sb += Tf[i] - o.T; sa += Math.abs(Tf[i] - o.T); const q = Math.floor(+t.slice(11, 13) / 6); sb4[q] += Tf[i] - o.T; n4[q]++; }
      if (o.W != null && Wf[i] != null) { nw++; sw += Wf[i] - o.W; }
      if (o.RH != null && Rf[i] != null) { nr++; sr += Rf[i] - o.RH; } }
    if (!n) continue;
    const dP = days.map(d => { let s = 0, c = 0; for (let h = 0; h < 24; h++) { const i = idx[d + 'T' + String(h).padStart(2, '0') + ':00']; if (i != null && Pf[i] != null) { s += Pf[i]; c++; } } return c >= 23 ? r1(s) : null; });
    const dT = days.map(d => { const v = []; for (let h = 0; h < 24; h++) { const i = idx[d + 'T' + String(h).padStart(2, '0') + ':00']; if (i != null && Tf[i] != null) v.push(Tf[i]); } return v.length >= 20 ? [r1(Math.min(...v)), r1(Math.max(...v))] : [null, null]; });
    const hits = days.reduce((a, d, k) => a + ((dP[k] != null && V.obsP[k] != null && ((dP[k] >= 1) === (V.obsP[k] >= 1))) ? 1 : 0), 0);
    V.m[m] = { P: dP, TN: dT.map(x => x[0]), TX: dT.map(x => x[1]), Tb: r1(sb / n), Tb4: sb4.map((s, q) => n4[q] ? r1(s / n4[q]) : null), n4, Tmae: r1(sa / n), Wb: nw ? r0(sw / nw) : null, RHb: nr ? r0(sr / nr) : null, hits, nT: n };
  }
  Z.ver = V;
  const XV = ['wind_gusts_10m_previous_day1', 'pressure_msl_previous_day1', 'cloud_cover_previous_day1'];
  const xr = await T(`https://previous-runs-api.open-meteo.com/v1/forecast?${Q}&hourly=${XV.join(',')}&models=${DET.join(',')}&${PRW}`, 'extra predictors');
  const xh = xr ? xr.hourly : null, xidx = {}; if (xh) xh.time.forEach((t, i) => xidx[t] = i);
  // archive pairs: per complete local day, hourly obs and each model's forecast issued 1, 2 and 3 days earlier
  Z.pairs = {};
  const cm = a => { let x = 0, y = 0, n = 0; a.forEach(d => { if (d != null) { x += Math.cos(d * Math.PI / 180); y += Math.sin(d * Math.PI / 180); n++; } }); return n ? Math.round(((Math.atan2(y, x) * 180 / Math.PI + 360) % 360) / 10) * 10 : null; };
  const todayL = locKey(Date.now()).slice(0, 10), yestL = locKey(Date.now() - 864e5).slice(0, 10), rano = +locKey(Date.now()).slice(11, 13) < 6;
  const cijel = (d, o) => d < yestL || !rano || o(d + 'T23:00') != null; // jučerašnji dan se upisuje kad stigne i njegov zadnji sat
  // archive days with at least 18 measured hours (ZHMS has short outages); daily rain sums later need 23 hours, gaps stay empty
  const pdays = [...new Set(Z.obs.time.map(t => t.slice(0, 10)))].filter(d => Z.obs.time.filter(t => t.startsWith(d) && OBS[t].P != null).length >= 18);
  for (const d of pdays.filter(x => x < todayL && cijel(x, k => (OBS[k] || {}).P))) {
    const hrs = [...Array(24)].map((_, x) => d + 'T' + String(x).padStart(2, '0') + ':00');
    const rec = { d, sat: 2, obs: { T: hrs.map(k => (OBS[k] || {}).T ?? null), RH: hrs.map(k => (OBS[k] || {}).RH ?? null), P: hrs.map(k => (OBS[k] || {}).P ?? null), W: hrs.map(k => (OBS[k] || {}).W ?? null) }, Dm: hrs.map(t => { const i = idx[t]; return i == null ? null : cm(DET.map(m => (ph[`wind_direction_10m_previous_day1_${m}`] || [])[i])); }), f: {} };
    for (const m of DET) {
      const pk = (k, f) => hrs.map(t => { const i = idx[t]; const v = i == null ? null : (ph[`${k}_${m}`] || [])[i]; return v == null ? null : f(v); });
      rec.f[m] = { T1: pk('temperature_2m_previous_day1', r1), P1: pk('precipitation_previous_day1', r1), W1: pk('wind_speed_10m_previous_day1', r0), RH1: pk('relative_humidity_2m_previous_day1', r0), T2: pk('temperature_2m_previous_day2', r1), P2: pk('precipitation_previous_day2', r1), T3: pk('temperature_2m_previous_day3', r1), P3: pk('precipitation_previous_day3', r1) };
      for (const L of [4, 5, 6, 7]) { const a = pk('precipitation_previous_day' + L, r1); if (a.some(v => v != null)) rec.f[m]['P' + L] = a; }
      if (xh) for (const [k, nm, f] of [['wind_gusts_10m', 'G1', r0], ['pressure_msl', 'MSL1', r0], ['cloud_cover', 'CC1', r0]]) {
        const a = hrs.map(t => { const i = xidx[t]; const v = i == null ? null : (xh[`${k}_previous_day1_${m}`] || [])[i]; return v == null ? null : f(v); });
        if (a.some(v => v != null)) rec.f[m][nm] = a;
      }
    }
    Z.pairs[d] = rec;
  }
} catch (e) { errs.push('verification: ' + e.message); }
// 8) Neighbouring ZHMS stations: rain in the last hours, hourly history, and model rain forecasts (1-7 days ahead) at each station
const NB = [['02VIRP20', 'Virpazar', 42.23941, 19.08301], ['02ULCN10', 'Ulcinj', 41.9166, 19.25293], ['02BUDV20', 'Budva', 42.29074, 18.83844], ['02CTNJ10', 'Cetinje', 42.38416, 18.92517], ['02PDGR10', 'Podgorica', 42.43648, 19.27199], ['02HNOV10', 'Herceg Novi', 42.45971, 18.50927]];
Z.nb = { st: [] };
const NOBS = {};
for (const [c, n, la, lo] of NB) {
  try {
    const gt = await TXT(`/Meteorologija/aws-graph.php?s=${c}&name=${encodeURIComponent(n)}&d=${ND}d`);
    const mm2 = gt.match(/var DataAll\s*=\s*(\{[\s\S]*?\});\s*(var|function|\/\/)/);
    const A = Function('return ' + mm2[1])();
    const o = {}; ((A.G1 && A.G1.RR) || []).forEach(([ms, v]) => { const x = (v === null || v === '') ? null : parseFloat(v); o[locKey(ms - ZSAT)] = (x == null || isNaN(x)) ? null : r1(x); });
    NOBS[c] = o;
    const ks = Object.keys(o).sort();
    const sl = hrs => r1(ks.slice(-hrs).reduce((a, k) => a + (o[k] || 0), 0));
    Z.nb.st.push({ c, n, lat: la, lon: lo, last: ks[ks.length - 1] || null, p1: sl(1), p3: sl(3), p6: sl(6), p24: sl(24) });
  } catch (e) { errs.push('nb ' + n + ': ' + e.message); }
}
if (Z.obs && Z.obs.time.length) { const ob = Z.obs, k = ob.time.length, sl = hrs => r1(ob.P.slice(-hrs).reduce((a, v) => a + (v || 0), 0)); Z.nb.bar = { last: ob.time[k - 1], p1: sl(1), p3: sl(3), p6: sl(6), p24: sl(24) }; }
try {
  const okNB = NB.filter(s => NOBS[s[0]]);
  if (okNB.length) {
    const PVr = [1, 2, 3, 4, 5, 6, 7].map(k => 'precipitation_previous_day' + k);
    const rr = await J(`https://previous-runs-api.open-meteo.com/v1/forecast?latitude=${okNB.map(s => s[2]).join(',')}&longitude=${okNB.map(s => s[3]).join(',')}&timezone=${encodeURIComponent(TZ)}&hourly=${PVr.join(',')}&models=${DET.join(',')}&${PRW}`);
    const arr = Array.isArray(rr) ? rr : [rr];
    const todayL2 = locKey(Date.now()).slice(0, 10), yestL2 = locKey(Date.now() - 864e5).slice(0, 10), rano2 = +locKey(Date.now()).slice(11, 13) < 6;
    Z.rpairs = {};
    arr.forEach((loc, si) => {
      const [c, n] = okNB[si], o = NOBS[c], ph = loc.hourly, idx = {};
      ph.time.forEach((t, i) => idx[t] = i);
      const ds = [...new Set(Object.keys(o).map(k => k.slice(0, 10)))].filter(d => d < todayL2 && (d < yestL2 || !rano2 || o[d + 'T23:00'] != null) && Object.keys(o).filter(k => k.startsWith(d) && o[k] != null).length >= 18);
      for (const d of ds) {
        const hrs = [...Array(24)].map((_, x) => d + 'T' + String(x).padStart(2, '0') + ':00');
        const f = {};
        for (const m of DET) { const fm = {}; for (let L = 1; L <= 7; L++) { const a = hrs.map(t => { const i = idx[t]; const v = i == null ? null : (ph[`precipitation_previous_day${L}_${m}`] || [])[i]; return v == null ? null : v; }); if (a.filter(v => v != null).length < 23) continue; fm['P' + L] = [...Array(8)].map((_, b) => r1(a.slice(b * 3, b * 3 + 3).reduce((x, y) => x + (y || 0), 0))); } if (Object.keys(fm).length) f[m] = fm; }
        (Z.rpairs[d] = Z.rpairs[d] || { d, sat: 2, st: {} }).st[c] = { n, obs: hrs.map(k => o[k] ?? null), f };
      }
    });
  }
} catch (e) { errs.push('regional: ' + e.message); }
H.z = {};
for (const [key, dir, suf] of [['zhms_wrf_gfs', '5danaA', 'A'], ['zhms_wrf_ecmwf', '5danaE', 'E']]) {
  try {
    const blocks = [], wd = [];
    for (let k = 1; k <= 5; k++) {
      const x = await TXT(`/Meteorologija/Pr/Gradovi/${dir}/BAR-${suf}${k}.html`);
      const dd = new DOMParser().parseFromString(x, 'text/html');
      const txt = dd.body.textContent.replace(/\s+/g, ' ');
      const date = (txt.match(/(\d{4}-\d{2}-\d{2})/) || [])[1]; if (!date) continue;
      wd.push({ d: date, tn: r1(parseFloat((txt.match(/Tmin\s*(-?[\d.]+)/) || [])[1])), tx: r1(parseFloat((txt.match(/Tmax\s*(-?[\d.]+)/) || [])[1])) });
      dd.querySelectorAll('tr').forEach(tr => { const td = tr.querySelectorAll('td'); if (td.length !== 5) return; const hh = td[0].textContent.trim(); if (!/^\d\d$/.test(hh)) return; const rr = parseFloat(td[2].textContent); if (isNaN(rr)) return; blocks.push({ ms: Date.UTC(+date.slice(0, 4), +date.slice(5, 7) - 1, +date.slice(8, 10), +hh), rr }); });
    }
    if (!blocks.length) throw new Error('no rows');
    const hp = {}; blocks.forEach(b => { for (let j = 0; j < 3; j++) hp[locKey(b.ms - j * 36e5)] = b.rr / 3; });
    H.z[key] = H.time.map(t => hp[t] != null ? r1(hp[t]) : null);
    const day = (d, f) => { const v = []; for (let h = 0; h < 24; h++) { const k = d + 'T' + String(h).padStart(2, '0') + ':00'; if (hp[k] != null) v.push(hp[k]); } return v.length >= 24 ? f(v) : null; };
    MD.m[key] = { P: MD.date.map(d => day(d, v => r1(v.reduce((a, b) => a + b, 0)))), PH: MD.date.map(d => day(d, v => v.filter(x => x >= 0.1).length)), TX: MD.date.map(d => (wd.find(o => o.d === d) || {}).tx ?? null), TN: MD.date.map(d => (wd.find(o => o.d === d) || {}).tn ?? null), GX: MD.date.map(() => null) };
  } catch (e) { errs.push('wrf ' + key + ': ' + e.message); }
}
try {
  const t = await TXT('/page.php?id=10');
  const scr = [...new DOMParser().parseFromString(t, 'text/html').querySelectorAll('script')].map(s => s.textContent).filter(s => /p-00\d/.test(s));
  const parse = s => { if (!s) return null; const lv = (s.match(/poly_ME003"\)\[0\]\.style\.fill=bg(\w+)/) || [])[1]; const items = [...s.matchAll(/p-003"\)\.innerHTML\+="<li>[\s\S]*?<\/i>([\s\S]*?)<\/li>/g)].map(x => x[1].replace(/<[^>]+>/g, '').replace(/\\/g, '').trim()); return { level: lv ? lv.toLowerCase() : 'none', items }; };
  const today = locKey(Date.now()).slice(0, 10), tom = locKey(Date.now() + 864e5).slice(0, 10);
  Z.alarm = { region: 'Primorje (ME003)', days: [{ d: today, ...(parse(scr.find(s => /D1-p-00/.test(s))) || { level: 'unknown', items: [] }) }, { d: tom, ...(parse(scr.find(s => /"p-00/.test(s) && !/D1-p-00/.test(s))) || { level: 'unknown', items: [] }) }] };
} catch (e) { errs.push('meteoalarm: ' + e.message); }
try {
  const d2 = new DOMParser().parseFromString(await TXT('/page.php?id=31'), 'text/html');
  const tx = id => { const e = d2.getElementById(id); if (!e) return null; const s = e.textContent.replace(/\s+/g, ' ').trim(); const u = (s.match(/prognoza ažurirana:\s*([^]*?CET|[^]*?CEST)/) || [])[1] || null; return { text: s.replace(/prognoza ažurirana:[^]*$/, '').trim().slice(0, 900), upd: u }; };
  Z.fc = { a: tx('tab_a'), b: tx('tab_b'), sea: tx('tab_c') };
} catch (e) { errs.push('zhms text: ' + e.message); }
try {
  const home = (await TXT('/')).replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
  const sm = home.match(/Temperatura mora u (\d+)h \(°C\):[^.]*?Bar (\d+)/);
  if (sm) Z.sea = { h: +sm[1], T: +sm[2] };
} catch (e) { errs.push('sea: ' + e.message); }

const out = { v: 3, gen: new Date().toISOString(), loc: { lat: LAT, lon: LON, elev: h.elevation }, run, ens: eInfo, H, B, B7, D, MD, W, M, N, Z, errs };
window.__barOut = JSON.stringify(out);
return { bytes: window.__barOut.length, b7: B7.start.length, errs, ens: eInfo, models: ms, mdModels: Object.keys(MD.m), obsHours: Z.obs ? Z.obs.time.length : 0, verDays: Z.ver ? Z.ver.days.length : 0, pairDays: Z.pairs ? Object.keys(Z.pairs) : [], rpairDays: Z.rpairs ? Object.keys(Z.rpairs) : [], nb: Z.nb, alarm: Z.alarm, now: Z.now, sea: Z.sea };
})()
