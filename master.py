#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════╗
║           RESTAURANT PROSPECTOR — Master Pipeline               ║
║                                                                  ║
║  Du SIRET jusqu'à l'envoi de l'email, en autonome.              ║
║                                                                  ║
║  Module 1 : Sourcing SIRENE (data.gouv.fr)                      ║
║  Module 2 : Diagnostic Web (Google Maps)                        ║
║  Module 3 : Template Routing                                     ║
║  Module 4 : Génération Emergent.sh                              ║
║  Module 5 : Sales Outreach                                       ║
╚══════════════════════════════════════════════════════════════════╝

Usage :
  python master.py                        # Pipeline complet (dry run)
  python master.py --live                  # Pipeline complet (envoi réel)
  python master.py --from-module 3         # Reprendre à partir du module 3
  python master.py --only 1               # Exécuter un seul module
  python master.py --maps-mode places_api  # Utiliser Google Places API
"""

import sys
import os
import argparse
import logging
import time
from datetime import datetime
from pathlib import Path

# Ajouter le répertoire parent au path
sys.path.insert(0, os.path.dirname(__file__))

from config import DATA_DIR, OUTPUT_DIR, LEADS_SIRENE_CSV, LEADS_ENRICHED_CSV, LEADS_ROUTED_CSV, LEADS_FINAL_CSV

logger = logging.getLogger("master")


class PipelineOrchestrator:
    """Orchestre l'exécution séquentielle des 5 modules."""

    def __init__(self, args):
        self.args = args
        self.start_time = None
        self.results = {}

    def run(self):
        """Exécute le pipeline complet ou partiel."""
        self.start_time = datetime.now()
        self._banner()

        modules = self._select_modules()

        for module_num in modules:
            success = self._run_module(module_num)
            if not success:
                logger.error(f"❌ Module {module_num} échoué. Pipeline arrêté.")
                break

        self._summary()

    def _select_modules(self) -> list[int]:
        """Détermine quels modules exécuter."""
        if self.args.only:
            return [self.args.only]
        elif self.args.from_module:
            return list(range(self.args.from_module, 6))
        else:
            return [1, 2, 3, 4, 5]

    def _run_module(self, num: int) -> bool:
        """Exécute un module spécifique."""
        t0 = time.time()
        logger.info(f"\n{'='*60}")
        logger.info(f"▶ LANCEMENT MODULE {num}")
        logger.info(f"{'='*60}")

        try:
            if num == 1:
                result = self._module_1()
            elif num == 2:
                result = self._module_2()
            elif num == 3:
                result = self._module_3()
            elif num == 4:
                result = self._module_4()
            elif num == 5:
                result = self._module_5()
            else:
                logger.error(f"Module {num} inconnu.")
                return False

            elapsed = time.time() - t0
            self.results[num] = {"status": "OK", "output": result, "time": f"{elapsed:.1f}s"}
            logger.info(f"✅ Module {num} terminé en {elapsed:.1f}s → {result}")
            return True

        except Exception as e:
            elapsed = time.time() - t0
            self.results[num] = {"status": "ERREUR", "error": str(e), "time": f"{elapsed:.1f}s"}
            logger.exception(f"❌ Module {num} — Erreur : {e}")
            return False

    # ── Module 1 : Sourcing SIRENE ──────────────────────────
    def _module_1(self) -> str:
        from modules.module1_sourcing import run as run_m1
        return run_m1(demo=self.args.demo)

    # ── Module 2 : Diagnostic Google Maps ───────────────────
    def _module_2(self) -> str:
        # Vérifier que le CSV du module 1 existe
        if not LEADS_SIRENE_CSV.exists():
            raise FileNotFoundError(
                f"CSV SIRENE introuvable : {LEADS_SIRENE_CSV}\n"
                "Exécutez d'abord le Module 1."
            )

        from modules.module2_diagnostic import run as run_m2
        mode = self.args.maps_mode
        if self.args.demo:
            mode = "demo"
        api_key = os.getenv("GOOGLE_PLACES_API_KEY", "")
        return run_m2(mode=mode, places_api_key=api_key, demo=self.args.demo)

    # ── Module 3 : Template Routing ─────────────────────────
    def _module_3(self) -> str:
        if not LEADS_ENRICHED_CSV.exists():
            raise FileNotFoundError(
                f"CSV enrichi introuvable : {LEADS_ENRICHED_CSV}\n"
                "Exécutez d'abord les Modules 1 & 2."
            )

        from modules.module3_templates import run as run_m3
        return run_m3()

    # ── Module 4 : Génération Emergent.sh ───────────────────
    def _module_4(self) -> str:
        if not LEADS_ROUTED_CSV.exists():
            raise FileNotFoundError(
                f"CSV routé introuvable : {LEADS_ROUTED_CSV}\n"
                "Exécutez d'abord les Modules 1-3."
            )

        from modules.module4_generation import run as run_m4
        return run_m4()

    # ── Module 5 : Sales Outreach ───────────────────────────
    def _module_5(self) -> str:
        if not LEADS_FINAL_CSV.exists():
            raise FileNotFoundError(
                f"CSV final introuvable : {LEADS_FINAL_CSV}\n"
                "Exécutez d'abord les Modules 1-4."
            )

        from modules.module5_outreach import run as run_m5
        dry_run = not self.args.live
        return run_m5(dry_run=dry_run)

    # ── Affichage ───────────────────────────────────────────
    def _banner(self):
        logger.info("""
╔══════════════════════════════════════════════════════════════╗
║         🍽️  RESTAURANT PROSPECTOR — Pipeline Master          ║
║                                                              ║
║  SIRET → Google Maps → Template → Maquette → Email           ║
╚══════════════════════════════════════════════════════════════╝
""")
        logger.info(f"  Démarrage : {self.start_time.strftime('%Y-%m-%d %H:%M:%S')}")
        logger.info(f"  Mode Maps : {self.args.maps_mode}")
        logger.info(f"  Envoi réel : {'OUI ⚡' if self.args.live else 'NON (dry run)'}")
        logger.info("")

    def _summary(self):
        elapsed = (datetime.now() - self.start_time).total_seconds()
        logger.info(f"\n{'='*60}")
        logger.info("📊 RÉSUMÉ DU PIPELINE")
        logger.info(f"{'='*60}")

        for num, res in sorted(self.results.items()):
            status_icon = "✅" if res["status"] == "OK" else "❌"
            logger.info(f"  Module {num} : {status_icon} {res['status']} ({res['time']})")
            if res.get("output"):
                logger.info(f"           → {res['output']}")
            if res.get("error"):
                logger.info(f"           ⚠️ {res['error']}")

        logger.info(f"\n  Durée totale : {elapsed:.0f}s ({elapsed/60:.1f} min)")
        logger.info(f"  Fichiers de sortie : {OUTPUT_DIR}/")
        logger.info(f"{'='*60}\n")


# ═══════════════════════════════════════════════════════════════
#  CLI
# ═══════════════════════════════════════════════════════════════

def parse_args():
    parser = argparse.ArgumentParser(
        description="Restaurant Prospector — Pipeline de prospection automatisée"
    )
    parser.add_argument(
        "--live", action="store_true",
        help="Envoyer les emails pour de vrai (par défaut : dry run)"
    )
    parser.add_argument(
        "--from-module", type=int, choices=[1,2,3,4,5],
        help="Reprendre le pipeline à partir du module N"
    )
    parser.add_argument(
        "--only", type=int, choices=[1,2,3,4,5],
        help="Exécuter uniquement le module N"
    )
    parser.add_argument(
        "--maps-mode", choices=["playwright", "places_api"],
        default="playwright",
        help="Mode pour le Module 2 (défaut: playwright)"
    )
    parser.add_argument(
        "--demo", action="store_true",
        help="Utiliser des données simulées (pour tester le pipeline)"
    )
    parser.add_argument(
        "--log-level", default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Niveau de logging"
    )
    return parser.parse_args()


def main():
    args = parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level),
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
        handlers=[
            logging.StreamHandler(),
            logging.FileHandler(OUTPUT_DIR / "pipeline.log", encoding="utf-8"),
        ]
    )

    orchestrator = PipelineOrchestrator(args)
    orchestrator.run()


if __name__ == "__main__":
    main()
