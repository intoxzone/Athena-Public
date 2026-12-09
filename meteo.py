"""Météo à la demande : « quel temps demain à Paris ? », « va-t-il pleuvoir ce week-end ? », « faut-il un parapluie ce soir au Havre ? ».

C'est le CODE qui interroge Open-Meteo (gratuit, sans clé) et qui écrit la réponse : le modèle n'intervient pas, donc aucune invention.
Seul le nom du lieu (géocodage), puis ses coordonnées, sont envoyés au service. Mention « Source : Open-Meteo.com » obligatoire.
- parse_weather_request(texte) reconnaît la demande (lieu, jour, moment de la journée, question sur la pluie ou la neige) ; None sinon.
- weather_answer(demande, lieu_par_defaut) interroge le service et retourne {"text": affiché, "spoken": dit}.
"""
import datetime
import re
import unicodedata

import requests

TIMEOUT = 10.0
GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


class MeteoError(Exception):
    """Météo impossible : le message (en français) est montré tel quel."""


WMO_FR = {0: "ciel dégagé", 1: "ciel plutôt dégagé", 2: "ciel partiellement nuageux", 3: "ciel couvert", 45: "brouillard", 48: "brouillard givrant",
          51: "bruine légère", 53: "bruine", 55: "bruine dense", 56: "bruine verglaçante", 57: "bruine verglaçante dense",
          61: "pluie faible", 63: "pluie", 65: "forte pluie", 66: "pluie verglaçante", 67: "forte pluie verglaçante",
          71: "neige faible", 73: "neige", 75: "forte neige", 77: "grains de neige", 80: "averses", 81: "averses", 82: "fortes averses",
          85: "averses de neige", 86: "fortes averses de neige", 95: "orage", 96: "orage avec grêle", 99: "violent orage avec grêle"}
SNOW_CODES = {71, 73, 75, 77, 85, 86}
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
MOIS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]


def _norm(t):
    t = "".join(c for c in unicodedata.normalize("NFD", str(t)) if unicodedata.category(c) != "Mn").lower()
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


# ------------------------------------------------------------------ reconnaissance de la demande
_TRIGGER = re.compile(r"\b(?:meteo|previsions?|quel temps|quelle temperature|il fait (?:chaud|froid|beau|bon|doux|frais|gris|humide)|"
                      r"fait il (?:chaud|froid|beau|bon|doux|frais|gris|humide)|(?:va t il|il va) (?:pleuvoir|neiger|faire)|pleuvoir|neiger|"
                      r"pleut il|neige t il|parapluie|temperature|degres)\b")
_NOT_WEATHER = re.compile(r"\b(?:pc|processeur|cpu|gpu|carte graphique|ordinateur|four|cuisson|moteur|corps|fievre|eau|piscine|bain|thermostat|chaudiere|radiateur|cpu)\b")
_WEEKDAY = re.compile(r"\b(lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)\b")
_TIME_PHRASES = (r"aujourd['’ ]?\s?hui", r"apr[eè]s[- ]demain", r"demain", r"ce\s+(?:soir|matin|midi|week[- ]?end)", r"cet\s+apr[eè]s[- ]midi",
                 r"maintenant", r"en ce moment", r"actuellement", r"cette\s+(?:semaine|nuit)", r"(?:de\s+)?la\s+semaine(?:\s+(?:prochaine|qui vient))?",
                 r"les?\s+(?:\d+\s+|sept\s+)?prochains?\s+jours", r"(?:ce\s+)?(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)(?:\s+prochain)?",
                 r"week[- ]?end", r"(?:dans\s+)?\d+\s+jours?", r"ce\s+soir", r"cet\s+apr[eè]s[- ]midi", r"toute\s+la\s+(?:semaine|journ[ée]e)",
                 r"dans\s+la\s+(?:journ[ée]e|soir[ée]e|nuit)", r"cette\s+soir[ée]e", r"demain\s+(?:matin|soir|midi)", r"ce\s+week[- ]?end")
_TIME_RE = re.compile(r"\b(?:" + "|".join(_TIME_PHRASES) + r")(?=\W|$)", re.I)
_PREP_RE = re.compile(r"(?<![A-Za-zÀ-ÿ])(?:(?P<prep>aux|au|à|a|en|dans|pour|sur|vers|près de|autour de|chez|du|des|de)\s+|(?P<prep2>d['’]))"
                      r"(?P<name>[A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’-]*(?:\s+[A-Za-zÀ-ÿ'’-]+){0,3})", re.I)
_NAME_STOP = {"il", "elle", "fait", "va", "vais", "est", "sera", "pleuvoir", "neiger", "faire", "et", "ou", "qu", "que", "quel", "quelle", "temps", "meteo",
              "temperature", "s", "il", "y", "a", "ai", "avoir", "plus", "moins", "tres", "bien", "pas", "svp", "stp", "merci", "peux", "tu", "pourrais",
              "donne", "dis", "moi", "me", "nous", "vous", "on", "ca", "cela", "ce", "cette", "cet", "ces", "pour", "dans", "a", "au", "aux"}
_BAD_FIRST = {"mon", "ma", "mes", "ton", "ta", "tes", "ce", "cet", "cette", "ces", "un", "une", "des", "moi", "toi", "tu", "vous", "nous", "il", "elle",
              "semaine", "journee", "soiree", "nuit", "matinee", "moment", "heure", "fin", "jour", "jours", "demain", "aujourd", "lundi", "mardi", "mercredi",
              "jeudi", "vendredi", "samedi", "dimanche", "week", "weekend", "temps", "meteo", "previsions", "pleuvoir", "neiger", "parapluie"}
_ARTICLES = {"le", "la", "les", "l"}


def _place_candidates(text):
    """Noms de lieux possibles (dans l'ordre) pour la demande, ex. « au Havre » → ["Le Havre", "Havre"]."""
    cleaned = _TIME_RE.sub(" , ", text)
    cleaned = re.sub(r"[?!.;:()]", " , ", cleaned)
    out = []
    for m in _PREP_RE.finditer(cleaned):
        prep = (m.group("prep") or m.group("prep2") or "").lower().replace("’", "'")
        toks = []
        for tok in m.group("name").split():
            if _norm(tok) in _NAME_STOP and toks: break
            if "," in tok: break
            toks.append(tok)
        while toks and _norm(toks[-1]) in _NAME_STOP: toks.pop()
        if not toks: continue
        first = _norm(toks[0])
        if first in _BAD_FIRST: continue
        if first in _ARTICLES and len(toks) == 1: continue
        if prep in ("de", "du", "des", "d'") and first.isdigit(): continue
        name = " ".join(toks).strip(" -'’")
        if not name or len(name) < 2: continue
        names = [name]
        if prep == "au" and first not in _ARTICLES: names = [f"Le {name}", name]
        elif prep == "aux" and first not in _ARTICLES: names = [f"Les {name}", name]
        out.append(names)
    return out[0] if out else []


def parse_weather_request(text):
    """{"places", "when", "weekday", "part", "focus"} si le message demande la météo ; None sinon.
    when : "now" (par défaut), "today", "tomorrow", "after", "weekday", "weekend", "week". part : "matin" / "apres-midi" / "soir" / "nuit" ou None.
    focus : "rain" (pleuvoir, parapluie), "snow" (neiger) ou None."""
    t = _norm(text)
    if not t or len(t.split()) > 25 or not _TRIGGER.search(t) or _NOT_WEATHER.search(t): return None
    if re.search(r"\b(?:degres)\b", t) and not re.search(r"\b(?:meteo|temps|temperature|fait il|il fait)\b", t): return None      # « 100 degrés en celsius » = conversion
    when, weekday, part = "now", None, None
    if re.search(r"\bapres demain\b", t): when = "after"
    elif re.search(r"\bdemain\b", t): when = "tomorrow"
    elif re.search(r"\b(?:aujourd hui|ce soir|ce matin|ce midi|cet apres midi|cette nuit|dans la journee|cette soiree)\b", t): when = "today"
    elif re.search(r"\b(?:week end|weekend)\b", t): when = "weekend"
    elif re.search(r"\b(?:cette semaine|la semaine|prochains jours|7 jours|sept jours|toute la semaine|previsions)\b", t): when = "week"
    elif _WEEKDAY.search(t): when, weekday = "weekday", JOURS.index(_WEEKDAY.search(t).group(1))
    elif re.search(r"\b(?:maintenant|en ce moment|actuellement)\b", t): when = "now"
    if re.search(r"\b(?:matin|matinee)\b", t): part = "matin"
    elif re.search(r"\bapres midi\b", t): part = "apres-midi"
    elif re.search(r"\b(?:soir|soiree)\b", t): part = "soir"
    elif re.search(r"\bnuit\b", t): part = "nuit"
    if part and when == "now": when = "today"
    focus = "snow" if re.search(r"\bneig", t) else "rain" if re.search(r"\b(?:pleu|parapluie|averse|pluie)", t) else None
    return {"places": _place_candidates(text), "when": when, "weekday": weekday, "part": part, "focus": focus}


# ------------------------------------------------------------------ service Open-Meteo
def geocode(name):
    """Meilleur lieu pour un nom (avec les noms plausibles uniquement) ou None. Lève MeteoError si le service est injoignable."""
    try:
        r = requests.get(GEOCODE_URL, params={"name": name, "count": 5, "language": "fr", "format": "json"}, timeout=TIMEOUT)
        r.raise_for_status()
        results = r.json().get("results") or []
    except (requests.exceptions.RequestException, ValueError):
        raise MeteoError("le service météo (Open-Meteo) est injoignable")
    wanted = _norm(name)
    for res in results:
        got = _norm(res.get("name", ""))
        if got and (wanted in got or got in wanted): return res
    return None


def at(where):
    """« à Paris », « au Havre », « aux Sables-d'Olonne »."""
    if where.startswith("Le "): return "au " + where[3:]
    if where.startswith("Les "): return "aux " + where[4:]
    return "à " + where


def At(where):
    s = at(where)
    return s[0].upper() + s[1:]


def place_label(res):
    """« Paris (Île-de-France) », « Saint-Denis (La Réunion) », « Londres (Royaume-Uni) »."""
    name, region, country = res.get("name", "?"), (res.get("admin1") or "").replace("Région ", "") or None, res.get("country")
    if res.get("country_code") == "FR": return f"{name} ({region})" if region and region != name else name
    return f"{name} ({country})" if country else name


def fetch_forecast(lat, lon, tz="auto"):
    """Prévisions sur 8 jours + conditions actuelles + heures. Lève MeteoError."""
    try:
        r = requests.get(FORECAST_URL, timeout=TIMEOUT, params={
            "latitude": lat, "longitude": lon, "timezone": tz or "auto", "forecast_days": 8,
            "current": "temperature_2m,apparent_temperature,weather_code,wind_speed_10m,precipitation",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max,wind_gusts_10m_max,sunrise,sunset",
            "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code"})
        r.raise_for_status()
        d = r.json()
    except (requests.exceptions.RequestException, ValueError):
        raise MeteoError("le service météo (Open-Meteo) est injoignable")
    try:
        day = d["daily"]
        days = [{"date": day["time"][i], "code": day["weather_code"][i], "tmin": day["temperature_2m_min"][i], "tmax": day["temperature_2m_max"][i],
                 "mm": day["precipitation_sum"][i], "prob": day["precipitation_probability_max"][i], "wind": day["wind_speed_10m_max"][i],
                 "gusts": day["wind_gusts_10m_max"][i], "sunrise": day["sunrise"][i], "sunset": day["sunset"][i]} for i in range(len(day["time"]))]
        hr = d.get("hourly") or {}
        hours = [{"time": hr["time"][i], "temp": hr["temperature_2m"][i], "prob": hr["precipitation_probability"][i], "mm": hr["precipitation"][i],
                  "code": hr["weather_code"][i]} for i in range(len(hr.get("time", [])))]
        cur = d.get("current") or {}
        return {"days": days, "hours": hours, "current": {"time": cur.get("time"), "temp": cur.get("temperature_2m"), "feels": cur.get("apparent_temperature"),
                                                          "code": cur.get("weather_code"), "wind": cur.get("wind_speed_10m"), "mm": cur.get("precipitation")}}
    except (KeyError, IndexError, TypeError):
        raise MeteoError("réponse météo illisible")


# ------------------------------------------------------------------ rédaction de la réponse
def _n(x, dec=0):
    if x is None: return "?"
    return str(int(round(x))) if dec == 0 else f"{x:.{dec}f}".replace(".", ",")


def _hour(iso):
    try: return f"{int(iso[11:13])} h {iso[14:16]}"
    except (TypeError, ValueError, IndexError): return "?"


def _date(iso):
    d = datetime.date.fromisoformat(iso)
    return f"{JOURS[d.weekday()]} {d.day} {MOIS[d.month - 1]}"


def _rainy(mm, prob): return (mm or 0) >= 0.5 or (prob or 0) >= 50


_PARTS = {"matin": (6, 12), "apres-midi": (12, 18), "soir": (18, 24), "nuit": (0, 6)}
_PART_FR = {"matin": "matin", "apres-midi": "après-midi", "soir": "soir", "nuit": "nuit"}
_PART_TODAY = {"matin": "ce matin", "apres-midi": "cet après-midi", "soir": "ce soir", "nuit": "cette nuit"}


def when_phrase(when_fr, part, is_today):
    """« demain » + soir -> « demain soir » ; aujourd'hui + soir -> « ce soir »."""
    if not part: return when_fr
    return _PART_TODAY[part] if is_today else f"{when_fr} {_PART_FR[part]}"


def _part_summary(fc, date, part):
    """Résumé d'un moment de la journée (matin, après-midi, soir, nuit) d'après les heures prévues, ou None."""
    lo, hi = _PARTS[part]
    hrs = [h for h in fc["hours"] if h["time"][:10] == date and lo <= int(h["time"][11:13]) < hi]
    if not hrs: return None
    temps = [h["temp"] for h in hrs if h["temp"] is not None]
    codes = [h["code"] for h in hrs if h["code"] is not None]
    probs = [h["prob"] for h in hrs if h["prob"] is not None]
    return {"tmin": min(temps) if temps else None, "tmax": max(temps) if temps else None, "code": max(codes) if codes else None,
            "prob": max(probs) if probs else None, "mm": sum(h["mm"] or 0 for h in hrs)}


def _day_lines(d, with_sun=False):
    desc = WMO_FR.get(d["code"], "temps variable")
    lines = [f"{desc[0].upper() + desc[1:]}."]
    if d["tmin"] is not None and d["tmax"] is not None:
        lines.append(f"Température : {_n(d['tmax'])} °C." if _n(d["tmin"]) == _n(d["tmax"]) else f"Températures : de {_n(d['tmin'])} à {_n(d['tmax'])} °C.")
    if _rainy(d["mm"], d["prob"]) or (d["prob"] or 0) >= 20:
        lines.append(f"Pluie : {_n(d['mm'], 1)} mm" + (f", probabilité jusqu'à {_n(d['prob'])} %." if d["prob"] is not None else "."))
    else:
        lines.append("Pas de pluie prévue.")
    if d["wind"] is not None: lines.append(f"Vent : jusqu'à {_n(d['wind'])} km/h" + (f" (rafales {_n(d['gusts'])} km/h)." if d["gusts"] is not None else "."))
    if with_sun and d.get("sunrise") and d.get("sunset"): lines.append(f"Soleil : lever {_hour(d['sunrise'])}, coucher {_hour(d['sunset'])}.")
    return lines


def _build_answer(req, fc, where):
    """{"text", "spoken"} pour la demande `req`, les prévisions `fc` et le nom du lieu `where`."""
    today = (fc["current"].get("time") or fc["days"][0]["date"])[:10]
    days = {d["date"]: d for d in fc["days"]}
    t0 = datetime.date.fromisoformat(today)
    when, focus, part = req["when"], req["focus"], req["part"]

    def date_plus(n): return (t0 + datetime.timedelta(days=n)).isoformat()

    if when == "week":
        sel = [d for d in fc["days"] if d["date"] >= today][:7]
        title = f"Prévisions {at(where)} pour les prochains jours :"
    elif when == "weekend":
        sel = [d for d in fc["days"] if datetime.date.fromisoformat(d["date"]).weekday() >= 5 and d["date"] >= today][:2]
        title = f"Week-end {at(where)} :"
    else:
        if when == "weekday":
            target = next((d["date"] for d in fc["days"] if datetime.date.fromisoformat(d["date"]).weekday() == req["weekday"] and d["date"] >= today), None)
        else:
            target = date_plus({"after": 2, "tomorrow": 1}.get(when, 0))
        sel = [days[target]] if target in days else []
        title = ""
    if not sel: raise MeteoError("je n'ai pas de prévision pour cette date (le service couvre les 7 prochains jours)")

    def day_name(d):
        iso = d["date"]
        if iso == today: return "Aujourd'hui"
        if iso == date_plus(1): return "Demain"
        if iso == date_plus(2): return "Après-demain"
        return _date(iso).capitalize()

    # --- plusieurs jours : une ligne par jour
    if len(sel) > 1 or when in ("week", "weekend"):
        lines = [title]
        for d in sel:
            desc = WMO_FR.get(d["code"], "temps variable")
            rain = f", pluie {_n(d['prob'])} %" if _rainy(d["mm"], d["prob"]) else ""
            lines.append(f"- {day_name(d)} : {desc}, {_n(d['tmin'])} à {_n(d['tmax'])} °C{rain}")
        lines.append("Source : Open-Meteo.com")
        tmin, tmax = min(d["tmin"] for d in sel), max(d["tmax"] for d in sel)
        wet = [_date(d["date"]).split()[0] for d in sel if _rainy(d["mm"], d["prob"])]
        spoken = f"{title.rstrip(' :')} : de {_n(tmin)} à {_n(tmax)} degrés" + (f", pluie probable {', '.join(wet[:3])}." if wet else ", pas de pluie prévue.")
        if focus in ("rain", "snow") and when in ("week", "weekend"):
            kind = "neige" if focus == "snow" else "pluie"
            hit = [d for d in sel if (d["code"] in SNOW_CODES if focus == "snow" else _rainy(d["mm"], d["prob"]))]
            head = (f"Oui, de la {kind} est annoncée : " + ", ".join(_date(d["date"]).split()[0] for d in hit) + "." if hit else f"Non, pas de {kind} annoncée sur cette période.")
            lines.insert(0, head)
            spoken = head
        return {"text": "\n".join(lines), "spoken": spoken}

    d = sel[0]
    when_fr = day_name(d).lower()
    block = d
    if part:                                           # « ce soir », « demain matin » : on résume ce moment de la journée
        ps = _part_summary(fc, d["date"], part)
        if ps:
            block = {**d, "tmin": ps["tmin"], "tmax": ps["tmax"], "code": ps["code"], "mm": ps["mm"], "prob": ps["prob"]}
            when_fr = when_phrase(when_fr, part, d["date"] == today)
    desc = WMO_FR.get(block["code"], "temps variable")
    cur = fc["current"]
    lines = []
    if focus == "snow":                                # question fermée : réponse directe d'abord
        yes = block["code"] in SNOW_CODES
        first = (f"Oui, de la neige est annoncée {when_fr} {at(where)}." if yes else f"Non, pas de neige annoncée {when_fr} {at(where)}.")
        lines, spoken, details = [first], first, _day_lines(block)[1:2]
    elif focus == "rain":
        if _rainy(block["mm"], block["prob"]):
            first = (f"Oui, il devrait pleuvoir {when_fr} {at(where)} (probabilité {_n(block['prob'])} %"
                     + (f", {_n(block['mm'], 1)} mm)." if (block["mm"] or 0) >= 0.1 else ")."))
        else:
            first = f"Non, pas de pluie prévue {when_fr} {at(where)} (probabilité {_n(block['prob'])} %)."
        lines, spoken, details = [first], first, _day_lines(block)[1:2]
    elif when == "now" and cur.get("temp") is not None:    # « quel temps fait-il ? » : conditions actuelles puis prévision du jour
        now_line = (f"Maintenant : {_n(cur['temp'], 1)} °C" + (f" (ressenti {_n(cur['feels'])} °C)" if cur.get("feels") is not None else "")
                    + f", {WMO_FR.get(cur.get('code'), 'temps variable')}" + (f", vent {_n(cur['wind'])} km/h." if cur.get("wind") is not None else "."))
        lines = [f"{At(where)} :", now_line, f"Aujourd'hui : {desc}."]
        spoken = f"{At(where)}, il fait {_n(cur['temp'])} degrés, {WMO_FR.get(cur.get('code'), 'temps variable')}."
        details = _day_lines(block, with_sun=True)[1:]
    else:
        lines = [f"{when_fr.capitalize()} {at(where)} : {desc}."]
        spoken = (f"{when_fr.capitalize()} {at(where)} : {desc}, de {_n(block['tmin'])} à {_n(block['tmax'])} degrés"
                  + (", pluie probable." if _rainy(block["mm"], block["prob"]) else "."))
        details = _day_lines(block, with_sun=(not part and when == "today"))[1:]
    lines += details
    lines.append("Source : Open-Meteo.com")
    return {"text": "\n".join(lines), "spoken": spoken}


def speakable(s, where):
    """Phrase prête à être dite : sans région entre parenthèses, « % » dit « pour cent »."""
    region = where.split(" (", 1)[1].rstrip(")") if " (" in where else ""
    if region: s = s.replace(f" ({region})", "")
    return s.replace(" (", ", ").replace(")", "").replace(" %", " pour cent").replace("°C", "degrés")


def build_answer(req, fc, where):
    """{"text", "spoken"} pour la demande `req`, les prévisions `fc` et le nom du lieu `where` (texte affiché + phrase dite)."""
    out = _build_answer(req, fc, where)
    out["spoken"] = speakable(out["spoken"], where)
    return out


def weather_answer(req, default_place=None, default_lat=None, default_lon=None):
    """Interroge Open-Meteo pour la demande `req` (voir parse_weather_request) et retourne {"text", "spoken"}. Lève MeteoError.
    Sans lieu dans la demande : le lieu par défaut (default_place, default_lat, default_lon)."""
    res = None
    for name in req.get("places") or []:
        res = geocode(name)
        if res: break
    if req.get("places") and not res:
        raise MeteoError(f"je ne trouve pas le lieu « {req['places'][-1]} »")
    if res:
        where, lat, lon, tz = place_label(res), res["latitude"], res["longitude"], res.get("timezone") or "auto"
    elif default_lat is not None and default_lon is not None:
        where, lat, lon, tz = default_place or "chez toi", default_lat, default_lon, "auto"
    else:
        raise MeteoError("dis-moi pour quelle ville tu veux la météo")
    return build_answer(req, fetch_forecast(lat, lon, tz), where)
