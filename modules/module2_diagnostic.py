"""
Module 2 — Diagnostic Web
==========================
Pour chaque lead du CSV SIRENE, détecte si l'entreprise a un site web
avec une cascade à coût zéro :

  A. Heuristique domaine   — DNS + HTTP direct sur variantes du nom
  B. DuckDuckGo HTML scrape — recherche "{nom} {ville}"
  C. Google Maps scraping   — uniquement sur les cibles SANS site
                              (note, avis, téléphone, photos)

Option (désactivée par défaut) :
  D. Google Places API     — plus fiable mais payant (~0,017 €/req)

Sorties :
  data/leads_enriched.csv  — tous les leads avec flag has_website
  data/leads_cibles.csv    — uniquement has_website=False (cibles M3)
  data/diagnostic_cache.json — cache persistant (TTL 30j)
"""

import csv
import json
import time
import random
import asyncio
import logging
import re
import socket
import unicodedata
from pathlib import Path
from datetime import datetime, timedelta
from typing import Optional, Callable
from urllib.parse import urlparse, unquote, parse_qs
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import (
    LEADS_SIRENE_CSV, LEADS_ENRICHED_CSV, LEADS_CIBLES_CSV,
    DIAGNOSTIC_CACHE_JSON,
    DELAY_MIN_SECONDS, DELAY_MAX_SECONDS,
    NOTE_GOLD_MIN, AVIS_MIN,
)

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════
#  RÉFÉRENTIELS
# ═══════════════════════════════════════════════════════════════

NAF_METIERS_BOUCHE = {
    # Restauration
    "56.10A": "Restauration traditionnelle",
    "56.10B": "Cafétérias et libres-services",
    "56.10C": "Restauration rapide",
    "56.21Z": "Services de traiteurs",
    "56.30Z": "Débits de boissons (bars, cafés)",
    # Boulangerie / Pâtisserie
    "10.71B": "Cuisson produits de boulangerie",
    "10.71C": "Boulangerie-pâtisserie artisanale",
    "10.71D": "Pâtisserie artisanale",
    "47.24Z": "Commerce boulangerie-pâtisserie",
    # Boucherie / Charcuterie
    "10.13A": "Préparation industrielle charcuterie",
    "10.13B": "Charcuterie artisanale",
    "47.22Z": "Boucheries, charcuteries",
    # Poissonnerie
    "47.23Z": "Commerce poissons, crustacés, mollusques",
    # Fromagerie / Crèmerie
    "10.51C": "Fromagerie",
    "47.29Z": "Autres commerces alimentaires spécialisés",
    # Caviste
    "47.25Z": "Commerce de boissons",
    # Glacier / Confiserie / Chocolat
    "10.52Z": "Fabrication de glaces et sorbets",
    "10.82Z": "Cacao, chocolat, confiserie",
    # Fruits et légumes
    "47.21Z": "Commerce fruits et légumes",
}

# Domaines à exclure des résultats de recherche (annuaires, réseaux, agrégateurs)
ANNUAIRES_EXCLUS = (
    "tripadvisor.", "pagesjaunes.fr", "118712.fr", "118000.fr",
    "thefork.", "lafourchette.", "yelp.", "opentable.", "resy.",
    "facebook.com", "instagram.com", "linkedin.com", "twitter.com",
    "x.com", "tiktok.com", "youtube.com", "pinterest.",
    "google.com/maps", "maps.google.", "google.com/search",
    "bing.com", "yahoo.", "duckduckgo.com", "qwant.",
    "pappers.", "societe.com", "infogreffe.fr", "bodacc.fr",
    "sortiraparis.", "parisbouge.com", "timeout.com", "lebonbon.fr",
    "restoparis.", "restaurantduweb.fr", "tf1info.fr", "lefigaro.fr",
    "wikipedia.org", "wikidata.org", "wikivoyage.org",
    "booking.com", "airbnb.", "expedia.",
    "doctolib.", "allodocteurs.", "pagespro.fr",
    "sedo.com", "afternic.com", "bodis.com", "dan.com",
)

# Marqueurs de parking / squatting de domaine
PARKING_MARKERS = (
    "this domain is for sale", "ce domaine est à vendre",
    "buy this domain", "acheter ce domaine",
    "domain for sale", "domain name for sale",
    "under construction", "en construction", "coming soon", "bientôt disponible",
    "parked domain", "parked free", "courtesy of godaddy",
    "sedo.com", "afternic.com", "bodis.com", "dan.com",
    "website coming soon", "site en cours", "site en construction",
    "error 404", "page not found", "nothing here yet",
)

# Mots-clés métier pour valider qu'une page est bien celle de l'entreprise
MOTS_CLES_METIER = (
    "restaurant", "brasserie", "bistrot", "bistro", "café", "bar",
    "menu", "carte", "réservation", "reservation", "reserver",
    "boulangerie", "pâtisserie", "patisserie", "viennoiserie",
    "boucherie", "charcuterie", "fromagerie", "poissonnerie",
    "traiteur", "caviste", "cave", "chocolat", "glacier",
    "cuisine", "chef", "table", "horaires", "ouvert",
)

# Articles/particules à ignorer dans les tokens
ARTICLES = {"l", "le", "la", "les", "du", "de", "des", "au", "aux", "a", "à", "et",
            "chez", "maison", "ma", "mon", "mes",
            "sarl", "sas", "sasu", "eurl", "snc", "sci", "ei", "scs", "scp"}

# Mots génériques de secteur à retirer du slug (pour garder l'enseigne)
MOTS_SECTEUR = {
    "restaurant", "brasserie", "bistrot", "bistro", "cafe", "café", "bar",
    "boulangerie", "patisserie", "pâtisserie", "viennoiserie",
    "boucherie", "charcuterie", "traiteur", "fromagerie",
    "poissonnerie", "cave", "caviste", "chocolat", "chocolatier",
    "glacier", "pizzeria", "pizza", "creperie", "crêperie", "kebab",
    "burger", "sushi", "ramen", "grill",
    "cuisine", "saveurs", "gourmet", "gourmand", "gourmande",
}


# ═══════════════════════════════════════════════════════════════
#  CACHE
# ═══════════════════════════════════════════════════════════════

_CACHE_TTL_DAYS = 30


def _load_cache() -> dict:
    """Charge le cache JSON ou retourne un dict vide."""
    try:
        if DIAGNOSTIC_CACHE_JSON.exists():
            with open(DIAGNOSTIC_CACHE_JSON, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"[cache] lecture impossible: {e}")
    return {"version": 1, "leads": {}}


def _save_cache(cache: dict):
    """Persiste le cache."""
    try:
        DIAGNOSTIC_CACHE_JSON.parent.mkdir(parents=True, exist_ok=True)
        with open(DIAGNOSTIC_CACHE_JSON, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning(f"[cache] écriture impossible: {e}")


def _cache_key(lead: dict) -> str:
    """Clé de cache = SIRET (stable et unique)."""
    return str(lead.get("siret", "")).strip()


def _cache_get(cache: dict, key: str) -> Optional[dict]:
    """Retourne l'entrée si présente et fraîche (< TTL)."""
    if not key:
        return None
    entry = cache.get("leads", {}).get(key)
    if not entry:
        return None
    try:
        ts = datetime.fromisoformat(entry.get("ts", ""))
        if datetime.now() - ts < timedelta(days=_CACHE_TTL_DAYS):
            return entry
    except Exception:
        pass
    return None


def _cache_put(cache: dict, key: str, data: dict):
    """Enregistre une entrée avec timestamp."""
    if not key:
        return
    cache.setdefault("leads", {})[key] = {**data, "ts": datetime.now().isoformat()}


# ═══════════════════════════════════════════════════════════════
#  SLUGIFY + CANDIDATS DOMAINES (Niveau A)
# ═══════════════════════════════════════════════════════════════

def _strip_accents(s: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", s)
        if unicodedata.category(c) != "Mn"
    )


def slugify(nom: str) -> str:
    """Normalise un nom d'entreprise en slug (minuscules, sans accents, sans forme juridique)."""
    if not nom:
        return ""
    s = _strip_accents(nom.lower())
    # Nettoie ponctuation en gardant lettres/chiffres/espaces
    s = re.sub(r"[^a-z0-9\s-]", " ", s)
    # Split en tokens et filtre articles/forme juridique/mots secteur
    tokens = [t for t in re.split(r"[\s-]+", s) if t]
    tokens = [t for t in tokens if t not in ARTICLES and t not in MOTS_SECTEUR]
    # Retire tokens trop courts (1 lettre)
    tokens = [t for t in tokens if len(t) > 1]
    return "-".join(tokens)


def generate_domain_candidates(nom: str, ville: str = "") -> list[str]:
    """
    Génère une liste de domaines candidats pour un nom d'entreprise.
    Ex. 'Chez Janou' → ['chezjanou.fr', 'chez-janou.fr', 'chezjanou.com', ...]
    """
    slug = slugify(nom)
    if not slug or len(slug) < 3:
        return []

    tokens = slug.split("-")
    base = slug.replace("-", "")

    variants = set()
    variants.add(slug)
    variants.add(base)
    if len(tokens) > 1:
        variants.add(tokens[0])            # premier mot seul
        variants.add(tokens[-1])           # dernier mot seul
        variants.add(f"{tokens[0]}{tokens[-1]}")   # premier+dernier collés
    if ville:
        ville_slug = slugify(ville)
        if ville_slug:
            variants.add(f"{slug}-{ville_slug}")
            variants.add(f"{base}{ville_slug.replace('-', '')}")

    # Filtre : éviter les variantes trop courtes
    variants = {v for v in variants if v and len(v) >= 4}

    tlds = ["fr", "com", "paris", "restaurant", "cafe", "bistro"]
    candidates = []
    for v in variants:
        for tld in tlds:
            candidates.append(f"{v}.{tld}")

    # Dédupe en conservant l'ordre, cap à 18 pour limiter le coût
    seen = set()
    out = []
    for c in candidates:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out[:18]


# ═══════════════════════════════════════════════════════════════
#  VÉRIFICATION DOMAINE (DNS + HTTP)
# ═══════════════════════════════════════════════════════════════

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

_HTTP_HEADERS = {
    "User-Agent": _UA,
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "fr,en;q=0.5",
}


def _resolves(domain: str, timeout: float = 2.0) -> bool:
    """DNS lookup rapide."""
    try:
        old_to = socket.getdefaulttimeout()
        socket.setdefaulttimeout(timeout)
        socket.gethostbyname(domain)
        return True
    except (socket.gaierror, socket.timeout, OSError):
        return False
    finally:
        try:
            socket.setdefaulttimeout(old_to)
        except Exception:
            pass


def _fetch(url: str, timeout: float = 5.0) -> Optional[tuple[int, str]]:
    """HTTP GET court. Retourne (status, html) ou None."""
    try:
        resp = requests.get(url, headers=_HTTP_HEADERS, timeout=timeout,
                            allow_redirects=True, stream=True)
        # Lit max 15 KB
        content = resp.raw.read(15000, decode_content=True)
        try:
            text = content.decode(resp.encoding or "utf-8", errors="replace")
        except Exception:
            text = content.decode("utf-8", errors="replace")
        return resp.status_code, text
    except requests.RequestException:
        return None


def _is_parking_or_empty(html: str) -> bool:
    """Détecte parking page / coming soon / site vide."""
    if not html or len(html) < 300:
        return True
    lower = html.lower()
    if any(m in lower for m in PARKING_MARKERS):
        return True
    # Titre vide ou générique
    m = re.search(r"<title[^>]*>([^<]*)</title>", html, re.IGNORECASE)
    title = (m.group(1) if m else "").strip().lower()
    if title in ("", "welcome", "index", "home"):
        # Vérifie qu'il y a du contenu textuel
        text = re.sub(r"<[^>]+>", " ", html)
        text = re.sub(r"\s+", " ", text).strip()
        if len(text) < 200:
            return True
    return False


def _match_score(html: str, slug: str) -> float:
    """
    Score 0.0 - 1.0 indiquant si la page correspond à l'entreprise.
    - Title contient un token du nom → 0.9
    - Body contient plusieurs tokens → 0.7
    - Mot-clé métier + 1 token → 0.6
    - Parking page → 0.0
    """
    if _is_parking_or_empty(html):
        return 0.0
    if not slug:
        return 0.0
    lower = html.lower()

    tokens = [t for t in slug.split("-") if len(t) >= 4]
    if not tokens:
        # Slug court — accepte le slug entier comme token si ≥ 3 chars
        if len(slug) >= 3:
            tokens = [slug]
        else:
            return 0.0

    # Title match
    m = re.search(r"<title[^>]*>([^<]*)</title>", html, re.IGNORECASE)
    title = (m.group(1) if m else "").lower()
    title_hits = sum(1 for t in tokens if t in title)
    if title_hits >= 1:
        return 0.9

    # Body tokens match
    text = re.sub(r"<[^>]+>", " ", lower)
    body_hits = sum(1 for t in tokens if t in text)
    metier_hit = any(k in text for k in MOTS_CLES_METIER)

    if body_hits >= 2:
        return 0.75
    if body_hits >= 1 and metier_hit:
        return 0.65
    if body_hits >= 1:
        return 0.5
    return 0.2


def check_domain(domain: str, slug: str) -> dict:
    """
    Teste un domaine : DNS → HTTP → score de correspondance.
    Retourne {resolves, responds, score, url}.
    """
    out = {"domain": domain, "resolves": False, "responds": False,
           "score": 0.0, "url": ""}
    if not _resolves(domain):
        return out
    out["resolves"] = True

    # Essaie HTTPS puis HTTP
    for scheme in ("https", "http"):
        url = f"{scheme}://{domain}"
        r = _fetch(url)
        if r and 200 <= r[0] < 400:
            out["responds"] = True
            out["url"] = url
            out["score"] = _match_score(r[1], slug)
            return out
    return out


# ═══════════════════════════════════════════════════════════════
#  NIVEAU A — cascade heuristique domaine
# ═══════════════════════════════════════════════════════════════

def detect_by_domain(lead: dict) -> dict:
    """
    Niveau A : teste les domaines candidats en parallèle.
    Retourne dict avec has_website, website_url, method, confidence.
    """
    nom = lead.get("nom_legal", "")
    ville = lead.get("ville", "")
    slug = slugify(nom)

    candidates = generate_domain_candidates(nom, ville)
    if not candidates:
        return {"has_website": None, "website_url": "", "method": "A-no-slug", "confidence": 0.0}

    best = {"score": 0.0, "url": "", "domain": ""}
    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {ex.submit(check_domain, c, slug): c for c in candidates}
        for fut in as_completed(futures):
            try:
                r = fut.result()
            except Exception:
                continue
            if r["score"] > best["score"]:
                best = r
            # Court-circuit : score > 0.85, on s'arrête
            if r["score"] >= 0.85:
                for f in futures:
                    f.cancel()
                break

    if best["score"] >= 0.6:
        return {
            "has_website": True,
            "website_url": best["url"],
            "method": "A-domain",
            "confidence": round(best["score"], 2),
        }
    return {"has_website": None, "website_url": "", "method": "A-no-match", "confidence": 0.0}


# ═══════════════════════════════════════════════════════════════
#  NIVEAU B — DuckDuckGo HTML scrape
# ═══════════════════════════════════════════════════════════════

_DDG_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
                  "(KHTML, like Gecko) Version/17.1 Safari/605.1.15",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
    "Referer": "https://html.duckduckgo.com/",
    "Origin": "https://html.duckduckgo.com",
    "Content-Type": "application/x-www-form-urlencoded",
}


def _ddg_search(query: str, max_results: int = 8) -> list[str]:
    """Scrape html.duckduckgo.com/html/ pour récupérer les URLs des résultats."""
    try:
        resp = requests.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query, "b": ""},
            headers=_DDG_HEADERS,
            timeout=10,
        )
        if resp.status_code != 200:
            return []
        html = resp.text
    except requests.RequestException:
        return []

    urls = []
    # Motif : <a class="result__a" rel="nofollow" href="URL">
    for m in re.finditer(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"', html):
        href = m.group(1)
        # DDG utilise des redirects /l/?uddg=<encoded>
        if href.startswith("//duckduckgo.com/l/") or href.startswith("/l/") \
                or href.startswith("https://duckduckgo.com/l/"):
            qs = parse_qs(urlparse(href).query)
            if "uddg" in qs:
                urls.append(unquote(qs["uddg"][0]))
        elif href.startswith("http"):
            urls.append(href)
        if len(urls) >= max_results:
            break
    return urls


def _is_annuaire(url: str) -> bool:
    """True si l'URL pointe vers un annuaire/réseau/agrégateur."""
    u = url.lower()
    return any(a in u for a in ANNUAIRES_EXCLUS)


def detect_by_duckduckgo(lead: dict) -> dict:
    """
    Niveau B : cherche via DDG, prend le premier résultat hors annuaires,
    valide le match.
    """
    nom = (lead.get("nom_legal") or "").strip()
    ville = (lead.get("ville") or "").strip()
    if not nom:
        return {"has_website": None, "website_url": "", "method": "B-no-name", "confidence": 0.0}

    query = f'"{nom}" {ville}'.strip()
    urls = _ddg_search(query)
    slug = slugify(nom)

    for url in urls:
        if _is_annuaire(url):
            continue
        # Valide le match
        r = _fetch(url)
        if not r or not (200 <= r[0] < 400):
            continue
        score = _match_score(r[1], slug)
        if score >= 0.6:
            host = urlparse(url).netloc
            return {
                "has_website": True,
                "website_url": f"{urlparse(url).scheme}://{host}",
                "method": "B-ddg",
                "confidence": round(score, 2),
            }

    return {"has_website": None, "website_url": "", "method": "B-no-match", "confidence": 0.0}


# ═══════════════════════════════════════════════════════════════
#  CASCADE COMPLÈTE
# ═══════════════════════════════════════════════════════════════

def detect_website(lead: dict, use_places_api: bool = False,
                   places_api_key: str = "") -> dict:
    """
    Cascade A → B (→ D si activée). Retourne dict avec :
      has_website (bool/None), website_url, method, confidence
    """
    # Niveau A
    r = detect_by_domain(lead)
    if r["has_website"]:
        return r

    # Niveau B — DuckDuckGo
    r = detect_by_duckduckgo(lead)
    if r["has_website"]:
        return r

    # Niveau D — Places API (optionnel)
    if use_places_api and places_api_key:
        r = detect_by_places_api(lead, places_api_key)
        if r["has_website"] is not None:
            return r

    # Rien trouvé — on considère que le site n'existe pas (avec faible confiance)
    return {
        "has_website": False,
        "website_url": "",
        "method": "no-detection",
        "confidence": 0.5,
    }


# ═══════════════════════════════════════════════════════════════
#  NIVEAU D — Google Places API (payant, désactivé par défaut)
# ═══════════════════════════════════════════════════════════════

def detect_by_places_api(lead: dict, api_key: str) -> dict:
    """Utilise Google Places Text Search + Details pour trouver le site web."""
    nom = lead.get("nom_legal", "")
    ville = lead.get("ville", "")
    adresse = lead.get("adresse", "")
    query = f"{nom} {adresse} {ville}".strip()
    try:
        search = requests.get(
            "https://maps.googleapis.com/maps/api/place/textsearch/json",
            params={"query": query, "key": api_key, "language": "fr"},
            timeout=10,
        ).json()
        results = search.get("results", [])
        if not results:
            return {"has_website": None, "website_url": "", "method": "D-no-match", "confidence": 0.0}
        place_id = results[0]["place_id"]
        detail = requests.get(
            "https://maps.googleapis.com/maps/api/place/details/json",
            params={"place_id": place_id,
                    "fields": "website,formatted_phone_number,rating,user_ratings_total",
                    "key": api_key, "language": "fr"},
            timeout=10,
        ).json().get("result", {})
        site = detail.get("website", "")
        return {
            "has_website": bool(site),
            "website_url": site,
            "method": "D-places-api",
            "confidence": 0.95,
            "note_google": detail.get("rating"),
            "nb_avis": detail.get("user_ratings_total"),
            "telephone": detail.get("formatted_phone_number", ""),
        }
    except requests.RequestException as e:
        logger.warning(f"[places-api] {e}")
    return {"has_website": None, "website_url": "", "method": "D-error", "confidence": 0.0}


# ═══════════════════════════════════════════════════════════════
#  NIVEAU C — Enrichissement Google Maps via Playwright (cibles sans site)
# ═══════════════════════════════════════════════════════════════

def _playwright_available() -> bool:
    """Vérifie si Playwright est installé avec un navigateur."""
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


async def enrich_cibles_via_playwright(cibles: list[dict],
                                        on_progress: Optional[Callable] = None,
                                        should_stop: Optional[Callable] = None) -> list[dict]:
    """
    Scrape Google Maps pour enrichir les cibles (sans site) :
    note, nb_avis, téléphone, horaires, 3 photos.
    """
    try:
        from playwright.async_api import async_playwright
    except ImportError:
        logger.error("[playwright] NON installé. Installation requise :\n"
                     "  pip install playwright\n"
                     "  playwright install chromium")
        raise RuntimeError(
            "Playwright n'est pas installé. Fais :\n"
            "  pip install playwright && playwright install chromium"
        )

    total = len(cibles)

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"],
        )
        context = await browser.new_context(
            user_agent=_UA,
            viewport={"width": 1920, "height": 1080},
            locale="fr-FR",
        )
        page = await context.new_page()

        for i, lead in enumerate(cibles):
            if should_stop and should_stop():
                logger.info("[playwright] arrêt demandé.")
                break

            query = f"{lead.get('nom_legal','')} {lead.get('adresse','')} {lead.get('ville','')}"
            if on_progress:
                on_progress(step="enrichment", current=i + 1, total=total,
                            lead_name=lead.get("nom_legal", ""))

            try:
                data = await _scrape_gmaps_place(page, query)
                logger.info(
                    f"[scrape {i+1}/{total}] {lead.get('nom_legal','')[:35]:35s} "
                    f"note={data.get('note_google')} "
                    f"avis={data.get('nb_avis')} "
                    f"tel={'✓' if data.get('telephone') else '×'} "
                    f"photos={len(data.get('photos', []))}"
                )
            except Exception as e:
                logger.warning(f"[scrape] échec '{query[:40]}': {e}")
                data = {}

            lead["note_google"] = data.get("note_google")
            lead["nb_avis"] = data.get("nb_avis")
            lead["telephone"] = data.get("telephone", "")
            lead["photos"] = json.dumps(data.get("photos", []))
            lead["horaires"] = data.get("horaires", "")

            # Délai anti-ban
            await asyncio.sleep(random.uniform(DELAY_MIN_SECONDS, DELAY_MAX_SECONDS))

        await browser.close()

    return cibles


async def _scrape_gmaps_place(page, query: str) -> dict:
    """
    Scrape une fiche Google Maps pour note/avis/tel/horaires/photos.
    Utilise des sélecteurs basés sur aria-label (résilients aux changements de classes CSS).
    """
    from urllib.parse import quote_plus
    url = f"https://www.google.com/maps/search/{quote_plus(query)}"
    await page.goto(url, wait_until="domcontentloaded", timeout=20000)
    await page.wait_for_timeout(2500)

    # Consent cookies — plusieurs variantes
    for sel in ("button:has-text('Tout accepter')",
                "button:has-text('Accept all')",
                "button[aria-label*='Accept']"):
        try:
            btn = page.locator(sel).first
            if await btn.is_visible(timeout=1500):
                await btn.click()
                await page.wait_for_timeout(2500)
                break
        except Exception:
            continue

    await page.wait_for_timeout(1500)

    data = {"note_google": None, "nb_avis": None, "telephone": "",
            "horaires": "", "photos": []}

    # Si on est encore sur une liste de résultats, clique sur le premier
    try:
        first = page.locator('[role="feed"] a').first
        if await first.is_visible(timeout=2000):
            await first.click()
            await page.wait_for_timeout(2500)
    except Exception:
        pass

    # ── Note + nb avis via aria-label « X,Y étoiles Z avis » ──
    try:
        candidates = page.locator('[aria-label*="étoiles" i], [aria-label*="stars" i]')
        count = await candidates.count()
        for i in range(min(count, 15)):
            aria = await candidates.nth(i).get_attribute("aria-label") or ""
            m = re.search(
                r"(\d[.,]\d)\s*(?:étoiles?|stars?)\s*([\d\s  ]+)\s*(?:avis|reviews?)",
                aria, re.IGNORECASE,
            )
            if m:
                try:
                    data["note_google"] = float(m.group(1).replace(",", "."))
                    nb_str = re.sub(r"[^\d]", "", m.group(2))
                    if nb_str:
                        data["nb_avis"] = int(nb_str)
                    break
                except (ValueError, TypeError):
                    continue
    except Exception as e:
        logger.debug(f"[scrape] rating: {e}")

    # ── Téléphone ──
    try:
        tel_el = page.locator('button[data-item-id^="phone:"]').first
        if await tel_el.is_visible(timeout=1500):
            tel_aria = await tel_el.get_attribute("aria-label") or ""
            m = re.search(r"[\+0][\d\s  .()-]{8,}", tel_aria)
            if m:
                data["telephone"] = re.sub(r"[\s  ]+", " ", m.group(0)).strip()
    except Exception:
        pass
    if not data["telephone"]:
        try:
            a_tel = page.locator('a[href^="tel:"]').first
            if await a_tel.is_visible(timeout=1500):
                href = await a_tel.get_attribute("href") or ""
                data["telephone"] = href.replace("tel:", "").strip()
        except Exception:
            pass

    # ── Horaires ──
    try:
        hours_el = page.locator('[aria-label*="Horaires" i], [aria-label*="Hours" i]').first
        if await hours_el.is_visible(timeout=1500):
            data["horaires"] = (await hours_el.get_attribute("aria-label") or "")[:200]
    except Exception:
        pass

    # ── Photos ──
    try:
        imgs = page.locator('img[src*="googleusercontent"], img[src*="gstatic.com"]')
        n = min(await imgs.count(), 3)
        for j in range(n):
            src = await imgs.nth(j).get_attribute("src") or ""
            if src.startswith("http"):
                data["photos"].append(src)
    except Exception:
        pass

    return data


# ═══════════════════════════════════════════════════════════════
#  PIPELINE PRINCIPAL
# ═══════════════════════════════════════════════════════════════

def detect_leads(
    leads: list[dict],
    use_places_api: bool = False,
    places_api_key: str = "",
    on_progress: Optional[Callable] = None,
    should_stop: Optional[Callable] = None,
    use_cache: bool = True,
) -> dict:
    """
    Phase 1 — DÉTECTION uniquement (cascade A+B+D).
    Renvoie {enriched, cibles, stats} sans enrichissement Playwright.
    """
    cache = _load_cache() if use_cache else {"version": 1, "leads": {}}
    total = len(leads)
    enriched = []

    stats = {"with_website": 0, "without_website": 0, "cache_hits": 0, "processed": 0}

    for i, lead in enumerate(leads):
        if should_stop and should_stop():
            logger.info("[detect] arrêt demandé.")
            break

        key = _cache_key(lead)
        cached = _cache_get(cache, key) if use_cache else None

        if cached and "has_website" in cached:
            for k in ("has_website", "website_url", "method", "confidence",
                      "note_google", "nb_avis", "telephone", "photos", "horaires"):
                if k in cached and k not in lead:
                    lead[k] = cached[k]
            stats["cache_hits"] += 1
        else:
            result = detect_website(lead, use_places_api, places_api_key)
            lead.update(result)
            _cache_put(cache, key, result)
            if (i + 1) % 20 == 0:
                _save_cache(cache)

        if lead.get("has_website") is True:
            stats["with_website"] += 1
        else:
            stats["without_website"] += 1
        stats["processed"] = i + 1

        if on_progress:
            on_progress(
                step="detection", current=i + 1, total=total,
                lead_name=lead.get("nom_legal", ""),
                with_website=stats["with_website"],
                without_website=stats["without_website"],
            )
        enriched.append(lead)

    _save_cache(cache)
    cibles = [l for l in enriched if l.get("has_website") is False]
    return {"enriched": enriched, "cibles": cibles, "stats": stats}


def enrich_leads(
    cibles: list[dict],
    on_progress: Optional[Callable] = None,
    should_stop: Optional[Callable] = None,
) -> list[dict]:
    """
    Phase 2 — ENRICHISSEMENT uniquement (Playwright Google Maps).
    Ajoute note, nb_avis, telephone, horaires, photos sur chaque cible.
    Lève RuntimeError si Playwright non installé.
    """
    if not cibles:
        return []

    logger.info(f"[enrich] enrichissement Playwright de {len(cibles)} cibles…")
    cibles = asyncio.run(
        enrich_cibles_via_playwright(cibles, on_progress, should_stop)
    )

    # Met à jour le cache avec les données d'enrichissement
    cache = _load_cache()
    for c in cibles:
        k = _cache_key(c)
        if k:
            entry = cache.get("leads", {}).get(k, {})
            for field in ("note_google", "nb_avis", "telephone", "photos", "horaires"):
                if field in c:
                    entry[field] = c[field]
            entry["ts"] = datetime.now().isoformat()
            cache.setdefault("leads", {})[k] = entry
    _save_cache(cache)

    return cibles


def diagnose_leads(
    leads: list[dict],
    use_places_api: bool = False,
    places_api_key: str = "",
    enrich_cibles: bool = True,
    on_progress: Optional[Callable] = None,
    should_stop: Optional[Callable] = None,
    should_stop_enrichment: Optional[Callable] = None,
    use_cache: bool = True,
) -> dict:
    """
    Pipeline complet : détection + enrichissement.
    - should_stop interrompt UNIQUEMENT la détection
    - should_stop_enrichment interrompt UNIQUEMENT l'enrichissement
    Par défaut, annuler la détection passe à l'enrichissement des cibles trouvées.
    """
    result = detect_leads(
        leads, use_places_api, places_api_key,
        on_progress=on_progress, should_stop=should_stop, use_cache=use_cache,
    )

    if enrich_cibles and result["cibles"]:
        detection_cancelled = bool(should_stop and should_stop())
        if detection_cancelled:
            logger.info(f"[diagnose] détection annulée — on enrichit quand même "
                        f"les {len(result['cibles'])} cibles déjà trouvées.")
        try:
            result["cibles"] = enrich_leads(
                result["cibles"],
                on_progress=on_progress,
                should_stop=should_stop_enrichment,
            )
        except RuntimeError as e:
            logger.error(f"[diagnose] enrichissement impossible : {e}")
            result["enrichment_error"] = str(e)
        except Exception as e:
            logger.exception(f"[diagnose] erreur enrichissement: {e}")
            result["enrichment_error"] = str(e)

    return result


# ═══════════════════════════════════════════════════════════════
#  EXPORT CSV
# ═══════════════════════════════════════════════════════════════

EXTRA_FIELDS = [
    "has_website", "website_url", "method", "confidence",
    "note_google", "nb_avis", "telephone", "horaires", "photos",
]


def _csv_fieldnames(leads: list[dict]) -> list[str]:
    """Champs standards + extras, dans un ordre stable."""
    if not leads:
        return EXTRA_FIELDS
    base = [k for k in leads[0].keys() if k not in EXTRA_FIELDS]
    return base + EXTRA_FIELDS


def save_enriched(leads: list[dict], filepath: Path = LEADS_ENRICHED_CSV) -> str:
    if not leads:
        return ""
    fieldnames = _csv_fieldnames(leads)
    with open(filepath, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        w.writeheader()
        for l in leads:
            w.writerow({k: l.get(k, "") for k in fieldnames})
    logger.info(f"[export] {filepath} ({len(leads)} lignes)")
    return str(filepath)


def save_cibles(cibles: list[dict], filepath: Path = LEADS_CIBLES_CSV) -> str:
    return save_enriched(cibles, filepath)


def load_sirene_leads(filepath: Path = LEADS_SIRENE_CSV) -> list[dict]:
    """Charge le CSV SIRENE (sortie module 1). Gère le BOM et les \\t anti-Excel."""
    if not filepath.exists():
        return []
    with open(filepath, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        leads = []
        for row in reader:
            for k in ("siret", "siren"):
                if k in row:
                    row[k] = row[k].strip().strip("\t").strip('"').strip("=")
            leads.append(row)
    return leads


def load_cibles(filepath: Path = LEADS_CIBLES_CSV) -> list[dict]:
    """Charge le CSV des cibles (has_website=False)."""
    if not filepath.exists():
        return []
    with open(filepath, "r", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        out = []
        for row in reader:
            for k in ("siret", "siren"):
                if k in row:
                    row[k] = row[k].strip().strip("\t").strip('"').strip("=")
            # Ré-hydrate has_website (CSV stocke "True"/"False" en string)
            hw = str(row.get("has_website", "")).lower()
            row["has_website"] = True if hw == "true" else False if hw == "false" else None
            out.append(row)
    return out


# ═══════════════════════════════════════════════════════════════
#  POINT D'ENTRÉE
# ═══════════════════════════════════════════════════════════════

def run(
    use_places_api: bool = False,
    places_api_key: str = "",
    enrich_cibles: bool = True,
    on_progress: Optional[Callable] = None,
    should_stop: Optional[Callable] = None,
) -> str:
    """Pipeline complet : charge SIRENE, diagnostic, exporte les CSV."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logger.info("=" * 60)
    logger.info("MODULE 2 — Diagnostic Web (cascade A + B)")
    logger.info("=" * 60)

    leads = load_sirene_leads()
    logger.info(f"[diagnose] {len(leads)} leads chargés depuis SIRENE.")

    if not leads:
        logger.warning("[diagnose] Aucun lead en entrée. Lance d'abord le module 1.")
        return ""

    result = diagnose_leads(
        leads,
        use_places_api=use_places_api,
        places_api_key=places_api_key,
        enrich_cibles=enrich_cibles,
        on_progress=on_progress,
        should_stop=should_stop,
    )

    save_enriched(result["enriched"])
    save_cibles(result["cibles"])

    s = result["stats"]
    logger.info(f"[diagnose] Terminé : {s['processed']} leads, "
                f"{s['with_website']} avec site, {s['without_website']} sans site, "
                f"{s['cache_hits']} depuis cache.")
    return str(LEADS_CIBLES_CSV)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--no-enrich", action="store_true",
                        help="Skip l'enrichissement Playwright")
    parser.add_argument("--places-api", action="store_true",
                        help="Active Google Places API (nécessite clé dans env)")
    args = parser.parse_args()

    run(
        use_places_api=args.places_api,
        places_api_key=os.getenv("GOOGLE_PLACES_API_KEY", ""),
        enrich_cibles=not args.no_enrich,
    )
