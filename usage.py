"""Compteur mensuel des recherches faites par Athena avec l'API Brave (fichier usage.json, à côté du code, ignoré par Git).

Le quota gratuit de Brave est MENSUEL (environ 1 000 recherches). Ce compteur ne voit que les recherches d'Athena : les autres usages de ton
SearXNG (Open WebUI par exemple) ne sont pas comptés, donc le vrai total peut être plus élevé. Il repart de zéro au changement de mois civil
(hypothèse : le quota de Brave suit le mois civil ; à vérifier dans ton tableau de bord Brave).
"""
import datetime
import json
import os
import threading

USAGE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "usage.json")


def current_month(today=None):
    return (today or datetime.date.today()).strftime("%Y-%m")


class UsageStore:
    def __init__(self, path=None, today=datetime.date.today):
        self.path = path or USAGE_PATH
        self._today = today
        self._lock = threading.Lock()
        self.month, self.brave = "", 0
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            self.month = str(data.get("month", "")) if isinstance(data, dict) else ""
            self.brave = max(0, int(data.get("brave", 0))) if isinstance(data, dict) else 0
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):             # fichier abîmé : mis de côté, on repart de zéro
            try: os.replace(self.path, self.path + ".bad")
            except OSError: pass
        self._rollover()

    def _rollover(self):
        month = current_month(self._today())
        if self.month != month: self.month, self.brave = month, 0

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "month": self.month, "brave": self.brave}, f)
            os.replace(tmp, self.path)
            return True
        except OSError as e:
            print(f"[Quota] enregistrement impossible : {e}")
            return False

    def add_brave(self, n=1):
        """Compte n recherche(s) de plus ce mois-ci ; retourne le total du mois."""
        with self._lock:
            self._rollover()
            self.brave += n
            self.save()
            return self.brave

    def brave_count(self):
        with self._lock:
            self._rollover()
            return self.brave
