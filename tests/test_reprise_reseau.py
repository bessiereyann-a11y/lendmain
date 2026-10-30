"""Tests de commun.requete_avec_reprise avec un faux serveur local.

Lancement : pytest tests/test_reprise_reseau.py (ou python -m unittest)
Aucun accès à Internet : le serveur tourne sur la machine (127.0.0.1).
"""

import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "collecte"))
import commun  # noqa: E402

# Liste des réponses que le faux serveur va donner, dans l'ordre :
# (code HTTP, en-têtes)
SCENARIO = []


class FauxServeur(BaseHTTPRequestHandler):
    def do_GET(self):
        code, entetes = SCENARIO.pop(0)
        self.send_response(code)
        for nom, valeur in entetes.items():
            self.send_header(nom, valeur)
        self.end_headers()
        self.wfile.write(b'{"ok": true}')

    def log_message(self, *args):  # pas d'affichage parasite
        pass


class TestReprise(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.serveur = HTTPServer(("127.0.0.1", 0), FauxServeur)
        cls.url = f"http://127.0.0.1:{cls.serveur.server_port}/test"
        threading.Thread(target=cls.serveur.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.serveur.shutdown()

    def setUp(self):
        # Journal dans un dossier temporaire, et pas de vraie attente (on note les durées)
        self.dossier = tempfile.TemporaryDirectory()
        self.journal = Path(self.dossier.name) / "journal.log"
        mock.patch.object(commun, "JOURNAL_RESEAU", self.journal).start()
        self.echecs = Path(self.dossier.name) / "echecs_api.csv"
        mock.patch.object(commun, "JOURNAL_ECHECS", self.echecs).start()
        self.sleep = mock.patch("time.sleep").start()
        self.addCleanup(mock.patch.stopall)
        self.addCleanup(self.dossier.cleanup)

    def attentes(self):
        return [appel.args[0] for appel in self.sleep.call_args_list]

    def test_reussite_directe(self):
        SCENARIO[:] = [(200, {})]
        r = commun.requete_avec_reprise(self.url)
        self.assertEqual(r.json(), {"ok": True})
        self.assertEqual(self.attentes(), [])
        self.assertFalse(self.journal.exists())

    def test_echec_visible_dans_le_journal_du_bandeau(self):
        # L'échec réseau doit aussi arriver dans echecs_api.csv, lu par app/fraicheur.py
        SCENARIO[:] = [(503, {}), (200, {})]
        commun.requete_avec_reprise(self.url)
        texte = self.echecs.read_text(encoding="utf-8")
        self.assertIn("date_utc,source,message", texte)
        self.assertIn("Réponse 503", texte)

    def test_5xx_puis_succes_attente_croissante(self):
        SCENARIO[:] = [(503, {}), (500, {}), (200, {})]
        r = commun.requete_avec_reprise(self.url, attente_s=2)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.attentes(), [2, 4])
        self.assertEqual(len(self.journal.read_text().splitlines()), 2)

    def test_429_respecte_retry_after(self):
        SCENARIO[:] = [(429, {"Retry-After": "7"}), (200, {})]
        commun.requete_avec_reprise(self.url, attente_s=1)
        self.assertEqual(self.attentes(), [7])

    def test_delai_maximal(self):
        SCENARIO[:] = [(429, {"Retry-After": "3600"}), (503, {}), (503, {}), (200, {})]
        commun.requete_avec_reprise(self.url, attente_s=50, attente_max_s=60)
        self.assertEqual(self.attentes(), [60, 60, 60])

    def test_404_arret_immediat(self):
        SCENARIO[:] = [(404, {})]
        with self.assertRaises(RuntimeError):
            commun.requete_avec_reprise(self.url)
        self.assertEqual(self.attentes(), [])
        self.assertIn("404", self.journal.read_text())

    def test_echec_apres_tous_les_essais(self):
        SCENARIO[:] = [(502, {})] * 3
        with self.assertRaises(RuntimeError):
            commun.requete_avec_reprise(self.url, essais=3, attente_s=1)
        self.assertEqual(self.attentes(), [1, 2])  # pas d'attente après le dernier essai

    def test_codes_ok_206(self):
        SCENARIO[:] = [(206, {})]
        self.assertEqual(commun.requete_avec_reprise(self.url, codes_ok=(200, 206)).status_code, 206)

    def test_coupure_reseau(self):
        # Port fermé : connexion refusée à chaque essai
        with self.assertRaises(RuntimeError):
            commun.requete_avec_reprise("http://127.0.0.1:9/rien", essais=2, attente_s=1, timeout=2)
        self.assertEqual(self.attentes(), [1])
        self.assertIn("Erreur réseau", self.journal.read_text())


if __name__ == "__main__":
    unittest.main()
