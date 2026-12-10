"""Compteur mensuel des recherches faites par Athena avec l'API Brave (fichier usage.json, à côté du code, ignoré par Git).

Le quota gratuit de Brave est MENSUEL (environ 1 000 recherches). Ce compteur ne voit que les recherches d'Athena : les autres usages de ton
SearXNG (Open WebUI par exemple) ne sont pas comptés, donc le vrai total peut être plus élevé. Il repart de zéro au changement de mois civil
(hypothèse : le quota de Brave suit le mois civil ; à vérifier dans ton tableau de bord Brave).
"""
import datetime
import json
import os
import threading

ADMIN_USAGE_URL = "https://api.search.brave.com/admin/v1/usage"      # API d'administration de Brave : usage en LECTURE SEULE (clé « admin », droit usage:read)


class BraveUsageError(Exception):
    """Lecture de l'usage Brave impossible. Le message ne contient JAMAIS la clé. `fatal` : inutile de réessayer (clé refusée) ;
    `retry_after` : secondes à attendre (limite atteinte ou service surchargé)."""
    def __init__(self, message, fatal=False, retry_after=None):
        super().__init__(message)
        self.fatal, self.retry_after = fatal, retry_after


def month_start_utc(now=None):
    now = now or datetime.datetime.now(datetime.timezone.utc)
    return now.astimezone(datetime.timezone.utc).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def fetch_brave_month(key, now=None, http=None, timeout=15):
    """Requêtes de recherche comptées par Brave pour le mois en cours (UTC), toutes clés et tous usages confondus (Open WebUI compris).
    Retourne (nombre, data_refreshed_at). Brave met ses chiffres à jour avec 5 à 10 minutes de retard ; l'API ne donne PAS le solde de crédits."""
    if not key: raise BraveUsageError("clé d'administration absente", fatal=True)
    if http is None:
        import requests as http
    start = month_start_utc(now)
    try:
        r = http.get(ADMIN_USAGE_URL, headers={"Authorization": "Bearer " + key},
                     params={"starting_at": start.strftime("%Y-%m-%dT%H:%M:%SZ"), "bucket_width": "1mo"}, timeout=timeout)
    except Exception as e:                                         # réseau : le texte de l'erreur peut citer l'adresse, jamais la clé (en-tête)
        raise BraveUsageError(f"Brave injoignable ({type(e).__name__})")
    code = getattr(r, "status_code", 0)
    if code in (401, 403): raise BraveUsageError(f"clé d'administration refusée (HTTP {code}) : droit usage:read ? clé expirée ?", fatal=True)
    if code in (429, 503):
        try: wait = int(float(r.headers.get("Retry-After", "60")))
        except (TypeError, ValueError, AttributeError): wait = 60
        raise BraveUsageError(f"Brave demande d'attendre (HTTP {code})", retry_after=max(30, min(wait, 3600)))
    if code != 200: raise BraveUsageError(f"réponse inattendue de Brave (HTTP {code})")
    try: data = r.json()
    except ValueError: raise BraveUsageError("réponse de Brave illisible")
    if not isinstance(data, dict) or not isinstance(data.get("data"), list): raise BraveUsageError("réponse de Brave de forme inattendue")
    total = 0
    for bucket in data["data"]:
        if not isinstance(bucket, dict) or not str(bucket.get("starting_at", "")).startswith(start.strftime("%Y-%m-%d")): continue
        for row in bucket.get("results") or []:
            n = row.get("requests") if isinstance(row, dict) else None
            if isinstance(n, int) and not isinstance(n, bool) and n > 0: total += n
    return total, str(data.get("data_refreshed_at") or "")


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
