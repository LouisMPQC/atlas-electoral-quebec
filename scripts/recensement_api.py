"""Recensement 2021 par aire de diffusion (AD), par les services Web de Statistique Canada.

Utilisé par la GitHub Action « recensement » (l'espace de travail de Claude ne joint pas statcan.gc.ca,
et www12.statcan.gc.ca refuse les serveurs de GitHub ; l'API SDMX et le service géographique répondent).
Sorties dans REC/ :
  caracteristiques.csv  : id, parent, nom anglais, nom français (toutes les caractéristiques du profil)
  ad_geo.json           : limites des AD de la zone (latitude/longitude)
  ad_profil.csv.gz      : ad, id, compte, taux pour les caractéristiques de donnees/recensement_ids.txt
Usage : python3 scripts/recensement_api.py REC
"""
import sys, os, re, csv, json, gzip, time, urllib.request, urllib.parse

REC = sys.argv[1]
os.makedirs(REC, exist_ok=True)
API = 'https://api.statcan.gc.ca/census-recensement/profile/sdmx/rest'
GEO = 'https://geo.statcan.gc.ca/geo_wa/rest/services/2021/Cartographic_boundary_files/MapServer'
ZONE = (-72.2, 45.75, -69.3, 47.75)  # ouest, sud, est, nord


def get(url, tries=4):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 atlas-electoral-quebec'})
            return urllib.request.urlopen(req, timeout=120).read()
        except Exception as e:
            print('  nouvel essai', i + 1, e)
            time.sleep(3 * (i + 1))
    raise SystemExit('échec ' + url)


# 1. Caractéristiques
st = get(f'{API}/dataflow/STC_CP/DF_DA/latest?references=all').decode('utf-8')
m = re.search(r'<structure:Codelist id="CL_CHARACTERISTIC".*?</structure:Codelist>', st, re.S).group(0)
with open(f'{REC}/caracteristiques.csv', 'w', encoding='utf-8', newline='') as f:
    w = csv.writer(f)
    w.writerow(['id', 'parent', 'en', 'fr'])
    for c in re.findall(r'<structure:Code id="[^"]+".*?</structure:Code>', m, re.S):
        cid = re.search(r'id="([^"]+)"', c).group(1)
        en = re.search(r'<common:Name xml:lang="en">([^<]*)', c)
        fr = re.search(r'<common:Name xml:lang="fr">([^<]*)', c)
        par = re.search(r'<structure:Parent>\s*<Ref id="([^"]+)"', c)
        w.writerow([cid, par.group(1) if par else '', en.group(1) if en else '', fr.group(1) if fr else ''])
print('caractéristiques écrites')

# 2. Limites des AD
lay = json.loads(get(f'{GEO}/layers?f=json'))['layers']
for l in lay:
    print('couche', l['id'], l['name'])
da = next(l for l in lay if l['name'].upper().startswith('DA'))
feats, off = [], 0
env = json.dumps({'xmin': ZONE[0], 'ymin': ZONE[1], 'xmax': ZONE[2], 'ymax': ZONE[3], 'spatialReference': {'wkid': 4326}})
while True:
    q = urllib.parse.urlencode({'where': "PRUID='24'", 'geometry': env, 'geometryType': 'esriGeometryEnvelope', 'inSR': 4326,
                                'spatialRel': 'esriSpatialRelIntersects', 'outFields': 'DAUID', 'outSR': 4326, 'f': 'geojson',
                                'resultOffset': off, 'resultRecordCount': 1000, 'geometryPrecision': 5})
    j = json.loads(get(f'{GEO}/{da["id"]}/query?{q}'))
    fs = j.get('features', [])
    feats += [{'type': 'Feature', 'properties': {'ad': x['properties']['DAUID']}, 'geometry': x['geometry']} for x in fs]
    print('AD', len(feats))
    if len(fs) < 1000:
        break
    off += len(fs)
json.dump({'type': 'FeatureCollection', 'features': feats}, open(f'{REC}/ad_geo.json', 'w'), separators=(',', ':'))

# 3. Profil (seulement les caractéristiques choisies)
f_ids = 'donnees/recensement_ids.txt'
if not os.path.exists(f_ids):
    print('pas de liste de caractéristiques : profil non téléchargé'); raise SystemExit(0)
ids = [x.split('#')[0].strip() for x in open(f_ids) if x.split('#')[0].strip()]
ads = sorted({x['properties']['ad'] for x in feats})
out = gzip.open(f'{REC}/ad_profil.csv.gz', 'wt', encoding='utf-8', newline='')
w = csv.writer(out)
w.writerow(['ad', 'id', 'n', 't'])
n = 0
for i in range(0, len(ads), 40):
    lot = '+'.join('2021S0512' + a for a in ads[i:i + 40])
    url = f'{API}/data/STC_CP,DF_DA/A5.{lot}.1.{"+".join(ids)}.1+4?format=csv'
    rows = list(csv.DictReader(get(url).decode('utf-8-sig').splitlines()))
    vals = {}
    for r in rows:
        k = (r['REF_AREA'][9:], r['CHARACTERISTIC'])
        vals.setdefault(k, ['', ''])[0 if r['STATISTIC'] == '1' else 1] = r['OBS_VALUE']
    for (a, c), (cnt, rate) in vals.items():
        w.writerow([a, c, cnt, rate]); n += 1
    print('lot', i // 40 + 1, 'lignes', n)
out.close()
