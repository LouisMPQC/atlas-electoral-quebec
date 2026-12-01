"""Atlas des analyses : plan de ciblage du PQ pour quelques circonscriptions choisies.

Lit les données des pages provinciales déjà construites (docs/circonscription/<slug>/index.html),
calcule pour chaque section de vote 2026 une catégorie (Mobiliser, Convaincre, Séduire, Maintenir),
regroupe par secteur, établit le calendrier, puis écrit des pages chiffrées dans docs/analyses/.

Tout le contenu est chiffré (AES-GCM, clé dérivée du code par PBKDF2) : sans le code, la page
ne contient aucune donnée lisible. Le code n'est jamais écrit dans le dépôt.

Usage : python3 scripts/analyses.py CODE docs
"""
import sys, os, re, json, gzip, base64, secrets, statistics as st, datetime
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

CODE, DOCS = sys.argv[1], sys.argv[2]
ICI = os.path.dirname(os.path.abspath(__file__))
RACINE = os.path.dirname(ICI)
CIRCOS = ['levis', 'cote-du-sud', 'lotbiniere-frontenac']
P = ['PQ', 'CAQ', 'PLQ', 'QS', 'PCQ', 'AUT']
ITER = 310000

# Hypothèses (affichées dans la page « Méthode »)
H = {
    'bastion_pts': 3,      # Mobiliser : PQ premier, ou au moins 3 points au-dessus de son score dans la circonscription
    'pivot_pts': 10,       # Convaincre : PQ à 10 points ou moins du premier
    'p1': 0.30,            # priorité 1 : le 30 % des sections au plus fort potentiel
    'p2': 0.65,            # priorité 2 : jusqu'à 65 % ; le reste : plus tard
    'gotv': 0.5,           # on fait voter la moitié des abstentionnistes qui penchent PQ
    'pers': 0.2,           # on convainc 1 électeur CAQ ou QS sur 5
}

NOMS = {}
f_noms = os.path.join(RACINE, 'donnees', 'analyses_noms.json')
if os.path.exists(f_noms):
    NOMS = json.load(open(f_noms, encoding='utf-8'))


def load(slug):
    s = open(f'{DOCS}/circonscription/{slug}/index.html', encoding='utf-8').read()
    return json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', s, re.S).group(1))


def tot(d):
    return sum(d.get(p, 0) for p in P)


def full(c):
    """Votes complets par section : jour + BVA répartis + votes spéciaux (même méthode que circo.js)."""
    D = c['R']
    o = {k: dict(v) for k, v in D.items()}
    ok = lambda s: s in o and not D[s].get('regr')
    tous = [k for k in o if ok(k)]

    def add(v, rej, mem):
        mem = [s for s in (mem or []) if ok(s)] or tous
        w = [tot(D[s]) for s in mem]
        t = sum(w)
        for i, s in enumerate(mem):
            f = w[i] / t if t else 1 / len(mem)
            for p in v:
                o[s][p] = o[s].get(p, 0) + v[p] * f
            o[s]['rej'] = o[s].get('rej', 0) + (rej or 0) * f
    for a in c.get('A', {}).values():
        add(a['v'], a['rej'], a['s'])
    for x, v in c.get('SP', {}).items():
        add(v, c.get('SPr', {}).get(x), None)
    return o


def q(vals, p):
    v = sorted(x for x in vals if x is not None)
    return v[min(len(v) - 1, int(p * len(v)))] if v else 0


def pct(d, p):
    t = tot(d)
    return 100 * d.get(p, 0) / t if t else 0


def lead(d):
    return max(P[:-1], key=lambda p: d.get(p, 0))


def r1(x):
    return round(x, 1)


SIGLE = {'PQ': 'PQ', 'CAQ': 'CAQ', 'PLQ': 'PLQ', 'QS': 'QS', 'PCQ': 'PCQ', 'AUT': 'Autres'}


def classer(pq, cpq, ld, gap):
    if ld == 'PQ' or pq >= cpq + H['bastion_pts']:
        return 'mob'
    if gap <= H['pivot_pts']:
        return 'conv'
    return 'sed'


def analyser(slug):
    d = load(slug)
    c = d['y26']
    F = full(c)
    R = c['R']
    res = c['res']
    cand = res['cand']
    valid = res['valid']
    cv = {}
    for p, nom, v in cand:
        cv[p] = cv.get(p, 0) + v
    cpq = 100 * cv.get('PQ', 0) / valid
    rang = sorted(cv, key=lambda p: -cv[p])
    gagnant = rang[0]
    ecart = cv[gagnant] - cv.get('PQ', 0)

    insx = {}
    for k, v in R.items():
        insx[k] = insx.get(k, 0) + v.get('ins', 0)
        if v.get('regr'):
            insx[v['regr']] = insx.get(v['regr'], 0) + v.get('ins', 0)
    feats = {f['properties']['k']: f['properties'] for f in c['fc']['features']}

    # Part du vote par anticipation de chaque BVA
    bshare = {}
    for a, A in c.get('A', {}).items():
        jour = sum(tot(R[s]) for s in A['s'] if s in R)
        t = tot(A['v'])
        bshare[a] = 100 * t / (t + jour) if t + jour else 0
    bmed = q(list(bshare.values()), .5)

    secs = []
    for k, v in F.items():
        if R[k].get('regr'):
            continue
        T = tot(v)
        if not T:
            continue
        ins = insx.get(k, 0)
        vot = T + v.get('rej', 0)
        part = min(100, 100 * vot / ins) if ins else None
        pq = pct(v, 'PQ')
        ld = lead(v)
        if ld == 'PQ':
            sec2 = sorted([p for p in P[:-1] if p != 'PQ'], key=lambda p: -v.get(p, 0))[0]
            gap = -(pq - pct(v, sec2))
            adv = sec2
        else:
            gap = pct(v, ld) - pq
            adv = ld
        e = d.get('evo', {}).get(k) or {}
        d22 = pq - e['e22']['PQ'] if e.get('e22') else None
        d18 = pq - e['e18']['PQ'] if e.get('e18') else None
        pool = v.get('CAQ', 0) + v.get('QS', 0)
        abst = max(0, ins - vot)
        b = c.get('bva', {}).get(k)
        secs.append(dict(
            k=k, n=feats.get(k, {}).get('n', k.split('_')[1]), mun=feats.get(k, {}).get('mun', ''),
            sec=c['sec'].get(k, ''), pq=r1(pq), ld=ld, adv=adv, gap=r1(gap), gapv=round(abs(gap) * T / 100),
            part=r1(part) if part is not None else None, ins=ins, T=round(T), pqv=round(v.get('PQ', 0)),
            d22=r1(d22) if d22 is not None else None, d18=r1(d18) if d18 is not None else None,
            poolp=r1(100 * pool / T), pool=round(pool), abst=round(abst),
            gotv=round(H['gotv'] * abst * pq / 100), pers=round(H['pers'] * pool),
            bva=(c['A'][b]['lab'] if b in c.get('A', {}) else None), bvap=r1(bshare.get(b, 0)) if b else None,
            parts={p: r1(pct(v, p)) for p in P}))

    part_med = q([s['part'] for s in secs], .5)
    d22_med = q([s['d22'] for s in secs], .5)
    for s in secs:
        s['cat'] = classer(s['pq'], cpq, s['ld'], s['gap'])
        fl = []
        if s['part'] is not None and 40 <= s['part'] < part_med - 4:
            fl.append('abst')
        if s['d22'] is not None and s['d22'] >= d22_med + 3:
            fl.append('elan')
        if s['bvap'] is not None and s['bvap'] >= bmed + 3:
            fl.append('bva')
        s['fl'] = fl
        s['gain'] = s['gotv'] + s['pers']
    rangs = sorted(secs, key=lambda s: -s['gain'])
    for i, s in enumerate(rangs):
        s['pr'] = 1 if i < H['p1'] * len(rangs) else 2 if i < H['p2'] * len(rangs) else 3

    # Secteurs
    by = {}
    for s in secs:
        by.setdefault(s['sec'] or s['mun'] or 'Sans secteur', []).append(s)
    secteurs = []
    for nom, L in by.items():
        agg = {p: sum(s['parts'][p] * s['T'] / 100 for s in L) for p in P}
        T = sum(s['T'] for s in L)
        ins = sum(s['ins'] for s in L)
        vot = sum(s['T'] for s in L)
        pq = 100 * agg['PQ'] / T
        ld = max(P[:-1], key=lambda p: agg[p])
        if ld == 'PQ':
            o2 = sorted([p for p in P[:-1] if p != 'PQ'], key=lambda p: -agg[p])[0]
            gap = -(pq - 100 * agg[o2] / T)
        else:
            gap = 100 * agg[ld] / T - pq
        poolp = 100 * (agg['CAQ'] + agg['QS']) / T
        cnt = {}
        for s in L:
            cnt[s['cat']] = cnt.get(s['cat'], 0) + 1
        # type d'action du secteur : celui qui pèse le plus parmi ses sections prioritaires
        poids = {}
        for s in L:
            if s['pr'] < 3:
                poids[s['cat']] = poids.get(s['cat'], 0) + s['gain']
        cat = max(poids, key=poids.get) if poids else classer(pq, cpq, ld, gap)
        p1 = [s for s in L if s['pr'] == 1]
        pr = 1 if sum(s['gain'] for s in p1) >= 0 and len(p1) * 3 >= len(L) and p1 else (2 if any(s['pr'] < 3 for s in L) else 3)
        d22s = [s['d22'] for s in L if s['d22'] is not None]
        part = [s['part'] for s in L if s['part'] is not None]
        secteurs.append(dict(
            nom=nom, alias=NOMS.get(slug, {}).get(nom, ''), cat=cat, n=len(L), pq=r1(pq), ld=ld, gap=r1(gap),
            poolp=r1(poolp), ins=ins, T=round(T), pqv=round(agg['PQ']),
            part=r1(sum(s['part'] * s['ins'] for s in L if s['part'] is not None) / max(1, sum(s['ins'] for s in L if s['part'] is not None))) if part else None,
            d22=r1(sum(d22s) / len(d22s)) if d22s else None, cnt=cnt, pr=pr,
            n1=len(p1), gain=sum(s['gain'] for s in L), gain1=sum(s['gain'] for s in L if s['pr'] < 3),
            gotv=sum(s['gotv'] for s in L), pers=sum(s['pers'] for s in L),
            top=[s['k'] for s in sorted(L, key=lambda s: -s['gain']) if s['pr'] < 3][:6],
            ks=[s['k'] for s in L]))
    secteurs.sort(key=lambda x: (x['pr'], -x['gain1']))

    # Leviers (sur les sections de priorité 1 et 2, là où l'équipe ira vraiment)
    gotv = sum(s['gotv'] for s in secs if s['pr'] < 3)
    pers = sum(s['pers'] for s in secs if s['pr'] < 3)
    gotv_t = sum(s['gotv'] for s in secs)
    pers_t = sum(s['pers'] for s in secs)

    # Zones de vote par anticipation où le PQ a le plus de votes
    bz = []
    for a, A in c.get('A', {}).items():
        if A.get('part'):
            continue
        w = sorted((A.get('w') or {}).items(), key=lambda x: -x[1])
        bz.append(dict(lab=A['lab'], pq=round(A['v'].get('PQ', 0)), pqp=r1(pct(A['v'], 'PQ')), part=r1(bshare[a]),
                       secs=[x[0] for x in w if x[1] >= .15][:3], ks=[s for s in A['s'] if s in F]))
    bz.sort(key=lambda x: -x['pq'])

    # Géométrie : seulement l'identifiant, les sections regroupées héritent de leur voisine
    feat = []
    for f in c['fc']['features']:
        k = f['properties']['k']
        kk = R.get(k, {}).get('regr') or k
        feat.append({'type': 'Feature', 'properties': {'k': kk}, 'geometry': f['geometry']})

    return dict(
        slug=slug, nom=d['nom'], reg=d['regn'], code=d['code'],
        res=dict(valid=valid, el=res.get('el'), adv=res.get('adv'),
                 cand=[[p, n, v, r1(100 * v / valid)] for p, n, v in cand],
                 cpq=r1(cpq), rang=rang.index('PQ') + 1, gagnant=gagnant, ecart=ecart),
        med=dict(part=r1(part_med), d22=r1(d22_med), bva=r1(bmed)),
        lev=dict(gotv=gotv, pers=pers, gotv_t=gotv_t, pers_t=pers_t),
        secs=secs, secteurs=secteurs, bz=bz[:6],
        fc={'type': 'FeatureCollection', 'features': feat}, H=H)


def chiffrer(obj):
    brut = gzip.compress(json.dumps(obj, ensure_ascii=False, separators=(',', ':')).encode(), 9)
    sel = secrets.token_bytes(16)
    iv = secrets.token_bytes(12)
    cle = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=sel, iterations=ITER).derive(CODE.encode())
    ct = AESGCM(cle).encrypt(iv, brut, None)
    b = lambda x: base64.b64encode(x).decode()
    return json.dumps({'s': b(sel), 'iv': b(iv), 'it': ITER, 'ct': b(ct)})


def main():
    gab = open(os.path.join(RACINE, 'gabarits', 'analyses.html'), encoding='utf-8').read()
    v = datetime.datetime.now().strftime('%Y%m%d%H%M')
    tout = [analyser(s) for s in CIRCOS]
    resume = [dict(slug=a['slug'], nom=a['nom'], res=a['res'], lev=a['lev'],
                   cnt={c: sum(1 for s in a['secs'] if s['cat'] == c and s['pr'] < 3) for c in ('mob', 'conv', 'sed')},
                   top=[x['alias'] or x['nom'] for x in a['secteurs'] if x['pr'] == 1][:3])
              for a in tout]
    liens = [(a['slug'], a['nom']) for a in tout]
    os.makedirs(f'{DOCS}/analyses', exist_ok=True)

    def ecrire(chemin, titre, charge, base):
        html = (gab.replace('__TITRE__', titre).replace('__CHARGE__', chiffrer(charge))
                .replace('__BASE__', base).replace('__V__', v))
        open(chemin, 'w', encoding='utf-8').write(html)

    ecrire(f'{DOCS}/analyses/index.html', 'Atlas des analyses',
           {'page': 'accueil', 'circ': resume, 'genere': datetime.date.today().isoformat()}, './')
    for a in tout:
        os.makedirs(f'{DOCS}/analyses/{a["slug"]}', exist_ok=True)
        a['page'] = 'circ'
        a['liens'] = liens
        ecrire(f'{DOCS}/analyses/{a["slug"]}/index.html', a['nom'] + ' · Atlas des analyses', a, '../')
        print(a['nom'], 'sections', len(a['secs']), 'secteurs', len(a['secteurs']),
              {c: sum(1 for s in a['secs'] if s['cat'] == c) for c in ('mob', 'conv', 'sed')},
              'écart', a['res']['ecart'], 'leviers', a['lev'])


if __name__ == '__main__':
    main()
