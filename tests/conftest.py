"""Réglages communs aux tests : rend importables les dossiers du projet.

Les scripts du projet ne sont pas un « paquet » Python : on ajoute donc
collecte/, nettoyage/ et modeles/ au chemin de recherche des modules.
Aucun test n'utilise Internet ni le dossier data/.
"""
import sys
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
for dossier in ["collecte", "nettoyage", "modeles"]:
    sys.path.insert(0, str(RACINE / dossier))
