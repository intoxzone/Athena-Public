"""Tavily : recherche web de secours (API officielle ; clé dans la variable d'environnement ATHENA_TAVILY_KEY, jamais dans un fichier).

Utilisée quand Brave est en pause (quota presque atteint) ou quand SearXNG est en panne. Les résultats sont rendus sous la même forme que ceux de
SearXNG ({"title", "url", "content", "engines"}), le reste d'Athena n'a donc rien à savoir de Tavily.
Une recherche simple coûte 1 crédit (search_depth « basic »). Aucun message d'erreur ne contient la clé.
"""

SEARCH_URL = "https://api.tavily.com/search"
USAGE_URL = "https://api.tavily.com/usage"


class TavilyError(Exception):
    """`fatal` : clé refusée (inutile de réessayer) ; `quota` : plafond de crédits atteint ; `retry_after` : secondes à attendre (429)."""
    def __init__(self, message, fatal=False, quota=False, retry_after=None):
        super().__init__(message)
        self.fatal, self.quota, self.retry_after = fatal, quota, retry_after


def _raise_for(r):
    code = getattr(r, "status_code", 0)
    if code == 200: return
    if code == 401: raise TavilyError("clé Tavily refusée (HTTP 401)", fatal=True)
    if code in (432, 433): raise TavilyError(f"plafond de crédits Tavily atteint (HTTP {code})", quota=True)
    if code == 429:
        try: wait = int(float(r.headers.get("Retry-After", "60")))
        except (TypeError, ValueError, AttributeError): wait = 60
        raise TavilyError("Tavily demande d'attendre (HTTP 429)", retry_after=max(30, min(wait, 3600)))
    raise TavilyError(f"réponse inattendue de Tavily (HTTP {code})")


def search(key, query, max_results=8, time_range=None, http=None, timeout=15):
    """Résultats [{"title", "url", "content", "engines": ["tavily"]}] (liens http/https seulement). Lève TavilyError."""
    if not key: raise TavilyError("clé Tavily absente", fatal=True)
    if http is None:
        import requests as http
    body = {"query": " ".join(str(query).split())[:400], "search_depth": "basic", "topic": "general", "max_results": max(1, min(int(max_results), 20)),
            "language": "fr"}                                    # « fr » favorise le français sans exclure le reste
    if time_range in ("day", "week", "month", "year"): body["time_range"] = time_range
    try:
        r = http.post(SEARCH_URL, json=body, headers={"Authorization": "Bearer " + key}, timeout=timeout)
    except Exception as e:                                       # réseau : jamais la clé dans le message
        raise TavilyError(f"Tavily injoignable ({type(e).__name__})")
    _raise_for(r)
    try: data = r.json()
    except ValueError: raise TavilyError("réponse de Tavily illisible")
    if not isinstance(data, dict) or not isinstance(data.get("results"), list): raise TavilyError("réponse de Tavily de forme inattendue")
    out = []
    for item in data["results"]:
        if not isinstance(item, dict): continue
        url = str(item.get("url") or "").strip()
        if not url.lower().startswith(("http://", "https://")): continue
        out.append({"title": str(item.get("title") or "")[:300], "url": url, "content": str(item.get("content") or ""), "engines": ["tavily"]})
    return out


def usage(key, http=None, timeout=10):
    """(crédits utilisés, plafond) du compte ce cycle ; le plafond est None s'il est inconnu. Lève TavilyError."""
    if not key: raise TavilyError("clé Tavily absente", fatal=True)
    if http is None:
        import requests as http
    try:
        r = http.get(USAGE_URL, headers={"Authorization": "Bearer " + key}, timeout=timeout)
    except Exception as e:
        raise TavilyError(f"Tavily injoignable ({type(e).__name__})")
    _raise_for(r)
    try: data = r.json()
    except ValueError: raise TavilyError("réponse de Tavily illisible")
    def num(v): return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else None
    account = data.get("account") if isinstance(data, dict) and isinstance(data.get("account"), dict) else {}
    keyinfo = data.get("key") if isinstance(data, dict) and isinstance(data.get("key"), dict) else {}
    used, limit = num(account.get("plan_usage")), num(account.get("plan_limit"))
    if used is None: used = num(keyinfo.get("usage"))
    if limit is None: limit = num(keyinfo.get("limit"))
    if used is None: raise TavilyError("réponse de Tavily de forme inattendue (usage)")
    return used, limit
