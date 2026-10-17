#!/bin/zsh
# Archivage quotidien des prévisions AROME (lancé chaque matin par une tâche
# planifiée de l'app Claude : macOS interdit aux tâches système classiques,
# launchd ou cron, de lire le dossier Bureau).
#
# Pourquoi ? Météo-France ne garde pas les anciennes prévisions AROME. Pour
# pouvoir tester un jour la pré-alerte avec AROME (comme le notebook 07 avec
# ARPEGE), il faut enregistrer nous-mêmes la prévision de chaque jour.
# Chaque lancement crée un fichier daté dans data/brut/meteofrance_arome/.
#
# Lancement à la main, depuis n'importe où :
#     zsh ~/Desktop/LendMain/collecte/archiver_arome.sh

cd "$(dirname "$0")/.." || exit 1
JOURNAL="data/brut/meteofrance_arome/journal_archivage.log"
mkdir -p data/brut/meteofrance_arome
echo "=== $(date '+%Y-%m-%d %H:%M:%S') ===" >> "$JOURNAL"
.venv/bin/python collecte/meteofrance_arome.py >> "$JOURNAL" 2>&1
echo "code de sortie : $?" >> "$JOURNAL"
