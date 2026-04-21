"""
Ghost Resto Hunter — Interface Web (Module 1)
==============================================
Recherche d'entreprises avec tous les filtres de l'API Recherche Entreprises.

Lance avec : python webapp.py
Ouvre : http://localhost:5000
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

import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from config import LEADS_SIRENE_CSV, LEADS_ENRICHED_CSV, LEADS_CIBLES_CSV, DATA_DIR, OUTPUT_DIR
from modules.module1_sourcing import (
    search_entreprises, count_results, save_to_csv, _decode_tranche,
    SECTIONS_NAF, CATEGORIES_ENTREPRISE, NATURES_JURIDIQUES,
    LABELS_COMPLEMENTS, TRANCHES_EFFECTIF, ETATS_ADMINISTRATIFS,
    tranches_ge,
)
from modules.module2_diagnostic import (
    diagnose_leads, detect_leads, enrich_leads,
    load_sirene_leads, load_cibles,
    save_enriched as m2_save_enriched,
    save_cibles as m2_save_cibles,
    NAF_METIERS_BOUCHE, _playwright_available,
)

logger = logging.getLogger("webapp")
app = Flask(__name__)


# ═══════════════════════════════════════════════════════════════
#  ÉTAT GLOBAL DU SCAN
# ═══════════════════════════════════════════════════════════════

pipeline_lock = threading.Lock()
pipeline_state = {
    "running": False,
    "progress": 0,
    "total_pages": 0,
    "total_results": 0,
    "leads_found": 0,
    "status": "idle",      # idle / running / done / cancelled / error
    "message": "",
    "log": [],
    "stop_event": threading.Event(),
}


def _public_state() -> dict:
    """État JSON-serialisable (exclut stop_event)."""
    return {k: v for k, v in pipeline_state.items() if k != "stop_event"}


# ── État du module 2 (diagnostic web) ──
pipeline_lock_m2 = threading.Lock()
pipeline_state_m2 = {
    "running": False,
    "step": "idle",            # idle / detection / enrichment / done / cancelled / error
    "current": 0,
    "total": 0,
    "with_website": 0,
    "without_website": 0,
    "cache_hits": 0,
    "current_lead": "",
    "message": "",
    "status": "idle",
    "log": [],
    "stop_event": threading.Event(),
}


def _public_state_m2() -> dict:
    return {k: v for k, v in pipeline_state_m2.items() if k != "stop_event"}


# ═══════════════════════════════════════════════════════════════
#  RÉFÉRENTIELS UI (géographie + raccourcis NAF)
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

REGIONS = {
    "11": "Île-de-France",
    "24": "Centre-Val de Loire",
    "27": "Bourgogne-Franche-Comté",
    "28": "Normandie",
    "32": "Hauts-de-France",
    "44": "Grand Est",
    "52": "Pays de la Loire",
    "53": "Bretagne",
    "75": "Nouvelle-Aquitaine",
    "76": "Occitanie",
    "84": "Auvergne-Rhône-Alpes",
    "93": "Provence-Alpes-Côte d'Azur",
    "94": "Corse",
    "01": "Guadeloupe",
    "02": "Martinique",
    "03": "Guyane",
    "04": "La Réunion",
    "06": "Mayotte",
}

# Raccourcis : catégories de business → codes NAF courants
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
        "87.10A": "Hébergement médicalisé",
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
        "49.32Z": "Transports par taxis",
        "49.41A": "Transports routiers de fret",
    },
}

ARRONDISSEMENTS_PARIS = {str(i).zfill(5): f"{i - 75000}ᵉ arrondissement" for i in range(75001, 75021)}
ARRONDISSEMENTS_LYON = {f"6900{i}": f"Lyon {i}ᵉ" for i in range(1, 10)}
ARRONDISSEMENTS_MARSEILLE = {f"130{str(i).zfill(2)}": f"Marseille {i}ᵉ" for i in range(1, 17)}


# ═══════════════════════════════════════════════════════════════
#  ROUTES
# ═══════════════════════════════════════════════════════════════

@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)


@app.route("/api/referentiels")
def api_referentiels():
    """Renvoie tous les référentiels nécessaires à l'UI."""
    return jsonify({
        "departements": DEPARTEMENTS,
        "regions": REGIONS,
        "naf_categories": NAF_CATEGORIES,
        "sections_naf": SECTIONS_NAF,
        "categories_entreprise": CATEGORIES_ENTREPRISE,
        "natures_juridiques": NATURES_JURIDIQUES,
        "labels_complements": LABELS_COMPLEMENTS,
        "tranches_effectif": TRANCHES_EFFECTIF,
        "etats_administratifs": ETATS_ADMINISTRATIFS,
    })


@app.route("/api/arrondissements/<dept>")
def api_arrondissements(dept):
    if dept == "75":
        return jsonify(ARRONDISSEMENTS_PARIS)
    if dept == "69":
        return jsonify(ARRONDISSEMENTS_LYON)
    if dept == "13":
        return jsonify(ARRONDISSEMENTS_MARSEILLE)
    return jsonify({})


@app.route("/api/communes/<dept>")
def api_communes(dept):
    """Communes d'un département via l'API Geo."""
    try:
        resp = requests.get(
            f"https://geo.api.gouv.fr/departements/{dept}/communes",
            params={"fields": "nom,codesPostaux,population,code", "format": "json"},
            timeout=10
        )
        if resp.status_code == 200:
            communes = resp.json()
            result = {}
            for c in sorted(communes, key=lambda x: x.get("nom", "")):
                code_insee = c.get("code", "")
                codes = c.get("codesPostaux", [])
                cp = codes[0] if codes else ""
                pop = c.get("population", 0)
                label = f"{c['nom']} ({pop:,} hab.)".replace(",", " ") if pop else c["nom"]
                # Clé = code INSEE commune (prioritaire), valeur = [label, code_postal]
                if code_insee:
                    result[code_insee] = {"label": label, "cp": cp}
            return jsonify(result)
    except Exception as e:
        logger.warning(f"[communes] {e}")
    return jsonify({})


@app.route("/api/count", methods=["POST"])
def api_count():
    """Comptage rapide sans scan complet."""
    data = flask_request.json or {}
    filters = data.get("filters", {})
    total = count_results(filters)
    if total < 0:
        return jsonify({"error": "Impossible de compter les résultats (API indisponible ou filtre invalide)."}), 502
    return jsonify({"total": total})


@app.route("/api/launch", methods=["POST"])
def api_launch():
    """Lance un scan avec les filtres fournis."""
    global pipeline_state

    with pipeline_lock:
        if pipeline_state["running"]:
            return jsonify({"error": "Un scan est déjà en cours."}), 409

        data = flask_request.json or {}
        filters = data.get("filters", {})
        max_pages = data.get("max_pages")
        try:
            max_pages = int(max_pages) if max_pages else None
        except (TypeError, ValueError):
            max_pages = None

        stop_event = threading.Event()
        pipeline_state = {
            "running": True,
            "progress": 0,
            "total_pages": 0,
            "total_results": 0,
            "leads_found": 0,
            "status": "running",
            "message": "Initialisation du scan…",
            "log": [f"Filtres : {json.dumps(filters, ensure_ascii=False)}"],
            "stop_event": stop_event,
        }

    thread = threading.Thread(
        target=_run_scan,
        args=(filters, max_pages, stop_event),
        daemon=True,
    )
    thread.start()
    return jsonify({"status": "started"})


@app.route("/api/cancel", methods=["POST"])
def api_cancel():
    """Annule le scan en cours."""
    with pipeline_lock:
        if not pipeline_state["running"]:
            return jsonify({"status": "not_running"}), 200
        pipeline_state["stop_event"].set()
        pipeline_state["message"] = "Arrêt en cours…"
        pipeline_state["log"].append("→ Annulation demandée par l'utilisateur.")
    return jsonify({"status": "cancelling"})


@app.route("/api/status")
def api_status():
    return jsonify(_public_state())


@app.route("/api/results")
def api_results():
    """Retourne les leads du CSV courant."""
    if not LEADS_SIRENE_CSV.exists():
        return jsonify([])
    try:
        with open(LEADS_SIRENE_CSV, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            leads = []
            for row in reader:
                for key in ("siret", "siren"):
                    if key in row:
                        row[key] = row[key].strip().strip("\t").strip('"').strip("=")
                leads.append(row)
            return jsonify(leads)
    except Exception as e:
        return jsonify({"error": str(e)}), 500


# ═══════════════════════════════════════════════════════════════
#  MODULE 2 — ENDPOINTS
# ═══════════════════════════════════════════════════════════════

@app.route("/api/m2/naf")
def api_m2_naf():
    """Référentiel NAF métiers de bouche."""
    return jsonify(NAF_METIERS_BOUCHE)


@app.route("/api/m2/preview")
def api_m2_preview():
    """Compte les leads SIRENE disponibles + les cibles déjà détectées."""
    leads = load_sirene_leads()
    cibles = load_cibles()
    enriched_count = sum(
        1 for c in cibles
        if c.get("note_google") not in (None, "", "None")
    )
    return jsonify({
        "total": len(leads),
        "cibles_existing": len(cibles),
        "cibles_enriched": enriched_count,
        "playwright_available": _playwright_available(),
    })


@app.route("/api/m2/enrich-only", methods=["POST"])
def api_m2_enrich_only():
    """Lance uniquement l'enrichissement Playwright sur les cibles existantes."""
    global pipeline_state_m2
    with pipeline_lock_m2:
        if pipeline_state_m2["running"]:
            return jsonify({"error": "Un diagnostic est déjà en cours."}), 409

        cibles = load_cibles()
        if not cibles:
            return jsonify({"error": "Aucune cible à enrichir. Lance d'abord une détection."}), 400

        if not _playwright_available():
            return jsonify({
                "error": "Playwright non installé. "
                         "Fais : pip install playwright && playwright install chromium"
            }), 500

        stop_event = threading.Event()
        pipeline_state_m2 = {
            "running": True,
            "step": "enrichment",
            "current": 0,
            "total": len(cibles),
            "with_website": 0,
            "without_website": len(cibles),
            "cache_hits": 0,
            "current_lead": "",
            "message": f"Enrichissement de {len(cibles)} cibles…",
            "status": "running",
            "log": [f"Enrichissement seul de {len(cibles)} cibles existantes."],
            "stop_event": stop_event,
        }

    thread = threading.Thread(
        target=_run_m2_enrich_only,
        args=(cibles, stop_event),
        daemon=True,
    )
    thread.start()
    return jsonify({"status": "started"})


@app.route("/api/m2/launch", methods=["POST"])
def api_m2_launch():
    global pipeline_state_m2
    with pipeline_lock_m2:
        if pipeline_state_m2["running"]:
            return jsonify({"error": "Un diagnostic est déjà en cours."}), 409

        data = flask_request.json or {}
        use_places = bool(data.get("use_places_api", False))
        places_key = str(data.get("places_api_key", "")).strip()
        enrich = bool(data.get("enrich_cibles", True))

        leads = load_sirene_leads()
        if not leads:
            return jsonify({"error": "Aucun lead SIRENE à diagnostiquer. Lance d'abord un scan Module 1."}), 400

        stop_event = threading.Event()
        pipeline_state_m2 = {
            "running": True,
            "step": "detection",
            "current": 0,
            "total": len(leads),
            "with_website": 0,
            "without_website": 0,
            "cache_hits": 0,
            "current_lead": "",
            "message": f"Diagnostic de {len(leads)} leads…",
            "status": "running",
            "log": [],
            "stop_event": stop_event,
        }

    thread = threading.Thread(
        target=_run_m2_scan,
        args=(leads, use_places, places_key, enrich, stop_event),
        daemon=True,
    )
    thread.start()
    return jsonify({"status": "started"})


@app.route("/api/m2/cancel", methods=["POST"])
def api_m2_cancel():
    with pipeline_lock_m2:
        if not pipeline_state_m2["running"]:
            return jsonify({"status": "not_running"}), 200
        pipeline_state_m2["stop_event"].set()
        pipeline_state_m2["message"] = "Arrêt en cours…"
        pipeline_state_m2["log"].append("→ Annulation demandée.")
    return jsonify({"status": "cancelling"})


@app.route("/api/m2/status")
def api_m2_status():
    return jsonify(_public_state_m2())


@app.route("/api/m2/results")
def api_m2_results():
    """Retourne le CSV enrichi (tous les leads avec has_website)."""
    if not LEADS_ENRICHED_CSV.exists():
        return jsonify([])
    try:
        with open(LEADS_ENRICHED_CSV, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            return jsonify(list(reader))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/m2/cibles")
def api_m2_cibles():
    """Retourne uniquement les cibles (has_website=False)."""
    if not LEADS_CIBLES_CSV.exists():
        return jsonify([])
    try:
        with open(LEADS_CIBLES_CSV, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            return jsonify(list(reader))
    except Exception as e:
        return jsonify({"error": str(e)}), 500


def _run_m2_enrich_only(cibles, stop_event):
    """Worker : enrichissement Playwright sur cibles existantes."""
    global pipeline_state_m2

    def on_progress(**kw):
        pipeline_state_m2["step"] = "enrichment"
        pipeline_state_m2["current"] = kw.get("current", 0)
        pipeline_state_m2["current_lead"] = kw.get("lead_name", "")
        pipeline_state_m2["message"] = (
            f"Enrichissement {kw.get('current',0)}/{kw.get('total','?')} — "
            f"{kw.get('lead_name','')[:40]}"
        )

    try:
        enriched = enrich_leads(cibles, on_progress=on_progress,
                                should_stop=stop_event.is_set)
        m2_save_cibles(enriched)

        # Met aussi à jour leads_enriched.csv si présent
        all_enriched = []
        if LEADS_ENRICHED_CSV.exists():
            with open(LEADS_ENRICHED_CSV, "r", encoding="utf-8-sig") as f:
                all_enriched = list(csv.DictReader(f))
            # Re-apply enrichment fields by SIRET
            by_siret = {c.get("siret", ""): c for c in enriched}
            for row in all_enriched:
                sir = row.get("siret", "")
                if sir in by_siret:
                    for k in ("note_google", "nb_avis", "telephone", "horaires", "photos"):
                        if k in by_siret[sir]:
                            row[k] = by_siret[sir][k]
            m2_save_enriched(all_enriched)

        cancelled = stop_event.is_set()
        with pipeline_lock_m2:
            if cancelled:
                pipeline_state_m2["status"] = "cancelled"
                pipeline_state_m2["message"] = f"Annulé. {len(enriched)} cibles partiellement enrichies."
            else:
                pipeline_state_m2["status"] = "done"
                pipeline_state_m2["message"] = f"Terminé. {len(enriched)} cibles enrichies."
            pipeline_state_m2["running"] = False
            pipeline_state_m2["step"] = "done"
    except RuntimeError as e:
        with pipeline_lock_m2:
            pipeline_state_m2["status"] = "error"
            pipeline_state_m2["message"] = str(e)
            pipeline_state_m2["running"] = False
    except Exception as e:
        logger.exception("[m2 enrich] erreur")
        with pipeline_lock_m2:
            pipeline_state_m2["status"] = "error"
            pipeline_state_m2["message"] = f"Erreur : {e}"
            pipeline_state_m2["running"] = False


def _run_m2_scan(leads, use_places, places_key, enrich, stop_event):
    """Worker module 2."""
    global pipeline_state_m2

    def on_progress(**kw):
        step = kw.get("step", "detection")
        pipeline_state_m2["step"] = step
        pipeline_state_m2["current"] = kw.get("current", 0)
        if "total" in kw:
            pipeline_state_m2["total"] = kw["total"]
        pipeline_state_m2["current_lead"] = kw.get("lead_name", "")
        if "with_website" in kw:
            pipeline_state_m2["with_website"] = kw["with_website"]
        if "without_website" in kw:
            pipeline_state_m2["without_website"] = kw["without_website"]

        label = "Détection" if step == "detection" else "Enrichissement"
        pipeline_state_m2["message"] = (
            f"{label} {kw.get('current',0)}/{kw.get('total','?')} — "
            f"{kw.get('lead_name','')[:40]}"
        )
        if len(pipeline_state_m2["log"]) > 200:
            pipeline_state_m2["log"] = pipeline_state_m2["log"][-200:]

    try:
        pipeline_state_m2["log"].append(
            f"Démarrage : {len(leads)} leads, places_api={use_places}, enrich={enrich}"
        )
        result = diagnose_leads(
            leads,
            use_places_api=use_places,
            places_api_key=places_key,
            enrich_cibles=enrich,
            on_progress=on_progress,
            should_stop=stop_event.is_set,
            use_cache=True,
        )

        m2_save_enriched(result["enriched"])
        m2_save_cibles(result["cibles"])

        cancelled = stop_event.is_set()
        s = result["stats"]
        with pipeline_lock_m2:
            pipeline_state_m2["with_website"] = s["with_website"]
            pipeline_state_m2["without_website"] = s["without_website"]
            pipeline_state_m2["cache_hits"] = s["cache_hits"]
            if cancelled:
                pipeline_state_m2["status"] = "cancelled"
                pipeline_state_m2["message"] = (
                    f"Annulé. {s['processed']} leads traités, "
                    f"{s['without_website']} cibles."
                )
            else:
                pipeline_state_m2["status"] = "done"
                pipeline_state_m2["message"] = (
                    f"Terminé. {s['processed']} leads, "
                    f"{s['with_website']} avec site, "
                    f"{s['without_website']} cibles retenues."
                )
            pipeline_state_m2["running"] = False
            pipeline_state_m2["step"] = "done"

    except Exception as e:
        logger.exception("[m2] erreur")
        with pipeline_lock_m2:
            pipeline_state_m2["status"] = "error"
            pipeline_state_m2["message"] = f"Erreur : {e}"
            pipeline_state_m2["running"] = False


# ═══════════════════════════════════════════════════════════════
#  WORKER M1
# ═══════════════════════════════════════════════════════════════

def _run_scan(filters: dict, max_pages, stop_event: threading.Event):
    """Exécute la recherche dans un thread (appelle module1)."""
    global pipeline_state

    def on_page(page, total_pages, leads, page_leads, total_results):
        pipeline_state["progress"] = page
        pipeline_state["total_pages"] = total_pages or 0
        pipeline_state["total_results"] = total_results
        pipeline_state["leads_found"] = len(leads)
        pipeline_state["message"] = f"Page {page}/{total_pages or '?'} — {len(leads)} leads"
        pipeline_state["log"].append(
            f"[page {page}] +{len(page_leads)} leads (total API: {total_results})"
        )
        # Limiter la croissance du log
        if len(pipeline_state["log"]) > 300:
            pipeline_state["log"] = pipeline_state["log"][-300:]

    try:
        leads = search_entreprises(
            filters,
            page_size=25,
            max_pages=max_pages,
            on_page=on_page,
            should_stop=stop_event.is_set,
        )

        if leads:
            save_to_csv(leads)

        cancelled = stop_event.is_set()
        with pipeline_lock:
            pipeline_state["leads_found"] = len(leads)
            if cancelled:
                pipeline_state["status"] = "cancelled"
                pipeline_state["message"] = f"Annulé. {len(leads)} leads sauvegardés."
            else:
                pipeline_state["status"] = "done"
                pipeline_state["message"] = f"Terminé. {len(leads)} leads sauvegardés."
            pipeline_state["running"] = False

    except Exception as e:
        logger.exception("[scan] erreur")
        with pipeline_lock:
            pipeline_state["status"] = "error"
            pipeline_state["message"] = f"Erreur : {e}"
            pipeline_state["running"] = False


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
  grid-template-columns: 420px 1fr;
  min-height: calc(100vh - 73px);
}
.sidebar {
  background: var(--bg2);
  border-right: 1px solid var(--border);
  padding: 20px;
  overflow-y: auto;
  max-height: calc(100vh - 73px);
}
.main {
  padding: 24px 32px;
  overflow-y: auto;
  max-height: calc(100vh - 73px);
}
details {
  background: var(--bg3);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  margin-bottom: 10px;
  overflow: hidden;
}
details[open] { background: var(--bg3); }
summary {
  cursor: pointer;
  padding: 12px 14px;
  font-size: 12px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 1.2px;
  color: var(--accent);
  list-style: none;
  display: flex;
  align-items: center;
  justify-content: space-between;
  user-select: none;
}
summary::-webkit-details-marker { display: none; }
summary::after {
  content: "+";
  font-size: 18px;
  color: var(--text3);
  transition: transform 0.2s;
}
details[open] summary::after {
  content: "−";
}
.details-body {
  padding: 8px 14px 14px;
  border-top: 1px solid var(--border);
}
label {
  display: block;
  font-size: 12px;
  color: var(--text2);
  margin-bottom: 5px;
  margin-top: 8px;
  font-weight: 500;
}
label:first-child { margin-top: 0; }
select, input[type="text"], input[type="number"], input[type="date"] {
  width: 100%;
  padding: 9px 12px;
  background: var(--bg2);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  color: var(--text);
  font-family: 'DM Sans', sans-serif;
  font-size: 13px;
  transition: border-color 0.2s;
  appearance: auto;
  color-scheme: dark;
}
select:focus, input:focus {
  outline: none;
  border-color: var(--accent);
}
.field-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 8px;
}
.checkbox-grid {
  display: grid;
  grid-template-columns: 1fr;
  gap: 4px;
}
.checkbox-item {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 5px 0;
  font-size: 12px;
  color: var(--text2);
  cursor: pointer;
}
.checkbox-item:hover { color: var(--text); }
.checkbox-item input[type="checkbox"] {
  width: 14px;
  height: 14px;
  accent-color: var(--accent);
  cursor: pointer;
}
.btn {
  width: 100%;
  padding: 13px;
  border: none;
  border-radius: var(--radius);
  font-family: 'DM Sans', sans-serif;
  font-size: 14px;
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
.btn-danger {
  background: rgba(239,68,68,0.15);
  color: var(--red);
  border: 1px solid rgba(239,68,68,0.3);
  margin-top: 8px;
}
.btn-danger:hover { background: rgba(239,68,68,0.25); }

.action-zone {
  position: sticky;
  bottom: 0;
  background: linear-gradient(transparent, var(--bg2) 20%);
  padding: 20px 0 4px;
  margin-top: 16px;
}
.count-box {
  background: var(--bg3);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 12px 14px;
  margin-bottom: 10px;
  font-size: 13px;
  color: var(--text2);
  display: none;
}
.count-box.show { display: block; }
.count-box .num {
  font-family: 'JetBrains Mono', monospace;
  font-weight: 700;
  color: var(--accent);
  font-size: 18px;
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
.status-cancelled { background: rgba(239,68,68,0.15); color: var(--red); }
.status-error { background: rgba(239,68,68,0.2); color: var(--red); }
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
  grid-template-columns: repeat(4, 1fr);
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
  font-size: 24px;
  font-weight: 700;
  font-family: 'JetBrains Mono', monospace;
}
.stat-card .label { font-size: 11px; color: var(--text3); margin-top: 4px; text-transform: uppercase; letter-spacing: 0.5px; }
.leads-value { color: var(--accent); }
.pages-value { color: var(--blue); }
.total-value { color: var(--green); }
.api-value { color: var(--text); }

.log-panel {
  background: var(--bg2);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  padding: 16px;
  max-height: 200px;
  overflow-y: auto;
  font-family: 'JetBrains Mono', monospace;
  font-size: 11px;
  color: var(--text3);
  line-height: 1.7;
}

table {
  width: 100%;
  border-collapse: collapse;
  font-size: 13px;
}
thead { position: sticky; top: 0; z-index: 1; }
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

.hidden { display: none !important; }
.section-title {
  font-size: 11px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 1.5px;
  color: var(--accent);
  margin-bottom: 12px;
}
@keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.5} }
.pulsing { animation: pulse 1.5s ease-in-out infinite; }

.hint {
  font-size: 11px;
  color: var(--text3);
  margin-top: 4px;
  line-height: 1.4;
}

/* ── Tabs ── */
.tabs {
  display: flex;
  gap: 4px;
  margin-left: auto;
}
.tab-btn {
  padding: 8px 18px;
  background: var(--bg3);
  border: 1px solid var(--border);
  border-radius: 8px;
  color: var(--text3);
  font-family: 'DM Sans', sans-serif;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  transition: all 0.2s;
}
.tab-btn:hover { color: var(--text); background: var(--bg4); }
.tab-btn.active {
  color: white;
  background: linear-gradient(135deg, var(--accent), #ea580c);
  border-color: transparent;
}
.tab-panel { display: none; }
.tab-panel.active { display: block; }

/* ── Check/cross icons ── */
.flag-yes { color: var(--green); font-weight: 600; }
.flag-no { color: var(--red); font-weight: 600; }
.flag-maybe { color: var(--text3); }

.chip {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 4px;
  font-size: 10px;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.5px;
}
.chip-has-site { background: rgba(239,68,68,0.15); color: var(--red); }
.chip-no-site { background: rgba(34,197,94,0.15); color: var(--green); }
.chip-unknown { background: var(--bg4); color: var(--text3); }
</style>
</head>
<body>

<div class="header">
  <h1>Ghost Resto Hunter</h1>
  <span>Pipeline métiers de bouche</span>
  <div class="tabs">
    <button class="tab-btn active" data-tab="sourcing" onclick="setTab('sourcing')">1. Sourcing</button>
    <button class="tab-btn" data-tab="diagnostic" onclick="setTab('diagnostic')">2. Diagnostic</button>
  </div>
</div>

<div class="layout">
  <!-- SIDEBAR -->
  <div class="sidebar">

  <!-- ═══════ SIDEBAR SOURCING (M1) ═══════ -->
  <div class="tab-panel tab-panel-sourcing active">

    <!-- ── 1. Recherche libre ── -->
    <details open>
      <summary>Recherche texte libre</summary>
      <div class="details-body">
        <label>Mot-clé (nom, dirigeant, adresse, SIREN…)</label>
        <input type="text" id="f-q" placeholder="Ex. « Big Mamma », « Dupont »…">
      </div>
    </details>

    <!-- ── 2. Activité ── -->
    <details open>
      <summary>Activité</summary>
      <div class="details-body">
        <label>Section NAF (filtre large)</label>
        <select id="f-section"><option value="">— Aucune —</option></select>

        <label>Raccourci secteur</label>
        <select id="f-naf-category"><option value="">— Choisir un secteur —</option></select>

        <label>Code NAF précis</label>
        <select id="f-naf-shortcut"><option value="">— Choisir d'abord un secteur —</option></select>

        <label>Codes NAF personnalisés</label>
        <input type="text" id="f-naf-custom" placeholder="Ex. 56.10A,56.10B">
        <div class="hint">Plusieurs codes séparés par virgule. Si renseigné, remplace le raccourci.</div>
      </div>
    </details>

    <!-- ── 3. Localisation ── -->
    <details open>
      <summary>Localisation</summary>
      <div class="details-body">
        <label>Région</label>
        <select id="f-region"><option value="">Toutes</option></select>

        <label>Département</label>
        <select id="f-departement" onchange="onDeptChange()"><option value="">Tous</option></select>

        <label>Commune</label>
        <select id="f-commune"><option value="">Toutes</option></select>

        <div id="arrond-section" class="hidden">
          <label>Arrondissement</label>
          <select id="f-arrondissement"><option value="">Tous</option></select>
        </div>

        <label>Code postal (saisie directe)</label>
        <input type="text" id="f-code-postal" placeholder="Ex. 75001">

        <label>Code EPCI (intercommunalité)</label>
        <input type="text" id="f-epci" placeholder="Ex. 200054781">
      </div>
    </details>

    <!-- ── 4. Entreprise ── -->
    <details>
      <summary>Profil entreprise</summary>
      <div class="details-body">
        <label>Nature juridique</label>
        <select id="f-nature">
          <option value="">Toutes</option>
        </select>

        <label>Catégorie entreprise</label>
        <select id="f-categorie">
          <option value="">Toutes</option>
        </select>

        <div class="field-row">
          <div>
            <label>Effectif (tranche)</label>
            <select id="f-tranche">
              <option value="">Toutes</option>
            </select>
          </div>
          <div>
            <label>État</label>
            <select id="f-etat">
              <option value="A">Actif</option>
              <option value="C">Cessé</option>
              <option value="">Tous</option>
            </select>
          </div>
        </div>
      </div>
    </details>

    <!-- ── 5. Finances ── -->
    <details>
      <summary>Finances</summary>
      <div class="details-body">
        <label>Chiffre d'affaires (€)</label>
        <div class="field-row">
          <input type="number" id="f-ca-min" placeholder="Min">
          <input type="number" id="f-ca-max" placeholder="Max">
        </div>

        <label>Résultat net (€)</label>
        <div class="field-row">
          <input type="number" id="f-rn-min" placeholder="Min">
          <input type="number" id="f-rn-max" placeholder="Max">
        </div>
        <div class="hint">Données disponibles pour les entreprises publiant leurs comptes.</div>
      </div>
    </details>

    <!-- ── 6. Dates ── -->
    <details>
      <summary>Date de création</summary>
      <div class="details-body">
        <div class="field-row">
          <div>
            <label>Après le</label>
            <input type="date" id="f-date-min">
          </div>
          <div>
            <label>Avant le</label>
            <input type="date" id="f-date-max">
          </div>
        </div>
      </div>
    </details>

    <!-- ── 7. Labels & qualifications ── -->
    <details>
      <summary>Labels & qualifications</summary>
      <div class="details-body">
        <div class="checkbox-grid" id="labels-grid"></div>
      </div>
    </details>

    <!-- ── 8. Limite ── -->
    <details>
      <summary>Options du scan</summary>
      <div class="details-body">
        <label>Limite de pages (25 résultats/page)</label>
        <input type="number" id="f-max-pages" placeholder="Ex. 40 = 1000 résultats" min="1">
        <div class="hint">Vide = toutes les pages. Utile pour éviter de scraper 20 000 résultats par erreur.</div>
      </div>
    </details>

    <!-- ── Zone d'action ── -->
    <div class="action-zone">
      <div class="count-box" id="count-box">
        <span id="count-text">—</span>
      </div>
      <button class="btn btn-secondary" onclick="countResults()">Compter les résultats</button>
      <button class="btn btn-primary" id="btn-launch" onclick="launchScan()">Lancer le scan</button>
      <button class="btn btn-danger hidden" id="btn-cancel" onclick="cancelScan()">Annuler le scan</button>
      <button class="btn btn-secondary" onclick="loadResults()">Charger le CSV existant</button>
    </div>

  </div>
  <!-- ═══════ FIN SIDEBAR SOURCING ═══════ -->

  <!-- ═══════ SIDEBAR DIAGNOSTIC (M2) ═══════ -->
  <div class="tab-panel tab-panel-diagnostic">

    <details open>
      <summary>Source des leads</summary>
      <div class="details-body">
        <div class="hint">Le diagnostic utilise <code>data/leads_sirene.csv</code> (sortie du module 1).</div>
        <div style="margin-top:10px" class="count-box show" id="m2-source-box">
          <span id="m2-source-text">Chargement…</span>
        </div>
      </div>
    </details>

    <details open>
      <summary>Options du diagnostic</summary>
      <div class="details-body">
        <label class="checkbox-item" style="margin-bottom:8px">
          <input type="checkbox" id="m2-enrich" checked>
          <span>Enrichir les cibles via Google Maps (Playwright)</span>
        </label>
        <div class="hint">Note, avis, téléphone, photos — uniquement pour les leads sans site. Utilise ~5-12 s par cible.</div>

        <label class="checkbox-item" style="margin-top:16px">
          <input type="checkbox" id="m2-places-api">
          <span>Activer Google Places API (payant)</span>
        </label>
        <div class="hint">Désactivé par défaut. ~0,017 €/requête. À n'utiliser que si les niveaux gratuits ne suffisent pas.</div>

        <div id="m2-places-key-row" style="display:none;margin-top:10px">
          <label>Clé Google Places API</label>
          <input type="text" id="m2-places-key" placeholder="AIza…">
        </div>
      </div>
    </details>

    <details>
      <summary>Cascade utilisée</summary>
      <div class="details-body">
        <div class="hint" style="line-height:1.6">
          <strong>A.</strong> Heuristique domaine : DNS + HTTP sur 12 variantes du nom<br>
          <strong>B.</strong> DuckDuckGo HTML scraping : requête nom + ville<br>
          <strong>C.</strong> Playwright Google Maps (enrichissement cibles)<br>
          <strong>D.</strong> Places API (si activée)
        </div>
      </div>
    </details>

    <div class="action-zone">
      <button class="btn btn-primary" id="m2-btn-launch" onclick="m2Launch()">Lancer le diagnostic complet</button>
      <button class="btn btn-secondary" id="m2-btn-enrich" onclick="m2EnrichOnly()" style="display:none">Enrichir les cibles existantes</button>
      <button class="btn btn-danger hidden" id="m2-btn-cancel" onclick="m2Cancel()">Annuler</button>
      <button class="btn btn-secondary" onclick="m2LoadResults()">Charger les résultats existants</button>
    </div>

  </div>
  <!-- ═══════ FIN SIDEBAR DIAGNOSTIC ═══════ -->

  </div>

  <!-- MAIN -->
  <div class="main">

  <!-- ═══════ MAIN SOURCING (M1) ═══════ -->
  <div class="tab-panel tab-panel-sourcing active">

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
        <div class="label">Leads extraits</div>
      </div>
      <div class="stat-card">
        <div class="value pages-value" id="stat-pages">0</div>
        <div class="label">Pages scannées</div>
      </div>
      <div class="stat-card">
        <div class="value total-value" id="stat-total">0</div>
        <div class="label">Pages totales</div>
      </div>
      <div class="stat-card">
        <div class="value api-value" id="stat-api">0</div>
        <div class="label">Résultats API</div>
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
              <th>CP</th>
              <th>Dirigeant</th>
              <th>Effectif</th>
              <th>Nat. jur.</th>
              <th>Cat.</th>
            </tr>
          </thead>
          <tbody id="results-body">
            <tr><td colspan="9" style="text-align:center;padding:40px;color:var(--text3)">
              Lancez un scan ou chargez le CSV existant.
            </td></tr>
          </tbody>
        </table>
      </div>
    </div>

  </div>
  <!-- ═══════ FIN MAIN SOURCING ═══════ -->

  <!-- ═══════ MAIN DIAGNOSTIC (M2) ═══════ -->
  <div class="tab-panel tab-panel-diagnostic">

    <div class="status-bar">
      <div class="top">
        <span id="m2-status-message" style="font-size:14px;color:var(--text2)">En attente de lancement…</span>
        <span class="status-badge status-idle" id="m2-status-badge">En attente</span>
      </div>
      <div class="progress-bar"><div class="progress-fill" id="m2-progress-fill"></div></div>
    </div>

    <div class="stats-grid">
      <div class="stat-card">
        <div class="value leads-value" id="m2-stat-processed">0</div>
        <div class="label">Traités</div>
      </div>
      <div class="stat-card">
        <div class="value" style="color:var(--red)" id="m2-stat-withsite">0</div>
        <div class="label">Avec site</div>
      </div>
      <div class="stat-card">
        <div class="value" style="color:var(--green)" id="m2-stat-nosite">0</div>
        <div class="label">Cibles (sans site)</div>
      </div>
      <div class="stat-card">
        <div class="value api-value" id="m2-stat-cache">0</div>
        <div class="label">Cache hits</div>
      </div>
    </div>

    <div style="display:flex;gap:10px;margin-bottom:16px">
      <button class="btn btn-secondary" style="flex:1;margin:0" onclick="m2SetFilter('all')" id="m2-filter-all">Tous</button>
      <button class="btn btn-secondary" style="flex:1;margin:0" onclick="m2SetFilter('no-site')" id="m2-filter-nosite">Sans site</button>
      <button class="btn btn-secondary" style="flex:1;margin:0" onclick="m2SetFilter('with-site')" id="m2-filter-withsite">Avec site</button>
    </div>

    <div class="log-panel" id="m2-log-panel">
      <div style="color:var(--text3)">Lance un diagnostic pour voir les logs…</div>
    </div>

    <div style="margin-top:20px">
      <div class="section-title">Résultats diagnostic</div>
      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Nom</th>
              <th>Ville</th>
              <th>NAF</th>
              <th>Site ?</th>
              <th>URL</th>
              <th>Méthode</th>
              <th>Note</th>
              <th>Avis</th>
              <th>Tel.</th>
            </tr>
          </thead>
          <tbody id="m2-results-body">
            <tr><td colspan="9" style="text-align:center;padding:40px;color:var(--text3)">
              Lance un diagnostic ou charge les résultats existants.
            </td></tr>
          </tbody>
        </table>
      </div>
    </div>

  </div>
  <!-- ═══════ FIN MAIN DIAGNOSTIC ═══════ -->

  </div>
</div>

<script>
let REF = null;
let pollInterval;

// ── Init ──
document.addEventListener('DOMContentLoaded', async () => {
  const resp = await fetch('/api/referentiels');
  REF = await resp.json();
  fillSelect('f-departement', REF.departements, (code, name) => `${code} — ${name}`);
  fillSelect('f-region', REF.regions, (code, name) => `${code} — ${name}`);
  fillSelect('f-section', REF.sections_naf, (code, name) => `${code} — ${name}`);
  fillSelect('f-naf-category', Object.fromEntries(Object.keys(REF.naf_categories).map(k => [k, k])), (k, v) => v);
  fillSelect('f-nature', REF.natures_juridiques, (code, name) => `${code} — ${name}`);
  fillSelect('f-categorie', REF.categories_entreprise, (code, name) => name);
  fillSelect('f-tranche', REF.tranches_effectif, (code, name) => name);

  // Labels — checkboxes
  const grid = document.getElementById('labels-grid');
  Object.entries(REF.labels_complements).forEach(([key, label]) => {
    const item = document.createElement('label');
    item.className = 'checkbox-item';
    item.innerHTML = `<input type="checkbox" data-label="${key}"> <span>${label}</span>`;
    grid.appendChild(item);
  });

  document.getElementById('f-naf-category').addEventListener('change', updateNafShortcuts);
});

function fillSelect(id, data, fmt) {
  const sel = document.getElementById(id);
  Object.entries(data)
    .sort((a, b) => a[0].localeCompare(b[0]))
    .forEach(([code, name]) => {
      const opt = document.createElement('option');
      opt.value = code;
      opt.textContent = fmt(code, name);
      sel.appendChild(opt);
    });
}

function updateNafShortcuts() {
  const cat = document.getElementById('f-naf-category').value;
  const sel = document.getElementById('f-naf-shortcut');
  sel.innerHTML = '<option value="">— Choisir —</option>';
  if (cat && REF.naf_categories[cat]) {
    Object.entries(REF.naf_categories[cat]).forEach(([code, name]) => {
      const opt = document.createElement('option');
      opt.value = code;
      opt.textContent = `${code} — ${name}`;
      sel.appendChild(opt);
    });
  }
}

async function onDeptChange() {
  const dept = document.getElementById('f-departement').value;
  const communeSel = document.getElementById('f-commune');
  communeSel.innerHTML = '<option value="">Toutes</option>';

  const arrSec = document.getElementById('arrond-section');
  const arrSel = document.getElementById('f-arrondissement');
  arrSel.innerHTML = '<option value="">Tous</option>';

  if (!dept) { arrSec.classList.add('hidden'); return; }

  try {
    const resp = await fetch(`/api/communes/${dept}`);
    const communes = await resp.json();
    Object.entries(communes).forEach(([codeInsee, info]) => {
      const opt = document.createElement('option');
      opt.value = codeInsee;
      opt.textContent = info.label;
      communeSel.appendChild(opt);
    });
  } catch(e) {}

  if (['75', '69', '13'].includes(dept)) {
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

function val(id) {
  const el = document.getElementById(id);
  return el ? el.value.trim() : '';
}

function collectFilters() {
  const filters = {};

  // Texte libre
  const q = val('f-q');
  if (q) filters.q = q;

  // Activité
  const section = val('f-section');
  if (section) filters.section_activite_principale = section;

  const nafCustom = val('f-naf-custom');
  const nafShortcut = val('f-naf-shortcut');
  if (nafCustom) filters.activite_principale = nafCustom;
  else if (nafShortcut) filters.activite_principale = nafShortcut;

  // Localisation
  const region = val('f-region');
  if (region) filters.region = region;

  const dept = val('f-departement');
  if (dept) filters.departement = dept;

  const arrond = val('f-arrondissement');
  const commune = val('f-commune');
  const cpInput = val('f-code-postal');
  if (cpInput) filters.code_postal = cpInput;
  else if (arrond) filters.code_postal = arrond;
  else if (commune) filters.code_commune = commune;

  const epci = val('f-epci');
  if (epci) filters.epci = epci;

  // Entreprise
  const nature = val('f-nature');
  if (nature) filters.nature_juridique = nature;

  const categorie = val('f-categorie');
  if (categorie) filters.categorie_entreprise = categorie;

  const tranche = val('f-tranche');
  if (tranche) filters.tranche_effectif_salarie = tranche;

  const etat = val('f-etat');
  if (etat) filters.etat_administratif = etat;

  // Finances
  const caMin = val('f-ca-min');
  if (caMin) filters.ca_min = caMin;
  const caMax = val('f-ca-max');
  if (caMax) filters.ca_max = caMax;

  const rnMin = val('f-rn-min');
  if (rnMin) filters.resultat_net_min = rnMin;
  const rnMax = val('f-rn-max');
  if (rnMax) filters.resultat_net_max = rnMax;

  // Dates
  const dMin = val('f-date-min');
  if (dMin) filters.date_creation_min = dMin;
  const dMax = val('f-date-max');
  if (dMax) filters.date_creation_max = dMax;

  // Labels
  document.querySelectorAll('#labels-grid input[type="checkbox"]').forEach(cb => {
    if (cb.checked) filters[cb.dataset.label] = true;
  });

  return filters;
}

async function countResults() {
  const filters = collectFilters();
  const box = document.getElementById('count-box');
  const txt = document.getElementById('count-text');
  box.classList.add('show');
  txt.innerHTML = 'Comptage en cours…';

  try {
    const resp = await fetch('/api/count', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({filters})
    });
    const data = await resp.json();
    if (data.error) {
      txt.innerHTML = `<span style="color:var(--red)">${data.error}</span>`;
      return;
    }
    const n = data.total;
    const pages = Math.ceil(n / 25);
    txt.innerHTML = `<span class="num">${n.toLocaleString('fr-FR')}</span> entreprises · ${pages} pages (~${Math.ceil(pages * 0.5)}s)`;
  } catch(e) {
    txt.innerHTML = `<span style="color:var(--red)">Erreur: ${e.message}</span>`;
  }
}

async function launchScan() {
  const filters = collectFilters();
  const maxPagesRaw = val('f-max-pages');
  const max_pages = maxPagesRaw ? parseInt(maxPagesRaw, 10) : null;

  if (Object.keys(filters).length === 0) {
    if (!confirm('Aucun filtre — cela peut renvoyer plusieurs millions d\'entreprises. Continuer ?')) return;
  }

  const btn = document.getElementById('btn-launch');
  const btnCancel = document.getElementById('btn-cancel');
  btn.disabled = true;
  btn.textContent = 'Scan en cours…';
  btnCancel.classList.remove('hidden');

  try {
    const resp = await fetch('/api/launch', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({filters, max_pages})
    });
    if (!resp.ok) {
      const err = await resp.json();
      throw new Error(err.error || 'Erreur inconnue');
    }
    pollStatus();
  } catch(e) {
    alert('Erreur : ' + e.message);
    btn.disabled = false;
    btn.textContent = 'Lancer le scan';
    btnCancel.classList.add('hidden');
  }
}

async function cancelScan() {
  try {
    await fetch('/api/cancel', {method: 'POST'});
    document.getElementById('btn-cancel').textContent = 'Annulation…';
  } catch(e) {}
}

function pollStatus() {
  if (pollInterval) clearInterval(pollInterval);
  pollInterval = setInterval(async () => {
    try {
      const resp = await fetch('/api/status');
      const s = await resp.json();
      updateUI(s);
      if (!s.running) {
        clearInterval(pollInterval);
        const btn = document.getElementById('btn-launch');
        btn.disabled = false;
        btn.textContent = 'Lancer le scan';
        document.getElementById('btn-cancel').classList.add('hidden');
        document.getElementById('btn-cancel').textContent = 'Annuler le scan';
        loadResults();
      }
    } catch(e) {}
  }, 1000);
}

function updateUI(s) {
  document.getElementById('status-message').textContent = s.message || '—';
  document.getElementById('stat-leads').textContent = s.leads_found || 0;
  document.getElementById('stat-pages').textContent = s.progress || 0;
  document.getElementById('stat-total').textContent = s.total_pages || '?';
  document.getElementById('stat-api').textContent = (s.total_results || 0).toLocaleString('fr-FR');

  const badge = document.getElementById('status-badge');
  badge.className = 'status-badge';
  badge.classList.remove('pulsing');
  const map = {
    running: ['status-running', 'En cours', true],
    done: ['status-done', 'Terminé', false],
    cancelled: ['status-cancelled', 'Annulé', false],
    error: ['status-error', 'Erreur', false],
    idle: ['status-idle', 'En attente', false],
  };
  const [cls, label, pulse] = map[s.status] || map.idle;
  badge.classList.add(cls);
  badge.textContent = label;
  if (pulse) badge.classList.add('pulsing');

  const pct = s.total_pages > 0 ? Math.min(100, (s.progress / s.total_pages) * 100) : 0;
  document.getElementById('progress-fill').style.width = pct + '%';

  if (s.log && s.log.length > 0) {
    const panel = document.getElementById('log-panel');
    panel.innerHTML = s.log.map(l => `<div>${escapeHtml(l)}</div>`).join('');
    panel.scrollTop = 99999;
  }
}

function escapeHtml(s) {
  return String(s)
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;');
}

async function loadResults() {
  try {
    const resp = await fetch('/api/results');
    const leads = await resp.json();
    if (Array.isArray(leads) && leads.length > 0) {
      const tbody = document.getElementById('results-body');
      tbody.innerHTML = leads.map(l => `
        <tr>
          <td title="${escapeHtml(l.nom_legal || '')}">${escapeHtml(l.nom_legal || '')}</td>
          <td style="font-family:'JetBrains Mono',monospace;font-size:11px">${escapeHtml(l.siret || '')}</td>
          <td title="${escapeHtml(l.adresse || '')}">${escapeHtml(l.adresse || '')}</td>
          <td>${escapeHtml(l.ville || '')}</td>
          <td>${escapeHtml(l.code_postal || '')}</td>
          <td>${escapeHtml(l.dirigeant || '')}</td>
          <td>${escapeHtml(l.tranche_effectif || '')}</td>
          <td>${escapeHtml(l.nature_juridique || '')}</td>
          <td>${escapeHtml(l.categorie_entreprise || '')}</td>
        </tr>
      `).join('');
      document.getElementById('stat-leads').textContent = leads.length;
    }
  } catch(e) {}
}

// ═══════════════════════════════════════════════════════════════
//  TABS
// ═══════════════════════════════════════════════════════════════

function setTab(name) {
  document.querySelectorAll('.tab-btn').forEach(b => {
    b.classList.toggle('active', b.dataset.tab === name);
  });
  document.querySelectorAll('.tab-panel').forEach(p => {
    p.classList.toggle('active', p.classList.contains(`tab-panel-${name}`));
  });
  if (name === 'diagnostic') m2Init();
}

// ═══════════════════════════════════════════════════════════════
//  MODULE 2 — DIAGNOSTIC
// ═══════════════════════════════════════════════════════════════

let m2PollInterval;
let m2AllResults = [];
let m2CurrentFilter = 'no-site';
let m2Initialized = false;

async function m2Init() {
  if (m2Initialized) {
    m2UpdateSource();
    return;
  }
  m2Initialized = true;
  document.getElementById('m2-places-api').addEventListener('change', e => {
    document.getElementById('m2-places-key-row').style.display = e.target.checked ? 'block' : 'none';
  });
  await m2UpdateSource();
  // Vérifie si un diagnostic tourne déjà
  const r = await fetch('/api/m2/status');
  const s = await r.json();
  if (s.running) {
    m2UpdateUI(s);
    m2PollStatus();
  }
}

async function m2UpdateSource() {
  try {
    const r = await fetch('/api/m2/preview');
    const d = await r.json();
    const txt = document.getElementById('m2-source-text');
    let html = '';

    if (d.total > 0) {
      html += `<span style="font-family:JetBrains Mono;font-weight:700;color:var(--accent);font-size:18px">${d.total.toLocaleString('fr-FR')}</span> leads prêts à diagnostiquer`;
    } else {
      html += `<span style="color:var(--red)">Aucun lead SIRENE — lance d'abord un scan Sourcing.</span>`;
    }

    if (d.cibles_existing > 0) {
      const remaining = d.cibles_existing - d.cibles_enriched;
      html += `<br><span style="font-size:12px;color:var(--text3)">${d.cibles_existing} cibles déjà détectées, ${d.cibles_enriched} enrichies, <strong style="color:var(--accent)">${remaining} à enrichir</strong></span>`;
      document.getElementById('m2-btn-enrich').style.display = remaining > 0 ? 'block' : 'none';
    } else {
      document.getElementById('m2-btn-enrich').style.display = 'none';
    }

    if (!d.playwright_available) {
      html += `<br><span style="color:var(--red);font-size:11px">⚠ Playwright non installé — enrichissement indisponible. Fais :<br><code style="background:var(--bg);padding:2px 4px;border-radius:3px">pip install playwright && playwright install chromium</code></span>`;
    }
    txt.innerHTML = html;
  } catch(e) {}
}

async function m2EnrichOnly() {
  if (!confirm('Enrichir les cibles existantes (note, avis, téléphone, photos) via Google Maps Playwright ? Durée ~8 s par cible.')) return;

  const btnE = document.getElementById('m2-btn-enrich');
  const btnL = document.getElementById('m2-btn-launch');
  btnE.disabled = true;
  btnL.disabled = true;
  document.getElementById('m2-btn-cancel').classList.remove('hidden');

  try {
    const resp = await fetch('/api/m2/enrich-only', {method: 'POST'});
    if (!resp.ok) {
      const err = await resp.json();
      throw new Error(err.error || 'Erreur');
    }
    m2PollStatus();
  } catch(e) {
    alert('Erreur : ' + e.message);
    btnE.disabled = false;
    btnL.disabled = false;
    document.getElementById('m2-btn-cancel').classList.add('hidden');
  }
}

async function m2Launch() {
  const enrich = document.getElementById('m2-enrich').checked;
  const usePlaces = document.getElementById('m2-places-api').checked;
  const placesKey = document.getElementById('m2-places-key').value.trim();

  if (usePlaces && !placesKey) {
    alert('Clé Google Places API requise si l\'option est cochée.');
    return;
  }

  const btn = document.getElementById('m2-btn-launch');
  btn.disabled = true;
  btn.textContent = 'Lancement…';
  document.getElementById('m2-btn-cancel').classList.remove('hidden');

  try {
    const resp = await fetch('/api/m2/launch', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        enrich_cibles: enrich,
        use_places_api: usePlaces,
        places_api_key: placesKey,
      }),
    });
    if (!resp.ok) {
      const err = await resp.json();
      throw new Error(err.error || 'Erreur inconnue');
    }
    m2PollStatus();
  } catch(e) {
    alert('Erreur : ' + e.message);
    btn.disabled = false;
    btn.textContent = 'Lancer le diagnostic';
    document.getElementById('m2-btn-cancel').classList.add('hidden');
  }
}

async function m2Cancel() {
  try {
    await fetch('/api/m2/cancel', {method: 'POST'});
    document.getElementById('m2-btn-cancel').textContent = 'Annulation…';
  } catch(e) {}
}

function m2PollStatus() {
  if (m2PollInterval) clearInterval(m2PollInterval);
  m2PollInterval = setInterval(async () => {
    try {
      const resp = await fetch('/api/m2/status');
      const s = await resp.json();
      m2UpdateUI(s);
      if (!s.running) {
        clearInterval(m2PollInterval);
        const btnL = document.getElementById('m2-btn-launch');
        const btnE = document.getElementById('m2-btn-enrich');
        btnL.disabled = false;
        btnE.disabled = false;
        btnL.textContent = 'Lancer le diagnostic complet';
        document.getElementById('m2-btn-cancel').classList.add('hidden');
        document.getElementById('m2-btn-cancel').textContent = 'Annuler';
        m2LoadResults();
        m2UpdateSource();
      }
    } catch(e) {}
  }, 1500);
}

function m2UpdateUI(s) {
  document.getElementById('m2-status-message').textContent = s.message || '—';
  document.getElementById('m2-stat-processed').textContent = s.current || 0;
  document.getElementById('m2-stat-withsite').textContent = s.with_website || 0;
  document.getElementById('m2-stat-nosite').textContent = s.without_website || 0;
  document.getElementById('m2-stat-cache').textContent = s.cache_hits || 0;

  const badge = document.getElementById('m2-status-badge');
  badge.className = 'status-badge';
  badge.classList.remove('pulsing');
  const map = {
    running: ['status-running', 'En cours', true],
    done: ['status-done', 'Terminé', false],
    cancelled: ['status-cancelled', 'Annulé', false],
    error: ['status-error', 'Erreur', false],
    idle: ['status-idle', 'En attente', false],
  };
  const [cls, label, pulse] = map[s.status] || map.idle;
  badge.classList.add(cls);
  badge.textContent = label;
  if (pulse) badge.classList.add('pulsing');

  const pct = s.total > 0 ? Math.min(100, (s.current / s.total) * 100) : 0;
  document.getElementById('m2-progress-fill').style.width = pct + '%';

  if (s.log && s.log.length > 0) {
    const panel = document.getElementById('m2-log-panel');
    panel.innerHTML = s.log.map(l => `<div>${escapeHtml(l)}</div>`).join('');
    panel.scrollTop = 99999;
  }
}

async function m2LoadResults() {
  try {
    const r = await fetch('/api/m2/results');
    const leads = await r.json();
    if (Array.isArray(leads)) {
      m2AllResults = leads;
      m2RenderTable();
    }
  } catch(e) {}
}

function m2SetFilter(f) {
  m2CurrentFilter = f;
  ['all','no-site','with-site'].forEach(x => {
    const btn = document.getElementById(`m2-filter-${x === 'no-site' ? 'nosite' : x === 'with-site' ? 'withsite' : 'all'}`);
    if (btn) btn.classList.toggle('btn-primary', x === f);
  });
  m2RenderTable();
}

function m2RenderTable() {
  const tbody = document.getElementById('m2-results-body');
  let rows = m2AllResults;

  if (m2CurrentFilter === 'no-site') {
    rows = rows.filter(l => String(l.has_website).toLowerCase() === 'false' || l.has_website === false);
  } else if (m2CurrentFilter === 'with-site') {
    rows = rows.filter(l => String(l.has_website).toLowerCase() === 'true' || l.has_website === true);
  }

  if (rows.length === 0) {
    tbody.innerHTML = `<tr><td colspan="9" style="text-align:center;padding:40px;color:var(--text3)">Aucun résultat pour ce filtre.</td></tr>`;
    return;
  }

  tbody.innerHTML = rows.map(l => {
    const hasSite = String(l.has_website).toLowerCase();
    let chip;
    if (hasSite === 'true') chip = '<span class="chip chip-has-site">site</span>';
    else if (hasSite === 'false') chip = '<span class="chip chip-no-site">cible</span>';
    else chip = '<span class="chip chip-unknown">?</span>';

    const url = l.website_url ?
      `<a href="${escapeHtml(l.website_url)}" target="_blank" style="color:var(--accent);font-size:11px">${escapeHtml(l.website_url.substring(0, 32))}…</a>` :
      '<span style="color:var(--text3)">—</span>';

    return `
      <tr>
        <td title="${escapeHtml(l.nom_legal || '')}">${escapeHtml(l.nom_legal || '')}</td>
        <td>${escapeHtml(l.ville || '')}</td>
        <td style="font-family:'JetBrains Mono',monospace;font-size:11px">${escapeHtml(l.naf || '')}</td>
        <td>${chip}</td>
        <td>${url}</td>
        <td style="font-size:11px;color:var(--text3)">${escapeHtml(l.method || '')}</td>
        <td>${escapeHtml(l.note_google || '')}</td>
        <td>${escapeHtml(l.nb_avis || '')}</td>
        <td style="font-size:11px">${escapeHtml(l.telephone || '')}</td>
      </tr>
    `;
  }).join('');
}
</script>

</body>
</html>
"""


# ═══════════════════════════════════════════════════════════════
#  POINT D'ENTRÉE
# ═══════════════════════════════════════════════════════════════

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    DATA_DIR.mkdir(exist_ok=True)
    OUTPUT_DIR.mkdir(exist_ok=True)
    print("\n" + "="*50)
    print("  Ghost Resto Hunter — Interface Web")
    print("  http://localhost:5000")
    print("="*50 + "\n")
    webbrowser.open("http://localhost:5000")
    app.run(debug=False, port=5000)
