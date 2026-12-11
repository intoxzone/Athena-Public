"""Lecture de documents contenant du texte (pas de reconnaissance d'images) : extraction, découpage et recherche des passages utiles.

Formats : PDF (pypdf), Word .docx (python-docx), Excel .xlsx (openpyxl), PowerPoint .pptx (python-pptx), OpenDocument .odt (bibliothèque standard + lxml),
et les fichiers texte (.txt, .md, .csv, .tsv, .log, .json, .yaml). Tous donnent la même chose : une liste d'« unités » de texte (pages d'un PDF, parties d'un
texte ou d'un Word, feuilles d'un classeur, diapositives), que le reste du code découpe et cherche de la même façon.

Rien ici n'appelle le modèle ni le réseau : le moteur (engine.py) s'en sert pour résumer par morceaux (la fenêtre du modèle est petite : 4096 tokens)
ou pour ne donner au modèle que les passages qui répondent à une question. Le contenu d'un document reste sur le PC : il n'est jamais écrit dans les logs.
Sécurité : on ne fait qu'extraire du texte (aucune macro, aucun lien, aucun fichier intégré n'est ouvert ni exécuté) ; les formats Office sont des zips :
leur taille une fois décompressée est vérifiée avant toute lecture (anti « zip bomb »), et le XML OpenDocument est lu sans entités ni accès réseau.
"""
import math
import os
import re
import unicodedata
import zipfile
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
    """Coupe un texte en morceaux d'au plus `size` caractères, de préférence à la fin d'une ligne ou d'une phrase (les retours à la ligne sont gardés :
    une ligne de tableau ou de CSV reste une ligne)."""
    text = text.strip()
    if len(text) <= size: return [text] if text else []
    out, cur = [], ""
    for line in text.split("\n"):
        line = line.strip()
        if not line: continue
        pieces = [line] if len(line) <= size else re.split(r"(?<=[.!?…])\s+", line)
        for piece in pieces:
            while len(piece) > size:                         # ligne ou phrase interminable : coupée à un espace
                cut = piece.rfind(" ", 0, size)
                cut = cut if cut > size // 2 else size
                if cur: out.append(cur); cur = ""
                out.append(piece[:cut].strip()); piece = piece[cut:].strip()
            if cur and len(cur) + 1 + len(piece) > size: out.append(cur); cur = ""
            cur = (cur + "\n" + piece) if cur else piece
    if cur: out.append(cur)
    return [p for p in out if p]


def split_pages(pages, max_chars, first_page=1, label="p."):
    """Découpe des unités (pages, parties, feuilles, diapositives) en morceaux d'au plus `max_chars` caractères pour un résumé : [{"start", "end", "text"}]
    (numéros réels ; chaque unité y est repérée par « [p. N] », ou « [partie N] » selon `label`). Une unité très longue est coupée à la fin d'une ligne."""
    chunks, blocks, length, start, end = [], [], 0, first_page, first_page

    def flush():
        nonlocal blocks, length
        if blocks: chunks.append({"start": start, "end": end, "text": "\n\n".join(blocks)})
        blocks, length = [], 0

    for offset, text in enumerate(pages):
        n = first_page + offset
        for part in _cut(text, max(200, max_chars - 40)):
            block = f"[{label} {n}] {part}"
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
quels quelles quand comment combien pourquoi fait font faire dit dire document pdf fichier texte page pages partie parties feuille feuilles diapositive diapositives diapo slide slides section sections classeur presentation dis moi toi peux peut donne donnes explique expliquer cherche trouve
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
_CLOSE_RE = re.compile(r"\b(?:ferme\w*|oublie\w*|detache\w*|retire\w*|enleve\w*|supprime\w*|efface\w*|arrete\w*)\b.*\b(?:pdf|document|fichier|texte|classeur|presentation|word|excel|powerpoint|tableur)\b")


def is_summary(text):
    return bool(_SUMMARY_RE.search(normalize(text)))


def is_close_request(text):
    t = normalize(text)
    return bool(_CLOSE_RE.search(t)) and not _SUMMARY_RE.search(t) and len(t.split()) <= 8


_UNIT = r"(?:pages?|parties?|feuilles?|diapositives?|diapos?|slides?|sections?)"


def parse_pages(text, n_pages, unit="page", unit_plural="pages"):
    """Unités demandées dans le message : (début, fin) ou None. « page 5 », « partie 2 », « feuille 3 », « diapositives 3 à 6 », « la dernière page »,
    « les 3 premières parties ». Lève DocError si elle n'existe pas dans le document (message avec le nom de l'unité : « le document n'a que 4 parties »)."""
    t = normalize(text)
    rng = None
    if m := re.search(rf"\b{_UNIT}\s+(\d{{1,4}})\s*(?:a|au|et|jusqu a(?: la {_UNIT})?)\s*(?:la {_UNIT}\s+)?(\d{{1,4}})\b", t): rng = (int(m.group(1)), int(m.group(2)))
    elif m := re.search(rf"\b{_UNIT}\s+(\d{{1,4}})\s+(\d{{1,4}})\b", t): rng = (int(m.group(1)), int(m.group(2)))      # « pages 3-6 » (le tiret est devenu un espace)
    elif m := re.search(rf"\bles\s+(\d{{1,3}})\s+premieres?\s+{_UNIT}\b", t): rng = (1, int(m.group(1)))
    elif m := re.search(rf"\bles\s+(\d{{1,3}})\s+dernieres?\s+{_UNIT}\b", t): rng = (max(1, n_pages - int(m.group(1)) + 1), n_pages)
    elif re.search(rf"\bpremiere\s+{_UNIT}\b", t): rng = (1, 1)
    elif re.search(rf"\bderniere\s+{_UNIT}\b", t): rng = (n_pages, n_pages)
    elif m := re.search(rf"\b{_UNIT}\s+(\d{{1,4}})\b", t): rng = (int(m.group(1)), int(m.group(1)))
    if rng is None: return None
    a, b = rng
    if a > b: a, b = b, a
    if a < 1 or b > n_pages:
        raise DocError(f"le document n'a que {n_pages} {unit if n_pages == 1 else unit_plural}")
    return a, b


# ======================================================================================
#  Formats : un lecteur par type de fichier, tous rendent une liste de textes (une « unité » chacun)
# ======================================================================================
TEXT_EXT = (".txt", ".md", ".markdown", ".csv", ".tsv", ".log", ".json", ".yaml", ".yml")
OFFICE_EXT = (".docx", ".xlsx", ".pptx", ".odt")
PICKER_EXT = ["pdf", "docx", "xlsx", "pptx", "odt", "txt", "md", "csv", "tsv", "log", "json", "yaml", "yml"]      # extensions proposées par le sélecteur de fichiers
LEGACY_EXT = {".doc": ".docx", ".rtf": ".docx", ".xls": ".xlsx", ".ppt": ".pptx", ".ods": ".xlsx", ".odp": ".pptx"}
# nom de l'unité : (singulier, pluriel, étiquette de citation)
UNITS = {"pdf": ("page", "pages", "p."), "text": ("partie", "parties", "partie"), "docx": ("partie", "parties", "partie"), "odt": ("partie", "parties", "partie"),
         "xlsx": ("feuille", "feuilles", "feuille"), "pptx": ("diapositive", "diapositives", "diapositive")}
MAX_UNZIPPED_MB = 150                                        # taille maximale d'un document Office une fois décompressé (anti « zip bomb »)
MAX_ZIP_ENTRIES = 20000
SHEET_MAX_CHARS = 60000                                      # texte lu au plus par feuille de classeur
SHEET_MAX_ROWS = 20000


def is_supported_path(path):
    """Vrai si l'extension du fichier est un format lisible (PDF, Word, Excel, PowerPoint, OpenDocument texte, texte)."""
    return os.path.splitext(str(path or ""))[1].lower() in (".pdf",) + TEXT_EXT + OFFICE_EXT


def document_path_from_text(text):
    """Chemin d'un document collé dans la zone de saisie (ex. « Copier en tant que chemin » de l'Explorateur : C:\\dossier\\rapport.docx entre guillemets),
    ou None si le message n'est pas un chemin vers un fichier existant et lisible. Un message qui est un chemin n'est jamais envoyé au modèle."""
    v = str(text or "").strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'": v = v[1:-1].strip()
    if not v or len(v) > 400 or "\n" in v or not os.path.isabs(v): return None
    return v if is_supported_path(v) and os.path.isfile(v) else None


def _check_zip(path):
    """Vérifie un document Office (fichier zip) AVANT de l'ouvrir : vrai zip, pas trop d'entrées, pas énorme une fois décompressé."""
    if not zipfile.is_zipfile(path):
        raise DocError("fichier illisible, ou protégé par un mot de passe (ou ancien format) : enregistre-le sans mot de passe en .docx, .xlsx ou .pptx")
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) > MAX_ZIP_ENTRIES: raise DocError("document anormalement complexe, refusé par sécurité")
            if sum(i.file_size for i in infos) > MAX_UNZIPPED_MB * 1024 * 1024:
                raise DocError("document trop volumineux une fois décompressé, refusé par sécurité")
    except zipfile.BadZipFile:
        raise DocError("document illisible ou abîmé")


def _split_text_parts(text, part_chars):
    """Texte d'un seul tenant (Word, texte) → parties d'environ `part_chars` caractères, coupées entre deux lignes ou phrases."""
    return _cut(text, max(500, part_chars))


def _read_text_file(path, max_chars):
    import codecs
    cap = max_chars * 4
    with open(path, "rb") as f: raw = f.read(cap + 1)
    truncated = len(raw) > cap
    raw = raw[:cap]
    if b"\x00" in raw[:8192]: raise DocError("ce n'est pas un fichier texte (contenu binaire)")
    try:
        text = codecs.getincrementaldecoder("utf-8-sig")().decode(raw, final=False)          # tolère une lettre coupée en fin de lecture
    except UnicodeDecodeError:                                # pas de l'UTF-8 : sur Windows, presque toujours du cp1252 (accents français) ; sinon on laisse deviner
        try:
            text = raw.decode("cp1252")
        except UnicodeDecodeError:
            text = None
            try:
                from charset_normalizer import from_bytes
                best = from_bytes(raw).best()
                if best is not None: text = str(best)
            except Exception:
                text = None
            if text is None: text = raw.decode("latin-1", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", " "), truncated


def _read_docx(path):
    _check_zip(path)
    try:
        import docx
        from docx.table import Table
        from docx.text.paragraph import Paragraph
    except ImportError:
        raise DocError("la bibliothèque python-docx n'est pas installée (commande : pip install python-docx)")
    try:
        d = docx.Document(path)
        out = []
        for child in d.element.body.iterchildren():
            tag = child.tag.rsplit("}", 1)[-1]
            if tag == "p":
                txt = Paragraph(child, d).text.strip()
                if txt: out.append(txt)
            elif tag == "tbl":
                for row in Table(child, d).rows:
                    cells, seen = [], set()
                    for c in row.cells:                      # une cellule fusionnée apparaît plusieurs fois : une seule fois
                        if id(c._tc) in seen: continue
                        seen.add(id(c._tc))
                        v = " ".join(c.text.split())
                        if v: cells.append(v)
                    if cells: out.append(" | ".join(cells))
    except DocError:
        raise
    except Exception:
        raise DocError("document Word illisible ou abîmé")
    return "\n".join(out)


def _odf_local(tag):
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _read_odt(path):
    _check_zip(path)
    try:
        from lxml import etree
    except ImportError:
        raise DocError("la bibliothèque lxml n'est pas installée (commande : pip install lxml)")
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("content.xml")
            if info.file_size > 100 * 1024 * 1024: raise DocError("document trop volumineux, refusé par sécurité")
            raw = z.read("content.xml")
        parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False, dtd_validation=False)
        root = etree.fromstring(raw, parser)
    except DocError:
        raise
    except Exception:
        raise DocError("document OpenDocument illisible ou abîmé")

    def para_text(el):
        parts = [el.text or ""]
        for ch in el:
            name = _odf_local(ch.tag)
            if name == "s": parts.append(" " * min(int(ch.get("{urn:oasis:names:tc:opendocument:xmlns:text:1.0}c", "1") or 1), 20))
            elif name == "tab": parts.append("\t")
            elif name == "line-break": parts.append("\n")
            elif name in ("note", "annotation"): pass         # notes de bas de page et commentaires : ignorés
            else: parts.append(para_text(ch))
            parts.append(ch.tail or "")
        return "".join(parts)

    out = []

    def walk(el):
        name = _odf_local(el.tag)
        if name in ("h", "p"):
            txt = " ".join(para_text(el).split())
            if txt: out.append(txt)
        elif name == "table-row":
            cells = []
            for cell in el:
                if _odf_local(cell.tag) not in ("table-cell", "covered-table-cell"): continue
                v = " ".join(" ".join(para_text(p).split()) for p in cell.iter() if _odf_local(p.tag) in ("h", "p")).strip()
                if v: cells.append(v)
            if cells: out.append(" | ".join(cells))
        else:
            for ch in el: walk(ch)

    walk(root)
    return "\n".join(out)


def _cell_text(v):
    if v is None: return ""
    if hasattr(v, "isoformat"):
        try: return v.date().isoformat() if getattr(v, "hour", None) == 0 and getattr(v, "minute", None) == 0 else v.isoformat(sep=" ")
        except Exception: return str(v)
    if isinstance(v, float) and v == int(v) and abs(v) < 1e15: return str(int(v))
    return " ".join(str(v).split())


def _read_xlsx(path, max_units):
    """Une feuille visible = une unité. Valeurs affichées (le dernier résultat calculé), pas les formules."""
    _check_zip(path)
    try:
        import openpyxl
    except ImportError:
        raise DocError("la bibliothèque openpyxl n'est pas installée (commande : pip install openpyxl)")
    units, truncated = [], False
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception:
        raise DocError("classeur Excel illisible ou abîmé")
    try:
        sheets = [ws for ws in wb.worksheets if getattr(ws, "sheet_state", "visible") == "visible"]
        for ws in sheets[:max_units]:
            lines, chars, rows = [f"Feuille « {ws.title} »"], 0, 0
            try:
                for row in ws.iter_rows(values_only=True):
                    rows += 1
                    if rows > SHEET_MAX_ROWS: truncated = True; break
                    vals = [_cell_text(v) for v in row]
                    while vals and not vals[-1]: vals.pop()
                    if not any(vals): continue
                    line = " | ".join(vals)
                    lines.append(line); chars += len(line) + 1
                    if chars > SHEET_MAX_CHARS: truncated = True; break
            except Exception:
                pass
            units.append("\n".join(lines) if len(lines) > 1 else "")      # feuille vide = unité vide (le titre seul ne compte pas)
        if len(sheets) > max_units: truncated = True
    finally:
        try: wb.close()
        except Exception: pass
    return units, truncated, len(sheets)


def _read_pptx(path, max_units):
    """Une diapositive = une unité : titre, zones de texte, tableaux (les notes de l'orateur ne sont pas lues)."""
    _check_zip(path)
    try:
        from pptx import Presentation
    except ImportError:
        raise DocError("la bibliothèque python-pptx n'est pas installée (commande : pip install python-pptx)")
    try:
        prs = Presentation(path)
        slides = list(prs.slides)
    except Exception:
        raise DocError("présentation PowerPoint illisible ou abîmée")

    def shape_lines(shape, depth=0):
        out = []
        try:
            if getattr(shape, "has_text_frame", False) and shape.has_text_frame:
                for para in shape.text_frame.paragraphs:
                    v = " ".join("".join(r.text for r in para.runs).split())
                    if v: out.append(v)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    cells = [" ".join(c.text.split()) for c in row.cells]
                    cells = [c for c in cells if c]
                    if cells: out.append(" | ".join(cells))
            if depth < 5 and getattr(shape, "shapes", None) is not None and shape.shape_type == 6:      # groupe de formes
                for sub in shape.shapes: out += shape_lines(sub, depth + 1)
        except Exception:
            pass
        return out

    units = []
    for slide in slides[:max_units]:
        lines = []
        for shape in slide.shapes: lines += shape_lines(shape)
        units.append("\n".join(lines))
    return units, len(slides) > max_units, len(slides)


def load_document(path, max_mb=20, max_pages=200, max_chars=1_500_000, part_chars=3000):
    """Lit un document : PDF, Word, Excel, PowerPoint, OpenDocument texte ou fichier texte. Retourne le même dictionnaire que `load_pdf` plus :
    "kind", "unit", "unit_plural", "cite" (étiquette de citation : « p. », « partie »…). Lève DocError (message en français pour l'utilisateur).
    Le fichier n'est jamais modifié ; aucune macro ni aucun lien n'est exécuté."""
    path = str(path or "")
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        doc = load_pdf(path, max_mb, max_pages, max_chars)
        kind = "pdf"
    else:
        if ext in LEGACY_EXT:
            raise DocError(f"ancien format ({ext}) non pris en charge : enregistre-le en {LEGACY_EXT[ext]} puis rejoins-le")
        if ext not in TEXT_EXT + OFFICE_EXT:
            raise DocError("format non pris en charge (PDF, Word .docx, Excel .xlsx, PowerPoint .pptx, OpenDocument .odt, ou fichier texte)")
        if not os.path.isfile(path): raise DocError("fichier introuvable")
        size = os.path.getsize(path)
        if size > max_mb * 1024 * 1024: raise DocError(f"fichier trop gros ({size / 1048576:.0f} Mo, maximum {max_mb} Mo)")
        truncated, total = False, None
        if ext in TEXT_EXT:
            kind = "text"
            text, truncated = _read_text_file(path, max_chars)
            units = _split_text_parts(text, part_chars)
        elif ext == ".docx":
            kind = "docx"; units = _split_text_parts(_read_docx(path), part_chars)
        elif ext == ".odt":
            kind = "odt"; units = _split_text_parts(_read_odt(path), part_chars)
        elif ext == ".xlsx":
            kind = "xlsx"; units, truncated, total = _read_xlsx(path, max_pages)
        else:
            kind = "pptx"; units, truncated, total = _read_pptx(path, max_pages)
        if total is None: total = len(units)
        if len(units) > max_pages: units, truncated = units[:max_pages], True
        units = [u.strip() for u in units]
        chars = sum(len(u) for u in units)
        if chars < (20 if kind == "text" else 10):
            raise DocError("aucun texte trouvé dans ce fichier")
        doc = {"name": os.path.basename(path), "pages": units, "n_pages": max(total, len(units)), "read_pages": len(units), "chars": chars,
               "empty_pages": sum(1 for u in units if not u), "truncated": truncated or len(units) < total}
    one, many, cite = UNITS[kind]
    doc.update({"kind": kind, "unit": one, "unit_plural": many, "cite": cite})
    return doc
