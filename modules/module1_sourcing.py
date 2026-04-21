"""
Module 1 — Sourcing Entreprises (API Recherche Entreprises)
=============================================================
Recherche d'entreprises via l'API data.gouv.fr avec filtres complets.

Point d'entrée principal : search_entreprises(filters, ...)
Comptage rapide          : count_results(filters)
Backward compat          : fetch_restaurants() — Paris / restauration

API : https://recherche-entreprises.api.gouv.fr/docs/
"""

import csv
import time
import logging
import requests
from typing import Optional, Callable

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import (
    SIRENE_SEARCH_ENDPOINT, NAF_RESTAURANT, DEPARTEMENT_PARIS,
    TRANCHES_VALIDES, LEADS_SIRENE_CSV
)

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════
#  RÉFÉRENTIELS (pour UI et validation)
# ═══════════════════════════════════════════════════════════════

TRANCHES_EFFECTIF = {
    "NN": "Non renseignée",
    "00": "0 salarié",
    "01": "1 à 2 salariés",
    "02": "3 à 5 salariés",
    "03": "6 à 9 salariés",
    "11": "10 à 19 salariés",
    "12": "20 à 49 salariés",
    "21": "50 à 99 salariés",
    "22": "100 à 199 salariés",
    "31": "200 à 249 salariés",
    "32": "250 à 499 salariés",
    "41": "500 à 999 salariés",
    "42": "1000 à 1999 salariés",
    "51": "2000 à 4999 salariés",
    "52": "5000 à 9999 salariés",
    "53": "10000+ salariés",
}
TRANCHES_ORDRE = ["00","01","02","03","11","12","21","22","31","32","41","42","51","52","53"]

SECTIONS_NAF = {
    "A": "Agriculture, sylviculture, pêche",
    "B": "Industries extractives",
    "C": "Industrie manufacturière",
    "D": "Production et distribution d'électricité, gaz",
    "E": "Eau, assainissement, déchets",
    "F": "Construction",
    "G": "Commerce, réparation d'automobiles",
    "H": "Transports et entreposage",
    "I": "Hébergement et restauration",
    "J": "Information et communication",
    "K": "Activités financières et d'assurance",
    "L": "Activités immobilières",
    "M": "Activités scientifiques et techniques",
    "N": "Services administratifs et de soutien",
    "O": "Administration publique",
    "P": "Enseignement",
    "Q": "Santé humaine et action sociale",
    "R": "Arts, spectacles, activités récréatives",
    "S": "Autres activités de services",
    "T": "Services des ménages",
    "U": "Activités extraterritoriales",
}

CATEGORIES_ENTREPRISE = {
    "PME": "PME (< 250 salariés)",
    "ETI": "ETI (250 à 4 999 salariés)",
    "GE":  "Grande entreprise (5 000+ salariés)",
}

# Sélection des natures juridiques les plus courantes (code INSEE)
NATURES_JURIDIQUES = {
    "1000": "Entrepreneur individuel",
    "5202": "Société en nom collectif (SNC)",
    "5308": "Société en commandite par actions",
    "5485": "SELAFA",
    "5498": "SARL unipersonnelle (EURL)",
    "5499": "SARL",
    "5505": "SA à participation ouvrière",
    "5510": "SA à conseil d'administration",
    "5520": "SA à directoire",
    "5599": "SA (autres)",
    "5710": "SAS",
    "5720": "SASU",
    "5770": "SAS à associé unique",
    "5785": "SELAS",
    "5800": "Société européenne (SE)",
    "6540": "Société civile",
    "6541": "SCI",
    "6551": "SCP",
    "5458": "Société coopérative",
    "9220": "Association loi 1901",
    "9221": "Association reconnue d'utilité publique",
    "9300": "Fondation",
}

LABELS_COMPLEMENTS = {
    "est_ess": "Économie sociale et solidaire",
    "est_rge": "RGE (garant de l'environnement)",
    "est_qualiopi": "Qualiopi (formation)",
    "est_bio": "Certifié bio",
    "est_finess": "FINESS (sanitaire/social)",
    "est_organisme_formation": "Organisme de formation",
    "est_societe_mission": "Société à mission",
    "est_entrepreneur_individuel": "Entrepreneur individuel",
    "est_entrepreneur_spectacle": "Entrepreneur du spectacle",
    "est_collectivite_territoriale": "Collectivité territoriale",
    "est_service_public": "Service public",
    "est_patrimoine_vivant": "Entreprise du patrimoine vivant",
    "est_uai": "UAI (éducation)",
    "est_l100_3": "Administration L100-3",
    "convention_collective_renseignee": "Convention collective renseignée",
}

ETATS_ADMINISTRATIFS = {
    "A": "Actif",
    "C": "Cessé",
    "":  "Tous",
}

# Whitelist des paramètres envoyés à l'API
API_FILTER_KEYS = {
    "q",
    "activite_principale", "section_activite_principale",
    "categorie_entreprise", "nature_juridique",
    "tranche_effectif_salarie",
    "departement", "region", "code_postal", "code_commune", "epci",
    "etat_administratif",
    "ca_min", "ca_max",
    "resultat_net_min", "resultat_net_max",
    "date_creation_min", "date_creation_max",
    *LABELS_COMPLEMENTS.keys(),
}


def _decode_tranche(code: str) -> str:
    """Convertit un code tranche INSEE en texte lisible."""
    return TRANCHES_EFFECTIF.get(code, f"Code {code}")


def tranches_ge(code_min: str) -> list[str]:
    """Retourne les codes tranche >= code_min (hors '00' = 0 salarié)."""
    if not code_min or code_min == "00":
        return []
    try:
        i = TRANCHES_ORDRE.index(code_min)
    except ValueError:
        return []
    return [c for c in TRANCHES_ORDRE[i:] if c != "00"]


# ═══════════════════════════════════════════════════════════════
#  RECHERCHE GÉNÉRIQUE
# ═══════════════════════════════════════════════════════════════

def _normalize_params(filters: dict) -> dict:
    """Filtre, whitelist et sérialise les paramètres pour l'API."""
    clean = {}
    for k, v in filters.items():
        if k not in API_FILTER_KEYS:
            continue
        if v is None or v == "" or v == []:
            continue
        if isinstance(v, bool):
            clean[k] = "true" if v else "false"
        elif isinstance(v, (list, tuple, set)):
            clean[k] = ",".join(str(x) for x in v)
        else:
            clean[k] = str(v)
    return clean


def search_entreprises(
    filters: dict,
    page_size: int = 25,
    max_retries: int = 5,
    max_pages: Optional[int] = None,
    on_page: Optional[Callable] = None,
    should_stop: Optional[Callable] = None,
) -> list[dict]:
    """
    Recherche paginée sur l'API Recherche Entreprises.

    Args:
        filters: dict de paramètres API (cf. API_FILTER_KEYS).
        page_size: taille page (max 25 côté API).
        max_pages: stoppe après N pages (optionnel).
        on_page: callback(page, total_pages, leads, page_leads, total_results).
        should_stop: callable () -> bool — interrompt si True.

    Returns:
        Liste de leads parsés (voir _parse_entreprise).
    """
    params_base = _normalize_params(filters)
    params_base["per_page"] = str(page_size)

    leads: list[dict] = []
    page = 1
    total_pages: Optional[int] = None
    consecutive_errors = 0

    while True:
        if should_stop and should_stop():
            logger.info("[SIRENE] Arrêt demandé.")
            break
        if max_pages and page > max_pages:
            logger.info(f"[SIRENE] Limite max_pages={max_pages} atteinte.")
            break
        if total_pages is not None and page > total_pages:
            logger.info(f"[SIRENE] Toutes les pages parcourues ({total_pages}).")
            break

        params = {**params_base, "page": str(page)}
        logger.info(f"[SIRENE] Page {page}{f'/{total_pages}' if total_pages else ''}…")

        success = False
        end_reached = False
        resp = None

        for attempt in range(1, max_retries + 1):
            try:
                resp = requests.get(SIRENE_SEARCH_ENDPOINT, params=params, timeout=30)

                if resp.status_code == 400:
                    logger.info(f"[SIRENE] Page {page} hors limites (400).")
                    end_reached = True
                    break

                if resp.status_code == 429:
                    retry_after = resp.headers.get("Retry-After", "")
                    try:
                        wait = int(retry_after) + 1
                    except (ValueError, TypeError):
                        wait = 15 * attempt
                    logger.warning(f"[SIRENE] 429 — pause {wait}s (tentative {attempt}/{max_retries})")
                    time.sleep(wait)
                    continue

                resp.raise_for_status()
                success = True
                consecutive_errors = 0
                break

            except requests.RequestException as e:
                logger.warning(f"[SIRENE] Erreur page {page} (tentative {attempt}/{max_retries}): {e}")
                if attempt < max_retries:
                    time.sleep(5 * attempt)

        if end_reached:
            break

        if not success:
            consecutive_errors += 1
            logger.error(f"[SIRENE] Page {page} abandonnée.")
            if consecutive_errors >= 3:
                logger.error("[SIRENE] 3 pages consécutives en erreur. Arrêt.")
                break
            page += 1
            continue

        data = resp.json()
        results = data.get("results", [])
        if not results:
            logger.info(f"[SIRENE] Fin des résultats (page {page}).")
            break

        total = data.get("total_results", 0)
        total_pages = (total // page_size) + (1 if total % page_size else 0)

        page_leads = []
        for ent in results:
            lead = _parse_entreprise(ent)
            if lead:
                page_leads.append(lead)
                leads.append(lead)

        if on_page:
            try:
                on_page(page=page, total_pages=total_pages, leads=leads,
                        page_leads=page_leads, total_results=total)
            except Exception as e:
                logger.warning(f"[SIRENE] on_page callback erreur: {e}")

        page += 1
        time.sleep(0.5)

    logger.info(f"[SIRENE] Total : {len(leads)} leads.")
    return leads


def count_results(filters: dict) -> int:
    """
    Comptage rapide sans pagination (1 requête, per_page=1).
    Returns: nombre total, ou -1 si erreur.
    """
    params = _normalize_params(filters)
    params["per_page"] = "1"
    params["page"] = "1"
    try:
        resp = requests.get(SIRENE_SEARCH_ENDPOINT, params=params, timeout=15)
        if resp.status_code == 200:
            return resp.json().get("total_results", 0)
        logger.warning(f"[SIRENE] count_results status={resp.status_code}")
    except requests.RequestException as e:
        logger.warning(f"[SIRENE] count_results erreur: {e}")
    return -1


# ═══════════════════════════════════════════════════════════════
#  BACKWARD COMPAT : Restaurants Paris > 5 salariés
# ═══════════════════════════════════════════════════════════════

def fetch_restaurants(
    naf: str = NAF_RESTAURANT,
    departement: str = DEPARTEMENT_PARIS,
    page_size: int = 25,
    max_retries: int = 5,
) -> list[dict]:
    """Wrapper historique — pipeline master.py."""
    leads = search_entreprises(
        {
            "activite_principale": naf,
            "departement": departement,
            "etat_administratif": "A",
        },
        page_size=page_size,
        max_retries=max_retries,
    )
    return [
        l for l in leads
        if l["tranche_code"] in TRANCHES_VALIDES
        and l["code_postal"].startswith("75")
    ]


# ═══════════════════════════════════════════════════════════════
#  PARSING
# ═══════════════════════════════════════════════════════════════

def _parse_entreprise(ent: dict) -> Optional[dict]:
    """Parse un résultat API en lead structuré."""
    try:
        nom_legal = (ent.get("nom_complet", "") or "").strip().upper()
        siren = str(ent.get("siren", "") or "")
        nature_juridique = str(ent.get("nature_juridique", "") or "")
        categorie = ent.get("categorie_entreprise", "") or ""

        siege = ent.get("siege", {}) or {}
        siret = str(siege.get("siret", "") or "")
        adresse = siege.get("adresse", "") or _build_adresse(siege)
        code_postal = str(siege.get("code_postal", "") or "")
        commune = siege.get("commune", "") or ""
        tranche_code = siege.get("tranche_effectif_salarie", "") or ""
        date_creation = siege.get("date_creation", "") or ""
        naf = siege.get("activite_principale", "") or ""

        complements = ent.get("complements", {}) or {}

        dirigeants = ent.get("dirigeants", []) or []
        dirigeant = _format_dirigeant(dirigeants)

        lead = {
            "nom_legal": nom_legal,
            "siren": siren,
            "siret": siret,
            "adresse": adresse,
            "code_postal": code_postal,
            "ville": commune,
            "dirigeant": dirigeant,
            "tranche_code": tranche_code or "NN",
            "tranche_effectif": _decode_tranche(tranche_code) if tranche_code else "Non renseignée",
            "date_creation": date_creation,
            "naf": naf,
            "nature_juridique": nature_juridique,
            "categorie_entreprise": categorie,
        }
        for k in LABELS_COMPLEMENTS:
            lead[k] = bool(complements.get(k))
        return lead
    except Exception as e:
        logger.warning(f"[SIRENE] Parse erreur: {e}")
        return None


def _build_adresse(siege: dict) -> str:
    parts = [
        siege.get("numero_voie", ""),
        siege.get("type_voie", ""),
        siege.get("libelle_voie", ""),
    ]
    return " ".join(p for p in parts if p).strip()


def _format_dirigeant(dirigeants: list) -> str:
    if not dirigeants:
        return "Non renseigné"

    for d in dirigeants:
        qualite = (d.get("qualite", "") or "").lower()
        nom = d.get("nom", "") or ""
        prenom = d.get("prenom", "") or ""
        if any(k in qualite for k in ["président", "gérant", "directeur"]):
            label = f"{prenom} {nom}".strip()
            return label or "Non renseigné"

    d = dirigeants[0]
    nom = d.get("nom", "") or ""
    prenom = d.get("prenom", "") or ""
    qualite = d.get("qualite", "") or ""
    label = f"{prenom} {nom}".strip()
    if qualite:
        label += f" ({qualite})"
    return label or "Non renseigné"


# ═══════════════════════════════════════════════════════════════
#  EXPORT CSV
# ═══════════════════════════════════════════════════════════════

CSV_FIELDNAMES = [
    "nom_legal", "siren", "siret", "adresse", "code_postal", "ville",
    "dirigeant", "tranche_effectif", "date_creation", "naf",
    "nature_juridique", "categorie_entreprise",
    *LABELS_COMPLEMENTS.keys(),
]


def save_to_csv(leads: list[dict], filepath=LEADS_SIRENE_CSV) -> str:
    """Exporte les leads en CSV (utf-8-sig pour Excel)."""
    if not leads:
        logger.warning("[SIRENE] Aucun lead à exporter.")
        return ""

    with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDNAMES, extrasaction="ignore")
        writer.writeheader()
        for lead in leads:
            row = dict(lead)
            row["siret"] = "\t" + row.get("siret", "")
            row["siren"] = "\t" + row.get("siren", "")
            writer.writerow(row)

    logger.info(f"[SIRENE] CSV exporté : {filepath} ({len(leads)} lignes)")
    return str(filepath)


# ═══════════════════════════════════════════════════════════════
#  MODE DÉMO
# ═══════════════════════════════════════════════════════════════

def generate_demo_leads() -> list[dict]:
    """Leads fictifs pour tester le pipeline sans appel API."""
    logger.info("[SIRENE] Mode DÉMO activé.")

    demo_data = [
        {"nom_legal": "LE BOUILLON CHARTIER", "siren": "552032534", "siret": "55203253400019",
         "adresse": "7 Rue du Faubourg Montmartre", "code_postal": "75009", "ville": "Paris",
         "dirigeant": "Pierre Martin (Gérant)", "tranche_code": "21", "tranche_effectif": "50 à 99 salariés",
         "date_creation": "1896-01-01", "naf": "56.10A"},
        {"nom_legal": "BRASSERIE LIPP", "siren": "312456789", "siret": "31245678900012",
         "adresse": "151 Boulevard Saint-Germain", "code_postal": "75006", "ville": "Paris",
         "dirigeant": "Claude Durand (Président)", "tranche_code": "12", "tranche_effectif": "20 à 49 salariés",
         "date_creation": "1880-05-15", "naf": "56.10A"},
        {"nom_legal": "BIG MAMMA - PINK MAMMA", "siren": "821345678", "siret": "82134567800023",
         "adresse": "20 Bis Rue de Douai", "code_postal": "75009", "ville": "Paris",
         "dirigeant": "Tigrane Seydoux (Président)", "tranche_code": "12", "tranche_effectif": "20 à 49 salariés",
         "date_creation": "2015-06-01", "naf": "56.10A"},
        {"nom_legal": "PHO 14", "siren": "412567890", "siret": "41256789000034",
         "adresse": "129 Avenue de Choisy", "code_postal": "75013", "ville": "Paris",
         "dirigeant": "Linh Nguyen (Gérant)", "tranche_code": "03", "tranche_effectif": "6 à 9 salariés",
         "date_creation": "1998-03-20", "naf": "56.10A"},
        {"nom_legal": "LE COMPTOIR DU PANTHÉON", "siren": "523678901", "siret": "52367890100045",
         "adresse": "5 Rue Soufflot", "code_postal": "75005", "ville": "Paris",
         "dirigeant": "Marie Lefebvre (Gérant)", "tranche_code": "11", "tranche_effectif": "10 à 19 salariés",
         "date_creation": "2005-09-12", "naf": "56.10A"},
        {"nom_legal": "CHEZ JANOU", "siren": "389012345", "siret": "38901234500056",
         "adresse": "2 Rue Roger Verlomme", "code_postal": "75003", "ville": "Paris",
         "dirigeant": "Sophie Bernard (Gérant)", "tranche_code": "11", "tranche_effectif": "10 à 19 salariés",
         "date_creation": "1992-04-08", "naf": "56.10A"},
        {"nom_legal": "KOJI RAMEN", "siren": "901234567", "siret": "90123456700067",
         "adresse": "44 Rue des Petites Écuries", "code_postal": "75010", "ville": "Paris",
         "dirigeant": "Kenji Tanaka (Gérant)", "tranche_code": "03", "tranche_effectif": "6 à 9 salariés",
         "date_creation": "2019-11-30", "naf": "56.10A"},
        {"nom_legal": "LE RELAIS DE L'ENTRECÔTE", "siren": "678901234", "siret": "67890123400078",
         "adresse": "20 Rue Marbeuf", "code_postal": "75008", "ville": "Paris",
         "dirigeant": "François Dubois (Président)", "tranche_code": "12", "tranche_effectif": "20 à 49 salariés",
         "date_creation": "1959-02-14", "naf": "56.10A"},
        {"nom_legal": "SMASH BURGERS RÉPUBLIQUE", "siren": "912345678", "siret": "91234567800089",
         "adresse": "15 Rue Oberkampf", "code_postal": "75011", "ville": "Paris",
         "dirigeant": "Julien Moreau (Gérant)", "tranche_code": "03", "tranche_effectif": "6 à 9 salariés",
         "date_creation": "2022-01-15", "naf": "56.10A"},
        {"nom_legal": "DAR YEMA - CUISINE LIBANAISE", "siren": "834567890", "siret": "83456789000090",
         "adresse": "8 Rue de Lancry", "code_postal": "75010", "ville": "Paris",
         "dirigeant": "Nadia Khoury (Gérant)", "tranche_code": "03", "tranche_effectif": "6 à 9 salariés",
         "date_creation": "2020-07-22", "naf": "56.10A"},
        {"nom_legal": "L'AMBROISIE", "siren": "345678901", "siret": "34567890100101",
         "adresse": "9 Place des Vosges", "code_postal": "75004", "ville": "Paris",
         "dirigeant": "Bernard Pacaud (Président)", "tranche_code": "11", "tranche_effectif": "10 à 19 salariés",
         "date_creation": "1986-10-01", "naf": "56.10A"},
        {"nom_legal": "LE GRAND VÉFOUR", "siren": "456789012", "siret": "45678901200112",
         "adresse": "17 Rue de Beaujolais", "code_postal": "75001", "ville": "Paris",
         "dirigeant": "Guy Martin (Président)", "tranche_code": "11", "tranche_effectif": "10 à 19 salariés",
         "date_creation": "1784-01-01", "naf": "56.10A"},
    ]

    logger.info(f"[SIRENE] {len(demo_data)} leads démo générés.")
    return demo_data


# ─── Point d'entrée ────────────────────────────────────────
def run(demo: bool = False) -> str:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logger.info("=" * 60)
    logger.info("MODULE 1 — Sourcing Entreprises")
    logger.info("=" * 60)

    if demo:
        leads = generate_demo_leads()
    else:
        leads = fetch_restaurants()
        if not leads:
            logger.warning("[SIRENE] API indisponible. Basculement en mode démo.")
            leads = generate_demo_leads()

    csv_path = save_to_csv(leads)
    logger.info(f"[MODULE 1] Terminé. {len(leads)} leads → {csv_path}")
    return csv_path


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true", help="Utiliser des données démo")
    args = parser.parse_args()
    run(demo=args.demo)
