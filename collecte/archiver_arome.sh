#!/bin/bash
# Archivage quotidien des prévisions AROME (lancé chaque matin par une tâche
# planifiée de l'app Claude sur le Mac, ou par GitHub Actions : voir
# .github/workflows/archiver_arome.yml).
#
# Pourquoi ? Météo-France ne garde les anciennes prévisions AROME que quelques
# jours. Pour pouvoir tester un jour la pré-alerte avec AROME (comme le notebook
# 07 avec ARPEGE), il faut enregistrer nous-mêmes la prévision de chaque jour.
# Chaque lancement crée un fichier daté dans data/brut/meteofrance_arome/.
#
# Ce que fait ce script :
#   1. jusqu'à 3 tentatives (pause de 5 puis 10 minutes entre deux) ;
#   2. chaque tentative lance le collecteur avec --rattrapage : il archive le
#      dernier calcul ET les calculs passés encore proposés et pas encore archivés ;
#   3. vérifie qu'un fichier du jour (calcul d'aujourd'hui, en UTC) existe et
#      n'est pas vide ;
#   4. écrit une ligne REUSSITE ou ECHEC dans data/journal/archiver_arome.log
#      (le détail de chaque tentative va dans data/journal/archiver_arome_detail.log).
# Code de sortie : 0 si réussite, 1 si échec (GitHub Actions affiche alors une croix rouge).
#
# Lancement à la main, depuis n'importe quel dossier (chemin du dépôt à adapter) :
#     bash chemin/vers/LendMain/collecte/archiver_arome.sh
# Pour tester sans attendre entre les tentatives : PAUSE_S=0 bash collecte/archiver_arome.sh

# Le script utilise la syntaxe bash. S'il est lancé par zsh (ancienne commande
# « zsh .../archiver_arome.sh » de la tâche planifiée du Mac), zsh s'arrêterait
# sur le motif de fichier sans correspondance (« no matches found ») : on se
# relance donc avec bash.
if [ -z "$BASH_VERSION" ]; then exec bash "$0" "$@"; fi

# On se place à la racine du dépôt (le dossier parent de collecte/), où qu'il soit
cd "$(dirname "$0")/.." || exit 1

DOSSIER_ARCHIVE="data/brut/meteofrance_arome"
DOSSIER_JOURNAL="data/journal"
JOURNAL="$DOSSIER_JOURNAL/archiver_arome.log"          # une ligne par lancement
DETAIL="$DOSSIER_JOURNAL/archiver_arome_detail.log"    # tout ce qu'affiche Python
TENTATIVES=3
PAUSE_S="${PAUSE_S:-300}"   # 5 minutes, multiplié par le numéro de la tentative
# Options du collecteur. Sur GitHub Actions, le disque est vide à chaque fois :
# le rattrapage y retéléchargerait tout, donc le workflow met OPTIONS="".
OPTIONS="${OPTIONS---rattrapage}"
mkdir -p "$DOSSIER_ARCHIVE" "$DOSSIER_JOURNAL"

# Python de l'environnement virtuel sur le Mac, sinon celui du système (GitHub Actions)
if [ -x .venv/bin/python ]; then PYTHON=.venv/bin/python; else PYTHON=python3; fi

# Vérifie qu'un fichier du calcul d'aujourd'hui existe et contient des lignes.
# Les fichiers s'appellent mesures_calculAAAAMMJJHH_<horodatage>.csv.gz.
fichier_du_jour_ok() {
    local jour fichier
    jour=$(date -u +%Y%m%d)
    for fichier in "$DOSSIER_ARCHIVE"/mesures_calcul"$jour"??_*.csv.gz; do
        [ -s "$fichier" ] || continue                       # absent ou taille 0
        # Plus d'une ligne une fois décompressé = en-tête + au moins une prévision
        if [ "$(gzip -cd "$fichier" 2>/dev/null | head -n 2 | wc -l)" -ge 2 ]; then
            echo "$fichier"
            return 0
        fi
    done
    return 1
}

for essai in $(seq 1 "$TENTATIVES"); do
    echo "=== $(date '+%Y-%m-%d %H:%M:%S') tentative $essai/$TENTATIVES ===" >> "$DETAIL"
    "$PYTHON" collecte/meteofrance_arome.py $OPTIONS >> "$DETAIL" 2>&1
    code=$?
    echo "code de sortie : $code" >> "$DETAIL"
    # Un échec de rattrapage d'un vieux calcul n'est pas grave si le jour est là
    if fichier=$(fichier_du_jour_ok); then
        echo "$(date '+%Y-%m-%d %H:%M:%S') REUSSITE tentative $essai, code $code, $(basename "$fichier")" >> "$JOURNAL"
        exit 0
    fi
    if [ "$essai" -lt "$TENTATIVES" ]; then
        sleep $((PAUSE_S * essai))
    fi
done

echo "$(date '+%Y-%m-%d %H:%M:%S') ECHEC après $TENTATIVES tentatives (dernier code $code), voir $DETAIL" >> "$JOURNAL"
exit 1
