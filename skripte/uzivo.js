(async () => {
// Satno: posljednja mjerenja svih glavnih stanica ZHMS (aws_m.php) i satne serije (sve koje ZHMS daje, 12 dana) za Bar i 6 susjednih stanica.
// Radi u stranici www.meteo.co.me, isto kao refresh.js. Rezultat ide u window.__uzOut.
const TZ = 'Europe/Podgorica', errs = [];
const TXT = async p => { const r = await fetch(p, { cache: 'no-store' }); if (!r.ok) throw new Error(p + ' ' + r.status); return r.text(); };
const tzf = new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', hourCycle: 'h23' });
const locKey = ms => { const p = {}; tzf.formatToParts(new Date(ms)).forEach(x => p[x.type] = x.value); return `${p.year}-${p.month}-${p.day}T${String(+p.hour % 24).padStart(2, '0')}:00`; };
const ZSAT = 2 * 36e5; // oznaka ZHMS je kraj sata u UTC+2 (skripte/zhms_sat.py)
const num = v => { if (v === null || v === '' || v === undefined) return null; const x = parseFloat(v); return isNaN(x) ? null : Math.round(x * 10) / 10; };
const ST = [['02BAR010', 'Bar'], ['02VIRP20', 'Virpazar'], ['02ULCN10', 'Ulcinj'], ['02BUDV20', 'Budva'], ['02CTNJ10', 'Cetinje'], ['02PDGR10', 'Podgorica'], ['02HNOV10', 'Herceg Novi']];
const out = { v: 1, gen: new Date().toISOString(), pos: null, st: {}, errs };
try {
  const aws = await TXT('/Meteorologija/aws_m.php');
  const mm = aws.match(/var posljednje\s*=\s*(\{[\s\S]*?\]\s*\})\s*;/);
  const pos = Function('return ' + mm[1])();
  // sve grupe stanica, redovi kakvi jesu (šifra, naziv, ..., vrijeme, T, kiša, vjetar m/s, smjer, udar m/s, ...)
  out.pos = {};
  for (const [g, rows] of Object.entries(pos)) if (Array.isArray(rows)) out.pos[g] = rows.map(r => Array.isArray(r) ? r.map(x => x == null ? null : String(x)) : r);
} catch (e) { errs.push('posljednje: ' + e.message); }
for (const [c, n] of ST) {
  try {
    const gt = await TXT(`/Meteorologija/aws-graph.php?s=${c}&name=${encodeURIComponent(n)}&d=12d`);
    const m = gt.match(/var DataAll\s*=\s*(\{[\s\S]*?\});\s*(var|function|\/\/)/);
    const A = Function('return ' + m[1])();
    const o = {};
    const put = (arr, k, f) => (arr || []).forEach(([ms, v]) => { const key = locKey(ms - ZSAT); (o[key] = o[key] || {})[k] = f(num(v)); });
    put(A.G1 && A.G1.T, 'T', x => x); put(A.G1 && A.G1.H, 'RH', x => x == null ? null : Math.round(x)); put(A.G1 && A.G1.RR, 'P', x => x);
    put(A.G2 && A.G2.BRV, 'W', x => x == null ? null : Math.round(x * 3.6));
    const keys = Object.keys(o).sort().slice(-48);
    out.st[c] = { n, time: keys, T: keys.map(k => o[k].T ?? null), RH: keys.map(k => o[k].RH ?? null), P: keys.map(k => o[k].P ?? null), W: keys.map(k => o[k].W ?? null),
      raw: Object.fromEntries(Object.entries(A).filter(([g, v]) => v && typeof v === 'object').map(([g, v]) => [g, Object.fromEntries(Object.entries(v).filter(([k, a]) => Array.isArray(a)).map(([k, a]) => [k, a.map(([ms, x]) => [ms, num(x)])]))])) };
  } catch (e) { errs.push(n + ': ' + e.message); }
}
window.__uzOut = JSON.stringify(out);
return { stanica: Object.keys(out.st).length, grupe: out.pos ? Object.keys(out.pos) : [], errs, bar: out.st['02BAR010'] ? out.st['02BAR010'].time.slice(-1)[0] : null };
})()
