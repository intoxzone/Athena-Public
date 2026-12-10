"""Lecture de PDF contenant du texte (pas de reconnaissance d'images) : extraction, découpage et recherche des passages utiles.

Rien ici n'appelle le modèle ni le réseau : le moteur (engine.py) s'en sert pour résumer par morceaux (la fenêtre du modèle est petite : 4096 tokens)
ou pour ne donner au modèle que les passages qui répondent à une question. Bibliothèque utilisée : pypdf (pip install pypdf).
Le contenu d'un PDF reste sur le PC : il n'est jamais écrit dans les logs.
"""
import math
import os
import re
import unicodedata
from collections import Counter


class DocError(Exception):
    """Problème avec le document : le message est écrit pour l'utilisateur (en français, sans point final)."""


def normalize(text):
    """Minuscules sans accents, ponctuation remplacée par des espaces (pour comparer des mots)."""
    t = "".join(c for c in unicodedata.normalize("NFD", str(text).lower()) if unicodedata.category(c) != "Mn")
    return " ".join(re.sub(r"[^\w\s]", " ", t).split())


def clean_text(raw):
    """Texte d'une page, remis en paragraphes : coupures de mots recollées, retours à la ligne simples remplacés par des espaces."""
    t = str(raw).replace("\x00", " ").replace("­", "")
    t = re.sub(r"(\w)-\n(\w)", r"\1\2", t)
    t = re.sub(r"[ \t\f\v\r]+", " ", t)
    t = re.sub(r"\n\s*\n+", "\n\n", t)
    t = re.sub(r"(?<!\n)\n(?!\n)", " ", t)
    return re.sub(r" {2,}", " ", t).strip()


def load_pdf(path, max_mb=20, max_pages=200, max_chars=1_500_000):
    """Lit un PDF : {"name", "pages" (texte de chaque page), "n_pages", "read_pages", "chars", "empty_pages", "truncated"}. Lève DocError.
    Le fichier n'est jamais modifié ; aucun script du PDF n'est exécuté (pypdf ne fait qu'extraire le texte)."""
    path = str(path or "")
    if not path.lower().endswith(".pdf"): raise DocError("ce n'est pas un fichier PDF")
    if not os.path.isfile(path): raise DocError("fichier introuvable")
    size = os.path.getsize(path)
    if size > max_mb * 1024 * 1024: raise DocError(f"fichier trop gros ({size / 1048576:.0f} Mo, maximum {max_mb} Mo)")
    try:
        from pypdf import PdfReader
    except ImportError:
        raise DocError("la bibliothèque pypdf n'est pas installée (commande : pip install pypdf)")
    try:
        reader = PdfReader(path, strict=False)
        if reader.is_encrypted:
            try: unlocked = reader.decrypt("")
            except Exception: unlocked = 0
            if not unlocked: raise DocError("PDF protégé par un mot de passe")
        total = len(reader.pages)
    except DocError:
        raise
    except Exception:
        raise DocError("PDF illisible ou abîmé")
    if total <= 0: raise DocError("PDF sans page")
    pages, chars, empty = [], 0, 0
    for i in range(min(total, max_pages)):
        try: text = clean_text(reader.pages[i].extract_text() or "")
        except Exception: text = ""
        if not text: empty += 1
        pages.append(text)
        chars += len(text)
        if chars > max_chars: break                          # document gigantesque : on s'arrête là
    if chars < 80:
        raise DocError("aucun texte trouvé : c'est probablement un PDF scanné (des images), que je ne sais pas lire")
    return {"name": os.path.basename(path), "pages": pages, "n_pages": total, "read_pages": len(pages), "chars": chars,
            "empty_pages": empty, "truncated": len(pages) < total}


def _cut(text, size):
    """Coupe un texte en morceaux d'au plus `size` caractères, de préférence à la fin d'une phrase."""
    text = text.strip()
    if len(text) <= size: return [text] if text else []
    out, cur = [], ""
    for sent in re.split(r"(?<=[.!?…])\s+|\n+", text):
        while len(sent) > size:                              # phrase interminable : coupée à un espace
            cut = sent.rfind(" ", 0, size)
            cut = cut if cut > size // 2 else size
            if cur: out.append(cur); cur = ""
            out.append(sent[:cut].strip()); sent = sent[cut:].strip()
        if cur and len(cur) + 1 + len(sent) > size: out.append(cur); cur = ""
        cur = (cur + " " + sent).strip()
    if cur: out.append(cur)
    return [p for p in out if p]


def split_pages(pages, max_chars, first_page=1):
    """Découpe des pages en morceaux d'au plus `max_chars` caractères pour un résumé : [{"start", "end", "text"}] (numéros de page réels ;
    chaque page y est repérée par « [p. N] »). Une page très longue est coupée à la fin d'une phrase."""
    chunks, blocks, length, start, end = [], [], 0, first_page, first_page

    def flush():
        nonlocal blocks, length
        if blocks: chunks.append({"start": start, "end": end, "text": "\n\n".join(blocks)})
        blocks, length = [], 0

    for offset, text in enumerate(pages):
        n = first_page + offset
        for part in _cut(text, max(200, max_chars - 40)):
            block = f"[p. {n}] {part}"
            if blocks and length + len(block) + 2 > max_chars: flush()
            if not blocks: start = n
            blocks.append(block); length += len(block) + 2; end = n
    flush()
    return chunks


def make_passages(pages, size=1400, first_page=1):
    """Petits passages [{"page", "text"}] pour chercher la réponse à une question."""
    return [{"page": first_page + i, "text": part} for i, text in enumerate(pages) for part in _cut(text, size)]


_STOP = set("""le la les un une des du de d l et ou mais donc or ni car que qui quoi dont est sont etre etait ete a ont avoir avait dans sur sous avec sans pour par au aux ce cet cette
ces se sa son ses leur leurs mon ma mes ton ta tes notre votre nos vos il elle ils elles on je tu nous vous y en ne pas plus moins tres tout tous toute toutes comme si quel quelle
quels quelles quand comment combien pourquoi fait font faire dit dire document pdf fichier texte page pages dis moi toi peux peut donne donnes explique expliquer cherche trouve
trouver lis lire parle parler indique indiquer precise est ce qu il y a t s m c n j va vont etc cela ca ceci celui celle ceux selon d apres entre vers chez""".split())


def _stem(word):
    return word[:7]                                          # troncature grossière : « montant », « montants » se rejoignent


def query_terms(text):
    """Mots utiles d'une question (sans mots vides), tronqués, sans doublon."""
    out = []
    for w in normalize(text).split():
        if len(w) >= 3 and w not in _STOP and _stem(w) not in out: out.append(_stem(w))
    return out


def rank(text, passages, k=4):
    """Les `k` passages qui répondent le mieux à la question (méthode BM25, sans modèle), rendus dans l'ordre des pages.
    Retourne (passages, mots cherchés). Liste vide si aucun mot de la question n'apparaît dans le document."""
    terms = query_terms(text)
    if not terms or not passages: return [], terms
    docs = [Counter(_stem(w) for w in normalize(p["text"]).split()) for p in passages]
    n, avg = len(docs), max(1.0, sum(sum(d.values()) for d in docs) / len(docs))
    df = {t: sum(1 for d in docs if t in d) for t in terms}
    scored = []
    for p, d in zip(passages, docs):
        length, score = sum(d.values()), 0.0
        for t in terms:
            tf = d.get(t, 0)
            if not tf: continue
            idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
            score += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * length / avg))
        if score > 0: scored.append((score, p))
    scored.sort(key=lambda x: -x[0])
    return sorted((p for _, p in scored[:k]), key=lambda p: p["page"]), terms


_SUMMARY_RE = re.compile(r"\b(resum\w*|synthes\w*|de quoi (?:ca |il )?(?:parle|traite)\w*|sujet|principaux? points?|l essentiel|en bref|recapitul\w*|presente\w*|grandes? lignes?|"
                         r"idees? principales?|contenu|apercu)\b")
_CLOSE_RE = re.compile(r"\b(?:ferme\w*|oublie\w*|detache\w*|retire\w*|enleve\w*|supprime\w*|efface\w*|arrete\w*)\b.*\b(?:pdf|document|fichier)\b")


def is_summary(text):
    return bool(_SUMMARY_RE.search(normalize(text)))


def is_close_request(text):
    t = normalize(text)
    return bool(_CLOSE_RE.search(t)) and not _SUMMARY_RE.search(t) and len(t.split()) <= 8


def parse_pages(text, n_pages):
    """Pages demandées dans le message : (début, fin) ou None. « page 5 », « pages 3 à 6 », « la dernière page », « les 3 premières pages ».
    Lève DocError si la page n'existe pas dans le document."""
    t = normalize(text)
    rng = None
    if m := re.search(r"\bpages?\s+(\d{1,4})\s*(?:a|au|et|jusqu a(?: la page)?)\s*(?:la page\s+)?(\d{1,4})\b", t): rng = (int(m.group(1)), int(m.group(2)))
    elif m := re.search(r"\bpages?\s+(\d{1,4})\s+(\d{1,4})\b", t): rng = (int(m.group(1)), int(m.group(2)))      # « pages 3-6 » (le tiret est devenu un espace)
    elif m := re.search(r"\bles\s+(\d{1,3})\s+premieres?\s+pages?\b", t): rng = (1, int(m.group(1)))
    elif m := re.search(r"\bles\s+(\d{1,3})\s+dernieres?\s+pages?\b", t): rng = (max(1, n_pages - int(m.group(1)) + 1), n_pages)
    elif re.search(r"\bpremiere page\b", t): rng = (1, 1)
    elif re.search(r"\bderniere page\b", t): rng = (n_pages, n_pages)
    elif m := re.search(r"\bpages?\s+(\d{1,4})\b", t): rng = (int(m.group(1)), int(m.group(1)))
    if rng is None: return None
    a, b = rng
    if a > b: a, b = b, a
    if a < 1 or b > n_pages:
        raise DocError(f"le PDF n'a que {n_pages} page{'s' if n_pages > 1 else ''}")
    return a, b
