"""Calculs, conversions d'unités et de devises EXACTS : c'est le code qui calcule, jamais le modèle (un 9B se trompe en arithmétique).

- parse_calc_request(texte) reconnaît « combien font 17 % de 240 », « convertis 5 miles en km », « 80 dollars en euros »,
  « 12 fois 15 », « racine carrée de 144 », « 15 % de réduction sur 80 euros », « 100 euros TTC en HT »... et retourne la réponse
  {"text": affiché, "spoken": dit} ; None si ce n'est pas un calcul (la demande suit alors son chemin normal).
- Le calcul passe par un évaluateur arithmétique SÛR (ast : nombres, + - * / ** %, racine, valeur absolue ; jamais d'eval).
- Les devises viennent de l'API publique Frankfurter (taux de référence de la Banque centrale européenne, sans clé).
"""
import ast
import datetime
import math
import operator
import re
import unicodedata

import requests

CURRENCY_API = "https://api.frankfurter.dev/v1/latest"
CURRENCY_TIMEOUT = 10.0


class CalcError(Exception):
    """Calcul impossible : le message (en français) est montré tel quel."""


# ------------------------------------------------------------------ nombres en toutes lettres
_UNITS = {"zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10,
          "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16}
_TENS = {"vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60}
_WORD = r"(?:z[ée]ro|une?|deux|trois|quatre|cinq|six|sept|huit|neuf|dix|onze|douze|treize|quatorze|quinze|seize|vingts?|trente|quarante|cinquante|soixante|cents?|mille)"
NUMW = rf"{_WORD}(?:(?:[- ]|\s+et\s+){_WORD})*"        # « dix-sept », « quatre-vingt-dix », « vingt et un », « deux cent vingt »


def strip_accents(s):
    return "".join(c for c in unicodedata.normalize("NFD", s) if unicodedata.category(c) != "Mn")


def words_to_int(s):
    """« quatre-vingt-dix-sept » → 97 ; « deux cent vingt » → 220 ; « deux mille cinq cents » → 2500 ; None si ce n'est pas un nombre."""
    toks = [t for t in re.split(r"[\s-]+", strip_accents(str(s).lower())) if t and t != "et"]
    if not toks: return None
    total = cur = i = 0
    while i < len(toks):
        t = toks[i]
        if t == "quatre" and i + 1 < len(toks) and toks[i + 1] in ("vingt", "vingts"):
            cur += 80; i += 2; continue
        if t in _UNITS: cur += _UNITS[t]
        elif t in _TENS: cur += _TENS[t]
        elif t in ("cent", "cents"): cur = (cur or 1) * 100
        elif t == "mille": total += (cur or 1) * 1000; cur = 0
        else: return None
        i += 1
    return total + cur


def _num_from_text(s):
    """« 1 234,5 » → 1234.5 ; « dix-sept » → 17 ; None si illisible."""
    s = str(s).strip()
    if re.fullmatch(r"-?\d[\d   ]*(?:[.,]\d+)?", s):
        return float(re.sub(r"[   ]", "", s).replace(",", "."))
    return words_to_int(s)


def fmt_num(x, max_dec=6):
    """Nombre à la française : 1234.5 → « 1 234,5 » ; 40.8 → « 40,8 » ; 3.0 → « 3 »."""
    if isinstance(x, float) and (math.isnan(x) or math.isinf(x)): return "indéfini"
    if x != 0 and (abs(x) >= 1e15 or abs(x) < 1e-6): return f"{x:.6g}".replace(".", ",")
    s = f"{x:,.{max_dec}f}".rstrip("0").rstrip(".")
    return (s or "0").replace(",", " ").replace(".", ",")


# ------------------------------------------------------------------ évaluateur arithmétique sûr
_BIN = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow,
        ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {"sqrt": math.sqrt, "abs": abs, "round": round}


def safe_eval(expr):
    """Évalue une expression arithmétique (nombres, + - * / // % **, parenthèses, sqrt, abs, round). Lève CalcError. Jamais d'eval()."""
    expr = str(expr).strip()
    if not expr or len(expr) > 160: raise CalcError("calcul trop long ou vide")
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError:
        raise CalcError("je n'ai pas compris ce calcul")

    def ev(n, depth=0):
        if depth > 40: raise CalcError("calcul trop compliqué")
        if isinstance(n, ast.Expression): return ev(n.body, depth + 1)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) and not isinstance(n.value, bool): return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _BIN:
            a, b = ev(n.left, depth + 1), ev(n.right, depth + 1)
            if isinstance(n.op, ast.Pow) and (abs(b) > 1000 or (abs(a) > 1e6 and b > 20)): raise CalcError("résultat trop grand")
            return _BIN[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UNARY: return _UNARY[type(n.op)](ev(n.operand, depth + 1))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNCS and 1 <= len(n.args) <= 2 and not n.keywords:
            return _FUNCS[n.func.id](*[ev(a, depth + 1) for a in n.args])
        raise CalcError("je n'ai pas compris ce calcul")

    try:
        result = ev(tree)
    except ZeroDivisionError:
        raise CalcError("on ne peut pas diviser par zéro")
    except (OverflowError, ValueError):
        raise CalcError("résultat impossible ou trop grand")
    if isinstance(result, float) and (math.isnan(result) or math.isinf(result)): raise CalcError("résultat impossible")
    return result


# ------------------------------------------------------------------ unités
# nom (singulier, pluriel) ; facteur vers l'unité de base de la dimension ; alias (regex, sur du texte sans accents ni majuscules)
def _u(dim, singular, plural, factor, *aliases): return {"dim": dim, "sing": singular, "plur": plural, "f": factor, "aliases": aliases}


UNITS = [
    _u("longueur", "millimètre", "millimètres", 0.001, r"millimetres?", r"mm"), _u("longueur", "centimètre", "centimètres", 0.01, r"centimetres?", r"cm"),
    _u("longueur", "décimètre", "décimètres", 0.1, r"decimetres?", r"dm"), _u("longueur", "mètre", "mètres", 1.0, r"metres?", r"m"),
    _u("longueur", "kilomètre", "kilomètres", 1000.0, r"kilometres?", r"km"),
    _u("longueur", "pouce", "pouces", 0.0254, r"pouces?", r"inch(?:es)?", r"in"), _u("longueur", "pied", "pieds", 0.3048, r"pieds?", r"foot", r"feet", r"ft"),
    _u("longueur", "yard", "yards", 0.9144, r"yards?", r"yd"), _u("longueur", "mile", "miles", 1609.344, r"miles?", r"mi"),
    _u("longueur", "mille marin", "milles marins", 1852.0, r"milles? marins?", r"milles? nautiques?"),
    _u("masse", "milligramme", "milligrammes", 1e-6, r"milligrammes?", r"mg"), _u("masse", "gramme", "grammes", 0.001, r"grammes?", r"gr", r"g"),
    _u("masse", "kilogramme", "kilogrammes", 1.0, r"kilogrammes?", r"kilos?", r"kg"), _u("masse", "tonne", "tonnes", 1000.0, r"tonnes?", r"t"),
    _u("masse", "once", "onces", 0.028349523125, r"onces?", r"oz"), _u("masse", "livre", "livres", 0.45359237, r"livres?", r"lbs?"),
    _u("volume", "millilitre", "millilitres", 0.001, r"millilitres?", r"ml"), _u("volume", "centilitre", "centilitres", 0.01, r"centilitres?", r"cl"),
    _u("volume", "décilitre", "décilitres", 0.1, r"decilitres?", r"dl"), _u("volume", "litre", "litres", 1.0, r"litres?", r"l"),
    _u("volume", "mètre cube", "mètres cubes", 1000.0, r"metres? cubes?", r"m3"), _u("volume", "gallon", "gallons", 3.785411784, r"gallons?", r"gal"),
    _u("volume", "once liquide", "onces liquides", 0.0295735295625, r"onces? liquides?", r"fl oz"),
    _u("surface", "mètre carré", "mètres carrés", 1.0, r"metres? carres?", r"m2"), _u("surface", "centimètre carré", "centimètres carrés", 1e-4, r"centimetres? carres?", r"cm2"),
    _u("surface", "kilomètre carré", "kilomètres carrés", 1e6, r"kilometres? carres?", r"km2"), _u("surface", "hectare", "hectares", 1e4, r"hectares?", r"ha"),
    _u("surface", "acre", "acres", 4046.8564224, r"acres?"), _u("surface", "pied carré", "pieds carrés", 0.09290304, r"pieds? carres?", r"ft2"),
    _u("vitesse", "kilomètre par heure", "kilomètres par heure", 1 / 3.6, r"kilometres? par heure", r"km/h", r"kmh", r"kph"),
    _u("vitesse", "mètre par seconde", "mètres par seconde", 1.0, r"metres? par seconde", r"m/s"),
    _u("vitesse", "mile par heure", "miles par heure", 0.44704, r"miles? par heure", r"mph"), _u("vitesse", "nœud", "nœuds", 1852 / 3600, r"noeuds?", r"kts?", r"kn"),
    _u("temps", "seconde", "secondes", 1.0, r"secondes?", r"secs?"), _u("temps", "minute", "minutes", 60.0, r"minutes?", r"mins?"),
    _u("temps", "heure", "heures", 3600.0, r"heures?", r"h"), _u("temps", "jour", "jours", 86400.0, r"jours?", r"j"),
    _u("temps", "semaine", "semaines", 604800.0, r"semaines?"),
    _u("données", "octet", "octets", 1.0, r"octets?", r"o"), _u("données", "kilo-octet", "kilo-octets", 1e3, r"kilo[- ]?octets?", r"ko"),
    _u("données", "méga-octet", "méga-octets", 1e6, r"mega[- ]?octets?", r"mo"), _u("données", "giga-octet", "giga-octets", 1e9, r"giga[- ]?octets?", r"go"),
    _u("données", "téra-octet", "téra-octets", 1e12, r"tera[- ]?octets?", r"to"),
    _u("température", "degré Celsius", "degrés Celsius", None, r"degres? celsius", r"degres? c", r"celsius", r"deg c", r"c"),
    _u("température", "degré Fahrenheit", "degrés Fahrenheit", None, r"degres? fahrenheit", r"degres? f", r"fahrenheit", r"deg f", r"f"),
    _u("température", "kelvin", "kelvins", None, r"kelvins?", r"k"),
]
# devises (ISO) : noms français et symboles ; chaque entrée = (code, nom singulier, nom pluriel, alias)
CURRENCIES = [
    ("EUR", "euro", "euros", r"euros?", r"eur"), ("USD", "dollar américain", "dollars américains", r"dollars? (?:us|americains?)", r"dollars?", r"usd", r"us"),
    ("GBP", "livre sterling", "livres sterling", r"livres? sterling", r"livres?", r"gbp"), ("CHF", "franc suisse", "francs suisses", r"francs? suisses?", r"chf"),
    ("JPY", "yen", "yens", r"yens?", r"jpy"), ("CNY", "yuan", "yuans", r"yuans?", r"renminbi", r"cny"),
    ("CAD", "dollar canadien", "dollars canadiens", r"dollars? canadiens?", r"cad"), ("AUD", "dollar australien", "dollars australiens", r"dollars? australiens?", r"aud"),
    ("NZD", "dollar néo-zélandais", "dollars néo-zélandais", r"dollars? neo[- ]zelandais", r"nzd"), ("HKD", "dollar de Hong Kong", "dollars de Hong Kong", r"dollars? de hong kong", r"hkd"),
    ("SGD", "dollar de Singapour", "dollars de Singapour", r"dollars? de singapour", r"sgd"), ("INR", "roupie indienne", "roupies indiennes", r"roupies? indiennes?", r"inr"),
    ("SEK", "couronne suédoise", "couronnes suédoises", r"couronnes? suedoises?", r"sek"), ("NOK", "couronne norvégienne", "couronnes norvégiennes", r"couronnes? norvegiennes?", r"nok"),
    ("DKK", "couronne danoise", "couronnes danoises", r"couronnes? danoises?", r"dkk"), ("CZK", "couronne tchèque", "couronnes tchèques", r"couronnes? tcheques?", r"czk"),
    ("PLN", "zloty", "zlotys", r"zlotys?", r"pln"), ("HUF", "forint", "forints", r"forints?", r"huf"), ("RON", "leu roumain", "lei roumains", r"leus? roumains?", r"lei roumains?", r"ron"),
    ("TRY", "livre turque", "livres turques", r"livres? turques?", r"lires? turques?", r"try"), ("BRL", "réal brésilien", "réals brésiliens", r"reals? bresiliens?", r"brl"),
    ("KRW", "won", "wons", r"wons?", r"krw"), ("ZAR", "rand", "rands", r"rands?", r"zar"), ("MXN", "peso mexicain", "pesos mexicains", r"pesos? mexicains?", r"mxn"),
    ("ILS", "shekel", "shekels", r"shekels?", r"ils"), ("THB", "baht", "bahts", r"bahts?", r"thb"), ("IDR", "roupie indonésienne", "roupies indonésiennes", r"roupies? indonesiennes?", r"idr"),
    ("MYR", "ringgit", "ringgits", r"ringgits?", r"myr"), ("PHP", "peso philippin", "pesos philippins", r"pesos? philippins?", r"php"), ("ISK", "couronne islandaise", "couronnes islandaises", r"couronnes? islandaises?", r"isk"),
]
_CUR_SYMBOLS = {"€": " euro ", "$": " dollar ", "£": " livre sterling ", "¥": " yen "}


def _alias_regex():
    """Alternance de tous les alias (les plus longs d'abord), chacun annoté par un groupe nommé pour retrouver l'unité."""
    items = []
    for i, u in enumerate(UNITS):
        for a in u["aliases"]: items.append((a, ("u", i)))
    for i, c in enumerate(CURRENCIES):
        for a in c[3:]: items.append((a, ("c", i)))
    items.sort(key=lambda x: -len(x[0].replace("\\", "")))
    return items


_ALIASES = _alias_regex()
_ALT = "|".join(a.replace(" ", r"\s+") for a, _ in _ALIASES)
_NUM = rf"(?:-?\d[\d   ]*(?:[.,]\d+)?|{NUMW})"


def _resolve(word):
    """Candidats (type, index) pour un mot d'unité déjà normalisé (« km », « livres », « degres celsius »)."""
    w = re.sub(r"\s+", " ", word.strip())
    return [key for a, key in _ALIASES if re.fullmatch(a.replace(" ", " "), w)]


def _norm(text):
    t = str(text)
    for sym, rep in _CUR_SYMBOLS.items(): t = t.replace(sym, rep)
    t = t.replace("°", " deg ").replace("²", "2").replace("³", "3")
    t = strip_accents(t.lower())
    t = re.sub(r"[?!;:\"«»]", " ", t)
    return " ".join(t.split())


def _name(kind, idx, value):
    if kind == "u":
        u = UNITS[idx]
        return u["plur"] if abs(value) >= 2 else u["sing"]
    c = CURRENCIES[idx]
    return c[2] if abs(value) >= 2 else c[1]


def _to_celsius(v, idx):
    name = UNITS[idx]["sing"]
    return v if "Celsius" in name else (v - 32) * 5 / 9 if "Fahrenheit" in name else v - 273.15


def _from_celsius(c, idx):
    name = UNITS[idx]["sing"]
    return c if "Celsius" in name else c * 9 / 5 + 32 if "Fahrenheit" in name else c + 273.15


def _pick_pair(from_cands, to_cands):
    """Choisit le couple d'unités de même dimension (« livre » = masse avec des kilos, monnaie avec des euros). None si aucun."""
    def dim(k): return "monnaie" if k[0] == "c" else UNITS[k[1]]["dim"]
    for f in from_cands:
        for t in to_cands:
            if dim(f) == dim(t): return f, t
    return None


def fetch_rate(amount, base, target):
    """Montant converti selon le taux de référence de la BCE (API Frankfurter). Retourne (valeur, date ISO). Lève CalcError."""
    try:
        r = requests.get(CURRENCY_API, params={"base": base, "symbols": target, "amount": amount},
                         headers={"User-Agent": "AthenaAssistant/1.0"}, timeout=CURRENCY_TIMEOUT)
        r.raise_for_status()
        d = r.json()
        return float(d["rates"][target]), str(d.get("date", ""))
    except (requests.exceptions.RequestException, ValueError, KeyError, TypeError):
        raise CalcError("je n'arrive pas à joindre le service des taux de change")


def _date_fr(iso):
    try:
        d = datetime.date.fromisoformat(iso)
        mois = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre", "décembre"]
        return f"{d.day} {mois[d.month - 1]}"
    except ValueError:
        return iso


def convert(value, from_key, to_key):
    """(valeur convertie, note éventuelle) pour deux unités de même dimension ou deux devises."""
    if from_key[0] == "c":
        f, t = CURRENCIES[from_key[1]][0], CURRENCIES[to_key[1]][0]
        if f == t: return value, ""
        converted, date = fetch_rate(value, f, t)
        return converted, f" (taux de référence de la BCE du {_date_fr(date)})"
    fu, tu = UNITS[from_key[1]], UNITS[to_key[1]]
    if fu["dim"] == "température":
        return _from_celsius(_to_celsius(value, from_key[1]), to_key[1]), ""
    return value * fu["f"] / tu["f"], ""


# ------------------------------------------------------------------ reconnaissance des demandes
_CONV_TRIGGER = re.compile(r"\b(?:convert\w*|combien|vaut|valent|equivaut|equivalent|taux|cours|change|c est combien)\b")
_CONV_RE = re.compile(rf"(?:(?P<num>{_NUM})\s*)?\b(?P<from>{_ALT})\b\s*(?:en|vers|dans|au|aux|a|contre|=|->)\s+(?:des\s+|les\s+)?(?P<to>{_ALT})\b")
_CONV_HOWMANY = re.compile(rf"combien (?:de |d )?(?P<to>{_ALT})\s+(?:dans|font|fait|y a t il dans|ca fait|vaut|valent|pour)\s+(?:un |une |l )?(?:(?P<num>{_NUM})\s*)?(?P<from>{_ALT})\b")


def _try_convert(t):
    m = _CONV_HOWMANY.search(t) or _CONV_RE.search(t)
    if not m: return None
    num = m.group("num")
    if num is None and not _CONV_TRIGGER.search(t): return None
    if num is not None and not _CONV_TRIGGER.search(t) and len(t.split()) > 7: return None
    pair = _pick_pair(_resolve(m.group("from")), _resolve(m.group("to")))
    if not pair: return None
    value = 1.0 if num is None else _num_from_text(num)
    if value is None: return None
    (fk, ti), (tk, tj) = pair
    from_key, to_key = (fk, ti), (tk, tj)
    result, note = convert(value, from_key, to_key)
    left, right = f"{fmt_num(value)} {_name(fk, ti, value)}", f"{fmt_num(result, 2 if tk == 'c' else 4)} {_name(tk, tj, result)}"      # monnaie : 2 décimales
    right_spoken = f"{fmt_num(result, 2)} {_name(tk, tj, result)}"             # à voix haute : 2 décimales suffisent
    return {"text": f"{left} = {right}{note}.", "spoken": f"{left} font {right_spoken}." if abs(value) >= 2 else f"{left} fait {right_spoken}."}


_PERCENT_OF = re.compile(rf"(?P<p>{_NUM})\s*(?:%|pour ?cent)\s*(?:de|d)\s*(?P<v>{_NUM})")
_DISCOUNT = [re.compile(rf"(?P<p>{_NUM})\s*(?:%|pour ?cent)\s*(?:de\s+)?(?:reduction|remise|rabais|solde|soldes)\s*(?:sur|pour)\s*(?P<v>{_NUM})"),
             re.compile(rf"(?:reduction|remise|rabais|soldes?)\s*(?:de|d)\s*(?P<p>{_NUM})\s*(?:%|pour ?cent)\s*(?:sur|pour)\s*(?P<v>{_NUM})"),
             re.compile(rf"(?P<v>{_NUM})\s*(?:euros?|dollars?)?\s*(?:avec|apres|moins)\s*(?:une?\s+)?(?:reduction|remise|rabais)?\s*(?:de|d)?\s*(?P<p>{_NUM})\s*(?:%|pour ?cent)")]
_INCREASE = re.compile(rf"(?P<v>{_NUM})\s*(?:euros?|dollars?)?\s*(?:augmente|majore|plus)\s*(?:de|d)?\s*(?P<p>{_NUM})\s*(?:%|pour ?cent)")
_TVA = re.compile(rf"(?P<v>{_NUM})\s*(?:euros?)?\s*(?P<kind>ht|ttc)\b")
_TVA_RATE = re.compile(rf"(?P<r>{_NUM})\s*(?:%|pour ?cent)\s*(?:de\s+)?tva")


def _try_percent(t):
    if "tva" in t or re.search(r"\b(?:ht|ttc)\b", t):
        m = _TVA.search(t)
        if m:
            value, kind = _num_from_text(m.group("v")), m.group("kind")
            rm = _TVA_RATE.search(t)
            rate = _num_from_text(rm.group("r")) if rm else 20.0
            if value is None or rate is None: return None
            if kind == "ht":
                ttc = value * (1 + rate / 100)
                return {"text": f"{fmt_num(value)} € HT = {fmt_num(ttc, 2)} € TTC (TVA {fmt_num(rate)} %).", "spoken": f"{fmt_num(value)} euros hors taxes font {fmt_num(ttc, 2)} euros toutes taxes comprises."}
            ht = value / (1 + rate / 100)
            return {"text": f"{fmt_num(value)} € TTC = {fmt_num(ht, 2)} € HT (TVA {fmt_num(rate)} %).", "spoken": f"{fmt_num(value)} euros toutes taxes comprises font {fmt_num(ht, 2)} euros hors taxes."}
    for rx in _DISCOUNT:
        m = rx.search(t)
        if m:
            p, v = _num_from_text(m.group("p")), _num_from_text(m.group("v"))
            if p is None or v is None: continue
            new, saved = v * (1 - p / 100), v * p / 100
            return {"text": f"Avec {fmt_num(p)} % de réduction sur {fmt_num(v)}, il reste {fmt_num(new, 2)} (économie : {fmt_num(saved, 2)}).",
                    "spoken": f"Avec {fmt_num(p)} pour cent de réduction sur {fmt_num(v)}, il reste {fmt_num(new, 2)}."}
    m = _INCREASE.search(t)
    if m:
        v, p = _num_from_text(m.group("v")), _num_from_text(m.group("p"))
        if v is not None and p is not None:
            new = v * (1 + p / 100)
            return {"text": f"{fmt_num(v)} augmenté de {fmt_num(p)} % = {fmt_num(new, 2)}.", "spoken": f"{fmt_num(v)} augmenté de {fmt_num(p)} pour cent fait {fmt_num(new, 2)}."}
    m = _PERCENT_OF.search(t)
    if m:
        p, v = _num_from_text(m.group("p")), _num_from_text(m.group("v"))
        if p is not None and v is not None:
            r = v * p / 100
            return {"text": f"{fmt_num(p)} % de {fmt_num(v)} = {fmt_num(r)}.", "spoken": f"{fmt_num(p)} pour cent de {fmt_num(v)} font {fmt_num(r)}."}
    return None


_CALC_TRIGGER = re.compile(r"\b(?:combien (?:font|fait|vaut|valent|ca fait|fais)|calcule\w*|quel est le (?:resultat|calcul)|resultat de|racine carree|le double|le triple|la moitie|le quart|le tiers)\b")


def to_expression(t):
    """Texte français (déjà normalisé) → expression arithmétique, ou None si une partie n'est pas du calcul."""
    s = t
    for pat in (r"combien (?:font|fait|vaut|valent|ca fait|fais)", r"calcule\w*", r"quel est le (?:resultat|calcul) (?:de|du)?", r"resultat de", r"s il (?:te|vous) plait", r"dis moi", r"donne moi", r"peux tu", r"pouvez vous"):
        s = re.sub(rf"\b{pat}\b", " ", s)
    s = re.sub(rf"\b{NUMW}\b", lambda m: str(words_to_int(m.group(0))) if words_to_int(m.group(0)) is not None else m.group(0), s)   # « dix-sept » → 17
    s = re.sub(r"(?<=\d)[   ](?=\d{3}\b)", "", s)                                                                           # « 1 234 » → 1234
    s = re.sub(r"(\d)\s*virgule\s*(\d)", r"\1.\2", s)
    s = re.sub(r"(\d),(\d)", r"\1.\2", s)
    s = re.sub(r"\bracine carree (?:de |du |d )?(\d+(?:\.\d+)?)", r"sqrt(\1)", s)
    s = re.sub(r"\b(?:le )?double (?:de |du |d )?(\d+(?:\.\d+)?)", r"(\1*2)", s)
    s = re.sub(r"\b(?:le )?triple (?:de |du |d )?(\d+(?:\.\d+)?)", r"(\1*3)", s)
    s = re.sub(r"\bla moitie (?:de |du |d )?(\d+(?:\.\d+)?)", r"(\1/2)", s)
    s = re.sub(r"\ble tiers (?:de |du |d )?(\d+(?:\.\d+)?)", r"(\1/3)", s)
    s = re.sub(r"\ble quart (?:de |du |d )?(\d+(?:\.\d+)?)", r"(\1/4)", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(?:au carre)\b", r"(\1**2)", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(?:au cube)\b", r"(\1**3)", s)
    s = re.sub(r"\b(?:puissance|exposant)\b", "**", s)
    s = re.sub(r"\b(?:multiplie(?:e)? par|fois)\b", "*", s)
    s = re.sub(r"(?<=[\d)])\s*[x×]\s*(?=[\d(])", "*", s)
    s = re.sub(r"\bdivise(?:e)? par\b|÷", "/", s)
    s = re.sub(r"\bplus\b", "+", s)
    s = re.sub(r"\bmoins\b", "-", s)
    s = re.sub(r"(\d+(?:\.\d+)?)\s*(?:%|pour ?cent)", r"(\1/100)", s)
    s = re.sub(r"\b(?:de|d)\b", "*", s) if re.search(r"/100\)\s*(?:de|d)\b", s) else s
    s = s.strip(" .,;?!")
    if not re.fullmatch(r"[\d+\-*/().%\s]*(?:sqrt\([\d+\-*/().\s]*\)[\d+\-*/().%\s]*)*", s) or not re.search(r"\d", s): return None
    if not re.search(r"[+\-*/%]|sqrt", s): return None
    return s


def _try_math(t):
    if not _CALC_TRIGGER.search(t): return None
    expr = to_expression(t)
    if expr is None: return None
    result = safe_eval(expr)
    shown = re.sub(r"\s+", " ", expr).replace("**", "^").replace("*", " × ").replace("/", " ÷ ").replace("sqrt", "√")
    shown = re.sub(r"\s+", " ", shown).strip()
    if shown.startswith("(") and shown.endswith(")") and shown.count("(") == 1: shown = shown[1:-1]          # « (21 × 2) » → « 21 × 2 »
    shown = re.sub(r"(\d)\.(\d)", r"\1,\2", shown)                                                           # « 3.5 » → « 3,5 » (virgule française)
    return {"text": f"{shown} = {fmt_num(result)}", "spoken": f"Le résultat est {fmt_num(result)}."}


def parse_calc_request(text):
    """Réponse {"text", "spoken"} si le message est un calcul / une conversion ; None sinon. Lève CalcError (message en français) si c'est
    bien un calcul mais qu'il est impossible (division par zéro, service de change injoignable...)."""
    t = _norm(text)
    if not t or len(t) > 200: return None
    return _try_convert(t) or _try_percent(t) or _try_math(t)
