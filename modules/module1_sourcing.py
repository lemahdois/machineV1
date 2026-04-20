"""
Module 1 — Sourcing Légal & Financier
======================================
Interroge l'API Recherche Entreprises (data.gouv.fr) pour lister
tous les restaurants (NAF 56.10A) actifs à Paris avec > 5 salariés.

Sortie : leads_sirene.csv
Colonnes : nom_legal, siret, siren, adresse, code_postal, ville,
           dirigeant, tranche_effectif, date_creation, naf
"""

import csv
import time
import logging
import requests
from typing import Optional

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import (
    SIRENE_SEARCH_ENDPOINT, NAF_RESTAURANT, DEPARTEMENT_PARIS,
    TRANCHES_VALIDES, LEADS_SIRENE_CSV
)

logger = logging.getLogger(__name__)


def _decode_tranche(code: str) -> str:
    """Convertit le code tranche INSEE en texte lisible.
    Utilise 'à' au lieu de '-' pour éviter qu'Excel interprète '6-9' comme une date.
    """
    mapping = {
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
    return mapping.get(code, f"Code {code}")


def fetch_restaurants(
    naf: str = NAF_RESTAURANT,
    departement: str = DEPARTEMENT_PARIS,
    page_size: int = 25,
    max_retries: int = 5,
) -> list[dict]:
    """
    Interroge l'API Recherche Entreprises.
    Docs : https://recherche-entreprises.api.gouv.fr/docs/
    Limite : 7 requêtes/seconde.
    S'arrête automatiquement quand il n'y a plus de résultats.
    """
    leads = []
    page = 1
    total_pages = None
    consecutive_errors = 0

    while True:
        # Arrêt si on a dépassé le nombre total de pages connu
        if total_pages is not None and page > total_pages:
            logger.info(f"[SIRENE] Toutes les pages parcourues ({total_pages}).")
            break

        params = {
            "activite_principale": naf,
            "departement": departement,
            "etat_administratif": "A",
            "page": page,
            "per_page": page_size,
        }

        logger.info(f"[SIRENE] Page {page}{f'/{total_pages}' if total_pages else ''} — requête en cours…")

        success = False
        end_reached = False

        for attempt in range(1, max_retries + 1):
            try:
                resp = requests.get(SIRENE_SEARCH_ENDPOINT, params=params, timeout=30)

                # 400 = page hors limites → fin normale des résultats
                if resp.status_code == 400:
                    logger.info(f"[SIRENE] Page {page} hors limites (400). Fin des résultats.")
                    end_reached = True
                    break

                # 429 = rate limit → attendre et réessayer
                if resp.status_code == 429:
                    retry_after = resp.headers.get("Retry-After", "")
                    try:
                        wait = int(retry_after) + 1
                    except (ValueError, TypeError):
                        wait = 15 * attempt
                    logger.warning(
                        f"[SIRENE] 429 Rate Limit — pause de {wait}s "
                        f"(tentative {attempt}/{max_retries})…"
                    )
                    time.sleep(wait)
                    continue

                resp.raise_for_status()
                success = True
                consecutive_errors = 0
                break

            except requests.ConnectionError as e:
                logger.warning(f"[SIRENE] Erreur connexion page {page} (tentative {attempt}/{max_retries}): {e}")
                if attempt < max_retries:
                    wait = 10 * attempt
                    logger.info(f"[SIRENE] Nouvelle tentative dans {wait}s…")
                    time.sleep(wait)

            except requests.RequestException as e:
                logger.warning(f"[SIRENE] Erreur page {page} (tentative {attempt}/{max_retries}): {e}")
                if attempt < max_retries:
                    wait = 5 * attempt
                    logger.info(f"[SIRENE] Nouvelle tentative dans {wait}s…")
                    time.sleep(wait)

        # Fin des résultats détectée (400)
        if end_reached:
            break

        if not success:
            consecutive_errors += 1
            logger.error(f"[SIRENE] Page {page} abandonnée après {max_retries} tentatives.")
            if consecutive_errors >= 3:
                logger.error("[SIRENE] 3 pages consécutives en erreur. Arrêt.")
                break
            page += 1
            continue

        data = resp.json()
        results = data.get("results", [])

        if not results:
            logger.info(f"[SIRENE] Fin des résultats à la page {page}.")
            break

        for entreprise in results:
            lead = _parse_entreprise(entreprise)
            if lead is None:
                continue
            # Filtre 1 : tranche effectif > 5 salariés
            if lead["tranche_code"] not in TRANCHES_VALIDES:
                continue
            # Filtre 2 : uniquement Paris intra-muros (code postal 75xxx)
            if not lead["code_postal"].startswith("75"):
                continue
            leads.append(lead)

        total = data.get("total_results", 0)
        total_pages = (total // page_size) + 1
        logger.info(f"[SIRENE] Page {page}/{total_pages} — "
                     f"{len(leads)} leads qualifiés cumulés.")

        page += 1
        time.sleep(0.5)

    logger.info(f"[SIRENE] Total : {len(leads)} leads qualifiés "
                f"(Paris 75xxx, > 5 salariés, actifs).")
    return leads


def _parse_entreprise(ent: dict) -> Optional[dict]:
    """Parse un résultat de l'API en lead structuré."""
    try:
        nom_legal = ent.get("nom_complet", "").strip().upper()
        siren = str(ent.get("siren", ""))

        siege = ent.get("siege", {}) or {}
        siret = str(siege.get("siret", ""))
        adresse = siege.get("adresse", "") or ""
        code_postal = str(siege.get("code_postal", "") or "")
        commune = siege.get("commune", "") or ""
        tranche_code = siege.get("tranche_effectif_salarie", "00") or "00"
        date_creation = siege.get("date_creation", "") or ""
        naf = siege.get("activite_principale", "") or ""

        dirigeants = ent.get("dirigeants", []) or []
        dirigeant = _format_dirigeant(dirigeants)

        return {
            "nom_legal": nom_legal,
            "siren": siren,
            "siret": siret,
            "adresse": adresse or _build_adresse(siege),
            "code_postal": code_postal,
            "ville": commune or "Paris",
            "dirigeant": dirigeant,
            "tranche_code": tranche_code,
            "tranche_effectif": _decode_tranche(tranche_code),
            "date_creation": date_creation,
            "naf": naf,
        }
    except Exception as e:
        logger.warning(f"[SIRENE] Parse erreur: {e}")
        return None


def _build_adresse(siege: dict) -> str:
    """Reconstruit l'adresse à partir des composants."""
    parts = [
        siege.get("numero_voie", ""),
        siege.get("type_voie", ""),
        siege.get("libelle_voie", ""),
    ]
    return " ".join(p for p in parts if p).strip()


def _format_dirigeant(dirigeants: list) -> str:
    """Extrait le premier dirigeant (président / gérant)."""
    if not dirigeants:
        return "Non renseigné"

    for d in dirigeants:
        qualite = d.get("qualite", "") or ""
        qualite_lower = qualite.lower()
        nom = d.get("nom", "") or ""
        prenom = d.get("prenom", "") or ""
        if any(k in qualite_lower for k in ["président", "gérant", "directeur"]):
            return f"{prenom} {nom}".strip() or "Non renseigné"

    d = dirigeants[0]
    nom = d.get("nom", "") or ""
    prenom = d.get("prenom", "") or ""
    qualite = d.get("qualite", "") or ""
    label = f"{prenom} {nom}".strip()
    if qualite:
        label += f" ({qualite})"
    return label or "Non renseigné"


def save_to_csv(leads: list[dict], filepath=LEADS_SIRENE_CSV) -> str:
    """Exporte les leads dans un CSV propre.
    SIRET et SIREN sont formatés pour qu'Excel les affiche en texte.
    """
    if not leads:
        logger.warning("[SIRENE] Aucun lead à exporter.")
        return ""

    fieldnames = [
        "nom_legal", "siren", "siret", "adresse", "code_postal",
        "ville", "dirigeant", "tranche_effectif", "date_creation", "naf"
    ]

    # utf-8-sig ajoute le BOM pour qu'Excel détecte l'encodage correctement
    with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for lead in leads:
            row = dict(lead)
            # Force Excel à traiter comme texte (pas de notation scientifique)
            row["siret"] = "\t" + row["siret"]
            row["siren"] = "\t" + row["siren"]
            writer.writerow(row)

    logger.info(f"[SIRENE] CSV exporté : {filepath} ({len(leads)} lignes)")
    return str(filepath)


# ═══════════════════════════════════════════════════════════════
#  MODE DÉMO
# ═══════════════════════════════════════════════════════════════

def generate_demo_leads() -> list[dict]:
    """Génère des leads réalistes pour tester le pipeline complet."""
    logger.info("[SIRENE] Mode DÉMO activé — génération de données simulées.")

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
    logger.info("MODULE 1 — Sourcing SIRENE (NAF 56.10A, Paris, > 5 sal.)")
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
