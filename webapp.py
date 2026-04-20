"""
Ghost Resto Hunter — Interface Web
====================================
Lance avec : python webapp.py
Ouvre automatiquement : http://localhost:5000
"""

import csv
import json
import threading
import time
import logging
import webbrowser
import requests
from pathlib import Path
from flask import Flask, render_template_string, jsonify, request as flask_request

# Import des modules du projet
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from config import LEADS_SIRENE_CSV, DATA_DIR, OUTPUT_DIR
from modules.module1_sourcing import fetch_restaurants, save_to_csv, _decode_tranche

app = Flask(__name__)

# ── État global du pipeline ──
pipeline_state = {
    "running": False,
    "progress": 0,
    "total_pages": 0,
    "leads_found": 0,
    "status": "idle",
    "message": "",
    "log": [],
}


# ═══════════════════════════════════════════════════════════════
#  DONNÉES DE RÉFÉRENCE
# ═══════════════════════════════════════════════════════════════

DEPARTEMENTS = {
    "01":"Ain","02":"Aisne","03":"Allier","04":"Alpes-de-Haute-Provence",
    "05":"Hautes-Alpes","06":"Alpes-Maritimes","07":"Ardèche","08":"Ardennes",
    "09":"Ariège","10":"Aube","11":"Aude","12":"Aveyron","13":"Bouches-du-Rhône",
    "14":"Calvados","15":"Cantal","16":"Charente","17":"Charente-Maritime",
    "18":"Cher","19":"Corrèze","21":"Côte-d'Or","22":"Côtes-d'Armor",
    "23":"Creuse","24":"Dordogne","25":"Doubs","26":"Drôme","27":"Eure",
    "28":"Eure-et-Loir","29":"Finistère","2A":"Corse-du-Sud","2B":"Haute-Corse",
    "30":"Gard","31":"Haute-Garonne","32":"Gers","33":"Gironde","34":"Hérault",
    "35":"Ille-et-Vilaine","36":"Indre","37":"Indre-et-Loire","38":"Isère",
    "39":"Jura","40":"Landes","41":"Loir-et-Cher","42":"Loire",
    "43":"Haute-Loire","44":"Loire-Atlantique","45":"Loiret","46":"Lot",
    "47":"Lot-et-Garonne","48":"Lozère","49":"Maine-et-Loire","50":"Manche",
    "51":"Marne","52":"Haute-Marne","53":"Mayenne","54":"Meurthe-et-Moselle",
    "55":"Meuse","56":"Morbihan","57":"Moselle","58":"Nièvre","59":"Nord",
    "60":"Oise","61":"Orne","62":"Pas-de-Calais","63":"Puy-de-Dôme",
    "64":"Pyrénées-Atlantiques","65":"Hautes-Pyrénées","66":"Pyrénées-Orientales",
    "67":"Bas-Rhin","68":"Haut-Rhin","69":"Rhône","70":"Haute-Saône",
    "71":"Saône-et-Loire","72":"Sarthe","73":"Savoie","74":"Haute-Savoie",
    "75":"Paris","76":"Seine-Maritime","77":"Seine-et-Marne","78":"Yvelines",
    "79":"Deux-Sèvres","80":"Somme","81":"Tarn","82":"Tarn-et-Garonne",
    "83":"Var","84":"Vaucluse","85":"Vendée","86":"Vienne",
    "87":"Haute-Vienne","88":"Vosges","89":"Yonne","90":"Territoire de Belfort",
    "91":"Essonne","92":"Hauts-de-Seine","93":"Seine-Saint-Denis",
    "94":"Val-de-Marne","95":"Val-d'Oise",
    "971":"Guadeloupe","972":"Martinique","973":"Guyane",
    "974":"La Réunion","976":"Mayotte",
}

NAF_CATEGORIES = {
    "Restauration": {
        "56.10A": "Restauration traditionnelle",
        "56.10B": "Cafétérias et libres-services",
        "56.10C": "Restauration rapide",
        "56.21Z": "Services de traiteurs",
        "56.30Z": "Débits de boissons",
    },
    "Hôtellerie": {
        "55.10Z": "Hôtels et hébergement similaire",
        "55.20Z": "Hébergement touristique",
        "55.30Z": "Terrains de camping",
    },
    "Commerce alimentaire": {
        "47.11A": "Supérettes",
        "47.11B": "Supermarchés",
        "47.11C": "Hypermarchés",
        "47.21Z": "Fruits et légumes",
        "47.22Z": "Boucheries, charcuteries",
        "47.23Z": "Poissonneries",
        "47.24Z": "Boulangeries, pâtisseries",
        "47.25Z": "Boissons",
    },
    "Beauté & Bien-être": {
        "96.02A": "Coiffure",
        "96.02B": "Soins de beauté",
        "96.04Z": "Entretien corporel",
        "86.90D": "Activités des infirmiers",
        "86.23Z": "Pratique dentaire",
    },
    "Services aux entreprises": {
        "69.10Z": "Activités juridiques",
        "69.20Z": "Comptabilité et audit",
        "70.22Z": "Conseil de gestion",
        "73.11Z": "Activités des agences de publicité",
        "62.01Z": "Programmation informatique",
        "62.02A": "Conseil en systèmes informatiques",
    },
    "Commerce de détail": {
        "47.71Z": "Habillement",
        "47.59B": "Meubles et décoration",
        "47.43Z": "Matériel audio/vidéo",
        "47.41Z": "Ordinateurs et logiciels",
        "47.61Z": "Librairies",
        "47.77Z": "Bijouterie, horlogerie",
    },
    "Santé": {
        "86.10Z": "Activités hospitalières",
        "86.21Z": "Médecine générale",
        "86.22C": "Médecine spécialisée",
        "86.90A": "Ambulances",
        "87.10A": "Hébergement médicalisé pour personnes âgées",
    },
    "BTP & Artisanat": {
        "41.20A": "Construction de maisons individuelles",
        "43.21A": "Travaux d'installation électrique",
        "43.22A": "Travaux de plomberie",
        "43.31Z": "Travaux de plâtrerie",
        "43.34Z": "Travaux de peinture",
    },
    "Auto & Transport": {
        "45.11Z": "Commerce de voitures",
        "45.20A": "Entretien et réparation auto",
        "49.32Z": "Transports de voyageurs par taxis",
        "49.41A": "Transports routiers de fret",
    },
}

TRANCHES_EFFECTIF = {
    "00": "Tous (pas de filtre)",
    "01": "1 à 2 salariés",
    "02": "3 à 5 salariés",
    "03": "6 à 9 salariés",
    "11": "10 à 19 salariés",
    "12": "20 à 49 salariés",
    "21": "50 à 99 salariés",
    "22": "100 à 199 salariés",
    "32": "250 à 499 salariés",
    "41": "500+ salariés",
}

ARRONDISSEMENTS_PARIS = {str(i).zfill(5): f"{i}ᵉ arrondissement" for i in range(75001, 75021)}
ARRONDISSEMENTS_LYON = {f"6900{i}": f"Lyon {i}ᵉ" for i in range(1, 10)}
ARRONDISSEMENTS_MARSEILLE = {f"130{str(i).zfill(2)}": f"Marseille {i}ᵉ" for i in range(1, 17)}


# ═══════════════════════════════════════════════════════════════
#  API ENDPOINTS
# ═══════════════════════════════════════════════════════════════

@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)


@app.route("/api/departements")
def api_departements():
    return jsonify(DEPARTEMENTS)


@app.route("/api/naf")
def api_naf():
    return jsonify(NAF_CATEGORIES)


@app.route("/api/arrondissements/<dept>")
def api_arrondissements(dept):
    if dept == "75":
        return jsonify(ARRONDISSEMENTS_PARIS)
    elif dept == "69":
        return jsonify(ARRONDISSEMENTS_LYON)
    elif dept == "13":
        return jsonify(ARRONDISSEMENTS_MARSEILLE)
    return jsonify({})


@app.route("/api/communes/<dept>")
def api_communes(dept):
    """Recherche les communes d'un département via l'API Geo."""
    try:
        resp = requests.get(
            f"https://geo.api.gouv.fr/departements/{dept}/communes",
            params={"fields": "nom,codesPostaux,population", "format": "json"},
            timeout=10
        )
        if resp.status_code == 200:
            communes = resp.json()
            result = {}
            for c in sorted(communes, key=lambda x: x.get("nom", "")):
                codes = c.get("codesPostaux", [])
                cp = codes[0] if codes else ""
                pop = c.get("population", 0)
                result[cp] = f"{c['nom']} ({pop:,} hab.)" if pop else c["nom"]
            return jsonify(result)
    except Exception:
        pass
    return jsonify({})


@app.route("/api/launch", methods=["POST"])
def api_launch():
    """Lance le scraping avec les paramètres choisis."""
    global pipeline_state

    if pipeline_state["running"]:
        return jsonify({"error": "Un scan est déjà en cours."}), 409

    data = flask_request.json
    naf = data.get("naf", "56.10A")
    departement = data.get("departement", "75")
    code_postal_filter = data.get("code_postal", "")
    tranche_min = data.get("tranche_min", "03")
    etat = data.get("etat", "A")

    # Reset state
    pipeline_state = {
        "running": True,
        "progress": 0,
        "total_pages": 0,
        "leads_found": 0,
        "status": "running",
        "message": f"Scan NAF {naf} — Département {departement}…",
        "log": [],
    }

    # Lancer en arrière-plan
    thread = threading.Thread(
        target=_run_scraping,
        args=(naf, departement, code_postal_filter, tranche_min, etat),
        daemon=True
    )
    thread.start()

    return jsonify({"status": "started"})


@app.route("/api/status")
def api_status():
    return jsonify(pipeline_state)


@app.route("/api/results")
def api_results():
    """Retourne les leads du CSV actuel."""
    if not LEADS_SIRENE_CSV.exists():
        return jsonify([])
    try:
        with open(LEADS_SIRENE_CSV, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            leads = []
            for row in reader:
                # Nettoyer les préfixes de texte Excel
                for key in ["siret", "siren"]:
                    if key in row:
                        row[key] = row[key].strip().strip('\t').strip('"').strip("=").strip('"')
                leads.append(row)
            return jsonify(leads)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def _run_scraping(naf, departement, code_postal_filter, tranche_min, etat):
    """Exécute le scraping dans un thread."""
    global pipeline_state

    from config import SIRENE_SEARCH_ENDPOINT, TRANCHES_VALIDES

    # Calculer les tranches valides selon le minimum choisi
    tranche_order = ["00","01","02","03","11","12","21","22","31","32","41","42","51","52","53"]
    try:
        min_idx = tranche_order.index(tranche_min)
    except ValueError:
        min_idx = 0
    valid_tranches = set(tranche_order[min_idx:]) - {"00"}

    leads = []
    page = 1
    total_pages_api = None
    consecutive_errors = 0

    while True:
        if total_pages_api and page > total_pages_api:
            break

        params = {
            "activite_principale": naf,
            "departement": departement,
            "etat_administratif": etat,
            "page": page,
            "per_page": 25,
        }

        pipeline_state["message"] = f"Page {page}{f'/{total_pages_api}' if total_pages_api else ''}…"

        try:
            resp = requests.get(SIRENE_SEARCH_ENDPOINT, params=params, timeout=30)

            if resp.status_code == 400:
                pipeline_state["log"].append(f"Fin des résultats (page {page}).")
                break

            if resp.status_code == 429:
                retry_after = resp.headers.get("Retry-After", "15")
                try:
                    wait = int(retry_after) + 1
                except (ValueError, TypeError):
                    wait = 15
                pipeline_state["log"].append(f"Rate limit — pause {wait}s…")
                pipeline_state["message"] = f"Rate limit — pause {wait}s…"
                time.sleep(wait)
                continue

            resp.raise_for_status()
            data = resp.json()

        except requests.RequestException as e:
            consecutive_errors += 1
            pipeline_state["log"].append(f"Erreur page {page}: {e}")
            if consecutive_errors >= 3:
                pipeline_state["log"].append("3 erreurs consécutives. Arrêt.")
                break
            time.sleep(5)
            page += 1
            continue

        consecutive_errors = 0
        results = data.get("results", [])
        if not results:
            break

        total = data.get("total_results", 0)
        total_pages_api = (total // 25) + 1
        pipeline_state["total_pages"] = total_pages_api

        for ent in results:
            try:
                nom = ent.get("nom_complet", "").strip().upper()
                siren = str(ent.get("siren", ""))
                siege = ent.get("siege", {}) or {}
                siret = str(siege.get("siret", ""))
                adresse = siege.get("adresse", "") or ""
                cp = str(siege.get("code_postal", "") or "")
                commune = siege.get("commune", "") or ""
                tranche = siege.get("tranche_effectif_salarie", "00") or "00"
                date_crea = siege.get("date_creation", "") or ""
                naf_code = siege.get("activite_principale", "") or ""

                dirigeants = ent.get("dirigeants", []) or []
                dirigeant = "Non renseigné"
                for d in dirigeants:
                    q = (d.get("qualite", "") or "").lower()
                    n = d.get("nom", "") or ""
                    p = d.get("prenom", "") or ""
                    if q and any(k in q for k in ["président", "gérant", "directeur"]):
                        dirigeant = f"{p} {n}".strip()
                        break
                if dirigeant == "Non renseigné" and dirigeants:
                    d = dirigeants[0]
                    dirigeant = f"{d.get('prenom', '')} {d.get('nom', '')}".strip() or "Non renseigné"

                # Filtres
                if tranche not in valid_tranches:
                    continue
                if code_postal_filter and not cp.startswith(code_postal_filter):
                    continue

                leads.append({
                    "nom_legal": nom,
                    "siren": siren,
                    "siret": siret,
                    "adresse": adresse,
                    "code_postal": cp,
                    "ville": commune,
                    "dirigeant": dirigeant,
                    "tranche_effectif": _decode_tranche(tranche),
                    "date_creation": date_crea,
                    "naf": naf_code,
                })
            except Exception:
                continue

        pipeline_state["leads_found"] = len(leads)
        pipeline_state["progress"] = page

        page += 1
        time.sleep(1.5)

    # Sauvegarder
    if leads:
        save_to_csv(leads)
        pipeline_state["message"] = f"Terminé ! {len(leads)} leads sauvegardés."
    else:
        pipeline_state["message"] = "Aucun lead trouvé avec ces critères."

    pipeline_state["status"] = "done"
    pipeline_state["running"] = False
    pipeline_state["leads_found"] = len(leads)


# ═══════════════════════════════════════════════════════════════
#  TEMPLATE HTML
# ═══════════════════════════════════════════════════════════════

HTML_TEMPLATE = r"""
<!DOCTYPE html>
<html lang="fr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Ghost Resto Hunter — Control Panel</title>
<link href="https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
:root {
  --bg: #0a0a0f;
  --bg2: #12121a;
  --bg3: #1a1a26;
  --bg4: #242433;
  --accent: #f97316;
  --accent2: #fb923c;
  --green: #22c55e;
  --red: #ef4444;
  --blue: #3b82f6;
  --text: #e4e4e7;
  --text2: #a1a1aa;
  --text3: #71717a;
  --border: #27272a;
  --radius: 10px;
}
* { margin: 0; padding: 0; box-sizing: border-box; }
body {
  font-family: 'DM Sans', sans-serif;
  background: var(--bg);
  color: var(--text);
  min-height: 100vh;
}
.header {
  background: linear-gradient(135deg, var(--bg2), var(--bg3));
  border-bottom: 1px solid var(--border);
  padding: 20px 32px;
  display: flex;
  align-items: center;
  gap: 16px;
}
.header h1 {
  font-size: 22px;
  font-weight: 700;
  background: linear-gradient(135deg, var(--accent), var(--accent2));
  -webkit-background-clip: text;
  -webkit-text-fill-color: transparent;
}
.header span { color: var(--text3); font-size: 13px; }
.layout {
  display: grid;
  grid-template-columns: 380px 1fr;
  min-height: calc(100vh - 73px);
}
.sidebar {
  background: var(--bg2);
  border-right: 1px solid var(--border);
  padding: 24px;
  overflow-y: auto;
  max-height: calc(100vh - 73px);
}
.main {
  padding: 24px 32px;
  overflow-y: auto;
  max-height: calc(100vh - 73px);
}
.section { margin-bottom: 24px; }
.section-title {
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 1.5px;
  color: var(--accent);
  margin-bottom: 12px;
}
label {
  display: block;
  font-size: 13px;
  color: var(--text2);
  margin-bottom: 6px;
  font-weight: 500;
}
select, input[type="text"], input[type="number"] {
  width: 100%;
  padding: 10px 14px;
  background: var(--bg3);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  color: var(--text);
  font-family: 'DM Sans', sans-serif;
  font-size: 14px;
  margin-bottom: 14px;
  transition: border-color 0.2s;
  appearance: auto;
}
select:focus, input:focus {
  outline: none;
  border-color: var(--accent);
}
.field-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 12px;
}
.btn {
  width: 100%;
  padding: 14px;
  border: none;
  border-radius: var(--radius);
  font-family: 'DM Sans', sans-serif;
  font-size: 15px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s;
}
.btn-primary {
  background: linear-gradient(135deg, var(--accent), #ea580c);
  color: white;
}
.btn-primary:hover { transform: translateY(-1px); box-shadow: 0 4px 20px rgba(249,115,22,0.3); }
.btn-primary:disabled { opacity: 0.5; cursor: not-allowed; transform: none; box-shadow: none; }
.btn-secondary {
  background: var(--bg3);
  color: var(--text);
  border: 1px solid var(--border);
  margin-top: 8px;
}

.status-bar {
  background: var(--bg3);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px;
  margin-bottom: 20px;
}
.status-bar .top { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.status-badge {
  padding: 4px 12px;
  border-radius: 20px;
  font-size: 12px;
  font-weight: 600;
}
.status-idle { background: var(--bg4); color: var(--text3); }
.status-running { background: rgba(249,115,22,0.15); color: var(--accent); }
.status-done { background: rgba(34,197,94,0.15); color: var(--green); }
.progress-bar {
  height: 6px;
  background: var(--bg);
  border-radius: 3px;
  overflow: hidden;
}
.progress-fill {
  height: 100%;
  background: linear-gradient(90deg, var(--accent), var(--accent2));
  border-radius: 3px;
  transition: width 0.3s;
  width: 0%;
}
.stats-grid {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 12px;
  margin-bottom: 20px;
}
.stat-card {
  background: var(--bg3);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px;
  text-align: center;
}
.stat-card .value {
  font-size: 28px;
  font-weight: 700;
  font-family: 'JetBrains Mono', monospace;
}
.stat-card .label { font-size: 12px; color: var(--text3); margin-top: 4px; }
.leads-value { color: var(--accent); }
.pages-value { color: var(--blue); }
.total-value { color: var(--green); }

.log-panel {
  background: var(--bg2);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px;
  max-height: 200px;
  overflow-y: auto;
  font-family: 'JetBrains Mono', monospace;
  font-size: 12px;
  color: var(--text3);
  line-height: 1.8;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
thead { position: sticky; top: 0; }
th {
  background: var(--bg3);
  padding: 10px 12px;
  text-align: left;
  font-weight: 600;
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 1px;
  color: var(--text3);
  border-bottom: 1px solid var(--border);
}
td {
  padding: 10px 12px;
  border-bottom: 1px solid var(--border);
  color: var(--text2);
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
tr:hover td { background: var(--bg3); color: var(--text); }
.table-wrap {
  background: var(--bg2);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  overflow: auto;
  max-height: 500px;
}

.naf-group { margin-bottom: 8px; }
.naf-group-title {
  font-size: 12px;
  font-weight: 600;
  color: var(--text3);
  padding: 6px 0;
}

.hidden { display: none; }
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.5} }
.pulsing { animation: pulse 1.5s ease-in-out infinite; }
</style>
</head>
<body>

<div class="header">
  <h1>Ghost Resto Hunter</h1>
  <span>Control Panel — Sourcing SIRENE</span>
</div>

<div class="layout">
  <!-- SIDEBAR : FILTRES -->
  <div class="sidebar">

    <div class="section">
      <div class="section-title">Catégorie de business</div>
      <label>Secteur d'activité</label>
      <select id="naf-category" onchange="updateNafCodes()">
        <option value="">— Choisir un secteur —</option>
      </select>
      <label>Code NAF précis</label>
      <select id="naf-code">
        <option value="">— Choisir d'abord un secteur —</option>
      </select>
    </div>

    <div class="section">
      <div class="section-title">Localisation</div>
      <label>Département</label>
      <select id="departement" onchange="onDeptChange()">
        <option value="">— Choisir —</option>
      </select>
      <label>Ville / Commune</label>
      <select id="commune">
        <option value="">Toutes les communes</option>
      </select>
      <div id="arrond-section" class="hidden">
        <label>Arrondissement</label>
        <select id="arrondissement">
          <option value="">Tous les arrondissements</option>
        </select>
      </div>
    </div>

    <div class="section">
      <div class="section-title">Filtres avancés</div>
      <div class="field-row">
        <div>
          <label>Effectif minimum</label>
          <select id="tranche-min">
            <option value="00">Tous</option>
            <option value="01">1+ salarié</option>
            <option value="02">3+ salariés</option>
            <option value="03" selected>6+ salariés</option>
            <option value="11">10+ salariés</option>
            <option value="12">20+ salariés</option>
            <option value="21">50+ salariés</option>
            <option value="22">100+ salariés</option>
          </select>
        </div>
        <div>
          <label>État</label>
          <select id="etat">
            <option value="A" selected>Actif</option>
            <option value="C">Fermé</option>
            <option value="">Tous</option>
          </select>
        </div>
      </div>
    </div>

    <button class="btn btn-primary" id="btn-launch" onclick="launchScan()">
      Lancer le scan
    </button>
    <button class="btn btn-secondary" onclick="loadResults()">
      Voir les résultats existants
    </button>

  </div>

  <!-- MAIN : RÉSULTATS -->
  <div class="main">

    <div class="status-bar">
      <div class="top">
        <span id="status-message" style="font-size:14px;color:var(--text2)">En attente de lancement…</span>
        <span class="status-badge status-idle" id="status-badge">En attente</span>
      </div>
      <div class="progress-bar"><div class="progress-fill" id="progress-fill"></div></div>
    </div>

    <div class="stats-grid">
      <div class="stat-card">
        <div class="value leads-value" id="stat-leads">0</div>
        <div class="label">Leads trouvés</div>
      </div>
      <div class="stat-card">
        <div class="value pages-value" id="stat-pages">0</div>
        <div class="label">Pages scannées</div>
      </div>
      <div class="stat-card">
        <div class="value total-value" id="stat-total">0</div>
        <div class="label">Pages totales</div>
      </div>
    </div>

    <div class="log-panel" id="log-panel">
      <div style="color:var(--text3)">Les logs apparaîtront ici pendant le scan…</div>
    </div>

    <div style="margin-top:20px">
      <div class="section-title">Résultats</div>
      <div class="table-wrap" id="results-table">
        <table>
          <thead>
            <tr>
              <th>Nom</th>
              <th>SIRET</th>
              <th>Adresse</th>
              <th>Ville</th>
              <th>Dirigeant</th>
              <th>Effectif</th>
            </tr>
          </thead>
          <tbody id="results-body">
            <tr><td colspan="6" style="text-align:center;padding:40px;color:var(--text3)">
              Lancez un scan pour voir les résultats
            </td></tr>
          </tbody>
        </table>
      </div>
    </div>

  </div>
</div>

<script>
const nafData = {{ naf_data | safe }};
const deptData = {{ dept_data | safe }};

// ── Init ──
document.addEventListener('DOMContentLoaded', () => {
  // Départements
  const deptSel = document.getElementById('departement');
  Object.entries(deptData)
    .sort((a,b) => a[0].localeCompare(b[0]))
    .forEach(([code, name]) => {
      const opt = document.createElement('option');
      opt.value = code;
      opt.textContent = `${code} — ${name}`;
      deptSel.appendChild(opt);
    });

  // NAF catégories
  const catSel = document.getElementById('naf-category');
  Object.keys(nafData).forEach(cat => {
    const opt = document.createElement('option');
    opt.value = cat;
    opt.textContent = cat;
    catSel.appendChild(opt);
  });
});

function updateNafCodes() {
  const cat = document.getElementById('naf-category').value;
  const nafSel = document.getElementById('naf-code');
  nafSel.innerHTML = '<option value="">— Choisir —</option>';
  if (cat && nafData[cat]) {
    Object.entries(nafData[cat]).forEach(([code, name]) => {
      const opt = document.createElement('option');
      opt.value = code;
      opt.textContent = `${code} — ${name}`;
      nafSel.appendChild(opt);
    });
  }
}

async function onDeptChange() {
  const dept = document.getElementById('departement').value;
  if (!dept) return;

  // Communes
  const communeSel = document.getElementById('commune');
  communeSel.innerHTML = '<option value="">Toutes les communes</option>';
  try {
    const resp = await fetch(`/api/communes/${dept}`);
    const communes = await resp.json();
    Object.entries(communes).forEach(([cp, name]) => {
      const opt = document.createElement('option');
      opt.value = cp;
      opt.textContent = `${cp} — ${name}`;
      communeSel.appendChild(opt);
    });
  } catch(e) {}

  // Arrondissements
  const arrSec = document.getElementById('arrond-section');
  const arrSel = document.getElementById('arrondissement');
  arrSel.innerHTML = '<option value="">Tous les arrondissements</option>';

  if (['75','69','13'].includes(dept)) {
    arrSec.classList.remove('hidden');
    try {
      const resp = await fetch(`/api/arrondissements/${dept}`);
      const arrs = await resp.json();
      Object.entries(arrs).forEach(([cp, name]) => {
        const opt = document.createElement('option');
        opt.value = cp;
        opt.textContent = `${cp} — ${name}`;
        arrSel.appendChild(opt);
      });
    } catch(e) {}
  } else {
    arrSec.classList.add('hidden');
  }
}

async function launchScan() {
  const naf = document.getElementById('naf-code').value;
  const dept = document.getElementById('departement').value;
  const arrond = document.getElementById('arrondissement').value;
  const commune = document.getElementById('commune').value;
  const tranche = document.getElementById('tranche-min').value;
  const etat = document.getElementById('etat').value;

  if (!naf) { alert('Choisis un code NAF.'); return; }
  if (!dept) { alert('Choisis un département.'); return; }

  // Le filtre code postal : arrondissement > commune > département
  let cpFilter = '';
  if (arrond) cpFilter = arrond;
  else if (commune) cpFilter = commune;
  else cpFilter = dept;

  const btn = document.getElementById('btn-launch');
  btn.disabled = true;
  btn.textContent = 'Scan en cours…';

  try {
    await fetch('/api/launch', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        naf, departement: dept, code_postal: cpFilter,
        tranche_min: tranche, etat
      })
    });
    pollStatus();
  } catch(e) {
    alert('Erreur: ' + e.message);
    btn.disabled = false;
    btn.textContent = 'Lancer le scan';
  }
}

let pollInterval;
function pollStatus() {
  if (pollInterval) clearInterval(pollInterval);
  pollInterval = setInterval(async () => {
    try {
      const resp = await fetch('/api/status');
      const s = await resp.json();
      updateUI(s);
      if (s.status === 'done') {
        clearInterval(pollInterval);
        document.getElementById('btn-launch').disabled = false;
        document.getElementById('btn-launch').textContent = 'Lancer le scan';
        loadResults();
      }
    } catch(e) {}
  }, 1000);
}

function updateUI(s) {
  document.getElementById('status-message').textContent = s.message;
  document.getElementById('stat-leads').textContent = s.leads_found;
  document.getElementById('stat-pages').textContent = s.progress;
  document.getElementById('stat-total').textContent = s.total_pages || '?';

  const badge = document.getElementById('status-badge');
  badge.className = 'status-badge';
  if (s.status === 'running') {
    badge.classList.add('status-running', 'pulsing');
    badge.textContent = 'En cours';
  } else if (s.status === 'done') {
    badge.classList.add('status-done');
    badge.textContent = 'Terminé';
  } else {
    badge.classList.add('status-idle');
    badge.textContent = 'En attente';
  }

  const pct = s.total_pages > 0 ? (s.progress / s.total_pages * 100) : 0;
  document.getElementById('progress-fill').style.width = pct + '%';

  if (s.log && s.log.length > 0) {
    document.getElementById('log-panel').innerHTML = s.log.map(l => `<div>${l}</div>`).join('');
    document.getElementById('log-panel').scrollTop = 99999;
  }
}

async function loadResults() {
  try {
    const resp = await fetch('/api/results');
    const leads = await resp.json();
    if (Array.isArray(leads) && leads.length > 0) {
      const tbody = document.getElementById('results-body');
      tbody.innerHTML = leads.map(l => `
        <tr>
          <td title="${l.nom_legal || ''}">${l.nom_legal || ''}</td>
          <td style="font-family:'JetBrains Mono',monospace;font-size:12px">${l.siret || ''}</td>
          <td title="${l.adresse || ''}">${l.adresse || ''}</td>
          <td>${l.ville || ''}</td>
          <td>${l.dirigeant || ''}</td>
          <td>${l.tranche_effectif || ''}</td>
        </tr>
      `).join('');
      document.getElementById('stat-leads').textContent = leads.length;
    }
  } catch(e) {}
}
</script>

</body>
</html>
"""

# Injecter les données dans le template
HTML_TEMPLATE = HTML_TEMPLATE.replace("{{ naf_data | safe }}", json.dumps(NAF_CATEGORIES, ensure_ascii=False))
HTML_TEMPLATE = HTML_TEMPLATE.replace("{{ dept_data | safe }}", json.dumps(DEPARTEMENTS, ensure_ascii=False))


# ═══════════════════════════════════════════════════════════════
#  POINT D'ENTRÉE
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    DATA_DIR.mkdir(exist_ok=True)
    OUTPUT_DIR.mkdir(exist_ok=True)
    print("\n" + "="*50)
    print("  Ghost Resto Hunter — Interface Web")
    print("  http://localhost:5000")
    print("="*50 + "\n")
    webbrowser.open("http://localhost:5000")
    app.run(debug=False, port=5000)
