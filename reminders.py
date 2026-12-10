"""Rappels, minuteurs et réveils, entièrement locaux (aucun modèle, aucun réseau) :
« minuteur de 10 minutes », « rappelle-moi dans une heure d'appeler Paul », « rappelle-moi demain à 9 h de ... », « réveille-moi à 7 h 30 »,
« quels sont mes rappels ? », « annule le minuteur ».

- parse_reminder_request(texte) reconnaît la demande (ajout, liste, annulation) ; None si ce n'est pas une demande de rappel.
- ReminderStore garde les rappels dans reminders.json (à côté du code, ignoré par Git : texte clair, personnel) et dit lesquels sont arrivés à échéance.
  Le moteur d'Athena le consulte chaque seconde (voir AssistantEngine._reminder_loop).
"""
import datetime
import json
import os
import re
import threading
import time
import uuid

from calcul import NUMW, strip_accents, _num_from_text as num_from_text

REMINDERS_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "reminders.json")
MAX_REMINDERS = 50
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
_QTY = rf"(?:\d+(?:[.,]\d+)?|{NUMW})"


# ------------------------------------------------------------------ durées : « 10 minutes », « 1 h 30 », « une heure et demie », « un quart d'heure »
_UNIT_SECONDS = {"h": 3600, "m": 60, "s": 1}
_DUR_ITEM = re.compile(rf"(?P<q>{_QTY})\s*(?P<u>heures?|h(?![a-zà-ÿ])|minutes?|mins?|secondes?|secs?)(?![a-zà-ÿ])", re.I)
_HM = re.compile(r"(?<!\d)(?P<h>\d{1,2})\s*h\s*(?P<m>\d{1,2})(?!\d)", re.I)
_SPECIAL_DUR = re.compile(r"(?:un\s+quart\s+d['’]\s?heure|une\s+demi[- ]?heure|trois\s+quarts?\s+d['’]\s?heure)", re.I)
_HALF_QUARTER = re.compile(r"\s*et\s+(?P<w>demie?|quart)\b", re.I)


def _unit_key(u):
    u = strip_accents(u.lower())
    return "h" if u.startswith("h") else "m" if u.startswith("min") else "s"


def parse_duration(text):
    """(secondes, (début, fin)) de la première durée du texte, ou None. « dans 1 h 30 » → 5400 ; « un quart d'heure » → 900."""
    m = _SPECIAL_DUR.search(text)
    if m:
        s = strip_accents(m.group(0).lower())
        return (2700 if s.startswith("trois") else 900 if "quart" in s else 1800), m.span()
    m = _HM.search(text)
    if m and not re.search(r"\b(?:à|a|vers)\s*$", text[:m.start()], re.I):
        return int(m.group("h")) * 3600 + int(m.group("m")) * 60, m.span()
    items = []
    for it in _DUR_ITEM.finditer(text):
        q = num_from_text(it.group("q"))
        if q is not None: items.append((it.start(), it.end(), q, _unit_key(it.group("u"))))
    if not items: return None
    group = [items[0]]
    for it in items[1:]:
        gap = text[group[-1][1]:it[0]]
        if len(gap) <= 6 and re.fullmatch(r"[\s,]*(?:et)?[\s,]*", gap, re.I): group.append(it)
        else: break
    total, end = 0.0, group[-1][1]
    for _, _, q, u in group: total += q * _UNIT_SECONDS[u]
    hq = _HALF_QUARTER.match(text, end)
    if hq and group[-1][3] == "h":
        total += 1800 if hq.group("w").lower().startswith("demi") else 900
        end = hq.end()
    if total <= 0: return None
    return int(round(total)), (group[0][0], end)


def human_duration(seconds):
    """3600 → « 1 heure » ; 5400 → « 1 heure 30 minutes » ; 45 → « 45 secondes »."""
    seconds = int(round(seconds))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    parts = []
    if h: parts.append(f"{h} heure{'s' if h > 1 else ''}")
    if m: parts.append(f"{m} minute{'s' if m > 1 else ''}")
    if s and not h: parts.append(f"{s} seconde{'s' if s > 1 else ''}")
    return " ".join(parts) or "0 seconde"


# ------------------------------------------------------------------ heures : « à 18 h 30 », « demain à 9 h », « à midi », « lundi à 7 h »
_DAY_WORDS = re.compile(r"\b(?P<day>apr[eè]s[- ]demain|demain|ce\s+soir|ce\s+matin|cet\s+apr[eè]s[- ]midi|cette\s+nuit|aujourd['’]?\s?hui|"
                        r"(?:ce\s+)?(?:lundi|mardi|mercredi|jeudi|vendredi|samedi|dimanche)(?:\s+prochain)?)\b", re.I)
_CLOCK = re.compile(rf"(?:\b(?:à|a|vers)\s+)?(?:(?P<noon>midi|minuit)(?:\s+et\s+(?P<nhalf>demi|quart))?|(?P<h>\d{{1,2}}|{NUMW})\s*(?:heures?|h|:)\s*(?:(?P<half>et\s+demie?|et\s+quart)|(?P<m>\d{{1,2}}))?)"
                    r"(?:\s*(?P<q>du\s+matin|du\s+soir|de\s+l['’]apr[eè]s[- ]midi|de\s+la\s+nuit))?", re.I)


def parse_clock(text, now):
    """(datetime, (début, fin), libellé) d'une heure précise (« demain à 9 h »), ou None. Lève ValueError si l'heure est déjà passée aujourd'hui
    alors qu'on a dit « aujourd'hui » / « ce soir ». Sans jour dit : la prochaine fois que cette heure arrive."""
    cm = None
    for m in _CLOCK.finditer(text):
        if m.group("noon") or re.search(r"\b(?:à|a|vers)\s+$", text[:m.start("h") if m.group("h") else m.start()], re.I) or m.group(0).lower().lstrip().startswith(("à", "a ", "vers")) \
                or re.search(r"\d\s*(?:heures?|h|:)", m.group(0), re.I):
            cm = m
            break
    if not cm: return None
    if cm.group("noon"):
        hour, minute, noon = (12 if cm.group("noon").lower() == "midi" else 0), 0, True
        if cm.group("nhalf"): minute = 30 if cm.group("nhalf").lower().startswith("demi") else 15
    else:
        hq = cm.group("h")
        hour = int(hq) if hq.isdigit() else num_from_text(hq)
        if hour is None or not 0 <= hour <= 24: return None
        minute = 30 if (cm.group("half") and "demi" in cm.group("half").lower()) else 15 if cm.group("half") else int(cm.group("m") or 0)
        if minute > 59: return None
        noon = False
    qual = strip_accents(cm.group("q").lower()) if cm.group("q") else ""
    if "soir" in qual or "apres" in qual or "nuit" in qual:
        if hour < 12: hour += 12
        if "nuit" in qual and hour >= 24: hour -= 24
    elif "matin" in qual and hour == 12: hour = 0
    start, end = cm.span()
    dm = _DAY_WORDS.search(text)
    day_label, offset, weekday = "", None, None
    if dm:
        d = strip_accents(dm.group("day").lower())
        if d.startswith("apres"): offset, day_label = 2, "après-demain"
        elif d == "demain": offset, day_label = 1, "demain"
        elif d.startswith(("ce soir", "ce matin", "cet apres", "cette nuit", "aujourd")): offset, day_label = 0, ""
        else: weekday = next((i for i, j in enumerate(JOURS) if j in d), None)
        start, end = min(start, dm.start()), max(end, dm.end())
        if "soir" in d and hour < 12 and not qual: hour += 12
        if "apres" in d.split()[-1:] or "cet apres" in d:
            if hour < 12: hour += 12
    base = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if hour == 24: hour = 0; base += datetime.timedelta(days=1)
    def at(day): return day.replace(hour=hour, minute=minute)
    if weekday is not None:
        delta = (weekday - now.weekday()) % 7
        due = at(base + datetime.timedelta(days=delta))
        if due <= now: due = at(base + datetime.timedelta(days=delta + 7))
        day_label = JOURS[weekday]
    elif offset is not None:
        due = at(base + datetime.timedelta(days=offset))
        if due <= now and offset == 0: raise ValueError("cette heure est déjà passée aujourd'hui")
    else:                                                   # aucun jour dit : la prochaine occurrence de cette heure
        cands = [at(base)]
        if not (noon or qual) and 1 <= hour < 12: cands.append(at(base).replace(hour=hour + 12))      # « à 5 heures » dit l'après-midi = 17 h
        cands.append(at(base + datetime.timedelta(days=1)))
        due = next(c for c in cands if c > now)
        day_label = "demain" if due.date() > now.date() else ""
    return due, (start, end), day_label


def hour_fr(dt):
    return f"{dt.hour} h {dt.minute:02d}"


def describe_due(due, now):
    """« dans 20 minutes (à 14 h 52) », « demain à 9 h 00 »."""
    delta = due - now
    if delta < datetime.timedelta(hours=6) and due.date() == now.date():
        return f"dans {human_duration(delta.total_seconds())} (à {hour_fr(due)})"
    if due.date() == now.date(): return f"aujourd'hui à {hour_fr(due)}"
    if due.date() == now.date() + datetime.timedelta(days=1): return f"demain à {hour_fr(due)}"
    return f"{JOURS[due.weekday()]} {due.day}/{due.month:02d} à {hour_fr(due)}"


# ------------------------------------------------------------------ reconnaissance de la demande
_LIST_RE = re.compile(r"\b(?:mes|quels sont mes|quel sont mes|liste(?: de)?(?: mes)?|montre(?:-moi)?(?: mes)?|affiche(?:-moi)?(?: mes)?|qu est ce que j ai comme|"
                      r"est ce que j ai (?:des|un|une)|j ai (?:des|un|une)|combien (?:de temps )?reste t il(?: sur)?(?: le| mon)?)\s*(?:rappels?|minuteurs?|alarmes?|reveils?|timers?|minuteries?)\b")
_CANCEL_RE = re.compile(r"\b(?:annule\w*|supprime\w*|efface\w*|enleve\w*|retire\w*|arrete\w*|stoppe\w*|desactive\w*)\b.*\b(?:rappels?|minuteurs?|alarmes?|reveils?|timers?|minuteries?|tout)\b")
_TIMER_RE = re.compile(r"\b(?:minuteurs?|minuteries?|timers?|compte a rebours)\b")      # le pluriel compte : Whisper entend souvent « minuteurs »
_ALARM_RE = re.compile(r"\b(?:reveil|alarme|reveille moi|reveillez moi)\b")
_REMIND_RE = re.compile(r"\b(?:rappelle moi|rappelez moi|me rappeler|rappel(?:le)? moi|"
                        r"(?:fais|fait|mets|met|programme|cree|ajoute|regle|lance)(?: moi)? (?:un|le) rappel|"
                        r"n oublie pas de me|prevenir? moi|previens moi|"
                        # formes courtes (la reconnaissance vocale perd souvent le « moi ») : « rappel dans une minute », « rappelle à 18 heures »
                        r"rappel(?:le|lez)? (?:dans|d ici|demain|apres demain|ce soir|ce matin|cet apres midi|a \d|a \w+ heures?|a midi|a minuit))\b")
_ADD_VERB = re.compile(r"\b(?:mets|met|lance|lancer|programme|programmer|demarre|demarrer|cree|creer|regle|regler|fais moi|fait moi|peux tu|pouvez vous|ajoute|ajouter)\b")


def _kind_of(tn):
    if "rappel" in tn and re.search(r"\b(?:annule|supprime|efface)", tn): return None
    if _TIMER_RE.search(tn): return "minuteur"
    if re.search(r"\b(?:reveil|reveille moi|reveillez moi|alarme)\b", tn): return "reveil"
    return None


def _label_from(text, spans, kind):
    """Ce dont il faut se souvenir : le texte du message sans les expressions de temps ni les mots de commande."""
    chars = list(text)
    for a, b in spans:
        for i in range(a, min(b, len(chars))): chars[i] = " "
    s = "".join(chars)
    commands = (r"\b(?:rappelle|rappelez)[- ]moi\b|\bme rappeler\b|\bfais[- ]moi un rappel\b|\br[ée]veille[- ]moi\b|\br[ée]veillez[- ]moi\b|"
                r"\b(?:mets|met|lance|lancer|programme|programmer|d[ée]marre|d[ée]marrer|cr[ée]e|cr[ée]er|r[èée]gle|r[èée]gler|ajoute|ajouter)(?:z)?(?:[- ]moi)?\b|"
                r"\bpeux[- ]tu\b|\bpouvez[- ]vous\b|\bs['’]il (?:te|vous) pla[iî]t\b|\bstp\b|\bsvp\b|\bn['’]oublie pas de me\b|\bpr[ée]viens[- ]moi\b|"
                r"\b(?:un|une|le|la|ce|mon|ma)\s+(?:rappel|minuteur|minuterie|timer|r[ée]veil|alarme)s?\b|"
                r"\b(?:rappel|minuteur|minuterie|timer|r[ée]veil|alarme)s?\b|\brappel(?:le|lez)\b(?!\s+(?:moi|-))|\bdans\b|\bd['’]ici\b")
    s = re.sub(commands, " ", s, flags=re.I)
    s = re.sub(r"\s+", " ", s).strip(" ,.;:!?-")
    s = re.sub(r"\s+(?:de|d['’]|dans)$", "", s, flags=re.I)                              # « les pâtes de » (la durée a été retirée)
    s = re.sub(r"^(?:de\s+|d['’]\s?|que\s+|qu['’]\s?|à\s+|afin de\s+" + ("" if kind == "minuteur" else r"|pour\s+(?=\S)") + r")", "", s, flags=re.I)
    s = re.sub(r"^(?:(?:mais|ma|mon|et|euh|ben|alors|ok|bon|donc|moi|à|a)\s+)+(?=\S)", "", s, flags=re.I)   # mots parasites en tête (« Mais à rappel… »)
    s = re.sub(r"^(?:de|d['’]?|pour|à|un|une|mais|ma|mon|et|euh|ben|alors|ok|bon|donc|moi|mais à)$", "", s, flags=re.I)
    return s.strip(" ,.;:!?-")[:140]


_TIMER_LIKE = re.compile(r"\b(?:minuteurs?|minuteries?|timers?|compte a rebours|reveils?|alarmes?|rappel\w*)\b")
_REAL_WORDS = {"minute", "minutes", "minuteur", "minuteurs", "minuterie", "minuteries", "minimum", "minuit", "minutie"}


def fix_heard_timer_word(text):
    """Corrige un « minuteur » mal compris par la reconnaissance vocale (« miniature dans 30 secondes », « miseteur de 1 minute »).
    Prudent : seulement si le message est court, contient une DURÉE et aucun mot de minuteur / rappel / réveil, et si UN mot
    ressemble à « minuteur » (≥ 0,70), sans être un vrai mot proche (minute, minimum…), ET s'il est directement suivi de
    « de / dans / pour… » puis de la durée (« mon moniteur s'éteint dans 5 minutes » reste donc intact). Les mots parasites avant lui
    (« Mère », « mets-moi ») sont jetés. Sinon le texte est rendu tel quel."""
    import difflib
    raw = str(text)
    words = raw.split()
    if len(words) > 9 or parse_duration(raw) is None: return raw
    tn = " ".join(strip_accents(raw.lower()).replace("'", " ").replace("’", " ").replace("-", " ").split())
    if _TIMER_LIKE.search(tn): return raw
    best = None
    for i, w in enumerate(words[:-1]):
        core = strip_accents(re.sub(r"[^\w]", "", w.lower()))
        if len(core) < 6 or core in _REAL_WORDS or core.isdigit(): continue
        nxt = strip_accents(re.sub(r"[^\w]", "", words[i + 1].lower()))
        if nxt not in ("de", "dans", "pour", "en", "du", "d") and not re.match(r"^d['’]", words[i + 1].lower()): continue
        if parse_duration(" ".join(words[i + 1:])) is None: continue
        r = difflib.SequenceMatcher(None, core, "minuteur").ratio()
        if r >= 0.70 and (best is None or r > best[0]): best = (r, i)
    if best is None: return _unknown_object_timer(raw.replace("-", " ").split()) or raw
    return "minuteur " + " ".join(words[best[1] + 1:])


_ORDER_VERBS = {"mets", "met", "lance", "regle", "programme", "demarre", "ajoute", "fais"}
_ARTICLES = {"un", "une", "le", "la", "l"}


def _unknown_object_timer(words):
    """Dernier recours : « Mets un ordre dans une minute » (Whisper a entendu un mot sans rapport à la place de « minuteur »).
    Forme exigée, et rien d'autre dans la phrase : VERBE [moi] ARTICLE MOT « dans / pour » DURÉE. → « minuteur dans une minute »."""
    norm = [strip_accents(re.sub(r"[^\w']", "", w.lower())).replace("'", " ").strip() for w in words]
    i = 0
    if not norm or norm[0] not in _ORDER_VERBS: return None
    i = 1
    if i < len(norm) and norm[i] == "moi": i += 1
    if i + 2 >= len(norm) or norm[i] not in _ARTICLES: return None
    noun, prep = norm[i + 1], norm[i + 2]
    if not (3 <= len(noun) <= 12 and noun.isalpha()) or prep not in ("dans", "pour"): return None
    tail = " ".join(words[i + 3:]).strip(" .!?,")
    d = parse_duration(tail)
    if d is None or d[1][0] != 0 or d[1][1] < len(tail): return None
    return "minuteur dans " + tail


def parse_reminder_request(text, now=None):
    """Demande de rappel / minuteur / réveil → dict, ou None. Actions :
    {"action": "add", "kind", "due" (datetime), "text", "seconds"}, {"action": "need_time", "kind"}, {"action": "list"}, {"action": "cancel", "scope": "all"|"last", "kind"}.
    Lève ValueError (message en français) si l'heure demandée est déjà passée."""
    now = now or datetime.datetime.now()
    raw = " ".join(str(text).split())
    if not raw or len(raw) > 300: return None
    raw = fix_heard_timer_word(raw)
    tn = " ".join(strip_accents(raw.lower()).replace("'", " ").replace("’", " ").replace("-", " ").split())
    tn = re.sub(r"[^\w\s]", " ", tn)
    tn = " ".join(tn.split())

    if _CANCEL_RE.search(tn) and re.search(r"\b(?:rappels?|minuteurs?|alarmes?|reveils?|timers?|minuteries?|tout)\b", tn):
        kind = "minuteur" if re.search(r"\b(?:minuteurs?|timers?|minuteries?)\b", tn) else "reveil" if re.search(r"\b(?:alarmes?|reveils?)\b", tn) else "rappel" if re.search(r"\brappels?\b", tn) else None
        everything = bool(re.search(r"\b(?:tous|toutes|tout|mes)\b", tn)) or bool(re.search(r"\b(?:rappels|minuteurs|alarmes|reveils|timers)\b", tn))
        return {"action": "cancel", "scope": "all" if everything else "last", "kind": kind}
    if _LIST_RE.search(tn): return {"action": "list"}

    kind = _kind_of(tn)
    remind = bool(_REMIND_RE.search(tn))
    if kind is None and not remind: return None
    if kind in ("minuteur", "reveil") and not (_ADD_VERB.search(tn) or re.search(r"\b(?:un|une|le|mon)\s+(?:minuteurs?|minuteries?|timers?|reveils?|alarmes?)\b", tn) or parse_duration(raw)):
        return None
    if kind is None: kind = "rappel"

    spans = []
    dur = parse_duration(raw)
    clock = parse_clock(raw, now) if (kind != "minuteur") else None
    if clock is None and kind in ("rappel", "reveil") and dur is None:
        return {"action": "need_time", "kind": kind}
    if dur is not None and (clock is None or kind == "minuteur" or re.search(r"\bdans\b", raw[max(0, dur[1][0] - 8):dur[1][0]], re.I)):
        seconds, span = dur
        due = now + datetime.timedelta(seconds=seconds)
        before = raw[:span[0]]
        dm = re.search(r"(?:dans|d['’]ici)\s*$", before, re.I)
        spans.append((dm.start() if dm else span[0], span[1]))
    elif clock is not None:
        due, span, _ = clock
        seconds = int((due - now).total_seconds())
        spans.append(span)
    else:
        return {"action": "need_time", "kind": kind}
    if kind == "minuteur" and dur is None: return {"action": "need_time", "kind": kind}
    label = _label_from(raw, spans, kind)
    if kind == "minuteur":
        text_out = f"minuteur de {human_duration(dur[0])}" if not label else f"minuteur {label} ({human_duration(dur[0])})"
    elif kind == "reveil": text_out = "Réveil"
    else: text_out = label or "Rappel"
    return {"action": "add", "kind": kind, "due": due, "text": text_out, "seconds": int(seconds)}


# ------------------------------------------------------------------ stockage et échéances
class ReminderStore:
    def __init__(self, path=None, clock=time.time):
        self.path = path or REMINDERS_PATH
        self._clock = clock
        self._lock = threading.Lock()
        self.items = []
        self.load()

    def load(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            raw = data.get("reminders", []) if isinstance(data, dict) else []
            self.items = [x for x in (self._clean(r) for r in raw) if x]
        except FileNotFoundError:
            self.items = []
        except (OSError, ValueError):
            try: os.replace(self.path, self.path + ".bad")
            except OSError: pass
            self.items = []

    @staticmethod
    def _clean(r):
        if not isinstance(r, dict) or not isinstance(r.get("text"), str): return None
        try: due, created = float(r["due"]), float(r.get("created", 0))
        except (KeyError, TypeError, ValueError): return None
        kind = r.get("kind") if r.get("kind") in ("minuteur", "rappel", "reveil") else "rappel"
        return {"id": str(r.get("id") or uuid.uuid4().hex[:8])[:16], "due": due, "kind": kind, "text": r["text"][:200], "created": created}

    def save(self):
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"version": 1, "reminders": self.items}, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)
            return True
        except OSError as e:
            print(f"[Rappels] enregistrement impossible : {e}")
            return False

    def add(self, kind, due_epoch, text):
        with self._lock:
            if len(self.items) >= MAX_REMINDERS: raise ValueError(f"trop de rappels en cours (maximum {MAX_REMINDERS})")
            item = {"id": uuid.uuid4().hex[:8], "due": float(due_epoch), "kind": kind, "text": str(text)[:200], "created": self._clock()}
            self.items.append(item)
            self.save()
            return dict(item)

    def upcoming(self):
        with self._lock:
            return sorted((dict(i) for i in self.items), key=lambda i: i["due"])

    def cancel(self, scope="last", kind=None):
        """Annule tous les rappels (ou ceux d'un type) ou le dernier créé. Retourne la liste des rappels annulés."""
        with self._lock:
            pool = [i for i in self.items if kind in (None, i["kind"])]
            gone = pool if scope == "all" else (sorted(pool, key=lambda i: i["created"])[-1:] if pool else [])
            ids = {i["id"] for i in gone}
            self.items = [i for i in self.items if i["id"] not in ids]
            if gone: self.save()
            return [dict(i) for i in gone]

    def pop_due(self, now=None):
        """Retire et retourne les rappels arrivés à échéance (les plus anciens d'abord)."""
        now = self._clock() if now is None else now
        with self._lock:
            due = sorted((i for i in self.items if i["due"] <= now), key=lambda i: i["due"])
            if due:
                ids = {i["id"] for i in due}
                self.items = [i for i in self.items if i["id"] not in ids]
                self.save()
            return [dict(i) for i in due]


# ------------------------------------------------------------------ phrases de réponse
def confirmation(action, now=None):
    """(texte affiché, phrase dite) pour un rappel qui vient d'être ajouté."""
    now = now or datetime.datetime.now()
    due, kind, text = action["due"], action["kind"], action["text"]
    when = describe_due(due, now)
    if kind == "minuteur": return f"C'est noté : {text}, il sonnera {when}.", f"{text.capitalize()}, c'est lancé."
    if kind == "reveil": return f"C'est noté : réveil {when}.", f"Réveil réglé {when.split(' (')[0]}."
    return f"Je te rappellerai « {text} » {when}.", f"Je te le rappellerai {when.split(' (')[0]}."


def listing(items, now=None):
    now = now or datetime.datetime.now()
    if not items: return "Tu n'as aucun rappel ni minuteur en cours.", "Tu n'as aucun rappel en cours."
    lines = [f"Tu as {len(items)} rappel{'s' if len(items) > 1 else ''} ou minuteur{'s' if len(items) > 1 else ''} en cours :"]
    for i in items:
        due = datetime.datetime.fromtimestamp(i["due"])
        lines.append(f"- {i['text']} : {describe_due(due, now)}")
    spoken = f"Tu as {len(items)} rappel{'s' if len(items) > 1 else ''} en cours. Le prochain : {items[0]['text']}, {describe_due(datetime.datetime.fromtimestamp(items[0]['due']), now).split(' (')[0]}."
    return "\n".join(lines), spoken


def fired_text(item, late_seconds=0):
    """(texte affiché, phrase dite) quand un rappel arrive à échéance. late_seconds > 120 : « manqué »."""
    when = datetime.datetime.fromtimestamp(item["due"])
    late = late_seconds > 120
    if item["kind"] == "minuteur":
        label = item["text"][0].upper() + item["text"][1:]
        return f"⏰ {label} : terminé" + (f" (il devait sonner à {hour_fr(when)})." if late else "."), f"{label} terminé."
    if item["kind"] == "reveil":
        return f"⏰ Réveil" + (f" (réglé pour {hour_fr(when)})" if late else "") + " !", "C'est l'heure, réveil !"
    return f"⏰ Rappel{' manqué' if late else ''} : {item['text']}" + (f" (prévu à {hour_fr(when)})" if late else ""), f"Rappel : {item['text']}."
