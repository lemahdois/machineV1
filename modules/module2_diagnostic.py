"""
Module 2 — Diagnostic Web (Google Maps)
========================================
Pour chaque lead du CSV SIRENE :
  1. Recherche sur Google Maps (Nom + Adresse)
  2. Extrait : note, nb avis, présence site web
  3. Marque 'GOLD' si pas de site web ET note > 4.2
  4. Récupère les URLs des 3 dernières photos « Menu »
  5. Délais aléatoires anti-blocage

⚠️  IMPORTANT — Choix d'implémentation :
  - Mode "playwright" : scraping direct (risque de blocage, ToS Google)
  - Mode "places_api" : Google Places API (recommandé en production, nécessite clé API)

Ce module fournit les DEUX implémentations. En production, privilégiez
l'API Places (clé gratuite jusqu'à ~300$/mois de crédits).

Sortie : leads_enriched.csv
"""

import csv
import json
import time
import random
import asyncio
import logging
import re
from typing import Optional
from pathlib import Path

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import (
    LEADS_SIRENE_CSV, LEADS_ENRICHED_CSV,
    DELAY_MIN_SECONDS, DELAY_MAX_SECONDS,
    NOTE_GOLD_MIN, AVIS_MIN
)

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════
#  MODE 1 : PLAYWRIGHT (scraping — zéro crédit)
# ═══════════════════════════════════════════════════════════════

async def scrape_google_maps_playwright(leads: list[dict]) -> list[dict]:
    """
    Scrape Google Maps via Playwright pour chaque lead.
    Ajoute : note_google, nb_avis, site_web, statut_gold, photos_menu
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.error("Playwright non installé. pip install playwright && playwright install chromium")
        return _fallback_enrichment(leads)

    enriched = []

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"]
        )
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1920, "height": 1080},
            locale="fr-FR",
        )
        page = await context.new_page()

        for i, lead in enumerate(leads):
            query = f"{lead['nom_legal']} {lead['adresse']} {lead['ville']}"
            logger.info(f"[MAPS] ({i+1}/{len(leads)}) Recherche : {query[:60]}…")

            try:
                result = await _scrape_single(page, query)
                lead.update(result)
            except Exception as e:
                logger.warning(f"[MAPS] Erreur scraping {lead['nom_legal']}: {e}")
                lead.update(_empty_maps_data())

            # Qualification GOLD
            lead["statut"] = _qualify_lead(lead)
            enriched.append(lead)

            # Délai aléatoire anti-blocage
            delay = random.uniform(DELAY_MIN_SECONDS, DELAY_MAX_SECONDS)
            logger.debug(f"[MAPS] Pause de {delay:.1f}s…")
            await asyncio.sleep(delay)

        await browser.close()

    return enriched


async def _scrape_single(page, query: str) -> dict:
    """Scrape les données d'un seul restaurant sur Google Maps."""
    search_url = f"https://www.google.com/maps/search/{requests_quote(query)}"
    await page.goto(search_url, wait_until="networkidle", timeout=15000)
    await page.wait_for_timeout(2000)

    # Accepter les cookies si le popup apparaît
    try:
        consent = page.locator("button:has-text('Tout accepter')")
        if await consent.is_visible(timeout=2000):
            await consent.click()
            await page.wait_for_timeout(1000)
    except Exception:
        pass

    # Cliquer sur le premier résultat si liste
    try:
        first_result = page.locator('[role="feed"] > div').first
        if await first_result.is_visible(timeout=3000):
            await first_result.click()
            await page.wait_for_timeout(2000)
    except Exception:
        pass

    data = {}

    # ── Note Google ──
    try:
        rating_el = page.locator('div.F7nice span[aria-hidden="true"]').first
        rating_text = await rating_el.text_content(timeout=3000)
        data["note_google"] = float(rating_text.replace(",", "."))
    except Exception:
        data["note_google"] = 0.0

    # ── Nombre d'avis ──
    try:
        reviews_el = page.locator('div.F7nice span[aria-label*="avis"]').first
        reviews_text = await reviews_el.text_content(timeout=3000)
        nb = re.sub(r"[^\d]", "", reviews_text)
        data["nb_avis"] = int(nb) if nb else 0
    except Exception:
        data["nb_avis"] = 0

    # ── Site Web ──
    try:
        website_el = page.locator('a[data-item-id="authority"]').first
        if await website_el.is_visible(timeout=2000):
            data["site_web"] = await website_el.get_attribute("href") or ""
        else:
            data["site_web"] = ""
    except Exception:
        data["site_web"] = ""

    # ── Photos Menu ──
    data["photos_menu"] = await _extract_menu_photos(page)

    return data


async def _extract_menu_photos(page) -> str:
    """Tente d'extraire les URLs des photos tagguées 'Menu'."""
    photos = []
    try:
        # Cliquer sur l'onglet photos
        photos_tab = page.locator('button[aria-label*="Photos"]').first
        if await photos_tab.is_visible(timeout=2000):
            await photos_tab.click()
            await page.wait_for_timeout(1500)

            # Chercher l'onglet "Menu" dans les catégories de photos
            menu_tab = page.locator('button:has-text("Menu")').first
            if await menu_tab.is_visible(timeout=2000):
                await menu_tab.click()
                await page.wait_for_timeout(1500)

            # Récupérer les 3 premières images
            images = page.locator('div[role="img"], img[src*="googleusercontent"]')
            count = min(await images.count(), 3)
            for j in range(count):
                img = images.nth(j)
                src = await img.get_attribute("style") or await img.get_attribute("src") or ""
                url_match = re.search(r'url\(["\']?(https?://[^"\')\s]+)', src)
                if url_match:
                    photos.append(url_match.group(1))
                elif src.startswith("http"):
                    photos.append(src)

            # Revenir en arrière
            await page.go_back()
            await page.wait_for_timeout(1000)

    except Exception as e:
        logger.debug(f"[MAPS] Photos menu non récupérées: {e}")

    return json.dumps(photos[:3])


def requests_quote(text: str) -> str:
    """URL-encode une chaîne."""
    from urllib.parse import quote_plus
    return quote_plus(text)


# ═══════════════════════════════════════════════════════════════
#  MODE 2 : GOOGLE PLACES API (recommandé en production)
# ═══════════════════════════════════════════════════════════════

def enrich_via_places_api(leads: list[dict], api_key: str) -> list[dict]:
    """
    Utilise l'API Google Places (Text Search + Details) pour enrichir.
    Plus fiable et conforme aux ToS. Nécessite une clé API.
    """
    import requests

    enriched = []
    for i, lead in enumerate(leads):
        query = f"{lead['nom_legal']} restaurant {lead['adresse']} Paris"
        logger.info(f"[PLACES API] ({i+1}/{len(leads)}) {query[:50]}…")

        try:
            # Étape 1 : Text Search pour trouver le place_id
            search_resp = requests.get(
                "https://maps.googleapis.com/maps/api/place/textsearch/json",
                params={"query": query, "key": api_key, "language": "fr"},
                timeout=10
            )
            search_data = search_resp.json()
            results = search_data.get("results", [])

            if not results:
                lead.update(_empty_maps_data())
                lead["statut"] = "NO_MATCH"
                enriched.append(lead)
                continue

            place = results[0]
            place_id = place["place_id"]

            # Étape 2 : Place Details
            detail_resp = requests.get(
                "https://maps.googleapis.com/maps/api/place/details/json",
                params={
                    "place_id": place_id,
                    "fields": "rating,user_ratings_total,website,photos",
                    "key": api_key,
                    "language": "fr"
                },
                timeout=10
            )
            detail = detail_resp.json().get("result", {})

            lead["note_google"] = detail.get("rating", 0.0)
            lead["nb_avis"] = detail.get("user_ratings_total", 0)
            lead["site_web"] = detail.get("website", "")

            # Photos (pas de filtre "menu" direct via l'API)
            photos = detail.get("photos", [])[:3]
            photo_urls = []
            for ph in photos:
                ref = ph.get("photo_reference", "")
                if ref:
                    url = (f"https://maps.googleapis.com/maps/api/place/photo"
                           f"?maxwidth=800&photo_reference={ref}&key={api_key}")
                    photo_urls.append(url)
            lead["photos_menu"] = json.dumps(photo_urls)

        except Exception as e:
            logger.warning(f"[PLACES API] Erreur: {e}")
            lead.update(_empty_maps_data())

        lead["statut"] = _qualify_lead(lead)
        enriched.append(lead)
        time.sleep(0.3)

    return enriched


# ═══════════════════════════════════════════════════════════════
#  UTILITAIRES COMMUNS
# ═══════════════════════════════════════════════════════════════

def _empty_maps_data() -> dict:
    return {
        "note_google": 0.0,
        "nb_avis": 0,
        "site_web": "",
        "photos_menu": "[]",
    }


def _qualify_lead(lead: dict) -> str:
    """
    Logique de qualification :
      GOLD  = pas de site web + note ≥ 4.2 + nb avis ≥ 10
      SILVER = pas de site web + note ≥ 3.5
      BRONZE = a un site web mais note ≥ 4.0
      SKIP   = reste
    """
    note = float(lead.get("note_google", 0))
    nb = int(lead.get("nb_avis", 0))
    site = lead.get("site_web", "").strip()

    if not site and note >= NOTE_GOLD_MIN and nb >= AVIS_MIN:
        return "GOLD"
    elif not site and note >= 3.5:
        return "SILVER"
    elif site and note >= 4.0:
        return "BRONZE"
    else:
        return "SKIP"


def _fallback_enrichment(leads: list[dict]) -> list[dict]:
    """Fallback si Playwright n'est pas dispo : marque tout comme à enrichir."""
    logger.warning("[MAPS] Fallback : pas de scraping, données maps vides.")
    for lead in leads:
        lead.update(_empty_maps_data())
        lead["statut"] = "A_ENRICHIR"
    return leads


def load_leads(filepath=LEADS_SIRENE_CSV) -> list[dict]:
    """Charge les leads depuis le CSV SIRENE."""
    with open(filepath, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save_enriched(leads: list[dict], filepath=LEADS_ENRICHED_CSV) -> str:
    """Sauvegarde le CSV enrichi."""
    if not leads:
        return ""

    fieldnames = list(leads[0].keys())
    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(leads)

    gold_count = sum(1 for l in leads if l.get("statut") == "GOLD")
    logger.info(f"[MAPS] CSV enrichi : {filepath}")
    logger.info(f"[MAPS] {gold_count} leads GOLD / {len(leads)} total")
    return str(filepath)


# ─── Point d'entrée ────────────────────────────────────────
def run(mode: str = "playwright", places_api_key: str = "", demo: bool = False) -> str:
    """
    Exécute le Module 2.
    mode = "playwright" | "places_api" | "demo"
    """
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logger.info("=" * 60)
    logger.info(f"MODULE 2 — Diagnostic Web Google Maps (mode: {mode})")
    logger.info("=" * 60)

    leads = load_leads()
    logger.info(f"[MAPS] {len(leads)} leads chargés depuis SIRENE.")

    if demo or mode == "demo":
        enriched = _demo_enrichment(leads)
    elif mode == "places_api" and places_api_key:
        enriched = enrich_via_places_api(leads, places_api_key)
    else:
        enriched = asyncio.run(scrape_google_maps_playwright(leads))

    csv_path = save_enriched(enriched)
    return csv_path


def _demo_enrichment(leads: list[dict]) -> list[dict]:
    """Enrichissement simulé pour tester le pipeline."""
    import random
    logger.info("[MAPS] Mode DÉMO — enrichissement simulé.")

    demo_profiles = {
        "LE BOUILLON CHARTIER": {"note_google": 4.3, "nb_avis": 18500, "site_web": ""},
        "BRASSERIE LIPP": {"note_google": 4.0, "nb_avis": 5200, "site_web": "https://brasserielipp.fr"},
        "BIG MAMMA - PINK MAMMA": {"note_google": 4.4, "nb_avis": 12300, "site_web": "https://bigmammagroup.com"},
        "PHO 14": {"note_google": 4.3, "nb_avis": 3800, "site_web": ""},
        "LE COMPTOIR DU PANTHÉON": {"note_google": 4.1, "nb_avis": 2100, "site_web": ""},
        "CHEZ JANOU": {"note_google": 4.5, "nb_avis": 6700, "site_web": ""},
        "KOJI RAMEN": {"note_google": 4.6, "nb_avis": 1400, "site_web": ""},
        "LE RELAIS DE L'ENTRECÔTE": {"note_google": 4.2, "nb_avis": 9800, "site_web": ""},
        "SMASH BURGERS RÉPUBLIQUE": {"note_google": 4.4, "nb_avis": 890, "site_web": ""},
        "DAR YEMA - CUISINE LIBANAISE": {"note_google": 4.7, "nb_avis": 620, "site_web": ""},
        "L'AMBROISIE": {"note_google": 4.8, "nb_avis": 1100, "site_web": "https://ambroisie-paris.com"},
        "LE GRAND VÉFOUR": {"note_google": 4.5, "nb_avis": 2300, "site_web": ""},
    }

    enriched = []
    for lead in leads:
        nom = lead.get("nom_legal", "")
        profile = demo_profiles.get(nom, {
            "note_google": round(random.uniform(3.5, 4.8), 1),
            "nb_avis": random.randint(50, 5000),
            "site_web": "" if random.random() > 0.3 else "https://example.com",
        })
        lead.update(profile)
        lead["photos_menu"] = json.dumps([])
        lead["statut"] = _qualify_lead(lead)
        enriched.append(lead)

        logger.info(f"[MAPS] {nom[:35]:35s} → {profile['note_google']}★ "
                     f"({profile['nb_avis']} avis) | Site: {'✅' if profile['site_web'] else '❌'} "
                     f"→ {lead['statut']}")

    return enriched


if __name__ == "__main__":
    run()
