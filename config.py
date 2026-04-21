"""
Configuration centrale du système Restaurant Prospector.
Toutes les clés API et paramètres sont centralisés ici.
"""
import os
from pathlib import Path

# Charger le fichier .env automatiquement
try:
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).parent / ".env")
except ImportError:
    pass  # python-dotenv non installé, on utilise les variables d'environnement

# ─── Chemins ────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
OUTPUT_DIR = BASE_DIR / "output"
TEMPLATES_DIR = BASE_DIR / "templates"

for d in [DATA_DIR, OUTPUT_DIR, TEMPLATES_DIR]:
    d.mkdir(exist_ok=True)

# ─── Fichiers de sortie ────────────────────────────────────
LEADS_SIRENE_CSV = DATA_DIR / "leads_sirene.csv"
LEADS_ENRICHED_CSV = DATA_DIR / "leads_enriched.csv"
LEADS_CIBLES_CSV = DATA_DIR / "leads_cibles.csv"
LEADS_ROUTED_CSV = DATA_DIR / "leads_routed.csv"
LEADS_FINAL_CSV = OUTPUT_DIR / "leads_final.csv"
DIAGNOSTIC_CACHE_JSON = DATA_DIR / "diagnostic_cache.json"

# ─── API SIRENE (data.gouv.fr / INSEE) ─────────────────────
# L'API Recherche Entreprises est gratuite et sans clé
SIRENE_API_BASE = "https://recherche-entreprises.api.gouv.fr"
SIRENE_SEARCH_ENDPOINT = f"{SIRENE_API_BASE}/search"

# Code NAF pour la restauration traditionnelle
NAF_RESTAURANT = "56.10A"

# Département Paris
DEPARTEMENT_PARIS = "75"

# Tranche d'effectif minimale (code INSEE)
# 03 = 6-9 salariés, 11 = 10-19, 12 = 20-49, etc.
TRANCHE_EFFECTIF_MIN = "03"
TRANCHES_VALIDES = {"03", "11", "12", "21", "22", "31", "32", "41", "42", "51", "52", "53"}

# ─── Google Maps / Places ──────────────────────────────────
# Pour le scraping (Module 2), délais anti-blocage
DELAY_MIN_SECONDS = 3
DELAY_MAX_SECONDS = 8
GOOGLE_MAPS_BASE = "https://www.google.com/maps/search/"

# Seuils de qualification
NOTE_GOLD_MIN = 4.2
AVIS_MIN = 10

# ─── Emergent.sh ────────────────────────────────────────────
EMERGENT_API_KEY = os.getenv("EMERGENT_API_KEY", "")
EMERGENT_API_BASE = os.getenv("EMERGENT_API_BASE", "https://api.emergent.sh/v1")

# ─── OpenAI (GPT-4o Vision pour OCR menus) ──────────────────
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")

# ─── SMTP pour l'outreach ───────────────────────────────────
SMTP_HOST = os.getenv("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SENDER_NAME = os.getenv("SENDER_NAME", "Votre Nom")
SENDER_EMAIL = os.getenv("SENDER_EMAIL", "")

# ─── Logging ────────────────────────────────────────────────
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
