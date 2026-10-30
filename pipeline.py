"""Pipeline Lendmain : enchaîne toutes les étapes, de la collecte à l'export du tableau de bord.

Ordre (voir CLAUDE.md) :
  1. collecte   : collecte/hubeau_hydrometrie.py, meteo.py, open_meteo.py, georisques.py -> data/brut
  2. nettoyage  : nettoyage/nettoyer.py        -> data/propre
  3. chargement : nettoyage/charger_duckdb.py  -> data/lendmain.duckdb,
                 puis nettoyage/charger_series.py (séries radar et atmosphère)
  4. prediction : modeles/predire_j3.py        -> probabilités J+3
  5. export     : nettoyage/exporter_dashboard.py -> data/propre/dashboard

Exemples :
  .venv/bin/python pipeline.py                         # tout
  .venv/bin/python pipeline.py --a-sec                 # affiche seulement ce qui serait lancé
  .venv/bin/python pipeline.py --etapes nettoyage,chargement
  .venv/bin/python pipeline.py --sans-reseau           # saute la collecte (pas d'internet)

Chaque script est lancé dans un processus séparé (subprocess) : on ne modifie pas les scripts
existants, et une erreur dans l'un d'eux arrête proprement le pipeline.
Un résumé est écrit dans data/journal/pipeline_AAAAMMJJ.log (ajouté à la fin si le fichier existe).
"""

import argparse
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

# Dossier du projet = dossier qui contient ce fichier
RACINE = Path(__file__).resolve().parent

# Les étapes, dans l'ordre. Chaque étape = une liste de scripts à lancer.
# reseau=True : l'étape a besoin d'internet (sautée avec --sans-reseau).
ETAPES = {
    "collecte": {
        "reseau": True,
        "scripts": [
            "collecte/hubeau_hydrometrie.py",
            "collecte/meteo.py",
            "collecte/open_meteo.py",
            "collecte/georisques.py",
        ],
    },
    "nettoyage": {"reseau": False, "scripts": ["nettoyage/nettoyer.py"]},
    "chargement": {"reseau": False, "scripts": ["nettoyage/charger_duckdb.py",
                                                     "nettoyage/charger_series.py"]},
    "prediction": {"reseau": False, "scripts": ["modeles/predire_j3.py"]},
    "export": {"reseau": False, "scripts": ["nettoyage/exporter_dashboard.py"]},
}


def lire_arguments():
    parser = argparse.ArgumentParser(description="Pipeline complet Lendmain")
    parser.add_argument(
        "--etapes",
        default=",".join(ETAPES),
        help="étapes à lancer, séparées par des virgules (défaut : toutes) : " + ", ".join(ETAPES),
    )
    parser.add_argument("--sans-reseau", action="store_true",
                        help="saute les étapes qui ont besoin d'internet (collecte)")
    parser.add_argument("--a-sec", action="store_true",
                        help="affiche ce qui serait lancé, sans rien lancer")
    return parser.parse_args()


def formater_duree(secondes):
    """Transforme 75.3 en '1 min 15 s'."""
    minutes, sec = divmod(round(secondes), 60)
    return f"{minutes} min {sec:02d} s" if minutes else f"{secondes:.1f} s"


def main():
    args = lire_arguments()

    # On vérifie les noms d'étapes demandés, et on garde l'ordre officiel
    demandees = [e.strip() for e in args.etapes.split(",") if e.strip()]
    inconnues = [e for e in demandees if e not in ETAPES]
    if inconnues:
        print(f"Étape(s) inconnue(s) : {', '.join(inconnues)}. Choix possibles : {', '.join(ETAPES)}")
        return 2
    a_lancer = [e for e in ETAPES if e in demandees]

    lignes_journal = []  # le résumé, écrit à la fin dans le fichier journal

    def noter(texte):
        print(texte)
        lignes_journal.append(texte)

    debut_pipeline = time.time()
    noter(f"=== Pipeline Lendmain, {datetime.now():%Y-%m-%d %H:%M:%S}"
          f"{' (à sec)' if args.a_sec else ''} ===")

    code_retour = 0
    for etape in a_lancer:
        infos = ETAPES[etape]
        if args.sans_reseau and infos["reseau"]:
            noter(f"[{etape}] sautée (--sans-reseau)")
            continue

        debut_etape = time.time()
        echec = False
        for script in infos["scripts"]:
            commande = [sys.executable, str(RACINE / script)]
            if args.a_sec:
                noter(f"[{etape}] serait lancé : {' '.join(commande)}")
                continue
            noter(f"[{etape}] lancement de {script}")
            # cwd=RACINE : les scripts trouvent data/, config/, sql/ comme d'habitude
            resultat = subprocess.run(commande, cwd=RACINE)
            if resultat.returncode != 0:
                noter(f"[{etape}] ERREUR : {script} a renvoyé le code {resultat.returncode}")
                echec = True
                code_retour = resultat.returncode
                break

        if not args.a_sec:
            duree = formater_duree(time.time() - debut_etape)
            noter(f"[{etape}] {'ÉCHEC' if echec else 'OK'} en {duree}")
        if echec:
            noter("Arrêt du pipeline à la première erreur : les étapes suivantes ne sont pas lancées.")
            break

    noter(f"=== Fin : {'OK' if code_retour == 0 else 'ÉCHEC'}, durée totale "
          f"{formater_duree(time.time() - debut_pipeline)} ===")

    # Écriture du journal (même en mode à sec, pour garder une trace)
    dossier_journal = RACINE / "data" / "journal"
    dossier_journal.mkdir(parents=True, exist_ok=True)
    fichier = dossier_journal / f"pipeline_{datetime.now():%Y%m%d}.log"
    with open(fichier, "a", encoding="utf-8") as f:
        f.write("\n".join(lignes_journal) + "\n\n")
    print(f"Résumé écrit dans {fichier.relative_to(RACINE)}")
    return code_retour


if __name__ == "__main__":
    sys.exit(main())
