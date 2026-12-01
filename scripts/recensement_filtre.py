"""Extrait le Profil du recensement 2021 pour les aires de diffusion (AD) d'une zone du Québec.

Utilisé par la GitHub Action « recensement » (l'espace de travail de Claude ne joint pas statcan.gc.ca).
Entrée : BRUT/profil.zip (Profil du recensement, AD, CSV) et BRUT/ad_limites.zip (limites des AD).
Sortie : REC/ad_geo.json (AD de la zone, en latitude/longitude), REC/ad_profil.csv.gz (DGUID, id, compte, taux)
et REC/caracteristiques.csv (id, nom).
Usage : python3 scripts/recensement_filtre.py BRUT REC
"""
import sys, os, io, csv, gzip, json, zipfile, glob
import shapefile
from pyproj import Transformer

BRUT, REC = sys.argv[1], sys.argv[2]
# Zone : Chaudière-Appalaches et environs (Lévis, Côte-du-Sud, Lotbinière-Frontenac et voisines)
LAT, LON = (45.75, 47.75), (-72.2, -69.3)

# 1. Limites des AD
z = zipfile.ZipFile(f'{BRUT}/ad_limites.zip')
z.extractall(f'{BRUT}/ad')
shp = glob.glob(f'{BRUT}/ad/**/*.shp', recursive=True)[0]
r = shapefile.Reader(shp, encoding='latin-1')
champs = [f[0] for f in r.fields[1:]]
print('champs', champs)
k_ad = next(c for c in champs if c.upper() in ('DAUID', 'ADIDU'))
k_pr = next((c for c in champs if c.upper() in ('PRUID', 'PRIDU')), None)
tr = Transformer.from_crs('EPSG:3347', 'EPSG:4326', always_xy=True)
prj = glob.glob(f'{BRUT}/ad/**/*.prj', recursive=True)
if prj:
    from pyproj import CRS
    tr = Transformer.from_crs(CRS.from_wkt(open(prj[0]).read()), 'EPSG:4326', always_xy=True)
feats, garde = [], set()
for sr in r.iterShapeRecords():
    rec = dict(zip(champs, sr.record))
    if k_pr and str(rec[k_pr]) != '24':
        continue
    pts = sr.shape.points
    if not pts:
        continue
    bx = sr.shape.bbox
    cx, cy = tr.transform((bx[0] + bx[2]) / 2, (bx[1] + bx[3]) / 2)
    if not (LAT[0] <= cy <= LAT[1] and LON[0] <= cx <= LON[1]):
        continue
    parts = list(sr.shape.parts) + [len(pts)]
    rings = []
    for i in range(len(parts) - 1):
        ring = pts[parts[i]:parts[i + 1]]
        xs, ys = tr.transform([p[0] for p in ring], [p[1] for p in ring])
        rings.append([[round(x, 5), round(y, 5)] for x, y in zip(xs, ys)])
    ad = str(rec[k_ad])
    garde.add(ad)
    feats.append({'type': 'Feature', 'properties': {'ad': ad}, 'geometry': {'type': 'Polygon' if len(rings) == 1 else 'MultiPolygon',
                  'coordinates': rings if len(rings) == 1 else [[g] for g in rings]}})
json.dump({'type': 'FeatureCollection', 'features': feats}, open(f'{REC}/ad_geo.json', 'w'), separators=(',', ':'))
print('AD gardées', len(garde))

# 2. Profil du recensement
zp = zipfile.ZipFile(f'{BRUT}/profil.zip')
noms = zp.namelist()
print('fichiers du profil', noms)
cands = [n for n in noms if n.lower().endswith('.csv') and ('quebec' in n.lower() or 'québec' in n.lower()) and 'geo' not in n.lower()]
data = cands[0] if cands else max((n for n in noms if n.lower().endswith('.csv')), key=lambda n: zp.getinfo(n).file_size)
print('fichier lu', data)
brut = zp.open(data)
debut = brut.read(200000)
try:
    debut.decode('utf-8'); enc = 'utf-8-sig'
except UnicodeDecodeError:
    enc = 'latin-1'
brut.close()
f = io.TextIOWrapper(zp.open(data), encoding=enc, newline='')
rd = csv.reader(f)
h = next(rd)
hl = [x.lower() for x in h]
print('entêtes', h[:16])
i_dg = next(i for i, x in enumerate(hl) if 'dguid' in x)
i_id = next(i for i, x in enumerate(hl) if 'characteristic_id' in x or 'id_caract' in x or x.startswith('id'))
i_nm = next(i for i, x in enumerate(hl) if 'characteristic_name' in x or 'nom_caract' in x or 'caract' in x and 'nom' in x)
i_c1 = next(i for i, x in enumerate(hl) if x.startswith('c1_'))
i_c10 = next((i for i, x in enumerate(hl) if x.startswith('c10_')), None)
out = gzip.open(f'{REC}/ad_profil.csv.gz', 'wt', encoding='utf-8', newline='')
w = csv.writer(out)
w.writerow(['ad', 'id', 'n', 't'])
cat, n = {}, 0
for row in rd:
    dg = row[i_dg]
    if not dg.startswith('2021S0512'):
        continue
    ad = dg[9:]
    if ad not in garde:
        continue
    cid = row[i_id]
    if cid not in cat:
        cat[cid] = row[i_nm].strip()
    w.writerow([ad, cid, row[i_c1], row[i_c10] if i_c10 is not None else ''])
    n += 1
out.close()
with open(f'{REC}/caracteristiques.csv', 'w', encoding='utf-8', newline='') as fc:
    cw = csv.writer(fc)
    cw.writerow(['id', 'nom'])
    for cid, nm in cat.items():
        cw.writerow([cid, nm])
print('lignes', n, 'caractéristiques', len(cat))
