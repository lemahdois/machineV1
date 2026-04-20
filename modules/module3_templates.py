"""
Module 3 — Template Library & Routing
=======================================
1. Bibliothèque de 4 templates restaurant (Brasserie, Street-Food, Gastro, Monde)
2. Moteur de routing par analyse du nom + mots-clés avis
3. Générateur de prompts visuels pour Emergent.sh

Sortie : leads_routed.csv (avec template_id + prompt_visuel)
"""

import csv
import json
import re
import logging
from typing import Optional
from dataclasses import dataclass, field, asdict

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
from config import LEADS_ENRICHED_CSV, LEADS_ROUTED_CSV

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════
#  1. BIBLIOTHÈQUE DE TEMPLATES
# ═══════════════════════════════════════════════════════════════

@dataclass
class TemplateSection:
    name: str
    description: str
    priority: int  # 1 = must-have, 2 = important, 3 = nice-to-have


@dataclass
class RestaurantTemplate:
    template_id: str
    name: str
    description: str
    sections: list[TemplateSection] = field(default_factory=list)
    keywords: list[str] = field(default_factory=list)
    visual_prompt: str = ""
    color_palette: list[str] = field(default_factory=list)


TEMPLATES: dict[str, RestaurantTemplate] = {

    # ── 1. BRASSERIE PARISIENNE ────────────────────────────────
    "brasserie": RestaurantTemplate(
        template_id="brasserie",
        name="Brasserie Parisienne",
        description="Template élégant et classique, esprit bistrot chic parisien.",
        sections=[
            TemplateSection("Hero", "Grande photo de la terrasse/salle avec nom du restaurant en typographie serif dorée. Bandeau 'Réservez votre table'.", 1),
            TemplateSection("Menu IA", "Menu structuré en catégories (Entrées, Plats, Desserts) avec descriptions courtes. Badge 'Suggestion du Chef'. Extraction IA depuis photos.", 1),
            TemplateSection("Avis Clients", "Carrousel des 3 meilleurs avis Google avec note étoilée. Design type citation avec guillemets décoratifs.", 1),
            TemplateSection("Réservation", "Formulaire intégré : date, heure, nombre de couverts. Bouton 'Réserver' + lien téléphone direct.", 1),
            TemplateSection("Notre Histoire", "Section storytelling : photo du chef/gérant, histoire du lieu. Ton chaleureux et authentique.", 2),
            TemplateSection("Galerie", "Grille photos : plats signature, ambiance, terrasse. Lazy-loading.", 2),
            TemplateSection("Footer GEO", "Données structurées JSON-LD LocalBusiness. Google Maps embed. Horaires. Icônes réseaux sociaux. Schema.org complet pour le référencement IA.", 1),
        ],
        keywords=[
            "brasserie", "bistrot", "café", "terrasse", "vin", "traditionnel",
            "français", "plat du jour", "steak", "entrecôte", "tartare",
            "crème brûlée", "confit", "canard", "classique", "zinc",
            "comptoir", "ardoise", "serveur", "nappe", "beurre"
        ],
        visual_prompt=(
            "Ambiance brasserie parisienne authentique. Tons chauds : bordeaux, "
            "doré, crème ivoire. Typographie : serif élégante (style Playfair Display). "
            "Textures : marbre, laiton, bois sombre. Éclairage tamisé, chaleureux. "
            "Photos avec profondeur de champ, bokeh doré. Esprit Haussmannien modernisé."
        ),
        color_palette=["#8B1A1A", "#D4A745", "#FAF3E0", "#2C2C2C", "#F5F0EB"],
    ),

    # ── 2. STREET-FOOD / FAST-CASUAL ──────────────────────────
    "streetfood": RestaurantTemplate(
        template_id="streetfood",
        name="Street-Food & Fast Casual",
        description="Template dynamique, urbain, coloré. Énergie jeune et accessible.",
        sections=[
            TemplateSection("Hero", "Photo plein cadre du plat signature avec typographie bold sans-serif. Badge 'Livraison disponible'. Animation subtle au scroll.", 1),
            TemplateSection("Menu IA", "Cards visuelles par plat avec photo, prix, tags (Veggie, Spicy, Best-seller). Filtres interactifs. Design app-like.", 1),
            TemplateSection("Avis Clients", "Style stories/bulles : photo profil + avis court. Compteur dynamique d'avis. Intégration TripAdvisor si dispo.", 1),
            TemplateSection("Commander", "CTA proéminent : 'Commander maintenant'. Liens vers UberEats / Deliveroo si existants. QR code pour menu digital.", 1),
            TemplateSection("Instagram Feed", "Grille Instagram live ou photos récentes. Hashtag du restaurant.", 2),
            TemplateSection("Footer GEO", "JSON-LD Restaurant + FoodEstablishment. Maps embed. Horaires étendus (late night). Points de livraison.", 1),
        ],
        keywords=[
            "burger", "tacos", "kebab", "pizza", "wrap", "bowl", "poke",
            "sandwich", "frites", "street", "food truck", "à emporter",
            "livraison", "rapide", "smash", "sauce", "cheddar", "poulet",
            "halal", "vegan", "veggie", "healthy", "fresh"
        ],
        visual_prompt=(
            "Ambiance street-food urbaine et énergique. Couleurs vives : jaune moutarde, "
            "rouge tomate, noir profond. Typographie : bold condensed sans-serif (style "
            "Bebas Neue / Oswald). Textures : béton, graffiti subtle, néon. Photos "
            "saturées avec vapeur/cheese pull. Mood : Instagram-worthy, Gen-Z friendly."
        ),
        color_palette=["#FFD700", "#E63946", "#1D1D1D", "#FFFFFF", "#FF6B35"],
    ),

    # ── 3. GASTRONOMIQUE ──────────────────────────────────────
    "gastro": RestaurantTemplate(
        template_id="gastro",
        name="Gastronomique",
        description="Template luxueux, minimaliste, raffiné. Haute cuisine.",
        sections=[
            TemplateSection("Hero", "Video ou photo cinématique du plat signature. Nom en typographie fine espacée. Pas de bruit visuel — élégance pure.", 1),
            TemplateSection("Menu IA", "Menu dégustation présenté comme une expérience narrative. Accords mets-vins suggérés par IA. Design éditorial type magazine.", 1),
            TemplateSection("Distinctions", "Étoiles Michelin, Gault & Millau, La Liste. Badges et logos officiels. Section presse/citations.", 1),
            TemplateSection("Le Chef", "Portrait éditorial du chef. Parcours, philosophie culinaire. Citation mise en avant.", 1),
            TemplateSection("Réservation", "Réservation premium : calendrier élégant, choix de salle (privée, comptoir, terrasse). Intégration La Fourchette / Resy.", 1),
            TemplateSection("Avis Clients", "Sélection de 3 avis premium. Style éditorial avec grandes citations. Note Google mise en avant subtilement.", 2),
            TemplateSection("Footer GEO", "JSON-LD complet avec priceRange, servesCuisine, starRating. Horaires. Politique d'annulation. Dress code.", 1),
        ],
        keywords=[
            "gastronomique", "étoile", "michelin", "chef", "dégustation",
            "accord", "vin", "sommelier", "nappe blanche", "raffiné",
            "saison", "produit", "terroir", "maison", "fait maison",
            "tasting", "menu", "amuse-bouche", "fine dining", "prestige",
            "élégant", "exceptionnel", "remarquable", "sublime"
        ],
        visual_prompt=(
            "Ambiance haute gastronomie, luxe discret. Palette : noir profond, blanc "
            "cassé, touches or rose. Typographie : thin extended sans-serif (style "
            "Cormorant Garamond light). Beaucoup d'espace négatif. Photos : macro "
            "des plats, éclairage naturel latéral, profondeur de champ extrême. "
            "Mood : magazine Condé Nast Traveler, calme et sophistiqué."
        ),
        color_palette=["#0D0D0D", "#F7F4EF", "#B8926A", "#4A4A4A", "#FFFFFF"],
    ),

    # ── 4. CUISINE DU MONDE ───────────────────────────────────
    "monde": RestaurantTemplate(
        template_id="monde",
        name="Cuisine du Monde",
        description="Template vibrant, culturellement riche. Voyage culinaire.",
        sections=[
            TemplateSection("Hero", "Photo immersive du plat ou de la salle avec éléments culturels. Typographie qui reflète l'origine (ex: brush pour asiatique). Drapeau/motif subtle.", 1),
            TemplateSection("Notre Cuisine", "Storytelling : origine du chef, voyage culinaire, authenticité des recettes. Photo du pays d'origine.", 1),
            TemplateSection("Menu IA", "Menu bilingue (français + langue d'origine). Icônes épices/allergènes. Photos par plat. Explications des plats méconnus.", 1),
            TemplateSection("Avis Clients", "Avis avec focus sur l'authenticité ('comme là-bas'). Mix de photos clients et pro.", 1),
            TemplateSection("Réservation", "Formulaire avec option événements (soirée à thème, cours de cuisine). CTA 'Réservez votre voyage culinaire'.", 1),
            TemplateSection("Footer GEO", "JSON-LD avec cuisine type spécifique. Menu multilingue schema. Mots-clés GEO culturels (ex: 'meilleur thai paris 11').", 1),
        ],
        keywords=[
            "japonais", "sushi", "ramen", "thaï", "pad", "curry", "indien",
            "tandoori", "naan", "chinois", "dim sum", "wok", "vietnamien",
            "pho", "banh mi", "libanais", "mezzé", "falafel", "couscous",
            "tajine", "mexicain", "guacamole", "péruvien", "ceviche",
            "coréen", "bibimbap", "éthiopien", "africain", "brésilien",
            "turc", "grec", "tapas", "espagnol", "italien", "pasta",
            "trattoria", "izakaya", "cantina", "épicé", "exotique"
        ],
        visual_prompt=(
            "Ambiance voyage et dépaysement culinaire. Couleurs chaudes et "
            "saturées reflétant la cuisine (ex: rouge & or pour chinois, vert & "
            "turquoise pour thaï, terracotta pour mexicain). Typographie mixte : "
            "une display culturelle + une body lisible. Motifs géométriques ou "
            "floraux issus de la culture. Photos vivantes, généreuses, colorées. "
            "Mood : carnet de voyage culinaire, convivialité, partage."
        ),
        color_palette=["#E07A5F", "#3D405B", "#81B29A", "#F4F1DE", "#F2CC8F"],
    ),
}


# ═══════════════════════════════════════════════════════════════
#  2. MOTEUR DE ROUTING
# ═══════════════════════════════════════════════════════════════

class TemplateRouter:
    """
    Analyse le nom du restaurant et les mots-clés des avis
    pour attribuer le meilleur template à chaque lead.
    """

    def __init__(self, templates: dict[str, RestaurantTemplate] = None):
        self.templates = templates or TEMPLATES

    def route(self, lead: dict) -> tuple[str, float]:
        """
        Retourne (template_id, confidence_score).
        Analyse le nom, l'adresse, et les avis (si disponibles).
        """
        text = self._build_analysis_text(lead)
        scores = {}

        for tid, tmpl in self.templates.items():
            score = self._compute_score(text, tmpl.keywords, lead)
            scores[tid] = score

        if not scores or max(scores.values()) == 0:
            return "brasserie", 0.3  # Default : brasserie parisienne

        best_id = max(scores, key=scores.get)
        confidence = scores[best_id] / max(sum(scores.values()), 1)

        return best_id, round(confidence, 2)

    def _build_analysis_text(self, lead: dict) -> str:
        """Construit le texte à analyser à partir des données du lead."""
        parts = [
            lead.get("nom_legal", "").lower(),
            lead.get("adresse", "").lower(),
            # Si des avis sont disponibles (enrichissement futur)
            lead.get("avis_text", "").lower(),
            lead.get("description_gmaps", "").lower(),
        ]
        return " ".join(parts)

    def _compute_score(self, text: str, keywords: list[str], lead: dict) -> float:
        """Calcule un score de matching pondéré."""
        score = 0.0

        for kw in keywords:
            kw_lower = kw.lower()
            if kw_lower in text:
                # Mot trouvé dans le nom = bonus x3
                if kw_lower in lead.get("nom_legal", "").lower():
                    score += 3.0
                else:
                    score += 1.0

                # Bonus si le mot est au début du nom (plus significatif)
                if lead.get("nom_legal", "").lower().startswith(kw_lower):
                    score += 2.0

        return score

    def route_all(self, leads: list[dict]) -> list[dict]:
        """Route tous les leads et ajoute template_id + prompt visuel."""
        routed = []
        stats = {tid: 0 for tid in self.templates}

        for lead in leads:
            # Ne router que les leads GOLD (ou tous si demandé)
            if lead.get("statut") not in ("GOLD", "SILVER"):
                lead["template_id"] = ""
                lead["template_name"] = ""
                lead["prompt_visuel"] = ""
                lead["routing_confidence"] = 0
                routed.append(lead)
                continue

            template_id, confidence = self.route(lead)
            template = self.templates[template_id]

            lead["template_id"] = template_id
            lead["template_name"] = template.name
            lead["prompt_visuel"] = template.visual_prompt
            lead["routing_confidence"] = confidence

            stats[template_id] += 1
            routed.append(lead)

            logger.info(
                f"[ROUTER] {lead.get('nom_legal', '?')[:30]:30s} → "
                f"{template.name} (conf: {confidence:.0%})"
            )

        logger.info("[ROUTER] Distribution des templates :")
        for tid, count in stats.items():
            if count > 0:
                logger.info(f"  {self.templates[tid].name}: {count}")

        return routed


# ═══════════════════════════════════════════════════════════════
#  3. GÉNÉRATEUR DE PROMPTS EMERGENT.SH
# ═══════════════════════════════════════════════════════════════

def generate_emergent_prompt(lead: dict, template: RestaurantTemplate) -> str:
    """
    Génère un prompt structuré pour l'IA d'Emergent.sh
    afin de créer le site web du restaurant.
    """
    prompt = f"""Crée un site web professionnel pour le restaurant suivant :

## Informations
- Nom : {lead.get('nom_legal', 'Restaurant')}
- Adresse : {lead.get('adresse', '')} {lead.get('code_postal', '')} {lead.get('ville', '')}
- Type : {template.name}
- Note Google : {lead.get('note_google', 'N/A')}/5 ({lead.get('nb_avis', 0)} avis)

## Style Visuel
{template.visual_prompt}

## Palette de couleurs
{', '.join(template.color_palette)}

## Sections à inclure (par ordre de priorité) :
"""
    for section in sorted(template.sections, key=lambda s: s.priority):
        priority_label = {1: "ESSENTIEL", 2: "IMPORTANT", 3: "OPTIONNEL"}
        prompt += f"\n### {section.name} [{priority_label.get(section.priority, '')}]"
        prompt += f"\n{section.description}\n"

    prompt += """
## Contraintes techniques :
- Mobile-first, responsive
- Temps de chargement < 3s
- Données structurées JSON-LD intégrées
- Meta tags OpenGraph pour le partage social
- Balises Schema.org pour le référencement IA (GEO)
- Accessibilité WCAG 2.1 AA minimum
"""
    return prompt


# ═══════════════════════════════════════════════════════════════
#  I/O
# ═══════════════════════════════════════════════════════════════

def load_enriched(filepath=LEADS_ENRICHED_CSV) -> list[dict]:
    with open(filepath, "r", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def save_routed(leads: list[dict], filepath=LEADS_ROUTED_CSV) -> str:
    if not leads:
        return ""

    fieldnames = list(leads[0].keys())
    with open(filepath, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(leads)

    gold_routed = sum(1 for l in leads if l.get("template_id"))
    logger.info(f"[ROUTER] CSV routé : {filepath} ({gold_routed} leads routés)")
    return str(filepath)


# ─── Point d'entrée ────────────────────────────────────────
def run() -> str:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    logger.info("=" * 60)
    logger.info("MODULE 3 — Template Library & Routing")
    logger.info("=" * 60)

    leads = load_enriched()
    router = TemplateRouter()
    routed = router.route_all(leads)
    csv_path = save_routed(routed)

    logger.info(f"[MODULE 3] Terminé → {csv_path}")
    return csv_path


if __name__ == "__main__":
    run()
