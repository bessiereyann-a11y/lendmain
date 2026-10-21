"""Page « Mon trajet » : les points inondables sur un trajet habituel du foyer.

Application Streamlit séparée du tableau de bord (pour ne pas le modifier
pendant qu'il évolue). On saisit un départ et une arrivée dans l'Aude ou
l'Hérault, la page trace l'itinéraire, liste les gués, passages sans pont
et zones inondables traversés, et rappelle quoi faire en cas d'alerte.

Le calcul est fait par modeles/mon_trajet.py (services gratuits de l'IGN et
de Géorisques, gués OpenStreetMap collectés par collecte/osm_gues.py).

Lancement, depuis le dossier LendMain (port 8503 pour ne pas gêner le
tableau de bord, qui utilise 8501) :
    .venv/bin/streamlit run app/mon_trajet.py --server.port 8503
"""

import sys
from pathlib import Path

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "modeles"))
import mon_trajet  # noqa: E402  (le module est dans modeles/, ajouté au chemin juste au-dessus)

COULEURS = {"fort": "#c53030", "moyen": "#dd6b20", "faible": "#d69e2e"}
MOMENTS = {"1_avant": "Avant (dès maintenant)", "2_pendant_alerte": "Pendant une alerte",
           "3_apres": "Après la crue"}
LIBELLES_PROFIL = {"car": "En voiture", "pedestrian": "À pied"}

st.set_page_config(page_title="Mon trajet", page_icon="🚗", layout="wide")


@st.cache_data(ttl=24 * 3600, show_spinner=False)
def etudier(nom, depart, arrivee, profil):
    """Analyse mise en cache une journée : même trajet = pas de nouvelles requêtes."""
    return mon_trajet.etudier_trajet(nom, depart, arrivee, profil)


def carte(resume, points):
    """Carte de l'itinéraire (bleu), de la variante (gris) et des points de vigilance."""
    fig = go.Figure()
    for cle, couleur, libelle in (("variante", "#718096", "Variante la plus courte"),
                                  ("itineraire", "#2b6cb0", "Itinéraire le plus rapide")):
        coords = resume[cle]["coords"]
        fig.add_trace(go.Scattermap(lon=coords[:, 0], lat=coords[:, 1], mode="lines",
                                    line={"width": 5 if cle == "itineraire" else 3, "color": couleur},
                                    name=libelle, hoverinfo="skip"))
    for niveau, couleur in COULEURS.items():
        p = points[points.niveau == niveau]
        if len(p):
            fig.add_trace(go.Scattermap(lon=p.longitude, lat=p.latitude, mode="markers",
                                        marker={"size": 14, "color": couleur},
                                        name=f"Vigilance {niveau}", text=p.description,
                                        hovertemplate="%{text}<extra></extra>"))
    coords = resume["itineraire"]["coords"]
    fig.update_layout(map={"style": "open-street-map",
                           "center": {"lon": coords[:, 0].mean(), "lat": coords[:, 1].mean()},
                           "zoom": 12},
                      height=520, margin={"l": 0, "r": 0, "t": 0, "b": 0},
                      legend={"orientation": "h", "y": 1.02})
    return fig


st.title("🚗 Mon trajet")
st.write("Repérez à l'avance les gués, passages bas et zones inondables sur vos trajets "
         "habituels (école, travail) dans l'Aude et l'Hérault, et préparez un itinéraire de repli.")
st.warning("**Ne vous engagez jamais sur une route inondée**, même si vous connaissez le passage : "
           "moins de 30 cm d'eau suffisent à emporter une voiture. Les consignes des autorités "
           "(préfecture, mairie, Météo-France, Vigicrues) priment toujours.")

# Trajets déjà décrits dans config/trajets.yaml, proposés comme exemples
exemples = mon_trajet.lire_trajets()
choix = st.selectbox("Partir d'un trajet enregistré (config/trajets.yaml)", [t["nom"] for t in exemples])
t = next(x for x in exemples if x["nom"] == choix)
# Formulaire : la page ne recalcule rien tant qu'on n'a pas cliqué sur « Analyser ».
# Les clés contiennent le nom du trajet choisi : changer de trajet remplit les cases.
with st.form("trajet"):
    colonne1, colonne2 = st.columns(2)
    depart = colonne1.text_input("Départ (adresse)", t["depart"], key=f"depart_{choix}")
    arrivee = colonne2.text_input("Arrivée (adresse)", t["arrivee"], key=f"arrivee_{choix}")
    profil = st.radio("Moyen de déplacement", list(LIBELLES_PROFIL), horizontal=True,
                      index=list(LIBELLES_PROFIL).index(t.get("profil", "car")),
                      format_func=LIBELLES_PROFIL.get, key=f"profil_{choix}")
    lancer = st.form_submit_button("Analyser ce trajet")

if lancer:
    with st.spinner("Calcul de l'itinéraire et recherche des points inondables (environ 15 s)…"):
        try:
            resume, points = etudier(choix, depart, arrivee, profil)
        except Exception as erreur:  # adresse introuvable, service indisponible...
            st.error(f"Analyse impossible : {erreur}")
            st.stop()

    st.write(f"**{resume['depart']}** → **{resume['arrivee']}** "
             f"(vérifiez que ce sont bien vos adresses) · {resume['distance_km']} km, "
             f"environ {resume['duree_min']} min")
    c1, c2, c3 = st.columns(3)
    c1.metric("Points de vigilance forte", resume["points_forts"])
    c2.metric("Points au total", resume["points_total"])
    c3.metric("Vigilance forte sur la variante", resume["variante_points_forts"])
    st.info(f"**Plan de repli** : {resume['repli']}")

    st.plotly_chart(carte(resume, points), width="stretch")

    if len(points):
        st.subheader("Points de vigilance, du départ vers l'arrivée")
        st.dataframe(points[["km", "niveau", "description"]].round({"km": 1}),
                     hide_index=True, width="stretch")
    else:
        st.success("Aucun gué, passage sans pont ni zone inondable cartographiée repéré sur ce trajet.")

    st.download_button("Télécharger le trajet pour un GPS hors connexion (GPX, Organic Maps)",
                       mon_trajet.en_gpx(choix, resume["itineraire"], points),
                       file_name="mon_trajet.gpx", mime="application/gpx+xml")

    st.subheader("Que faire ?")
    tableau = mon_trajet.conseils(set(points["type"]))
    for moment, libelle in MOMENTS.items():
        with st.expander(libelle, expanded=(moment == "2_pendant_alerte")):
            for _, c in tableau[tableau.moment == moment].iterrows():
                st.markdown(f"- {c.conseil} [Source : {c.source_nom}]({c.source_url})")

    st.caption("Limites : un point repéré n'est pas forcément dangereux, et un point dangereux peut "
               "manquer (gués OpenStreetMap saisis par des bénévoles, ponts déduits de la BD TOPO, "
               "zones inondables Géorisques seulement sur les secteurs les plus peuplés). "
               "Regardez votre trajet sur place, par temps sec. Données : © IGN, Géorisques, "
               "© les contributeurs d'OpenStreetMap (ODbL).")
