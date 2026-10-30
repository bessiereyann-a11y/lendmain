"""Tableau de bord Lendmain (version 1) : risque inondation dans l'Aude et l'Hérault.

Application web locale construite avec Streamlit : chaque fois qu'on change un
filtre, Streamlit relance ce script de haut en bas et redessine la page.

Elle lit la base data/lendmain.duckdb en LECTURE SEULE (aucune modification),
à travers les vues de sql/vues_dashboard.sql.

Lancement, depuis le dossier LendMain :
    .venv/bin/streamlit run app/tableau_de_bord.py
La page s'ouvre dans le navigateur (adresse http://localhost:8501).

Avant de relancer charger_duckdb.py ou predire_j3.py, fermer l'application
(Ctrl+C dans le Terminal) : DuckDB n'accepte pas qu'un programme écrive dans
la base pendant qu'un autre la lit.
"""

import sys
from pathlib import Path

import duckdb
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "data" / "lendmain.duckdb"
NOMS_DEPARTEMENTS = {"11": "Aude (11)", "34": "Hérault (34)"}
COULEURS_STATUT = {"normal": "#2f855a", "à surveiller": "#dd6b20",
                   "au-dessus du seuil": "#c53030", "pas de seuil": "#a0aec0"}

st.set_page_config(page_title="Lendmain · Inondations", page_icon="🌊", layout="wide")


# ---------- Lecture des données ----------
# @st.cache_data garde le résultat en mémoire : la requête n'est refaite que si
# ses paramètres changent (ou au bout de 10 minutes), ce qui rend la page rapide.

@st.cache_data(ttl=600)
def lire(requete, parametres=None):
    """Exécute une requête SQL sur la base, en lecture seule, et renvoie un tableau."""
    with duckdb.connect(str(BASE), read_only=True) as con:
        con.execute("SET TimeZone = 'UTC'")
        return con.execute(requete, parametres or []).df()


# ---------- En-tête ----------
st.title("🌊 Lendmain · Risque inondation dans l'Aude et l'Hérault")
st.caption("Prototype de portfolio (données publiques). **Les consignes de Vigicrues, de Météo-France "
           "et des autorités priment toujours** : ce tableau de bord n'est pas un outil d'alerte officiel.")

# Bandeau « Fraîcheur des données » (logique dans app/fraicheur.py). Les lectures réussies
# de Vigilance et Vigicrues sont celles du chargement précédent (module gardé en mémoire),
# les échecs viennent du journal data/brut/echecs_api.csv.
sys.path.append(str(RACINE / "app"))
import fraicheur as module_fraicheur  # noqa: E402  (nom distinct de la variable « fraicheur » plus bas)
module_fraicheur.afficher_bandeau(dates_connues=module_fraicheur.LECTURES_REUSSIES)

if not BASE.exists():
    st.error("La base data/lendmain.duckdb est introuvable. Lancez d'abord nettoyage/charger_duckdb.py "
             "puis modeles/predire_j3.py.")
    st.stop()

onglet_alertes, onglet_direct, onglet_communes, onglet_stations, onglet_courbes, onglet_modele = st.tabs(
    ["🚨 Alertes officielles", "⚡ En direct", "🏘️ Communes", "📍 Stations (dernière collecte)",
     "📈 Débits et pluie", "🔮 Modèle J+3"])


# ---------- Alertes officielles (Météo-France, Vigicrues, lien APIC) ----------
# Tout le code est dans app/alertes_officielles.py, pour garder ce fichier lisible
with onglet_alertes:
    import alertes_officielles
    alertes_officielles.afficher()


# ---------- 0. En direct ----------
# Le modèle est entraîné une seule fois par session (@st.cache_resource le garde en mémoire)
@st.cache_resource
def module_direct():
    """Charge modeles/direct_j3.py une seule fois (ses modèles restent en mémoire)."""
    import sys
    sys.path.append(str(RACINE / "modeles"))
    import direct_j3
    return direct_j3


@st.cache_resource
def module_arome():
    """Charge le collecteur collecte/meteofrance_arome.py (prévision AROME de Météo-France)."""
    import sys
    sys.path.append(str(RACINE / "collecte"))
    import meteofrance_arome
    return meteofrance_arome


# AROME demande une requête par heure prévue (environ 1 minute en tout) : on garde le
# résultat 30 minutes. Le calcul utilisé fait partie des paramètres, donc dès qu'un
# nouveau calcul AROME sort, il est téléchargé à la place de l'ancien.
@st.cache_data(ttl=1800, show_spinner=False)
def prevision_arome(calcul):
    arome = module_arome()
    return arome.pluie_horaire(arome.lire_points(), calcul)


def comparer_arpege_arome(arpege, arome, noms_postes):
    """Pluie prévue par ARPEGE et par AROME sur les MÊMES heures, par groupe de pluviomètres.

    arpege, arome : pluie heure par heure (index : heure UTC, une colonne par pluviomètre).
    AROME s'arrête au bout de 51 heures : on coupe ARPEGE au même endroit pour que la
    comparaison soit juste. Renvoie (tableau à afficher, phrase sur le point le plus arrosé).
    """
    crue_j3 = module_direct().crue_j3
    maintenant = pd.Timestamp.now(tz="UTC").tz_localize(None).floor("h")
    fin = arome.index.max()
    aujourd_hui = maintenant.normalize()
    lignes = {}
    for k in range(3):
        jour = aujourd_hui + pd.Timedelta(days=k)
        if k == 0:
            libelle = "Aujourd'hui (heures restantes)"
        else:
            libelle = jour.strftime("%a %d/%m")
            if fin < jour + pd.Timedelta(hours=23):
                libelle += f" (jusqu'à {fin:%H}h UTC)"
        # Heures retenues : ce jour-là, après maintenant, et couvertes par AROME
        def garder(pluie):
            return pluie[(pluie.index.normalize() == jour) & (pluie.index > maintenant) & (pluie.index <= fin)]
        sommes = {"ARPEGE": garder(arpege).sum(), "AROME": garder(arome).sum()}
        ligne = {}
        for modele, somme in sommes.items():
            groupes = crue_j3.pluie_par_groupe(somme.to_frame().T)
            ligne[f"Orbieu · {modele}"] = groupes["pluie_orbieu_moy"].iloc[0]
            ligne[f"Aude · {modele}"] = groupes["pluie_aude_moy"].iloc[0]
        lignes[libelle] = ligne
    tableau = pd.DataFrame(lignes).T.round(1)
    # Les deux modèles côte à côte pour chaque côté du bassin
    tableau = tableau[["Orbieu · ARPEGE", "Orbieu · AROME", "Aude · ARPEGE", "Aude · AROME"]]
    # Le pluviomètre le plus arrosé selon AROME d'ici la fin de sa prévision
    total = arome[arome.index > maintenant].sum()
    if total.max() > 0:
        phrase = (f"Point le plus arrosé selon AROME d'ici le {fin:%d/%m à %H}h UTC : "
                  f"**{noms_postes.get(total.idxmax(), total.idxmax()).title()}, {total.max():.0f} mm**.")
    else:
        phrase = "AROME ne prévoit pas de pluie sur les pluviomètres du modèle."
    return tableau, phrase


with onglet_direct:
    st.markdown("**Probabilité de crue à Saint-Marcel-sur-Aude dans les 3 prochains jours, calculée maintenant** "
                "à partir des débits Hub'Eau en temps réel, de la pluie observée par Météo-France et de la "
                "prévision de pluie ARPEGE (Open-Meteo). La prévision AROME de Météo-France peut être "
                "affichée en complément, pour comparer.")
    if st.button("🔄 Actualiser", type="primary"):
        with st.spinner("Téléchargement des données du jour…"):
            try:
                st.session_state["direct"] = module_direct().calculer()
                st.session_state["direct_heure"] = pd.Timestamp.now(tz="Europe/Paris")
            except Exception as erreur:  # réseau coupé, service indisponible...
                st.error(f"Impossible de récupérer les données en direct : {erreur}")

    resultat = st.session_state.get("direct")
    if resultat is None:
        st.info("Cliquez sur « Actualiser » (environ 15 secondes la première fois).")
    else:
        heure = st.session_state["direct_heure"]
        noms = {"carcassonne": "Carcassonne", "trebes": "Trèbes", "puicheric": "Puichéric",
                "luc_orbieu": "Luc-sur-Orbieu", "villedaigne": "Villedaigne", "st_marcel": "Saint-Marcel"}
        p = resultat["probabilite"]
        c1, c2, c3 = st.columns(3)
        c1.metric("Probabilité de crue à J+3", f"{p:.0%}",
                  help="Probabilité que le débit max dépasse le seuil entre demain et dans 3 jours")
        c2.metric("Alerte du modèle (≥ 50 %)", "OUI" if resultat["alerte"] else "non")
        c3.metric("Seuil de crue (statistique)", f"{resultat['seuil']:.0f} m³/s")
        st.caption(f"Calculé le {heure:%d/%m/%Y à %H:%M} (heure de Paris), pour le jour {resultat['jour']:%d/%m/%Y}.")
        if 0.4 <= p <= 0.6:
            st.info("Probabilité **proche du seuil d'alerte** (entre 40 et 60 %) : le résultat peut basculer "
                    "d'un côté ou de l'autre à la prochaine actualisation. À lire comme « situation à surveiller ».")

        c4, c5 = st.columns(2)
        with c4:
            st.markdown("**Pluie sur 7 jours, jusqu'à ce soir** (moyenne des pluviomètres)")
            st.write({k: f"{v:.1f} mm" for k, v in resultat["pluie_7j"].items()})
            st.markdown("**Dont aujourd'hui** (observé + prévu pour les heures restantes)")
            st.write({k: f"{v:.1f} mm" for k, v in resultat["pluie_aujourdhui"].items()})
            st.markdown("**Pluie prévue par ARPEGE, jour par jour** (mm)")
            prevision = resultat["prevision_par_jour"].rename(
                columns={"pluie_orbieu_moy": "côté Orbieu", "pluie_aude_moy": "côté Aude"})
            prevision.index = prevision.index.strftime("%a %d/%m")
            st.dataframe(prevision)
        with c5:
            st.markdown("**Fraîcheur des données de débit**")
            fraicheur = resultat["fraicheur_stations"].rename("dernier relevé (UTC)")
            fraicheur.index = [noms.get(i, i) for i in fraicheur.index]
            st.dataframe(fraicheur)
            st.caption(f"Pluie observée connue jusqu'à {resultat['derniere_heure_pluie_utc']:%d/%m %H:%M} UTC "
                       "(Météo-France met ce fichier à jour une fois par jour). Les heures suivantes "
                       "d'aujourd'hui sont complétées par la prévision ARPEGE.")

        # Deuxième avis : AROME, le modèle fin de Météo-France (maille de 1 km, jusqu'à 51 h).
        # Bouton séparé, car il faut environ 1 minute (une requête par heure prévue).
        st.markdown("**Deuxième avis : prévision AROME de Météo-France** (maille de 1 km, plus précise "
                    "pour les orages, mais limitée à environ 2 jours)")
        if st.button("🌧️ Comparer avec AROME (environ 1 minute)"):
            with st.spinner("Téléchargement de la prévision AROME, heure par heure…"):
                try:
                    calcul = module_arome().dernier_calcul()
                    st.session_state["arome"] = (calcul, prevision_arome(calcul))
                except Exception as erreur:  # clé absente ou refusée, service indisponible...
                    st.error(f"Impossible de récupérer la prévision AROME : {erreur}")
        if "arome" in st.session_state and "prevision_horaire" in resultat:
            calcul, pluie_arome = st.session_state["arome"]
            noms_postes = module_arome().lire_points().set_index("code_point")["nom"].to_dict()
            tableau, phrase = comparer_arpege_arome(resultat["prevision_horaire"], pluie_arome, noms_postes)
            st.dataframe(tableau)
            st.markdown(phrase)
            st.caption(f"Moyenne des pluviomètres de chaque côté, en mm, sur les mêmes heures pour les deux modèles. "
                       f"Calcul AROME du {calcul.tz_convert('Europe/Paris'):%d/%m à %H:%M} (heure de Paris). "
                       "AROME ne va pas jusqu'à J+3 : **le modèle de crue utilise toujours ARPEGE** (c'est avec "
                       "lui qu'il a été testé). Si AROME prévoit nettement plus de pluie, la probabilité "
                       "affichée est sans doute sous-estimée.")
        elif "arome" in st.session_state:
            st.info("Cliquez d'abord sur « Actualiser » pour pouvoir comparer avec ARPEGE.")

        # Quel modèle a servi, et ce qu'il vaut sur la période de test
        utilisees = resultat["stations_utilisees"]
        sc = resultat["scores_modele"]
        st.markdown("**Modèle utilisé aujourd'hui** : "
                    + (("débits de " + ", ".join(noms.get(s, s) for s in utilisees) + " + pluie et prévisions")
                       if utilisees else "pluie observée et prévue seulement (aucune station de débit ne transmet)"))
        st.caption(f"Ce modèle a été entraîné sans les stations muettes. Sur la période de test "
                   f"({sc['periode']}, vraies prévisions ARPEGE) : rappel {sc['rappel']:.0%} "
                   f"({sc['crues_manquees']} jours de crue manqués), précision {sc['precision']:.0%} "
                   f"({sc['fausses_alertes']} fausses alertes), {sc['episodes_vus']} épisode(s) sur "
                   f"{sc['episodes']} vus 1 à 3 jours à l'avance. Avec les 6 stations : rappel 93 %, précision 74 %.")

        # Avertissements honnêtes sur la qualité du calcul du jour
        vides = resultat["stations_sans_donnees_du_jour"]
        if vides:
            st.warning("⚠️ Pas de débit aujourd'hui pour : " + ", ".join(noms.get(v, v) for v in vides)
                       + ". Le calcul utilise un modèle entraîné sans ces stations (scores ci-dessus) : "
                       "il reste utile mais un peu moins précis. Certaines stations n'émettent plus en "
                       "temps réel (panne, maintenance).")
        if "st_marcel" in vides:
            st.warning("⚠️ La station cible elle-même (Saint-Marcel) ne transmet pas aujourd'hui : "
                       "impossible de vérifier son niveau actuel.")
    st.caption("Ce calcul est un prototype. **En cas de doute, suivez Vigicrues (vigicrues.gouv.fr) et les "
               "consignes des autorités.**")


# ---------- Menus dépliants des recommandations ----------
# On écrit un peu de HTML : les balises <details>/<summary> font des menus qui se
# déplient au clic, fermés par défaut. Au survol d'un titre de menu, une bulle
# (« infobulle ») montre ce qu'il contient, grâce à un petit style CSS.
CATEGORIES = [("vie", "🆘", "Protéger les vies"), ("resilience", "🏠", "Garder un logement habitable"),
              ("biens", "📦", "Protéger ses biens"), ("finances", "💶", "Sécuriser ses finances")]
PLANS = {"voiture": "Plan A · en voiture, avant l'arrivée de l'eau",
         "a_pied_point_haut": "Plan B · à pied vers le point haut",
         "abri_sur_place": "Plan C · à l'abri en hauteur sur place"}
STYLE_MENUS = """
<style>
.lm details { border: 1px solid rgba(128,128,128,.35); border-radius: 8px; margin: 6px 0; padding: 0 12px; }
.lm details[open] { padding-bottom: 8px; }
.lm summary { cursor: pointer; padding: 8px 0; font-weight: 600; position: relative; list-style-position: inside; }
.lm .moment > summary { font-size: 1.1rem; }
.lm .action > summary { font-weight: 500; }
.lm .action { border-style: dashed; }
.lm .detail { margin: 4px 0 0 0; line-height: 1.5; }
.lm .detail b { font-weight: 600; }
/* Infobulle : apparaît au survol du titre d'un menu (texte pris dans l'attribut data-bulle) */
.lm summary[data-bulle]:hover::after {
  content: attr(data-bulle); white-space: pre-line; position: absolute; left: 24px; top: 100%;
  z-index: 10; min-width: 260px; max-width: 460px; padding: 8px 10px; border-radius: 6px;
  background: #1a202c; color: #f7fafc; font-size: .85rem; font-weight: 400;
  box-shadow: 0 4px 12px rgba(0,0,0,.3); pointer-events: none;
}
</style>
"""


def menus_recommandations(actions):
    """Construit les menus dépliants : moment (avant/pendant/après) > catégorie > action."""
    from html import escape as echapper  # affiche le texte tel quel, sans risque de casser le HTML

    def escape(valeur):
        """Texte prêt pour le HTML ; une case vide de la base (NaN, None) devient un texte vide."""
        return echapper(str(valeur)) if pd.notna(valeur) else ""
    morceaux = [STYLE_MENUS, '<div class="lm">']
    for moment, titre_moment in [("avant", "Avant"), ("pendant", "Pendant"), ("apres", "Après")]:
        bloc = actions[actions["moment"] == moment]
        if bloc.empty:
            continue
        # Bulle du menu « moment » : les catégories qu'il contient, avec leur nombre d'actions
        resume = [f"{icone} {nom} : {(bloc['priorite_libelle'] == code).sum()}"
                  for code, icone, nom in CATEGORIES if (bloc["priorite_libelle"] == code).any()]
        bulle = "Catégories dans ce menu :\n" + "\n".join(resume)
        morceaux.append(f'<details class="moment"><summary data-bulle="{escape(bulle)}">'
                        f'{titre_moment} l\'inondation · {len(bloc)} actions</summary>')
        for code, icone, nom in CATEGORIES:
            groupe = bloc[bloc["priorite_libelle"] == code]
            if groupe.empty:
                continue
            # Bulle du menu « catégorie » : la liste des actions qu'il contient
            bulle = "\n".join(f"• {t}" for t in groupe["titre"])
            morceaux.append(f'<details class="categorie"><summary data-bulle="{escape(bulle)}">'
                            f'{icone} {nom} ({len(groupe)})</summary>')
            for _, a in groupe.iterrows():
                lignes = [f'<p class="detail">{escape(a["action"])}</p>']
                if a["niveau_evacuation"] in PLANS:
                    lignes.append(f'<p class="detail"><b>Évacuation :</b> {escape(PLANS[a["niveau_evacuation"]])}</p>')
                if pd.notna(a["note_cout"]) and a["note_cout"]:
                    lignes.append(f'<p class="detail"><b>Coût indicatif :</b> {escape(a["note_cout"])}</p>')
                if pd.notna(a["aides"]) and a["aides"]:
                    lignes.append(f'<p class="detail"><b>Aides :</b> {escape(a["aides"])}</p>')
                if pd.notna(a["protege_contre"]) and a["protege_contre"]:
                    lignes.append(f'<p class="detail"><b>Protège contre :</b> {escape(a["protege_contre"])}</p>')
                lignes.append(f'<p class="detail"><b>Source officielle :</b> <a href="{escape(a["source_url"])}" '
                              f'target="_blank" rel="noopener">{escape(a["source_nom"])}</a></p>')
                morceaux.append(f'<details class="action"><summary>{escape(a["titre"])}</summary>'
                                + "".join(lignes) + "</details>")
            morceaux.append("</details>")
        morceaux.append("</details>")
    morceaux.append("</div>")
    return "".join(morceaux)


# ---------- 1. Communes ----------
with onglet_communes:
    communes = lire("SELECT * FROM v_communes_risque")
    communes["département"] = communes["departement"].map(NOMS_DEPARTEMENTS)

    col_filtre, col_commune = st.columns([1, 2])
    deps = col_filtre.multiselect("Département", list(NOMS_DEPARTEMENTS.values()),
                                  default=list(NOMS_DEPARTEMENTS.values()))
    choix = communes[communes["département"].isin(deps)]
    nom_commune = col_commune.selectbox("Commune (pour voir sa fiche)",
                                        ["—"] + sorted(choix["nom"].unique().tolist()))

    # Indicateurs en haut de page
    a, b, c, d = st.columns(4)
    a.metric("Communes", f"{len(choix):,}".replace(",", " "))
    b.metric("Arrêtés inondation (1982-2026)", f"{choix['nb_arretes_inondation'].sum():,}".replace(",", " "))
    c.metric("Communes avec un PPR inondation", f"{choix['a_ppr_inondation'].sum():,}")
    d.metric("Communes en TRI", f"{choix['a_tri'].sum():,}")

    # Carte : un point par commune, plus gros et plus foncé quand il y a eu beaucoup d'arrêtés
    carte = px.scatter_map(
        choix, lat="latitude", lon="longitude", size="nb_arretes_inondation",
        color="nb_arretes_inondation", color_continuous_scale="Blues", size_max=18,
        hover_name="nom",
        hover_data={"population": ":,", "nb_arretes_inondation": True, "a_azi": True,
                    "a_tri": True, "a_ppr_inondation": True, "latitude": False, "longitude": False},
        labels={"nb_arretes_inondation": "Arrêtés inondation", "a_azi": "Atlas zones inondables",
                "a_tri": "Territoire à risque (TRI)", "a_ppr_inondation": "PPR inondation"},
        zoom=7.3, center={"lat": 43.35, "lon": 3.0}, map_style="open-street-map", height=560)
    carte.update_layout(margin=dict(l=0, r=0, t=0, b=0))
    st.plotly_chart(carte, width="stretch")
    st.caption("Source : Géorisques (arrêtés de catastrophe naturelle « inondations et coulées de boue », "
               "AZI, TRI, PPR), INSEE via geo.api.gouv.fr. Un point = le centre de la commune.")

    if nom_commune != "—":
        fiche = choix[choix["nom"] == nom_commune].iloc[0]
        st.subheader(f"Fiche : {fiche['nom']} ({fiche['département']})")
        f1, f2, f3 = st.columns(3)
        f1.metric("Population", f"{fiche['population']:,}".replace(",", " "))
        f2.metric("Arrêtés inondation", int(fiche["nb_arretes_inondation"]),
                  help="Nombre d'arrêtés de catastrophe naturelle pour inondation depuis 1982")
        f3.metric("Dont depuis 2000", int(fiche["nb_arretes_inondation_depuis_2000"]))
        oui_non = lambda v: "oui" if v else "non"
        st.markdown(f"- Atlas des zones inondables (AZI) : **{oui_non(fiche['a_azi'])}**\n"
                    f"- Territoire à risque important d'inondation (TRI) : **{oui_non(fiche['a_tri'])}**\n"
                    f"- Plan de prévention du risque inondation (PPR) : **{oui_non(fiche['a_ppr_inondation'])}**")
        arretes = lire("""SELECT date_debut AS début, date_fin AS fin, date_publication AS publication_JO, description
                          FROM evenements WHERE code_insee = ? AND code_risque = 'inondation'
                          ORDER BY date_debut DESC""", [fiche["code_insee"]])
        # Liste repliée par défaut pour ne pas allonger la page
        with st.expander(f"📜 Liste des arrêtés inondation ({len(arretes)})"):
            st.dataframe(arretes, hide_index=True, width="stretch")

        # Recommandations adaptées à l'exposition de la commune
        st.subheader("Que faire ? Recommandations pour cette commune")
        st.warning("**Les consignes des autorités (préfecture, mairie, Vigicrues, Météo-France) priment toujours** "
                   "sur ces recommandations. En cas d'ordre d'évacuation ou de mise à l'abri, suivez-le.")
        zone_inondable = bool(fiche["a_azi"] or fiche["a_tri"] or fiche["a_ppr_inondation"])
        conditions = ["toutes"] + (["zone_inondable"] if zone_inondable else []) \
            + (["ppr_inondation"] if fiche["a_ppr_inondation"] else [])
        actions = lire("""SELECT * FROM actions_prevention
                          WHERE code_risque = 'inondation' AND list_contains(?, condition_exposition)
                          ORDER BY CASE moment WHEN 'avant' THEN 1 WHEN 'pendant' THEN 2 ELSE 3 END,
                                   priorite, id""", [conditions])
        if actions.empty:
            st.info("Catalogue non chargé : relancez nettoyage/charger_duckdb.py.")
        else:
            raison = ("zone inondable connue (" + ", ".join(
                n for n, v in [("AZI", fiche["a_azi"]), ("TRI", fiche["a_tri"]),
                               ("PPR inondation", fiche["a_ppr_inondation"])] if v) + ")"
                      if zone_inondable else "pas de document de zone inondable : consignes générales seulement")
            st.caption(f"{len(actions)} actions retenues · {raison} · "
                       f"{int(fiche['nb_arretes_inondation'])} arrêtés inondation depuis 1982.")
            public = st.radio("Pour qui ?", ["famille", "pro"], horizontal=True,
                              format_func={"famille": "Famille", "pro": "Professionnel"}.get)
            actions = actions[actions["public"].isin([public, "les_deux"])]
            st.html(menus_recommandations(actions))
            st.caption("Cliquez sur un menu pour le déplier ; survolez son titre pour voir ce qu'il contient. "
                       "🆘 vie · 🏠 logement habitable · 📦 biens · 💶 finances. Recommandations indépendantes, "
                       "sans offre partenaire ; coûts indicatifs tirés des documents officiels (souvent HT, prix 2011).")


# ---------- 2. Stations aujourd'hui ----------
with onglet_stations:
    stations = lire("SELECT * FROM v_stations_dernier_niveau")
    dernier = stations["date_releve_utc"].max()
    st.markdown(f"Dernier relevé disponible : **{dernier:%d/%m/%Y %H:%M} UTC** "
                "(données Hub'Eau, mises à jour en relançant la collecte).")

    compte = stations["statut"].value_counts()
    cols = st.columns(len(COULEURS_STATUT))
    for col, statut in zip(cols, COULEURS_STATUT):
        col.metric(statut.capitalize(), int(compte.get(statut, 0)))

    carte_st = px.scatter_map(
        stations, lat="latitude", lon="longitude", color="statut",
        color_discrete_map=COULEURS_STATUT, hover_name="nom",
        hover_data={"cours_eau": True, "debit_m3s": True, "seuil_debit_m3s": ":.0f",
                    "ratio_seuil": True, "hauteur_m": True, "latitude": False, "longitude": False},
        labels={"debit_m3s": "Débit (m³/s)", "seuil_debit_m3s": "Seuil (m³/s)",
                "ratio_seuil": "Part du seuil", "hauteur_m": "Hauteur (m)", "cours_eau": "Cours d'eau"},
        zoom=7.3, center={"lat": 43.35, "lon": 3.0}, map_style="open-street-map", height=520)
    carte_st.update_traces(marker=dict(size=11))
    carte_st.update_layout(margin=dict(l=0, r=0, t=0, b=0), legend_title_text="Statut")
    st.plotly_chart(carte_st, width="stretch")
    st.caption("Seuil = débit dépassé 1 jour sur 100 entre 2015 et 2022 à cette station (seuil statistique, "
               "pas un seuil officiel Vigicrues). « À surveiller » = plus de la moitié du seuil.")

    tableau = stations[["nom", "cours_eau", "debit_m3s", "seuil_debit_m3s", "ratio_seuil",
                        "hauteur_m", "statut", "date_releve_utc"]].sort_values("ratio_seuil", ascending=False)
    st.dataframe(tableau, hide_index=True, width="stretch",
                 column_config={"nom": "Station", "cours_eau": "Cours d'eau", "debit_m3s": "Débit (m³/s)",
                                "seuil_debit_m3s": st.column_config.NumberColumn("Seuil (m³/s)", format="%.0f"),
                                "ratio_seuil": st.column_config.ProgressColumn(
                                    "Part du seuil", min_value=0.0, max_value=1.0, format="%.2f"),
                                "hauteur_m": "Hauteur (m)", "statut": "Statut",
                                "date_releve_utc": "Relevé (UTC)"})


# ---------- 3. Débits et pluie ----------
with onglet_courbes:
    liste = lire("""SELECT DISTINCT code_point, nom, cours_eau FROM v_debits_journaliers
                    WHERE debit_max_m3s IS NOT NULL ORDER BY cours_eau, nom""")
    liste["libelle"] = liste["nom"]
    par_defaut = liste.index[liste["code_point"] == "Y145202001"]  # Saint-Marcel-sur-Aude
    c1, c2 = st.columns([2, 1])
    libelle = c1.selectbox("Station de rivière", liste["libelle"],
                           index=int(par_defaut[0]) if len(par_defaut) else 0)
    code = liste.loc[liste["libelle"] == libelle, "code_point"].iloc[0]
    periode = c2.date_input("Période", value=(pd.Timestamp("2018-09-01"), pd.Timestamp("2018-12-31")),
                            min_value=pd.Timestamp("2015-01-01"), max_value=pd.Timestamp.today())
    if isinstance(periode, tuple) and len(periode) == 2:
        debut, fin = periode
    else:
        st.info("Choisissez une date de début et une date de fin.")
        st.stop()

    debits = lire("""SELECT jour, debit_max_m3s, debit_moyen_m3s FROM v_debits_journaliers
                     WHERE code_point = ? AND jour BETWEEN ? AND ? ORDER BY jour""", [code, debut, fin])
    seuil = lire("SELECT seuil_debit_m3s FROM v_seuils_stations WHERE code_point = ?", [code])
    # Pluie : moyenne des pluviomètres dans un rayon d'environ 30 km autour de la station
    pluie = lire("""
        WITH station AS (SELECT latitude, longitude FROM points_mesure
                         WHERE source = 'hubeau' AND code_point = ?)
        SELECT v.jour, round(avg(v.pluie_mm), 1) AS pluie_mm, count(DISTINCT v.code_point) AS nb_postes
        FROM v_pluie_journaliere v, station s
        WHERE v.jour BETWEEN ? AND ?
          AND abs(v.latitude - s.latitude) < 0.27 AND abs(v.longitude - s.longitude) < 0.37
        GROUP BY v.jour ORDER BY v.jour""", [code, debut, fin])

    fig = go.Figure()
    fig.add_bar(x=pluie["jour"], y=pluie["pluie_mm"], name="Pluie (mm/jour, postes proches)",
                marker_color="#90cdf4", yaxis="y2")
    fig.add_scatter(x=debits["jour"], y=debits["debit_max_m3s"], name="Débit max (m³/s)",
                    line=dict(color="#2b6cb0", width=2))
    fig.add_scatter(x=debits["jour"], y=debits["debit_moyen_m3s"], name="Débit moyen (m³/s)",
                    line=dict(color="#2b6cb0", width=1, dash="dot"))
    if not seuil.empty:
        fig.add_hline(y=seuil["seuil_debit_m3s"].iloc[0], line_dash="dash", line_color="#c05621",
                      annotation_text=f"seuil {seuil['seuil_debit_m3s'].iloc[0]:.0f} m³/s")
    fig.update_layout(
        height=480, margin=dict(l=10, r=10, t=30, b=10), hovermode="x unified",
        yaxis=dict(title="Débit (m³/s)", rangemode="tozero"),
        # pluie sur un 2e axe, retourné (les barres « tombent » du haut, comme la pluie)
        # plage x3 : les barres de pluie n'occupent que le tiers haut du graphique
        yaxis2=dict(title="Pluie (mm)", overlaying="y", side="right", showgrid=False,
                    range=[max(pluie["pluie_mm"].max(), 1) * 3, 0]),
        legend=dict(orientation="h", y=1.08))
    st.plotly_chart(fig, width="stretch")
    st.caption("Débits journaliers : Hub'Eau (observations élaborées). Pluie : Météo-France, moyenne des "
               "pluviomètres situés à environ 30 km ou moins de la station. Par défaut : la crue d'octobre 2018.")


# ---------- 4. Modèle J+3 ----------
with onglet_modele:
    st.markdown("**Question posée chaque soir** : l'Aude à Saint-Marcel-sur-Aude va-t-elle dépasser son seuil "
                "de crue dans les 3 prochains jours ? Le modèle (forêt aléatoire) donne une probabilité ; "
                "l'alerte se déclenche à 50 %.")
    alertes = lire("SELECT * FROM v_alertes_modele ORDER BY jour")
    if alertes.empty:
        st.warning("Pas encore de probabilités : lancez modeles/predire_j3.py.")
        st.stop()

    versions = {"avec_prevision_arpege": "Avec prévisions de pluie ARPEGE (depuis 2024)",
                "sans_prevision": "Sans prévision (pluie déjà tombée seulement)"}
    version = st.radio("Version du modèle", list(versions), format_func=versions.get, horizontal=True)
    choisi = alertes[alertes["version"] == version]
    annees = sorted(pd.to_datetime(choisi["jour"]).dt.year.unique())
    annee_debut, annee_fin = st.select_slider("Années", options=annees, value=(annees[0], annees[-1]))
    choisi = choisi[pd.to_datetime(choisi["jour"]).dt.year.between(annee_debut, annee_fin)]

    fig = go.Figure()
    fig.add_scatter(x=choisi["jour"], y=choisi["debit_max_jour_m3s"], name="Débit max observé (m³/s)",
                    line=dict(color="#2b6cb0", width=1.2))
    fig.add_hline(y=choisi["seuil_m3s"].iloc[0], line_dash="dash", line_color="#c05621",
                  annotation_text=f"seuil {choisi['seuil_m3s'].iloc[0]:.0f} m³/s")
    fig.add_scatter(x=choisi["jour"], y=choisi["probabilite"] * 100, name="Probabilité de crue à J+3 (%)",
                    line=dict(color="#dd6b20", width=1.2), yaxis="y2")
    fig.update_layout(height=460, margin=dict(l=10, r=10, t=30, b=10), hovermode="x unified",
                      yaxis=dict(title="Débit (m³/s)", rangemode="tozero"),
                      yaxis2=dict(title="Probabilité (%)", overlaying="y", side="right", range=[0, 100],
                                  showgrid=False),
                      legend=dict(orientation="h", y=1.08))
    st.plotly_chart(fig, width="stretch")

    test = choisi[choisi["periode"] == "test"]
    st.info(f"Sur la période affichée : **{int(choisi['alerte'].sum())} jours en alerte**. "
            f"Les années 2015-2022 ont servi à l'apprentissage : le modèle y paraît meilleur qu'il ne l'est. "
            f"Seule la période de test ({len(test):,} jours affichés, à partir de 2023) montre sa vraie qualité. "
            "Détails et limites : notebooks 02 à 04.".replace(",", " "))
    st.caption("Seuil statistique (99e centile 2015-2022), pas un seuil officiel. Probabilités calculées par "
               "modeles/predire_j3.py ; prévisions archivées ARPEGE via Open-Meteo.")
