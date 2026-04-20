"""
Module 5 — Sales Outreach
==========================
1. Template d'email ultra-personnalisé avec argument GEO/IA
2. Système d'envoi SMTP avec throttling
3. Tracking des envois

Sortie : emails envoyés + rapport d'envoi
"""

import csv
import json
import time
import random
import smtplib
import logging
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from typing import Optional

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import (
    LEADS_FINAL_CSV, OUTPUT_DIR,
    SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD,
    SENDER_NAME, SENDER_EMAIL
)

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════
#  1. TEMPLATES D'EMAIL
# ═══════════════════════════════════════════════════════════════

def generate_email_subject(lead: dict) -> str:
    """Génère un objet d'email personnalisé et accrocheur."""
    nom = lead.get("nom_legal", "Votre restaurant")
    note = lead.get("note_google", "")

    subjects = [
        f"{nom} : {note}/5 sur Google… mais invisible pour les IA 🤖",
        f"{nom} — Vos clients vous adorent. Siri et ChatGPT ne vous connaissent pas.",
        f"J'ai créé le site web de {nom} (sans que vous le demandiez)",
        f"{nom} — {note}★ mériterait un site à la hauteur",
    ]
    return random.choice(subjects)


def generate_email_body_html(lead: dict) -> str:
    """
    Génère le corps HTML de l'email ultra-personnalisé.
    Argument choc : invisibilité sur les IA (GEO).
    """
    nom = lead.get("nom_legal", "Votre restaurant")
    prenom_dirigeant = _extract_prenom(lead.get("dirigeant", ""))
    note = lead.get("note_google", "N/A")
    nb_avis = lead.get("nb_avis", "0")
    adresse = lead.get("adresse", "")
    ville = lead.get("ville", "Paris")
    preview_url = lead.get("preview_url", "#")
    template_name = lead.get("template_name", "")

    salutation = f"Bonjour {prenom_dirigeant}," if prenom_dirigeant else "Bonjour,"

    html = f"""
<!DOCTYPE html>
<html lang="fr">
<head><meta charset="UTF-8"></head>
<body style="font-family: 'Helvetica Neue', Arial, sans-serif; color: #2C2C2C;
             max-width: 600px; margin: 0 auto; line-height: 1.7; font-size: 15px;">

<p style="font-size: 16px;">{salutation}</p>

<p>Je me permets de vous écrire car j'ai découvert <strong>{nom}</strong>
en analysant les restaurants les mieux notés de {ville}.</p>

<p><strong>{note}/5 avec {nb_avis} avis</strong> — vos clients sont clairement
conquis. Bravo, c'est remarquable.</p>

<div style="background: #FFF3E0; border-left: 4px solid #FF6B35; padding: 16px 20px;
            margin: 24px 0; border-radius: 0 8px 8px 0;">
    <p style="margin: 0; font-weight: 600; color: #E65100;">
        ⚠️ Le problème que j'ai identifié
    </p>
    <p style="margin: 8px 0 0;">
        Quand un client demande à <strong>Siri, Google Assistant, ChatGPT ou Gemini</strong> :
        <em>«&nbsp;Trouve-moi un bon restaurant près de {adresse}&nbsp;»</em>…
        <strong>{nom} n'apparaît pas.</strong>
    </p>
    <p style="margin: 8px 0 0;">
        Pourquoi ? Parce que sans site web avec des
        <strong>données structurées</strong> (JSON-LD, Schema.org),
        les IA ne peuvent pas vous référencer. Vous êtes invisible
        pour la prochaine génération de recherche.
    </p>
</div>

<p>Ce n'est pas une critique — c'est une <strong>opportunité énorme</strong>.
La majorité de vos concurrents n'ont pas non plus de site optimisé pour les IA.
Celui qui bouge en premier rafle la mise.</p>

<div style="background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
            border-radius: 12px; padding: 24px; margin: 24px 0; text-align: center;">
    <p style="color: #F4F4F4; margin: 0 0 8px; font-size: 14px; text-transform: uppercase;
              letter-spacing: 1px;">
        J'ai préparé quelque chose pour vous
    </p>
    <p style="color: #FFFFFF; margin: 0 0 16px; font-size: 18px; font-weight: 600;">
        🎁 Une maquette de site web pour {nom}
    </p>
    <a href="{preview_url}"
       style="display: inline-block; background: #FF6B35; color: #FFF; padding: 14px 32px;
              border-radius: 8px; text-decoration: none; font-weight: 600; font-size: 16px;">
        Voir la maquette →
    </a>
    <p style="color: #AAA; margin: 12px 0 0; font-size: 12px;">
        Aucun engagement. Juste pour vous montrer le potentiel.
    </p>
</div>

<p>Ce que cette maquette inclut déjà :</p>
<ul style="padding-left: 20px;">
    <li>✅ Votre menu extrait et mis en forme automatiquement</li>
    <li>✅ Vos meilleurs avis Google mis en avant</li>
    <li>✅ Bouton de réservation intégré</li>
    <li>✅ <strong>Référencement IA complet</strong> (JSON-LD, Schema.org, OpenGraph)</li>
    <li>✅ Design responsive adapté à votre style ({template_name})</li>
</ul>

<p><strong>Si ça vous plaît, je peux le mettre en ligne en 24h.</strong>
Pas d'abonnement caché, pas de surprise.</p>

<p>Un simple échange de 10 minutes suffirait pour voir si c'est pertinent pour vous.
Quand seriez-vous disponible cette semaine ?</p>

<p style="margin-top: 32px;">
    Bonne continuation,<br>
    <strong>{SENDER_NAME}</strong><br>
    <span style="color: #777; font-size: 13px;">
        Spécialiste en visibilité digitale pour la restauration
    </span>
</p>

<hr style="border: none; border-top: 1px solid #EEE; margin: 32px 0 16px;">
<p style="color: #999; font-size: 11px; text-align: center;">
    Cet email vous a été envoyé car {nom} est un établissement
    enregistré au RCS (SIRET : {lead.get('siret', '')}).
    Si vous ne souhaitez plus recevoir nos suggestions,
    <a href="#" style="color: #999;">cliquez ici</a>.
</p>

</body>
</html>
"""
    return html


def generate_email_body_text(lead: dict) -> str:
    """Version texte brut de l'email (fallback)."""
    nom = lead.get("nom_legal", "Votre restaurant")
    prenom = _extract_prenom(lead.get("dirigeant", ""))
    note = lead.get("note_google", "N/A")
    nb_avis = lead.get("nb_avis", "0")
    preview_url = lead.get("preview_url", "")

    salutation = f"Bonjour {prenom}," if prenom else "Bonjour,"

    return f"""{salutation}

J'ai découvert {nom} en analysant les restaurants les mieux notés de Paris.
{note}/5 avec {nb_avis} avis — vos clients sont clairement conquis. Bravo.

LE PROBLÈME : Quand un client demande à Siri, ChatGPT ou Gemini de trouver
un bon restaurant près de chez vous… {nom} n'apparaît pas.

Sans site web avec des données structurées (JSON-LD), les IA ne peuvent pas
vous référencer. Vous êtes invisible pour la prochaine génération de recherche.

J'ai préparé une maquette de site web pour {nom} :
👉 {preview_url}

Aucun engagement. Juste pour vous montrer le potentiel.

Un échange de 10 minutes suffirait. Quand seriez-vous disponible cette semaine ?

{SENDER_NAME}
Spécialiste en visibilité digitale pour la restauration
"""


def _extract_prenom(dirigeant: str) -> str:
    """Extrait le prénom du dirigeant."""
    if not dirigeant or dirigeant == "Non renseigné":
        return ""
    parts = dirigeant.split("(")[0].strip().split()
    return parts[0] if parts else ""


# ═══════════════════════════════════════════════════════════════
#  2. SYSTÈME D'ENVOI SMTP
# ═══════════════════════════════════════════════════════════════

class EmailSender:
    """Gère l'envoi d'emails avec throttling et reporting."""

    def __init__(self):
        self.sent_count = 0
        self.error_count = 0
        self.report = []

    def send_email(
        self,
        to_email: str,
        subject: str,
        html_body: str,
        text_body: str,
        lead: dict,
    ) -> bool:
        """Envoie un email individuel via SMTP."""
        if not SMTP_USER or not SMTP_PASSWORD:
            logger.info(f"[EMAIL] (simulation) → {to_email} | Sujet: {subject}")
            self._log_result(lead, to_email, subject, "SIMULATED")
            return True

        msg = MIMEMultipart("alternative")
        msg["From"] = f"{SENDER_NAME} <{SENDER_EMAIL}>"
        msg["To"] = to_email
        msg["Subject"] = subject
        msg["Reply-To"] = SENDER_EMAIL

        msg.attach(MIMEText(text_body, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        try:
            with smtplib.SMTP(SMTP_HOST, SMTP_PORT) as server:
                server.starttls()
                server.login(SMTP_USER, SMTP_PASSWORD)
                server.send_message(msg)

            self.sent_count += 1
            self._log_result(lead, to_email, subject, "SENT")
            logger.info(f"[EMAIL] ✅ Envoyé → {to_email}")
            return True

        except Exception as e:
            self.error_count += 1
            self._log_result(lead, to_email, subject, f"ERROR: {e}")
            logger.error(f"[EMAIL] ❌ Erreur → {to_email}: {e}")
            return False

    def _log_result(self, lead: dict, to_email: str, subject: str, status: str):
        self.report.append({
            "timestamp": datetime.now().isoformat(),
            "siret": lead.get("siret", ""),
            "nom": lead.get("nom_legal", ""),
            "to_email": to_email,
            "subject": subject,
            "status": status,
        })

    def save_report(self, filepath=None) -> str:
        """Sauvegarde le rapport d'envoi."""
        if filepath is None:
            filepath = OUTPUT_DIR / "outreach_report.csv"

        if not self.report:
            return ""

        fieldnames = list(self.report[0].keys())
        with open(filepath, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            writer.writerows(self.report)

        logger.info(f"[EMAIL] Rapport : {filepath}")
        logger.info(f"[EMAIL] {self.sent_count} envoyés, {self.error_count} erreurs")
        return str(filepath)


# ═══════════════════════════════════════════════════════════════
#  3. PIPELINE OUTREACH
# ═══════════════════════════════════════════════════════════════

def run_outreach(leads: list[dict], dry_run: bool = True) -> str:
    """
    Envoie les emails de prospection aux leads GOLD.

    dry_run=True  → simule l'envoi (pas de SMTP)
    dry_run=False → envoi réel
    """
    sender = EmailSender()
    gold_leads = [l for l in leads if l.get("statut") == "GOLD" and l.get("preview_url")]

    logger.info(f"[OUTREACH] {len(gold_leads)} leads GOLD avec maquette à contacter.")

    for i, lead in enumerate(gold_leads):
        # En production, récupérer l'email du dirigeant via enrichissement
        # Pour l'instant, on construit une simulation
        to_email = _find_email(lead)
        if not to_email:
            logger.warning(f"[OUTREACH] Pas d'email pour {lead.get('nom_legal')}")
            continue

        subject = generate_email_subject(lead)
        html_body = generate_email_body_html(lead)
        text_body = generate_email_body_text(lead)

        if dry_run:
            logger.info(f"[OUTREACH] (DRY RUN) ({i+1}/{len(gold_leads)}) {lead.get('nom_legal')}")
            sender._log_result(lead, to_email, subject, "DRY_RUN")

            # Sauvegarder l'email HTML en preview
            _save_email_preview(lead, html_body)
        else:
            sender.send_email(to_email, subject, html_body, text_body, lead)

            # Throttling entre les envois
            delay = random.uniform(30, 90)  # 30-90s entre chaque email
            logger.debug(f"[OUTREACH] Pause {delay:.0f}s…")
            time.sleep(delay)

    report_path = sender.save_report()
    return report_path


def _find_email(lead: dict) -> str:
    """
    Tente de trouver l'email du restaurant.
    En production : utiliser un service d'enrichissement (Hunter.io, etc.)
    """
    # Placeholder : construire un email de contact générique
    nom = lead.get("nom_legal", "").lower()
    nom_clean = "".join(c for c in nom if c.isalnum() or c == " ").strip()
    nom_slug = nom_clean.replace(" ", ".")[:30]

    # Retourne un placeholder — en production, enrichir avec Hunter/Dropcontact
    return f"contact@{nom_slug}.fr" if nom_slug else ""


def _save_email_preview(lead: dict, html_body: str):
    """Sauvegarde une preview HTML de l'email pour validation."""
    siret = lead.get("siret", "unknown")
    filepath = OUTPUT_DIR / f"email_preview_{siret}.html"
    with open(filepath, "w", encoding="utf-8") as f:
        f.write(html_body)


# ─── Point d'entrée ────────────────────────────────────────
def load_final(filepath=LEADS_FINAL_CSV) -> list[dict]:
    with open(filepath, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def run(dry_run: bool = True) -> str:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logger.info("=" * 60)
    logger.info(f"MODULE 5 — Sales Outreach (dry_run={dry_run})")
    logger.info("=" * 60)

    leads = load_final()
    report_path = run_outreach(leads, dry_run=dry_run)

    logger.info(f"[MODULE 5] Terminé → {report_path}")
    return report_path


if __name__ == "__main__":
    run(dry_run=True)
