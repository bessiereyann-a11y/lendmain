"""Relais des alertes officielles pour l'Aude (11) et l'Hérault (34).

Lendmain ne remplace pas les services officiels : cette page RELAIE leurs alertes,
puis traduit chaque niveau de couleur en gestes concrets pour la famille, pris dans
le catalogue reco/actions_inondation.csv (sources officielles uniquement).

Trois sources :
1. Vigilance météo de Météo-France (API « DPVigilance », clé METEOFRANCE_API_KEY
   dans .env, la même que pour AROME, mais l'application doit être ABONNÉE à cette
   API sur portail-api.meteofrance.fr).
2. Vigilance crues de Vigicrues (fichier public sans clé : la couleur de chaque
   tronçon de rivière surveillé).
3. APIC / Vigicrues Flash (pluies intenses et crues soudaines par commune) :
   seulement un lien vers la carte officielle, sans téléchargement automatique,
   tant que Météo-France et le SCHAPI n'ont pas répondu à notre demande.

Les couleurs ont le même sens partout : 1 vert, 2 jaune, 3 orange, 4 rouge.

Ce fichier se teste sans Streamlit : les fonctions de téléchargement et de lecture
ne dépendent pas de l'affichage. Seule afficher() utilise Streamlit.
"""

import sys
from pathlib import Path

import pandas as pd
import requests

RACINE = Path(__file__).resolve().parent.parent
sys.path.append(str(RACINE / "collecte"))
from commun import lire_cle_api  # noqa: E402  (lit .env ; ne jamais afficher la clé)
sys.path.append(str(Path(__file__).resolve().parent))
import fraicheur  # noqa: E402  (journal des échecs d'API, bandeau de fraîcheur)

DEPARTEMENTS = {"11": "Aude (11)", "34": "Hérault (34)"}

URL_VIGILANCE_MF = "https://public-api.meteofrance.fr/public/DPVigilance/v1/cartevigilance/encours"
URL_VIGICRUES = "https://www.vigicrues.gouv.fr/services/InfoVigiCru.geojson"

# Pages officielles à ouvrir dans le navigateur (aucune n'est aspirée)
LIENS = {
    "vigilance_11": "https://vigilance.meteofrance.fr/fr/aude",
    "vigilance_34": "https://vigilance.meteofrance.fr/fr/herault",
    "vigicrues": "https://www.vigicrues.gouv.fr/",
    "apic": "https://apic.meteo.fr/",
    "portail_api": "https://portail-api.meteofrance.fr/",
}

# Couleurs officielles : numéro -> (nom, pastille)
COULEURS = {1: ("vert", "🟢"), 2: ("jaune", "🟡"), 3: ("orange", "🟠"), 4: ("rouge", "🔴")}

# Phénomènes de la vigilance Météo-France (numérotation de l'API)
PHENOMENES = {"1": "Vent violent", "2": "Pluie-inondation", "3": "Orages", "4": "Crues",
              "5": "Neige-verglas", "6": "Canicule", "7": "Grand froid", "8": "Avalanches",
              "9": "Vagues-submersion"}
# Ceux qui comptent pour le risque inondation (les autres sont affichés, sans conseils)
PHENOMENES_INONDATION = {"2", "3", "4", "9"}

# Tronçons Vigicrues qui traversent nos deux départements (territoire « Méditerranée
# Ouest » et voisins). Liste faite à la main à partir de la carte Vigicrues : le fichier
# public ne dit pas dans quel département passe chaque tronçon.
TRONCONS = {
    "MO6": "11", "MO7": "11", "MO8": "11", "MO9": "11", "MO10": "11", "MO18": "11",
    "MO15": "11",  # Berre (Corbières)
    "MO11": "11",  # Agly : surtout Pyrénées-Orientales, source dans l'Aude
    "MP1": "11",   # Ariège - Hers vif : l'Hers passe à Chalabre
    "MO1": "34", "MO2": "34", "MO4": "34", "MO5": "34", "MO14": "34",
    "GA6": "34",   # Vidourle : limite Gard / Hérault
}


# ---------- 1. Téléchargement ----------

class CleNonAbonnee(Exception):
    """La clé Météo-France existe mais n'a pas accès à l'API Vigilance."""


def telecharger_vigilance_mf():
    """Carte de vigilance Météo-France en cours (aujourd'hui et demain), au format JSON."""
    entetes = {"apikey": lire_cle_api("METEOFRANCE_API_KEY")}
    reponse = requests.get(URL_VIGILANCE_MF, headers=entetes, timeout=30)
    if reponse.status_code in (401, 403):
        # On n'affiche jamais la clé : seulement la raison du refus
        raise CleNonAbonnee(f"accès refusé par Météo-France (code {reponse.status_code})")
    reponse.raise_for_status()
    return reponse.json()


def telecharger_vigicrues():
    """Couleur de vigilance de chaque tronçon de rivière (fichier GeoJSON public, ~2 Mo)."""
    reponse = requests.get(URL_VIGICRUES, timeout=60)
    reponse.raise_for_status()
    return reponse.json()


# ---------- 2. Lecture : on ne garde que nos départements ----------

def lire_vigilance_mf(donnees):
    """Tableau département x jour x phénomène -> couleur, à partir du JSON Météo-France.

    Le JSON contient une « période » par jour (echeance J = aujourd'hui, J1 = demain),
    et pour chaque domaine (un département) la couleur maximale de chaque phénomène.
    Les départements côtiers ont en plus un domaine « littoral » (code du département
    suivi de 10, par exemple 3410) pour les vagues-submersion : on le rattache au
    département.
    """
    lignes = []
    for periode in donnees.get("product", {}).get("periods", []):
        jour = {"J": "aujourd'hui", "J1": "demain"}.get(periode.get("echeance"), periode.get("echeance"))
        for domaine in periode.get("timelaps", {}).get("domain_ids", []):
            code = str(domaine.get("domain_id"))
            if code in DEPARTEMENTS:
                dep = code
            elif len(code) == 4 and code.endswith("10") and code[:2] in DEPARTEMENTS:
                dep = code[:2]  # domaine littoral
            else:
                continue
            for phenomene in domaine.get("phenomenon_items", []):
                numero = str(phenomene.get("phenomenon_id"))
                lignes.append({"departement": dep, "jour": jour, "phenomene_id": numero,
                               "phenomene": PHENOMENES.get(numero, f"phénomène {numero}"),
                               "couleur": int(phenomene.get("phenomenon_max_color_id", 1))})
    tableau = pd.DataFrame(lignes, columns=["departement", "jour", "phenomene_id", "phenomene", "couleur"])
    # Un même phénomène peut apparaître deux fois (domaine terrestre + littoral) : on garde le pire
    return tableau.groupby(["departement", "jour", "phenomene_id", "phenomene"], as_index=False)["couleur"].max()


def lire_vigicrues(donnees):
    """Tableau des tronçons de l'Aude et de l'Hérault avec leur couleur de vigilance crues."""
    lignes = []
    for troncon in donnees.get("features", []):
        p = troncon["properties"]
        if p.get("CdEntCru") in TRONCONS:
            lignes.append({"departement": TRONCONS[p["CdEntCru"]], "code": p["CdEntCru"],
                           "troncon": p.get("lbentcru"), "couleur": int(p.get("NivInfViCr") or 1)})
    tableau = pd.DataFrame(lignes, columns=["departement", "code", "troncon", "couleur"])
    return tableau.drop_duplicates("code").sort_values(["departement", "couleur", "troncon"],
                                                        ascending=[True, False, True])


def niveau_retenu(vigilance, crues, dep):
    """Couleur la plus grave pour le risque inondation dans un département.

    On prend le maximum entre la vigilance Météo-France (pluie-inondation, orages, crues,
    vagues-submersion, aujourd'hui et demain) et les tronçons Vigicrues du département.
    Renvoie aussi la liste des raisons (pour expliquer d'où vient la couleur).
    """
    raisons = []
    if vigilance is not None and not vigilance.empty:
        mf = vigilance[(vigilance["departement"] == dep) & vigilance["phenomene_id"].isin(PHENOMENES_INONDATION)]
        for _, l in mf[mf["couleur"] >= 2].iterrows():
            raisons.append((l["couleur"], f"Météo-France : {l['phenomene']} {COULEURS[l['couleur']][0]} ({l['jour']})"))
    if crues is not None and not crues.empty:
        vc = crues[(crues["departement"] == dep) & (crues["couleur"] >= 2)]
        for _, l in vc.iterrows():
            raisons.append((l["couleur"], f"Vigicrues : {l['troncon']} {COULEURS[l['couleur']][0]}"))
    niveau = max([1] + [c for c, _ in raisons])
    return niveau, [texte for _, texte in sorted(raisons, reverse=True)]


# ---------- 3. Traduction de chaque couleur en gestes pour la famille ----------
# Pour chaque couleur : une phrase officielle de sens général, puis les actions du
# catalogue (par leur identifiant INO-xxx), puis la place de « Mon ancre » et des
# plans d'évacuation A/B/C. Les textes des actions viennent du catalogue lui-même.

CONSIGNES = {
    1: {"titre": "Pas de vigilance particulière",
        "sens": "Rien à signaler : c'est le bon moment pour se préparer, à froid.",
        "actions": ["INO-001", "INO-002", "INO-003", "INO-006"],
        "ancre": "Remplissez ou relisez votre plan « Mon ancre » en famille : point de retrouvailles, "
                 "qui fait quoi, contact relais hors zone.",
        "plan": "Repérez dès maintenant vos trois plans : A en voiture (seulement avant l'arrivée de l'eau), "
                "B à pied vers le point haut, C à l'abri en hauteur sur place."},
    2: {"titre": "Soyez attentifs",
        "sens": "Des phénomènes habituels dans la région mais localement dangereux sont prévus.",
        "actions": ["INO-004", "INO-003", "INO-002", "INO-006"],
        "ancre": "Ressortez « Mon ancre » : chacun sait où se retrouver et qui appeler hors zone. "
                 "Chargez les téléphones.",
        "plan": "Vérifiez que le chemin du Plan B (à pied vers le point haut) ne longe pas un cours d'eau. "
                "Évitez les sorties près des rivières, gués et berges."},
    3: {"titre": "Soyez très vigilants",
        "sens": "Des phénomènes dangereux sont prévus : tenez-vous au courant et suivez les consignes.",
        "actions": ["INO-019", "INO-020", "INO-022", "INO-016", "INO-007", "INO-023"],
        "ancre": "Activez « Mon ancre » : prévenez le contact relais hors zone, rappelez à chacun son rôle "
                 "et le point de retrouvailles. Ne partez pas chercher les enfants à l'école.",
        "plan": "Plan A (voiture) seulement si les autorités le recommandent et AVANT l'arrivée de l'eau. "
                "Sinon, préparez le Plan C : kit 72 h et refuge à l'étage."},
    4: {"titre": "Vigilance absolue",
        "sens": "Des phénomènes dangereux d'intensité exceptionnelle sont prévus : protégez votre vie.",
        "actions": ["INO-021", "INO-019", "INO-020", "INO-022", "INO-023"],
        "ancre": "Restez où vous êtes en sécurité ; donnez des nouvelles au contact relais par SMS "
                 "et ne téléphonez qu'en cas d'urgence pour laisser les lignes aux secours.",
        "plan": "Suivez immédiatement tout ordre d'évacuation ou de mise à l'abri. Sans ordre : Plan C, à l'abri "
                "en hauteur sur place. Jamais de voiture sur une route inondée, jamais de sous-sol."},
}


def lire_catalogue():
    """Catalogue des actions de prévention (une ligne par action, sources officielles)."""
    return pd.read_csv(RACINE / "reco" / "actions_inondation.csv").set_index("id")


def gestes_famille(niveau, catalogue):
    """Les actions du catalogue à afficher pour une couleur, dans l'ordre choisi (famille ou les deux)."""
    ids = [i for i in CONSIGNES[niveau]["actions"] if i in catalogue.index]
    actions = catalogue.loc[ids]
    return actions[actions["public"].isin(["famille", "les_deux"])]


# ---------- 4. Affichage dans le tableau de bord (Streamlit) ----------

def afficher():
    """Dessine l'onglet « Alertes officielles » (appelé depuis app/tableau_de_bord.py)."""
    import streamlit as st

    # Les services sont interrogés au plus une fois toutes les 10 minutes
    @st.cache_data(ttl=600, show_spinner=False)
    def vigilance_mf():
        return telecharger_vigilance_mf()

    @st.cache_data(ttl=600, show_spinner=False)
    def vigicrues():
        return telecharger_vigicrues()

    st.error("**Les consignes des autorités (préfecture, mairie, Météo-France, Vigicrues) priment toujours.** "
             "Cette page relaie leurs alertes et propose des gestes ; elle ne remplace pas leurs messages. "
             "**En danger immédiat : appelez le 112.**")

    vigilance, crues = None, None
    with st.spinner("Lecture des alertes officielles…"):
        try:
            vigilance = lire_vigilance_mf(vigilance_mf())
            fraicheur.LECTURES_REUSSIES["vigilance_mf"] = pd.Timestamp.now(tz="UTC")
        except CleNonAbonnee as erreur:
            fraicheur.noter_echec("vigilance_mf", erreur)
            st.warning(f"Vigilance Météo-France indisponible ici : {erreur}. La clé du fichier .env n'est "
                       f"sans doute pas abonnée à l'API Vigilance. Sur le [portail des API]({LIENS['portail_api']}), "
                       "abonnez votre application à « Données Publiques Vigilance » (gratuit), puis rechargez. "
                       f"En attendant, consultez [l'Aude]({LIENS['vigilance_11']}) et "
                       f"[l'Hérault]({LIENS['vigilance_34']}) sur vigilance.meteofrance.fr.")
        except Exception as erreur:  # réseau coupé, service indisponible, clé absente...
            fraicheur.noter_echec("vigilance_mf", erreur)
            st.warning(f"Vigilance Météo-France indisponible : {erreur}. Consultez "
                       f"[vigilance.meteofrance.fr]({LIENS['vigilance_11']}).")
        try:
            crues = lire_vigicrues(vigicrues())
            fraicheur.LECTURES_REUSSIES["vigicrues"] = pd.Timestamp.now(tz="UTC")
        except Exception as erreur:
            fraicheur.noter_echec("vigicrues", erreur)
            st.warning(f"Vigicrues indisponible : {erreur}. Consultez [vigicrues.gouv.fr]({LIENS['vigicrues']}).")
    st.caption(f"Lu le {pd.Timestamp.now(tz='Europe/Paris'):%d/%m/%Y à %H:%M} (heure de Paris), "
               "mis à jour au plus toutes les 10 minutes. Sources : Météo-France (vigilance météo), "
               "Vigicrues (vigilance crues).")

    # Sans aucune source, on ne devine pas : afficher « vert » serait faussement rassurant
    if vigilance is None and crues is None:
        st.error("Aucune alerte officielle n'a pu être lue : la couleur du jour est **inconnue**. "
                 f"Consultez directement [Météo-France]({LIENS['vigilance_11']}) et [Vigicrues]({LIENS['vigicrues']}).")
        return

    catalogue = lire_catalogue()
    for colonne, (dep, nom) in zip(st.columns(2), DEPARTEMENTS.items()):
        with colonne:
            niveau, raisons = niveau_retenu(vigilance, crues, dep)
            nom_couleur, pastille = COULEURS[niveau]
            consigne = CONSIGNES[niveau]
            st.subheader(f"{pastille} {nom} · {nom_couleur}")
            boite = {1: st.success, 2: st.info, 3: st.warning, 4: st.error}[niveau]
            boite(f"**{consigne['titre']}.** {consigne['sens']}")
            if vigilance is None or crues is None:
                st.caption("⚠️ Couleur calculée avec une seule des deux sources : elle peut être sous-estimée, "
                           "vérifiez sur les sites officiels.")
            if raisons:
                st.markdown("**Pourquoi cette couleur :**\n" + "\n".join(f"- {r}" for r in raisons))

            # Ce que fait la famille, maintenant
            st.markdown("**Ce que fait la famille maintenant**")
            st.markdown(f"- ⚓ **Mon ancre** : {consigne['ancre']}\n- 🧭 **Évacuation** : {consigne['plan']}")
            for _, action in gestes_famille(niveau, catalogue).iterrows():
                with st.expander(action["titre"]):
                    st.write(action["action"])
                    st.caption(f"Source officielle : [{action['source_nom']}]({action['source_url']})")

            # Le détail des deux sources
            with st.expander("Détail de la vigilance Météo-France"):
                if vigilance is None or vigilance.empty:
                    st.write("Non disponible.")
                else:
                    detail = vigilance[vigilance["departement"] == dep].pivot_table(
                        index="phenomene", columns="jour", values="couleur", aggfunc="max")
                    st.dataframe(detail.map(lambda c: " ".join(reversed(COULEURS[int(c)])) if pd.notna(c) else ""))
                st.markdown(f"[Carte officielle Météo-France]({LIENS['vigilance_' + dep]})")
            with st.expander("Détail de la vigilance crues (Vigicrues)"):
                if crues is None or crues.empty:
                    st.write("Non disponible.")
                else:
                    tron = crues[crues["departement"] == dep].copy()
                    tron["vigilance"] = tron["couleur"].map(lambda c: " ".join(reversed(COULEURS[c])))
                    st.dataframe(tron[["troncon", "vigilance"]], hide_index=True, width="stretch")
                st.markdown(f"[Carte officielle Vigicrues]({LIENS['vigicrues']})")

    st.markdown("---")
    st.markdown("**Pluies intenses et crues soudaines, commune par commune** (petits cours d'eau que Vigicrues "
                f"ne surveille pas) : ouvrez la [carte APIC / Vigicrues Flash]({LIENS['apic']}). "
                "Ces avertissements sont envoyés d'abord aux mairies, qui préviennent les habitants : "
                "renseignez-vous auprès de la vôtre sur son système d'alerte.")
    st.caption("Lendmain n'aspire pas cette carte : nous attendons la réponse de Météo-France et du SCHAPI "
               "pour savoir si et comment ses données peuvent être réutilisées. Les gestes proposés viennent "
               "du catalogue reco/actions_inondation.csv (Géorisques, gouvernement, sources officielles).")
