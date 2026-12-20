"""Prediktori za procjenu kiše u Baru u naredna 3 sata (isti za obuku u vjerovatnoca.py i za satni posao u uzivo.py)."""
import math

NCF = ['kiša u Baru zadnji sat', 'Bar zadnja 3 sata', 'najviše na obalnim stanicama, 3 sata', 'udio obalnih stanica s kišom',
       'udio modela s kišom u naredna 3 sata', 'medijan modela, naredna 3 sata']
COAST = ['02BUDV20', '02ULCN10', '02VIRP20']  # Budva, Ulcinj, Virpazar


def nc_features(barp, nbp, modf):
    """barp: kiša u Baru u satima t-2, t-1, t; nbp: {stanica: [3 vrijednosti]}; modf: po modelu [3 vrijednosti] za t+1..t+3."""
    b3 = sum(barp)
    nb3 = [sum(v) for v in nbp.values() if v and all(x is not None for x in v)]
    nb1 = [v[-1] for v in nbp.values() if v and v[-1] is not None]
    ms = sorted(sum(v) for v in modf if v and all(x is not None for x in v))
    if len(nb3) < 2 or len(ms) < 3:
        return None
    med = ms[len(ms) // 2] if len(ms) % 2 else (ms[len(ms) // 2 - 1] + ms[len(ms) // 2]) / 2
    return [1.0 if barp[-1] >= 0.1 else 0.0, math.log1p(b3), math.log1p(max(nb3)), sum(1 for x in nb1 if x >= 0.1) / len(nb1),
            sum(1 for x in ms if x >= 0.2) / len(ms), math.log1p(med)]
