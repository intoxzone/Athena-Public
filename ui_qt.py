"""Interface d'Athena en PySide6 (Qt) : même dessin, mêmes réglages et mêmes comportements que l'ancienne interface Flet (ui.py), avec en plus
le glisser-déposer natif d'un document. Le moteur (engine.py) est inchangé : il parle à l'interface par les mêmes fonctions de rappel."""
import datetime
import os
import queue
import sys
import threading
import time
from urllib.parse import urlparse

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QKeySequence, QPainter, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QLineEdit, QMainWindow, QScrollArea, QSizePolicy, QStackedWidget,
                               QVBoxLayout, QWidget, QLabel)

import engine
import history
import documents
import reminders
import veille
from qtkit import *          # palette, icônes, Box, Clickable, Text…  (voir qtkit.py)

ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
CONTENT_W = 860          # largeur maximale de la colonne de conversation (elle se réduit si la fenêtre est étroite)
SIDEBAR_W = 280          # largeur de la barre latérale des discussions
DEFAULT_KEY = "__defaut__"
ACTIVE_STATUS   = ("Écoute", "Transcription", "Réflexion", "Recherche", "Chargement")
THINKING_STATUS = ("Réflexion", "Recherche", "Lecture", "Routine")
BRAVE_MIN_WIDTH = 960    # largeur (à droite de la barre latérale) à partir de laquelle l'encart Brave a la place d'être affiché
NOTE_TEXTS = {"memoire": "Réponse de mémoire, non vérifiée : elle peut contenir des erreurs.",
              "doc": "Rédigé d'après un extrait de Wikipédia (source ci-dessous).",
              "pdf": "Rédigé d'après le document joint : vérifie les chiffres et les dates sur l'original."}


def open_url(url):
    if str(url).lower().startswith(("http://", "https://")): QDesktopServices.openUrl(QUrl(url))


def vlay(widget, margins=(0, 0, 0, 0), spacing=0):
    l = QVBoxLayout(widget); l.setContentsMargins(*margins); l.setSpacing(spacing)
    return l


def hlay(widget, margins=(0, 0, 0, 0), spacing=0):
    l = QHBoxLayout(widget); l.setContentsMargins(*margins); l.setSpacing(spacing)
    return l


def pill_button(icon, label, strong=False, size=13, pad=(12, 7)):
    """Petit bouton « Ouvrir » (plein, orange) ou « Lire » (contour) des cartes."""
    b = Clickable(bg=ACCENT if strong else None, border=None if strong else BORDER, radius=10)
    hlay(b, (pad[0], pad[1], pad[0], pad[1]), 6)
    b.layout().addWidget(Icon(icon, 16 if size == 13 else 15, ON_ACCENT if strong else ACCENT))
    b.layout().addWidget(Text(label, size, ON_ACCENT if strong else TEXT_2, 600 if strong else 500))
    return b


class FileField(QLineEdit):
    """Champ de saisie : Ctrl+V d'un fichier copié dans l'Explorateur le joint comme un document (le texte se colle normalement)."""
    def __init__(self, on_paste_files):
        super().__init__()
        self._on_paste_files = on_paste_files

    def keyPressEvent(self, e):
        if e.matches(QKeySequence.Paste) and self._on_paste_files():
            e.accept(); return
        super().keyPressEvent(e)


class DropOverlay(QWidget):
    """Calque affiché pendant le glissement d'un fichier au-dessus de la fenêtre."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(18, 19, 21, 215))
        p.setPen(QPen(QColor(ACCENT), 3, Qt.DashLine))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(24, 24, -24, -24), 18, 18)
        p.setPen(QColor(TEXT)); p.setFont(make_font(22, 600))
        p.drawText(self.rect().adjusted(0, -20, 0, -20), Qt.AlignCenter, "Dépose ton document ici")
        p.setPen(QColor(TEXT_2)); p.setFont(make_font(15, 400))
        p.drawText(self.rect().adjusted(0, 50, 0, 50), Qt.AlignCenter, "PDF, Word, Excel, PowerPoint, OpenDocument, texte")


class ClickOverlay(QWidget):
    """Voile sombre plein écran (derrière le panneau des réglages ou la fenêtre Audio) ; un clic dessus le ferme."""
    clicked = Signal()
    def __init__(self, parent):
        super().__init__(parent); self.hide()
    def paintEvent(self, _):
        QPainter(self).fillRect(self.rect(), QColor(18, 19, 21, 153))
    def mousePressEvent(self, e): self.clicked.emit()


class ClearOverlay(ClickOverlay):
    """Calque invisible plein écran (derrière le menu des rappels) : un clic n'importe où ailleurs ferme le menu."""
    def paintEvent(self, _): pass


class FlowInner(QWidget):
    """Contenu d'une zone défilante : sa hauteur vient de la largeur disponible (textes qui passent à la ligne), jamais d'un minimum calculé trop grand."""
    def minimumSizeHint(self): return QSize(0, 0)


class AthenaWindow(QMainWindow):
    quit_ready = Signal()

    def __init__(self, store=None):
        super().__init__()
        self.setWindowTitle("Athena")
        self.resize(1408, 792)
        self.setMinimumSize(920, 560)
        for nom in ("athena-qt.png", "athena.ico"):                # icône ronde de la nouvelle interface, sinon l'ancienne
            ico = os.path.join(ASSETS_DIR, nom)
            if os.path.isfile(ico): self.setWindowIcon(QIcon(ico)); break
        self.setAcceptDrops(True)
        self.setStyleSheet(f"QMainWindow, QWidget#root {{ background: {BG}; }}")

        # ----- état (les mêmes variables que l'ancienne interface)
        self.assistant = None
        self.mic_on = False
        self.pending_sources, self.pending_actions, self.pending_agenda, self.pending_mails, self.pending_veille, self.pending_note = [], [], None, None, None, None
        prefs = engine.load_prefs()
        audio_pref = prefs.get("audio") if isinstance(prefs.get("audio"), dict) else {}
        self.audio_in, self.audio_out = str(audio_pref.get("input") or ""), str(audio_pref.get("output") or "")
        self.audio_confirmed = bool(audio_pref.get("confirmed"))
        self.audio_done = None
        self.current_turn = None
        self.pending = None
        self.pending_label = None
        self.ui_queue = queue.Queue()
        self.store = store or history.HistoryStore()
        if not engine.HISTORY_KEEP_PRIVATE:
            n = self.store.scrub_private()
            if n: print(f"[Historique] garder_prive désactivé : {n} échange(s) privé(s) effacé(s) de l'historique.")
        self.conv_id = None
        self.closing = False
        self._closed_ok = False
        self.routine_active = False
        self.last_question = None
        self.turn_private = False
        ui_prefs = prefs.get("ui", {}) if isinstance(prefs.get("ui"), dict) else {}
        self.sidebar_open = bool(ui_prefs.get("sidebar", True))
        self.show_tokens = bool(ui_prefs.get("tokens", True))
        self.show_brave = bool(ui_prefs.get("brave", True))
        self.brave_state = {"info": None, "avail": 99999}
        self.doc_state = {"name": None}

        self._build()
        self.quit_ready.connect(self._finish_close)
        self.callbacks = {
            "on_status": lambda t: self.ui_queue.put(("status", t)), "on_user_text": lambda t: self.ui_queue.put(("user_text", t)),
            "on_ai_text": lambda t: self.ui_queue.put(("ai_text", t)), "on_sources": lambda s: self.ui_queue.put(("sources", s)),
            "on_stop": lambda: self.ui_queue.put(("stop", "")), "on_mode": lambda m: self.ui_queue.put(("mode", m)),
            "on_private": lambda: self.ui_queue.put(("private", "")), "on_note": lambda k: self.ui_queue.put(("note", k)),
            "on_reminder": lambda t: self.ui_queue.put(("reminder", t)), "on_reminders": lambda l: self.ui_queue.put(("reminders", l)), "on_usage": lambda i: self.ui_queue.put(("usage", i)),
            "on_document": lambda i: self.ui_queue.put(("document", i)), "on_routine": lambda a: self.ui_queue.put(("routine", bool(a))),
            "on_action": lambda n: self.ui_queue.put(("action", n)), "on_agenda": lambda d: self.ui_queue.put(("agenda", d)),
            "on_mails": lambda d: self.ui_queue.put(("mails", d)), "on_veille": lambda d: self.ui_queue.put(("veille", d)),
            "on_quit": lambda: self.ui_queue.put(("quit", "")), "on_tokens": lambda i: self.ui_queue.put(("tokens", i)),
            "on_log": lambda m: print(m)}
        self._poll = QTimer(self); self._poll.timeout.connect(self.process_ui_queue); self._poll.start(100)

        self.refresh_mic(); self.refresh_send(); self.refresh_hint(); self.refresh_welcome(); self.set_run_button("off")
        self.refresh_audio_summary(); self.refresh_sidebar(); self.apply_layout()

    def begin(self):
        """Démarre Athena toute seule (plus de bouton « Démarrer ») et les vérifications discrètes."""
        self.start_ia()
        threading.Thread(target=engine.prepare_thunderbird_icon, daemon=True).start()
        if veille.ACTIVE and veille.CHECK_AT_START:
            threading.Thread(target=self.veille_startup_check, daemon=True).start()

    # ================================================================== construction
    def _build(self):
        root = QWidget(); root.setObjectName("root"); self.setCentralWidget(root)
        self.root = root
        root.installEventFilter(self)            # on suit la taille réelle de la zone centrale (calques, marges de la conversation)
        outer = hlay(root)

        # ---------- barre latérale
        self.sidebar = Box(bg=PANEL); self.sidebar.setFixedWidth(SIDEBAR_W)
        sl = vlay(self.sidebar, (14, 16, 10, 14), 12)
        sl.addWidget(Text("DISCUSSIONS", 13, TEXT_2, 600))
        self.new_chat_btn = Clickable(border=BORDER, radius=12); self.new_chat_btn.setToolTip("Commencer une nouvelle discussion")
        hlay(self.new_chat_btn, (14, 10, 14, 10), 8)
        self.new_chat_btn.layout().addWidget(Icon("add", 18, ACCENT)); self.new_chat_btn.layout().addWidget(Text("Nouvelle discussion", 14, TEXT, 500))
        self.new_chat_btn.layout().addStretch(1)
        self.new_chat_btn.clicked.connect(self.new_conversation)
        sl.addWidget(self.new_chat_btn)
        self.side_scroll = self._scroll_area()
        self.side_inner = FlowInner(); self.side_lay = vlay(self.side_inner, (0, 0, 0, 0), 4); self.side_lay.addStretch(1)
        self.side_scroll.setWidget(self.side_inner)
        sl.addWidget(self.side_scroll, 1)
        sl.addWidget(Text(f"Les discussions non épinglées sont supprimées après {history.RETENTION_DAYS} jours sans activité. Épingle-les pour les garder.",
                          12, TEXT_2, wrap=True))
        self.side_line = Box(bg=LINE); self.side_line.setFixedWidth(1)
        self.sidebar.setVisible(self.sidebar_open); self.side_line.setVisible(self.sidebar_open)
        outer.addWidget(self.sidebar); outer.addWidget(self.side_line)

        right = QWidget(); rl = vlay(right)
        outer.addWidget(right, 1)

        # ---------- en-tête
        header = QWidget(); hl = hlay(header, (24, 12, 24, 12), 12)
        self.sidebar_btn = IconButton("menu", 22, TEXT_2, 40, "Afficher / masquer les discussions"); self.sidebar_btn.clicked.connect(self.toggle_sidebar)
        hl.addWidget(self.sidebar_btn)
        brand = QWidget(); bl = hlay(brand, (0, 0, 0, 0), 10)
        bl.addWidget(Dot(12, ACCENT)); bl.addWidget(Text("Athena", 18, TEXT, 600))
        self.tokens_box, self.tok_dot, self.tok_count, self.tok_detail = self._stat_box("Génération", 14,
            "Tokens générés par l'IA (masquable dans ⚙)")
        self.brave_box, self.brave_dot, self.brave_count, self.brave_detail = self._stat_box("Brave", 8, "")
        self.tokens_box.setVisible(False); self.brave_box.setVisible(False)
        bl.addSpacing(4); bl.addWidget(self.tokens_box); bl.addWidget(self.brave_box); bl.addStretch(1)
        hl.addWidget(brand, 1)
        # pastille « Rappels » (menu déroulant : liste, modification, suppression)
        self.rem_items, self.rem_editing = [], None
        self.rem_pill = Clickable(bg=SURFACE, radius=18); self.rem_pill.setFixedHeight(36)
        self.rem_pill.setToolTip("Rappels, minuteurs et réveils en cours : clique pour les voir, les modifier ou les supprimer")
        rl_ = hlay(self.rem_pill, (12, 0, 12, 0), 8)
        rl_.addWidget(Icon("alarm_outlined", 18, ACCENT)); rl_.addWidget(Text("Rappels", 14, TEXT))
        self.rem_count = Box(bg=ACCENT, radius=9); self.rem_count.setFixedHeight(18)
        self.rem_count_text = Text("0", 11, ON_ACCENT, 700, align=Qt.AlignCenter)
        hlay(self.rem_count, (6, 0, 6, 0)).addWidget(self.rem_count_text)
        self.rem_count.setVisible(False); rl_.addWidget(self.rem_count); rl_.addWidget(Icon("expand_more", 18, TEXT_2))
        self.rem_pill.setVisible(bool(engine.REMINDERS_ACTIVE)); self.rem_pill.clicked.connect(self.toggle_reminders)
        self.rem_pill.setMinimumWidth(self.rem_pill.sizeHint().width() + 14)          # ne jamais rogner « Rappels » (c'est la pastille d'état qui cède)
        hl.addWidget(self.rem_pill)
        # pastille « News IA »
        self.veille_pill = Clickable(bg=SURFACE, radius=18); self.veille_pill.setFixedHeight(36)
        self.veille_pill.setToolTip("News IA : clique pour afficher les nouveaux modèles")
        vl = hlay(self.veille_pill, (12, 0, 12, 0), 8)
        vl.addWidget(Icon("newspaper", 18, ACCENT)); vl.addWidget(Text("News IA", 14, TEXT))
        self.veille_spin = Spinner(14, 2, ACCENT); self.veille_spin.setVisible(False); vl.addWidget(self.veille_spin)
        self.veille_count = Box(bg=ACCENT, radius=9); self.veille_count.setFixedHeight(18)
        self.veille_count_text = Text("0", 11, ON_ACCENT, 700, align=Qt.AlignCenter)
        hlay(self.veille_count, (6, 0, 6, 0)).addWidget(self.veille_count_text)
        self.veille_count.setVisible(False); vl.addWidget(self.veille_count)
        self.veille_pill.setVisible(bool(veille.ACTIVE)); self.veille_pill.clicked.connect(self.veille_click)
        hl.addWidget(self.veille_pill)
        # pastille d'état
        self.status_pill = Box(bg=SURFACE, radius=18); self.status_pill.setFixedHeight(36)
        sp = hlay(self.status_pill, (14, 0, 14, 0), 8)
        self.status_dot = Dot(8, DOT_OFF); self.status_label = Text("Hors ligne", 14, TEXT_2)
        sp.addWidget(self.status_dot); sp.addWidget(self.status_label)
        hl.addWidget(self.status_pill)
        self.settings_btn = IconButton("settings", 22, TEXT_2, 40, "Réglages"); self.settings_btn.clicked.connect(self.open_settings)
        hl.addWidget(self.settings_btn)
        self.run_btn = Clickable(bg=ACCENT, radius=22); self.run_btn.setFixedHeight(44)
        rb = hlay(self.run_btn, (20, 0, 20, 0), 8)
        rb.addWidget(Icon("refresh", 18, ON_ACCENT)); rb.addWidget(Text("Relancer", 15, ON_ACCENT, 600))
        self.run_btn.clicked.connect(self.on_run_click)
        hl.addWidget(self.run_btn)
        rl.addWidget(header)
        line = Box(bg=LINE); line.setFixedHeight(1); rl.addWidget(line)

        # ---------- corps : accueil ou conversation
        self.stack = QStackedWidget()
        welcome = QWidget(); wl = vlay(welcome, (0, 0, 0, 0), 12); wl.addStretch(1)
        wl.addWidget(Text("Athena", 44, TEXT, 600, align=Qt.AlignCenter))
        self.welcome_sub = Text("", 17, TEXT_2, align=Qt.AlignCenter); wl.addWidget(self.welcome_sub)
        wl.addStretch(1)
        self.stack.addWidget(welcome)
        self.chat_scroll = self._scroll_area()
        self.chat_inner = FlowInner(); self.chat_lay = vlay(self.chat_inner, (24, 36, 24, 24), 32); self.chat_lay.addStretch(1)
        self.chat_scroll.setWidget(self.chat_inner)
        self.stack.addWidget(self.chat_scroll)
        rl.addWidget(self.stack, 1)

        # ---------- pied : Stop, pastille du document, saisie, ligne d'aide
        footer = QWidget(); fl = vlay(footer, (24, 8, 24, 18), 8)
        self.stop_btn = Clickable(bg=SURFACE, border=ACCENT, radius=20)
        self.stop_btn.setToolTip("Couper la voix et arrêter la routine (ou tape « stop », ou dis « stop » entre deux parties)")
        hlay(self.stop_btn, (18, 8, 18, 8), 8)
        self.stop_btn.layout().addWidget(Icon("stop_circle_outlined", 20, ACCENT)); self.stop_btn.layout().addWidget(Text("Stop", 14, TEXT, 600))
        self.stop_btn.setVisible(False); self.stop_btn.clicked.connect(self.stop_routine)
        fl.addWidget(self.stop_btn, 0, Qt.AlignHCenter)
        self.pdf_chip = Box(bg=SURFACE, border=ACCENT, radius=16); self.pdf_chip.setFixedWidth(CONTENT_W); self.pdf_chip.setVisible(False)
        pc = hlay(self.pdf_chip, (14, 2, 4, 2), 8)
        pc.addWidget(Icon("description_outlined", 18, ACCENT))
        self.pdf_name = ElideLabel("", 13, TEXT); pc.addWidget(self.pdf_name, 1)
        self.pdf_detail = Text("", 12, TEXT_2); pc.addWidget(self.pdf_detail)
        self.pdf_close = IconButton("close", 16, TEXT_2, 32, "Fermer le document"); self.pdf_close.clicked.connect(self.close_pdf)
        pc.addWidget(self.pdf_close)
        fl.addWidget(self.pdf_chip, 0, Qt.AlignHCenter)
        self.input_bar = Box(bg=SURFACE, border=BORDER, radius=32); self.input_bar.setFixedWidth(CONTENT_W)
        ib = hlay(self.input_bar, (8, 8, 8, 8), 8)
        self.attach_btn = CircleButton("attach_file", SURFACE_2, 22, ICON_GREY,
            "Joindre un document (PDF, Word, Excel, PowerPoint, texte) : Athena le lit et répond à tes questions dessus (il reste sur ton PC). "
            "Autres moyens : glisse-le dans la fenêtre, copie un fichier dans l'Explorateur puis Ctrl+V ici, ou colle son chemin.")
        self.attach_btn.clicked.connect(self.attach_click)
        self.mic_btn = CircleButton("mic_off", SURFACE_2, 22, ICON_GREY); self.mic_btn.clicked.connect(self.toggle_mic)
        self.text_input = FileField(self.paste_files)
        self.text_input.setFrame(False)
        self.text_input.setStyleSheet(f"QLineEdit {{ background: transparent; border: none; color: {TEXT}; padding: 12px 4px; "
                                      f"selection-background-color: {ACCENT}; selection-color: {ON_ACCENT}; }}")
        self.text_input.setFont(make_font(16))
        pal = self.text_input.palette(); pal.setColor(pal.ColorRole.PlaceholderText, QColor(TEXT_2)); self.text_input.setPalette(pal)
        self.text_input.setPlaceholderText("Écris ta question…")
        self.text_input.returnPressed.connect(self.send_typed_message); self.text_input.textChanged.connect(lambda _: self.refresh_send())
        self.send_btn = CircleButton("arrow_upward", SURFACE_2, 22, TEXT_2, "Envoyer"); self.send_btn.clicked.connect(self.send_typed_message)
        for w, st in ((self.attach_btn, 0), (self.mic_btn, 0), (self.text_input, 1), (self.send_btn, 0)): ib.addWidget(w, st)
        fl.addWidget(self.input_bar, 0, Qt.AlignHCenter)
        self.hint = Text("", 13, TEXT_2, align=Qt.AlignCenter); fl.addWidget(self.hint)
        rl.addWidget(footer)

        # ---------- calques : glisser-déposer, réglages, fenêtre Audio
        self.drop_overlay = DropOverlay(root)
        self.scrim = ClickOverlay(root); self.scrim.clicked.connect(self.close_settings)
        self._build_settings(root)
        self._build_audio_modal(root)
        self._build_reminders(root)
        QShortcut(QKeySequence.Paste, self, activated=self.paste_files)

    def _scroll_area(self):
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setFrameShape(QScrollArea.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setStyleSheet(f"""QScrollArea {{ background: transparent; border: none; }}
            QScrollArea > QWidget > QWidget {{ background: transparent; }}
            QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
            QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 4px; min-height: 40px; margin: 2px; }}
            QScrollBar::handle:vertical:hover {{ background: #5A5F67; }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}""")
        return sc

    def _stat_box(self, title, left_margin, tip):
        """Encart de l'en-tête (« Génération », « Brave ») : point, titre, valeur en gras, ligne de détail."""
        box = Box(bg=SURFACE, border=BORDER, radius=12)
        box.setToolTip(tip)
        lay = vlay(box, (12, 6, 12, 6), 2)
        top = QWidget(); tl = hlay(top, (0, 0, 0, 0), 8)
        dot = Dot(8, TEXT_2); count = Text("", 12, TEXT, 600)
        tl.addWidget(dot); tl.addWidget(Text(title, 12, TEXT_2)); tl.addWidget(count)
        detail = Text("", 12, TEXT_2)
        lay.addWidget(top); lay.addWidget(detail)
        return box, dot, count, detail

    def _build_settings(self, root):
        self.panel = Box(bg=PANEL, border=BORDER, sides="l", radius=0); self.panel.setParent(root); self.panel.setFixedWidth(360); self.panel.hide()
        pl = vlay(self.panel, (24, 20, 24, 20), 20)
        head = QWidget(); hh = hlay(head); hh.addWidget(Text("Réglages", 20, TEXT, 600)); hh.addStretch(1)
        close = IconButton("close", 22, TEXT_2, 40, "Fermer"); close.clicked.connect(self.close_settings); hh.addWidget(close)
        pl.addWidget(head)
        pl.addWidget(Text("AUDIO", 13, TEXT_2, 600))
        card = Box(bg=SURFACE, border=BORDER, radius=14); cl = vlay(card, (16, 16, 16, 16), 4)
        self.audio_in_text, self.audio_out_text = Text("", 14, TEXT, wrap=True), Text("", 14, TEXT, wrap=True)
        for w in (Text("Micro", 12, TEXT_2), self.audio_in_text, Text("Sortie audio", 12, TEXT_2), self.audio_out_text): cl.addWidget(w)
        pl.addWidget(card)
        self.audio_edit_btn = Clickable(border="#5A5F67", radius=22); self.audio_edit_btn.setFixedHeight(44)
        hlay(self.audio_edit_btn, (20, 0, 20, 0)).addWidget(Text("Modifier", 15, TEXT, 600))
        self.audio_edit_btn.clicked.connect(lambda: self.open_audio_dialog(self.apply_audio_change))
        pl.addWidget(row(self.audio_edit_btn, None))
        self.audio_note = Text("", 13, TEXT_2, wrap=True); pl.addWidget(self.audio_note)
        pl.addWidget(Text("AFFICHAGE", 13, TEXT_2, 600))
        self.tokens_switch, self.brave_switch = Switch(self.show_tokens), Switch(self.show_brave)
        self.tokens_switch.toggled.connect(self.toggle_tokens); self.brave_switch.toggled.connect(self.toggle_brave)
        for label, sw in (("Compteur de tokens (en haut)", self.tokens_switch), ("Compteur Brave (en haut)", self.brave_switch)):
            pl.addWidget(row(Text(label, 14, TEXT), None, sw, spacing=8))
        pl.addWidget(Text("La voix, la pause de fin de phrase, le modèle et les mots-clés de recherche se règlent dans config.toml.", 13, TEXT_2, wrap=True))
        pl.addStretch(1)

    # ---------- menu déroulant « Rappels »
    REM_W = 440

    def _build_reminders(self, root):
        self.rem_overlay = ClearOverlay(root); self.rem_overlay.clicked.connect(self.close_reminders)
        self.rem_panel = Box(bg=PANEL, border=BORDER, radius=14); self.rem_panel.setParent(root); self.rem_panel.setFixedWidth(self.REM_W); self.rem_panel.hide()
        pl = vlay(self.rem_panel, (16, 14, 16, 14), 10)
        head = QWidget(); hh = hlay(head, (0, 0, 0, 0), 8)
        hh.addWidget(Text("Rappels et minuteurs", 16, TEXT, 600)); hh.addStretch(1)
        close = IconButton("close", 18, TEXT_2, 32, "Fermer"); close.clicked.connect(self.close_reminders); hh.addWidget(close)
        pl.addWidget(head)
        self.rem_scroll = self._scroll_area()
        self.rem_inner = FlowInner(); self.rem_lay = vlay(self.rem_inner, (0, 0, 6, 0), 8); self.rem_lay.addStretch(1)
        self.rem_scroll.setWidget(self.rem_inner)
        pl.addWidget(self.rem_scroll, 1)
        self.rem_note = Text("Tu peux aussi le dire à Athena : « supprime le premier rappel », « rappelle-moi dans 2 jours de… ».", 12, TEXT_2, wrap=True)
        pl.addWidget(self.rem_note)

    def _input_css(self):
        return (f"QLineEdit {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 8px; padding: 7px 10px; font-size: 14px; "
                f"selection-background-color: {ACCENT}; selection-color: {ON_ACCENT}; }} QLineEdit:focus {{ border: 1px solid {ACCENT}; }}")

    @staticmethod
    def rem_item_ok(it):
        return (isinstance(it, dict) and isinstance(it.get("id"), str) and isinstance(it.get("text"), str)
                and it.get("kind") in ("rappel", "minuteur", "reveil") and isinstance(it.get("due"), (int, float)))

    def refresh_reminders(self, items):
        """Liste reçue du moteur (au démarrage, à chaque ajout / suppression / sonnerie) : met à jour le compteur et le menu."""
        self.rem_items = [dict(i) for i in items if self.rem_item_ok(i)] if isinstance(items, list) else []
        n = len(self.rem_items)
        self.rem_count.setVisible(n > 0); self.rem_count_text.setText(str(n))
        self.rem_pill.setMinimumWidth(0); self.rem_pill.layout().activate()
        self.rem_pill.setMinimumWidth(self.rem_pill.sizeHint().width())               # jamais rognée : c'est la pastille d'état qui cède
        if self.rem_editing and not any(i["id"] == self.rem_editing for i in self.rem_items): self.rem_editing = None
        if self.rem_panel.isVisible(): self.build_reminders_list()

    def build_reminders_list(self):
        while self.rem_lay.count() > 1:
            wdg = self.rem_lay.takeAt(0).widget()
            if wdg is not None: wdg.setParent(None); wdg.deleteLater()
        now = datetime.datetime.now()
        if not self.rem_items:
            self.rem_lay.insertWidget(0, Text("Aucun rappel ni minuteur en cours.", 14, TEXT_2))
        for k, it in enumerate(self.rem_items):
            self.rem_lay.insertWidget(k, self.rem_edit_form(it) if it["id"] == self.rem_editing else self.rem_row(it, now))
        self.fit_reminders()

    def fit_reminders(self):
        """Hauteur du menu d'après son contenu réel (textes qui passent à la ligne, formulaire, message d'erreur)."""
        inner_w = self.REM_W - 32 - 10                       # largeur du contenu : panneau, marges et barre de défilement
        content = 0
        for i in range(self.rem_lay.count() - 1):
            wdg = self.rem_lay.itemAt(i).widget()
            if wdg is None: continue
            if wdg.layout() is not None: wdg.layout().activate()
            h = wdg.heightForWidth(inner_w)
            content += (h if h > 0 else wdg.sizeHint().height()) + 8
        scroll_h = max(40, min(380, content + 2))
        self.rem_scroll.setFixedHeight(scroll_h)
        note_h = self.rem_note.heightForWidth(self.REM_W - 32)
        self.rem_panel.setFixedHeight(14 + 32 + 10 + scroll_h + 10 + max(note_h, 16) + 14)
        self.position_reminders()

    def rem_row(self, it, now):
        r = Box(bg=SURFACE, border=BORDER, radius=12); rl = hlay(r, (12, 8, 6, 8), 8)
        rl.addWidget(Icon("timer_outlined" if it["kind"] == "minuteur" else "alarm_outlined", 20, ACCENT), 0, Qt.AlignTop)
        col = QWidget(); cl = vlay(col, (0, 0, 0, 0), 1)
        cl.addWidget(ElideLabel(it["text"], 14, TEXT, max_lines=2))
        try: when = reminders.describe_due(datetime.datetime.fromtimestamp(it["due"]), now)
        except (OverflowError, OSError, ValueError): when = "date inconnue"
        cl.addWidget(Text(when, 12, TEXT_2, wrap=True))
        rl.addWidget(col, 1)
        ed = IconButton("edit_outlined", 18, TEXT_2, 34, "Modifier le texte ou l'heure")
        de = IconButton("delete_outline", 18, TEXT_2, 34, "Supprimer")
        ed.clicked.connect(lambda i=it["id"]: self.rem_start_edit(i)); de.clicked.connect(lambda i=it["id"]: self.rem_delete(i))
        rl.addWidget(ed); rl.addWidget(de)
        return r

    def rem_edit_form(self, it):
        f = Box(bg=SURFACE, border=ACCENT, radius=12); fl = vlay(f, (12, 10, 12, 10), 6)
        fl.addWidget(Text("Modifier", 12, ACCENT, 600))
        self.rem_text_in = QLineEdit(it["text"]); self.rem_text_in.setStyleSheet(self._input_css()); self.rem_text_in.setMaxLength(200)
        when = datetime.datetime.fromtimestamp(it["due"])
        self.rem_date_in = QLineEdit(when.strftime("%d/%m/%Y")); self.rem_time_in = QLineEdit(when.strftime("%H:%M"))
        for e in (self.rem_date_in, self.rem_time_in): e.setStyleSheet(self._input_css())
        self.rem_date_in.setPlaceholderText("jj/mm/aaaa"); self.rem_time_in.setPlaceholderText("hh:mm")
        fl.addWidget(Text("Texte", 12, TEXT_2)); fl.addWidget(self.rem_text_in)
        dt = QWidget(); dl = hlay(dt, (0, 0, 0, 0), 10)
        c1 = QWidget(); l1 = vlay(c1, (0, 0, 0, 0), 4); l1.addWidget(Text("Date", 12, TEXT_2)); l1.addWidget(self.rem_date_in)
        c2 = QWidget(); l2 = vlay(c2, (0, 0, 0, 0), 4); l2.addWidget(Text("Heure", 12, TEXT_2)); l2.addWidget(self.rem_time_in)
        dl.addWidget(c1, 3); dl.addWidget(c2, 2); fl.addWidget(dt)
        self.rem_error = Text("", 12, ACCENT, wrap=True); self.rem_error.setVisible(False); fl.addWidget(self.rem_error)
        save = Clickable(bg=ACCENT, radius=18); save.setFixedHeight(36); hlay(save, (18, 0, 18, 0)).addWidget(Text("Enregistrer", 14, ON_ACCENT, 600))
        cancel = Clickable(border=BORDER, radius=18); cancel.setFixedHeight(36); hlay(cancel, (18, 0, 18, 0)).addWidget(Text("Annuler", 14, TEXT, 500))
        save.clicked.connect(lambda i=it["id"]: self.rem_save(i)); cancel.clicked.connect(self.rem_cancel_edit)
        for e in (self.rem_text_in, self.rem_date_in, self.rem_time_in): e.returnPressed.connect(lambda i=it["id"]: self.rem_save(i))
        fl.addWidget(row(save, cancel, None, spacing=8))
        return f

    def _rem_show_error(self):
        self.rem_error.setVisible(True); self.fit_reminders(); self.position_reminders()

    def rem_start_edit(self, rid):
        self.rem_editing = rid; self.build_reminders_list()
        self.rem_text_in.setFocus(); self.rem_text_in.selectAll()

    def rem_cancel_edit(self):
        self.rem_editing = None; self.build_reminders_list()

    def rem_save(self, rid):
        if not self.assistant:
            self.rem_error.setText("Athena est arrêtée : clique sur « Relancer »."); self._rem_show_error(); return
        try:
            due = reminders.parse_edit_datetime(self.rem_date_in.text(), self.rem_time_in.text())
        except ValueError as e:
            msg = str(e); self.rem_error.setText(msg[:1].upper() + msg[1:] + "."); self._rem_show_error(); return
        ok, msg = self.assistant.edit_reminder(rid, self.rem_text_in.text(), due.timestamp())
        if not ok:
            self.rem_error.setText(msg); self._rem_show_error(); return
        self.rem_editing = None
        for it in self.rem_items:                         # affichage immédiat (le moteur renverra aussi la liste à jour)
            if it["id"] == rid: it["text"], it["due"] = " ".join(self.rem_text_in.text().split()), due.timestamp()
        self.rem_items.sort(key=lambda i: i["due"]); self.build_reminders_list()

    def rem_delete(self, rid):
        if not self.assistant: self.flash_hint("Athena est arrêtée : clique sur « Relancer »."); return
        self.assistant.delete_reminder(rid)
        self.rem_items = [i for i in self.rem_items if i["id"] != rid]
        if self.rem_editing == rid: self.rem_editing = None
        self.refresh_reminders(self.rem_items)

    def position_reminders(self):
        """Le menu s'ouvre juste sous la pastille « Rappels », sans dépasser de la fenêtre."""
        top = self.rem_pill.mapTo(self.root, QPoint(0, self.rem_pill.height() + 6))
        x = max(8, min(top.x(), self.root.width() - self.REM_W - 8))
        self.rem_panel.move(x, top.y())

    def toggle_reminders(self):
        if self.rem_panel.isVisible(): self.close_reminders()
        else: self.open_reminders()

    def open_reminders(self):
        self.rem_editing = None
        self.rem_overlay.setGeometry(self.root.rect()); self.rem_overlay.show(); self.rem_overlay.raise_()
        self.build_reminders_list()
        self.rem_panel.show(); self.rem_panel.raise_(); self.position_reminders()

    def close_reminders(self):
        self.rem_editing = None; self.rem_overlay.hide(); self.rem_panel.hide()

    def _build_audio_modal(self, root):
        self.audio_modal = ClickOverlay(root)
        ml = vlay(self.audio_modal); ml.addStretch(1)
        self.audio_box = Box(bg=PANEL, border=BORDER, radius=16); self.audio_box.setFixedWidth(460)
        bl = vlay(self.audio_box, (24, 24, 24, 24), 18)
        bl.addWidget(Text("Audio", 20, TEXT, 600))
        bl.addWidget(Text("Choisis le micro et la sortie audio pour parler avec Athena. Tu pourras les changer dans les réglages (⚙).", 14, TEXT_2, wrap=True))
        combo_css = (f"QComboBox {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 8px; padding: 10px 12px; font-size: 14px; }}"
                     f"QComboBox::drop-down {{ border: none; width: 28px; }}"
                     f"QComboBox QAbstractItemView {{ background: {PANEL}; color: {TEXT}; border: 1px solid {BORDER}; selection-background-color: {ACCENT}; selection-color: {ON_ACCENT}; outline: none; }}")
        self.dd_in, self.dd_out = QComboBox(), QComboBox()
        for label, dd in (("Micro", self.dd_in), ("Sortie audio", self.dd_out)):
            dd.setStyleSheet(combo_css); dd.setFont(make_font(14))
            bl.addWidget(Text(label, 12, TEXT_2)); bl.addWidget(dd)
        cancel = Clickable(radius=22); cancel.setFixedHeight(44); hlay(cancel, (20, 0, 20, 0)).addWidget(Text("Annuler", 15, TEXT_2, 500))
        ok = Clickable(bg=ACCENT, radius=22); ok.setFixedHeight(44); hlay(ok, (24, 0, 24, 0)).addWidget(Text("Valider", 15, ON_ACCENT, 600))
        cancel.clicked.connect(self.cancel_audio); ok.clicked.connect(self.validate_audio)
        bl.addWidget(row(None, cancel, ok, spacing=8))
        center = QWidget(); cl = hlay(center); cl.addStretch(1); cl.addWidget(self.audio_box); cl.addStretch(1)
        ml.addWidget(center); ml.addStretch(1)
        self.audio_modal.clicked.connect(lambda: None)      # un clic à côté de la fenêtre ne la ferme pas (comme avant)

    # ================================================================== mises à jour de l'affichage
    def refresh_mic(self):
        if self.mic_on: self.mic_btn.set("mic", ACCENT, ON_ACCENT)
        else: self.mic_btn.set("mic_off", SURFACE_2, ICON_GREY)
        self.mic_btn.setToolTip("Micro allumé : cliquer pour l'éteindre" if self.mic_on else "Micro éteint : cliquer pour l'allumer")

    def refresh_send(self):
        has = bool(self.text_input.text().strip())
        self.send_btn.set("arrow_upward", ACCENT if has else SURFACE_2, ON_ACCENT if has else TEXT_2)

    def refresh_hint(self):
        if self.mic_on:
            self.hint.setText("Micro allumé · Athena t'écoute et te répond à voix haute" if self.assistant
                              else "Micro allumé · Athena est arrêtée : clique sur « Relancer »")
        else:
            self.hint.setText("Micro éteint · mode écrit")

    @staticmethod
    def pdf_info_ok(info):
        if info is None: return True
        if not isinstance(info, dict): return False
        if "error" in info: return isinstance(info["error"], str)
        return isinstance(info.get("name"), str) and isinstance(info.get("pages"), int)

    def refresh_pdf(self, info):
        if info and "name" in info:
            self.doc_state["name"] = info["name"]
            self.pdf_name.setText(info["name"][:80])
            n = info["pages"]
            one, many = info.get("unit"), info.get("unit_plural")
            one, many = (one, many) if isinstance(one, str) and isinstance(many, str) and one.isalpha() and many.isalpha() else ("page", "pages")
            self.pdf_detail.setText(f"{n} {one if n == 1 else many}")
            self.pdf_chip.setVisible(True)
            self.text_input.setPlaceholderText("Pose une question sur le document, ou écris « résume »…")
        else:
            self.doc_state["name"] = None
            self.pdf_chip.setVisible(False)
            self.text_input.setPlaceholderText("Écris ta question…")

    def refresh_welcome(self):
        if self.assistant:
            self.welcome_sub.setText("Dis « Athena » ou écris ta question." if self.mic_on else "Écris ta question.")
        else:
            self.welcome_sub.setText("Athena est arrêtée. Clique sur « Relancer » en haut à droite.")

    def set_status(self, text):
        active = any(k in text for k in ACTIVE_STATUS)
        self.status_dot.set_color(ACCENT if active else DOT_OFF)
        self.status_label.setText(text.replace("...", "…"))
        self.status_label.set_color(TEXT if active else TEXT_2)

    def set_run_button(self, state):
        self.run_btn.setVisible(state == "off")

    def refresh_audio_summary(self):
        self.audio_in_text.setText(self.audio_in or "Par défaut de Windows")
        self.audio_out_text.setText(self.audio_out or "Par défaut de Windows")
        self.audio_note.setText("" if self.audio_confirmed else "Pas encore choisi : la fenêtre s'ouvrira au premier allumage du micro.")

    def refresh_brave(self):
        info = self.brave_state["info"]
        ok = (isinstance(info, dict) and isinstance(info.get("used"), int) and isinstance(info.get("limit"), int)
              and not isinstance(info.get("used"), bool) and info["limit"] > 0 and info["used"] >= 0)
        self.brave_box.setVisible(bool(self.show_brave and ok and self.brave_state["avail"] >= BRAVE_MIN_WIDTH))
        if not ok: return
        used, limit = info["used"], info["limit"]
        def threshold(key, default):
            v = info.get(key)
            return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else default
        warn, block = threshold("warn", int(limit * 0.9)), threshold("block", 0)
        level = 2 if (block > 0 and used >= block) else 1 if (warn > 0 and used >= warn) else 0
        self.brave_count.setText(f"{used} / {limit}")
        self.brave_dot.set_color((VEILLE_FIT_COLORS["no"], ACCENT, TEXT_2)[2 - level])
        self.brave_box.style(border=(BORDER, ACCENT, VEILLE_FIT_COLORS["no"])[level])
        self.brave_box.glow((None, ACCENT, VEILLE_FIT_COLORS["no"])[level])
        official = info.get("source") == "brave"
        self.brave_detail.setText("Brave en pause" if level == 2 else "quota bientôt atteint" if level == 1 else
                                  "requêtes ce mois-ci" if official else "recherches ce mois-ci")
        self.brave_box.setToolTip(
            (f"Quota presque atteint : Brave est mis en pause à {block} requêtes (les recherches continuent avec les autres moteurs). "
             if level == 2 else f"Quota bientôt atteint : Brave sera mis en pause à {block} requêtes. " if (level == 1 and block > 0) else "") + (
            "Requêtes comptées par Brave lui-même ce mois-ci, tous usages confondus (Athena, Open WebUI…) ; Brave met ses chiffres à jour avec 5 à 10 minutes de retard. "
            if official else
            "Recherches faites par Athena avec l'API Brave ce mois-ci. Les autres usages de ton SearXNG (Open WebUI…) ne sont pas comptés "
            "(pour les voir : clé d'administration Brave dans ATHENA_BRAVE_ADMIN_KEY). ") + "Le quota gratuit est d'environ 1 000 par mois (masquable dans ⚙).")

    def flash_hint(self, msg):
        self.hint.setText(msg); self.hint.set_color(ACCENT)
        def back():
            self.hint.set_color(TEXT_2); self.refresh_hint()
        QTimer.singleShot(2500, back)

    # ================================================================== éléments de la conversation
    def show_chat(self): self.stack.setCurrentIndex(1)

    def new_turn(self, first=None):
        t = QWidget(); t.lay = vlay(t, (0, 0, 0, 0), 16)
        if first is not None: t.lay.addWidget(first)
        self.add_to_chat(t)
        return t

    def add_to_chat(self, widget):
        self.chat_lay.insertWidget(self.chat_lay.count() - 1, widget)
        self.scroll_to_end()

    def scroll_to_end(self):
        """Descend tout en bas, cartes Sources comprises : leur hauteur n'est connue qu'après l'affichage, donc on recommence un peu plus tard."""
        def go():
            bar = self.chat_scroll.verticalScrollBar(); bar.setValue(bar.maximum())
        for delay in (0, 80, 300): QTimer.singleShot(delay, go)

    def question_text(self, text):
        return Text(text, 20, TEXT, 600, sel=True, wrap=True)

    def source_card(self, number, src):
        url = src["url"]
        domain = urlparse(url).netloc.removeprefix("www.") or url
        card = Clickable(bg=SURFACE, border=BORDER, radius=12); card.setFixedWidth(224); card.setToolTip(url)
        cl = vlay(card, (14, 12, 14, 12), 8)
        cl.addWidget(row(Badge(str(number)), ElideLabel(domain, 12, TEXT_2), spacing=8))
        cl.addWidget(ElideLabel(src.get("title") or domain, 14, TEXT, 500, max_lines=2))
        card.clicked.connect(lambda u=url: open_url(u))
        read = Clickable(radius=10); read.setToolTip("Athena lit la page et la résume")
        hlay(read, (10, 6, 10, 6), 6)
        read.layout().addWidget(Icon("auto_stories", 16, ACCENT)); read.layout().addWidget(Text("Lire", 13, TEXT_2, 500))
        read.clicked.connect(lambda u=url: self.read_page(u))
        via = str(src.get("via") or "").strip()
        foot = row(read, ElideLabel(f"via {via}", 12, TEXT_2), spacing=6) if via else row(read, None)
        if via: foot.findChild(ElideLabel).setToolTip(f"Trouvé par : {via}")
        foot.setFixedWidth(224)
        return column(card, foot, spacing=2)

    def read_page(self, url):
        if self.assistant:
            threading.Thread(target=self.assistant.process_text, args=(f"Lis et résume cette page : {url}",), daemon=True).start()

    def offer_card(self, number, src):
        url = src["url"]
        card = Box(bg=SURFACE, border=BORDER, radius=12); card.setToolTip(url)
        cl = vlay(card, (16, 14, 16, 14), 8)
        cl.addWidget(row(Badge(str(number), 22, 11), ElideLabel(src.get("title") or url, 16, TEXT, 600, max_lines=2), spacing=10))
        if src.get("subtitle"):
            cl.addWidget(row(Icon("place_outlined", 15, ACCENT), ElideLabel(src["subtitle"], 13, TEXT_2), spacing=6))
        if src.get("snippet"): cl.addWidget(ElideLabel(src["snippet"], 14, ANSWER, max_lines=3))
        b_open, b_read = pill_button("open_in_new", "Ouvrir", True), pill_button("auto_stories", "Lire")
        b_open.clicked.connect(lambda u=url: open_url(u)); b_read.clicked.connect(lambda u=url: self.read_page(u))
        cl.addWidget(row(b_open, b_read, None, spacing=8))
        return card

    def sources_block(self, sources):
        w = QWidget(); l = vlay(w, (0, 0, 0, 0), 10)
        if sources and all(s.get("kind") == "offre" for s in sources):
            l.addWidget(Text("OFFRES", 13, TEXT_2, 600))
            col = QWidget(); cl = vlay(col, (0, 0, 0, 0), 10)
            for i, s in enumerate(sources, 1): cl.addWidget(self.offer_card(i, s))
            l.addWidget(col)
        else:
            l.addWidget(Text("SOURCES", 13, TEXT_2, 600))
            flow = QWidget(); fl = FlowLayout(12); flow.setLayout(fl); fl.setContentsMargins(0, 0, 0, 0)
            for i, s in enumerate(sources, 1): fl.addWidget(self.source_card(i, s))
            l.addWidget(flow)
        return w

    def action_button(self, icon_widget, label, tip, handler):
        b = Clickable(bg=SURFACE, border=BORDER, radius=12); b.setToolTip(tip)
        hlay(b, (14, 9, 14, 9), 10)
        b.layout().addWidget(icon_widget); b.layout().addWidget(Text(label, 14, TEXT, 500))
        b.clicked.connect(handler)
        return row(b, None)

    def thunderbird_button(self):
        def open_mail():
            def work():
                try: engine.open_thunderbird()
                except engine.MailError as ex: self.ui_queue.put(("hint", str(ex)))
            threading.Thread(target=work, daemon=True).start()
        if os.path.isfile(engine.THUNDERBIRD_ICON):
            icon = QLabel(); icon.setFixedSize(22, 22); icon.setScaledContents(True); icon.setPixmap(QPixmap(engine.THUNDERBIRD_ICON))
        else:
            icon = Icon("mail_outline", 20, ACCENT)
        return self.action_button(icon, "Ouvrir Thunderbird", "Ouvrir Thunderbird sur ta boîte de réception", open_mail)

    def agenda_connect_button(self):
        def run_bat():
            def work():
                try:
                    engine.launch_agenda_connect()
                    self.ui_queue.put(("hint", "Fenêtre de connexion ouverte : accepte dans ton navigateur, puis redemande ton agenda."))
                except engine.agenda.AgendaError as ex:
                    self.ui_queue.put(("hint", str(ex)))
            threading.Thread(target=work, daemon=True).start()
        return self.action_button(Icon("event_repeat", 20, ACCENT), "Renouveler l'accès à l'agenda",
                                  "Lance Connecter-agenda.bat pour te reconnecter à Google Agenda", run_bat)

    def capsule(self, index, title=None):
        """Capsule (une par jour, par boîte mail, par rubrique) : deux gris très proches, un sur deux."""
        c = Box(bg=AGENDA_BG[index % 2], radius=16); cl = vlay(c, (16, 12, 16, 12), 9)
        if title: cl.addWidget(Text(title, 15, TEXT, 600))
        return c, cl

    def veille_cards(self, data):
        out = QWidget(); ol = vlay(out, (0, 0, 0, 0), 10)

        def new_tag():
            t = Box(bg=ACCENT, radius=8); hlay(t, (7, 1, 7, 1)).addWidget(Text("NOUVEAU", 10, ON_ACCENT, 700)); return t

        def buttons(url):
            a, b = pill_button("open_in_new", "Ouvrir", True, pad=(12, 6)), pill_button("auto_stories", "Lire", pad=(12, 6))
            a.clicked.connect(lambda u=url: open_url(u)); b.clicked.connect(lambda u=url: self.read_page(u))
            return row(a, b, None, spacing=8)

        def wrapped_row(items):
            w = QWidget(); fl = FlowLayout(8); w.setLayout(fl); fl.setContentsMargins(0, 0, 0, 0)
            for it in items: fl.addWidget(it)
            return w

        def model_row(m):
            color = VEILLE_FIT_COLORS.get(m["fit"], DOT_OFF)
            size = "taille inconnue" if m["size_gb"] is None else f"{'≈ ' if m['estimated'] else ''}{m['size_gb']:.1f} Go"
            head = [Text(m["name"], 15, TEXT, 600, sel=True)]
            if m["star"]: head.insert(0, Icon("star", 16, ACCENT))
            if m["new"]: head.append(new_tag())
            meta = [Dot(9, color), Text(f"{VEILLE_FIT_LABELS.get(m['fit'], '')} · {size}", 12, color, 600)]
            extra = " · ".join(x for x in (", ".join(m["caps"]), m["by"], m["date"]) if x)
            meta.append(Text(extra, 12, TEXT_2))
            w = QWidget(); l = vlay(w, (0, 0, 0, 0), 5)
            l.addWidget(wrapped_row(head)); l.addWidget(wrapped_row(meta))
            if m.get("desc"): l.addWidget(ElideLabel(m["desc"], 13, ANSWER, max_lines=2))
            if m.get("pull"): l.addWidget(Text(m["pull"], 12, TEXT_2, sel=True, wrap=True, family="Consolas"))
            l.addWidget(buttons(m["url"]))
            return w

        def article_row(a):
            head = [Text(a["title"], 15, TEXT, 600, sel=True)]
            if a["new"]: head.append(new_tag())
            w = QWidget(); l = vlay(w, (0, 0, 0, 0), 5)
            l.addWidget(wrapped_row(head)); l.addWidget(Text(" · ".join(x for x in (a["source"], a["date"]) if x), 12, TEXT_2))
            l.addWidget(buttons(a["url"]))
            return w

        if data.get("recap"):
            ol.addWidget(Text("Rien de nouveau depuis tes dernières news IA. Derniers éléments connus :", 14, TEXT_2, wrap=True))
        for i, (title, rows) in enumerate((("Modèles", [model_row(m) for m in data.get("models") or []]),
                                           ("Articles (en français)", [article_row(a) for a in data.get("articles") or []]))):
            if rows:
                c, cl = self.capsule(i, title); cl.setSpacing(14)
                for r_ in rows: cl.addWidget(r_)
                ol.addWidget(c)
        notes = []
        if data.get("hidden_big"):
            notes.append(f"{data['hidden_big']} modèle(s) trop gros pour ta carte (plus de {veille.SIZE_LIMIT_GB:g} Go) non affichés.")
        notes += [f"⚠ Source indisponible — {e}" for e in data.get("errors") or []]
        for n in notes: ol.addWidget(Text(n, 13, TEXT_2, sel=True, wrap=True))
        return out

    def mail_cards(self, data):
        out = QWidget(); ol = vlay(out, (0, 0, 0, 0), 10)
        for i, box in enumerate(data["boxes"]):
            color = MAIL_COLORS[i % len(MAIL_COLORS)]
            n, shown = box["total"], len(box["mails"])
            count = f"{n} non lu{'s' if n > 1 else ''}" + (f" (les {shown} plus récents)" if data.get("listing") and shown < n else "")
            c, cl = self.capsule(i); cl.setSpacing(10)
            cl.addWidget(row(Dot(9, color), Text(box["name"], 15, TEXT, 600), Text(count, 13, TEXT_2), spacing=10))
            for m in box["mails"]:
                sender = "  ·  ".join(x for x in (m["name"], m["addr"]) if x)
                when = Text(m["when"], 13, color, 600, wrap=True); when.setFixedWidth(86)
                mw = QWidget(); ml = vlay(mw, (0, 0, 0, 0), 2)
                ml.addWidget(row(when, Text(m["subject"], 15, ANSWER, sel=True, wrap=True), spacing=8, align=Qt.AlignTop))
                if sender: ml.addWidget(row(94, Text(sender, 12, TEXT_2, sel=True, wrap=True), spacing=0))
                cl.addWidget(mw)
            ol.addWidget(c)
        for line in data.get("errors") or []: ol.addWidget(Text(line, 14, TEXT_2, sel=True, wrap=True))
        return out

    def agenda_cards(self, data):
        out = QWidget(); ol = vlay(out, (0, 0, 0, 0), 10)

        def event_row(ev, show_cal):
            color = AGENDA_MINE if ev["mine"] else AGENDA_SHARED
            detail = [x for x in (ev["location"], ev["calendar"] if show_cal else "") if x]
            when = Text(ev["when"], 14, color, 600, wrap=True); when.setFixedWidth(118)
            col = QWidget(); cl = vlay(col, (0, 0, 0, 0), 2)
            cl.addWidget(row(when, Text(ev["title"], 15, ANSWER, sel=True, wrap=True), spacing=8, align=Qt.AlignTop))
            if detail: cl.addWidget(Text("  ·  ".join(detail), 12, TEXT_2, sel=True, wrap=True))
            d = Dot(9, color)
            dot_wrap = QWidget(); dw = vlay(dot_wrap, (0, 6, 0, 0)); dw.addWidget(d); dw.addStretch(1); dot_wrap.setFixedWidth(9)
            col._expand = True
            return row(dot_wrap, col, spacing=10, align=Qt.AlignTop)

        for i, day in enumerate(data["days"]):
            c, cl = self.capsule(i, day["title"])
            for ev in day["events"]: cl.addWidget(event_row(ev, data["show_calendar"]))
            ol.addWidget(c)
        for line in [data.get("empty"), data.get("more"), data.get("count")] + list(data.get("errors") or []):
            if line: ol.addWidget(Text(line, 14, TEXT_2, sel=True, wrap=True))
        if data.get("mixed"):
            ol.addWidget(row(Dot(9, AGENDA_MINE), Text("Mes agendas", 12, TEXT_2), Dot(9, AGENDA_SHARED), Text("Partagés avec moi", 12, TEXT_2), None, spacing=8))
        return out

    def ai_block(self, text, sources=None, actions=None, agenda=None, mails=None, veille_data=None, note=None):
        w = QWidget(); l = vlay(w, (0, 0, 0, 0), 14)
        l.addWidget(row(Dot(10, ACCENT), Text("Athena", 14, TEXT, 600), None, spacing=8))
        body = QWidget(); bl = vlay(body, (0, 0, 0, 0), 12)
        if agenda:
            bl.addWidget(Text(text.partition("\n\n")[0], 17, ANSWER, sel=True, wrap=True)); bl.addWidget(self.agenda_cards(agenda))
        elif mails:
            bl.addWidget(Text(text, 17, ANSWER, sel=True, wrap=True)); bl.addWidget(self.mail_cards(mails))
        elif veille_data:
            bl.addWidget(Text(text.partition("\n\n")[0], 17, ANSWER, sel=True, wrap=True)); bl.addWidget(self.veille_cards(veille_data))
        else:
            bl.addWidget(Text(text, 17, ANSWER, sel=True, wrap=True))
        l.addWidget(body)
        # bouton « Copier »
        copy = Clickable(radius=10); hlay(copy, (10, 10, 10, 10), 8)
        c_icon, c_label = Icon("content_copy", 18, TEXT_2), Text("Copier", 14, TEXT_2)
        copy.layout().addWidget(c_icon); copy.layout().addWidget(c_label)
        def do_copy():
            QApplication.clipboard().setText(text)
            c_icon.set_icon("check"); c_label.setText("Copié")
            QTimer.singleShot(1500, lambda: (c_icon.set_icon("content_copy"), c_label.setText("Copier")))
        copy.clicked.connect(do_copy)
        l.addWidget(row(copy, None))
        if note in NOTE_TEXTS:
            l.insertWidget(2, row(Icon("info_outline", 15, TEXT_2), Text(NOTE_TEXTS[note], 12, TEXT_2, wrap=True), spacing=6))
        if "thunderbird" in (actions or []): l.addWidget(self.thunderbird_button())
        if "agenda_connect" in (actions or []): l.addWidget(self.agenda_connect_button())
        if sources: l.addWidget(self.sources_block(sources))
        return w

    def system_note(self, text):
        return Text(text, 13, TEXT_2, align=Qt.AlignCenter)

    def show_pending(self, label):
        if self.pending is None:
            self.pending_label = Text(label, 15, TEXT_2)
            self.pending = row(Spinner(16, 2, ACCENT), self.pending_label, None, spacing=12)
            self.current_turn.lay.addWidget(self.pending)
            self.scroll_to_end()
        else:
            self.pending_label.setText(label)

    def hide_pending(self):
        if self.pending is not None:
            self.pending.setParent(None); self.pending.deleteLater()
        self.pending = self.pending_label = None

    # ================================================================== barre latérale : historique des discussions
    @staticmethod
    def when(ts):
        d, today = datetime.datetime.fromtimestamp(ts), datetime.date.today()
        days = (today - d.date()).days
        if days <= 0: return f"Aujourd'hui {d:%H:%M}"
        return "Hier" if days == 1 else f"Il y a {days} jours"

    def is_busy(self): return self.current_turn is not None or self.pending is not None

    def refresh_sidebar(self):
        while self.side_lay.count() > 1:
            wdg = self.side_lay.takeAt(0).widget()
            if wdg: wdg.setParent(None); wdg.deleteLater()
        items = self.store.items(keep=self.conv_id)

        def add(w): self.side_lay.insertWidget(self.side_lay.count() - 1, w)

        def section(label, group):
            if not group: return
            add(Text(label, 12, TEXT_2, 600))
            for it in group: add(self.conv_row(it))

        section("ÉPINGLÉES", [it for it in items if it["pinned"]])
        section("RÉCENTES", [it for it in items if not it["pinned"]])
        if not items: add(Text("Aucune discussion pour l'instant.", 13, TEXT_2, wrap=True))

    def conv_row(self, it):
        cid, active = it["id"], it["id"] == self.conv_id
        r = Clickable(bg=SURFACE if active else None, radius=10); r.setToolTip(it["title"])
        rl = hlay(r, (10, 2, 0, 2), 0)
        col = QWidget(); cl = vlay(col, (0, 0, 0, 0), 1)
        cl.addWidget(ElideLabel(it["title"], 14, TEXT)); cl.addWidget(Text("Épinglée" if it["pinned"] else self.when(it["updated"]), 12, TEXT_2))
        rl.addWidget(col, 1)
        pin = IconButton("push_pin" if it["pinned"] else "push_pin_outlined", 16, ACCENT if it["pinned"] else TEXT_2, 32,
                         "Désépingler" if it["pinned"] else "Épingler (garder)")
        dele = IconButton("delete_outline", 16, TEXT_2, 32, "Supprimer cette discussion")
        pin.clicked.connect(lambda c=cid: self.toggle_pin(c)); dele.clicked.connect(lambda c=cid: self.delete_conversation(c))
        rl.addWidget(pin); rl.addWidget(dele)
        r.clicked.connect(lambda c=cid: self.open_conversation(c))
        return r

    def engine_turns(self, cid):
        c = self.store.get(cid)
        return [t for t in (c["turns"] if c else []) if not history.is_private(t)]

    @staticmethod
    def agenda_ok(d): return isinstance(d, dict) and isinstance(d.get("days"), list)
    @staticmethod
    def mails_ok(d): return isinstance(d, dict) and isinstance(d.get("boxes"), list) and all(isinstance(b, dict) and isinstance(b.get("mails"), list) for b in d["boxes"])
    @staticmethod
    def veille_ok(d): return isinstance(d, dict) and isinstance(d.get("models"), list) and isinstance(d.get("articles"), list)

    def render_turn(self, t):
        """Un échange de l'historique redessiné COMME À L'ORIGINE (texte, capsules, cartes, boutons, sources)."""
        w = QWidget(); w.lay = vlay(w, (0, 0, 0, 0), 16)
        try:
            extra = t.get("extra") or {}
            text = (t["part"] + "\n\n" + t["a"]) if t.get("part") else t["a"]
            block = self.ai_block(text, t["sources"], extra.get("actions"),
                                  extra.get("agenda") if self.agenda_ok(extra.get("agenda")) else None,
                                  extra.get("mails") if self.mails_ok(extra.get("mails")) else None,
                                  extra.get("veille") if self.veille_ok(extra.get("veille")) else None,
                                  extra.get("note") if extra.get("note") in NOTE_TEXTS else None)
            if not t.get("part"): w.lay.addWidget(self.question_text(t["q"]))
            w.lay.addWidget(block)
        except Exception as ex:
            print(f"[Historique] un échange n'a pas pu être redessiné à l'identique ({type(ex).__name__}) : texte seul affiché.")
            w = QWidget(); w.lay = vlay(w, (0, 0, 0, 0), 16)
            w.lay.addWidget(self.question_text(t["q"])); w.lay.addWidget(self.ai_block(t["a"], t["sources"]))
        return w

    def clear_chat(self):
        while self.chat_lay.count() > 1:
            wdg = self.chat_lay.takeAt(0).widget()
            if wdg: wdg.setParent(None); wdg.deleteLater()

    def show_welcome(self):
        self.clear_chat(); self.stack.setCurrentIndex(0)

    def open_conversation(self, cid):
        if self.is_busy():
            self.flash_hint("Attends la fin de la réponse avant de changer de discussion."); return
        c = self.store.get(cid)
        if c is None:
            self.refresh_sidebar(); return
        self.clear_chat()
        for t in c["turns"]: self.chat_lay.insertWidget(self.chat_lay.count() - 1, self.render_turn(t))
        self.conv_id, self.last_question = cid, None
        self.show_chat()
        if self.assistant: self.assistant.restore_history(self.engine_turns(cid))
        self.refresh_sidebar()
        self.scroll_to_end()

    def new_conversation(self):
        if self.is_busy():
            self.flash_hint("Attends la fin de la réponse avant de changer de discussion."); return
        self.conv_id, self.last_question = None, None
        self.show_welcome()
        if self.assistant: self.assistant.reset_conversation()
        self.refresh_sidebar()
        self.text_input.setFocus()

    def toggle_pin(self, cid):
        c = self.store.get(cid)
        if c is not None: self.store.pin(cid, not c["pinned"])
        self.refresh_sidebar()

    def delete_conversation(self, cid):
        if cid == self.conv_id and self.is_busy():
            self.flash_hint("Attends la fin de la réponse avant de supprimer cette discussion."); return
        self.store.delete(cid)
        if cid == self.conv_id: self.new_conversation()
        else: self.refresh_sidebar()

    # ================================================================== News IA
    def set_veille_badge(self, count=None, state=None):
        self.veille_spin.setVisible(state == "checking")
        if count is not None:
            self.veille_count.setVisible(count > 0); self.veille_count_text.setText(str(count))
        n = int(self.veille_count_text.text() or 0) if self.veille_count.isVisible() else 0
        self.veille_pill.setToolTip("Vérification des nouveautés…" if state == "checking"
                                    else "News IA indisponibles pour l'instant : clique pour réessayer" if state == "error"
                                    else f"{n} nouveauté(s) à voir : clique pour les afficher" if n
                                    else "News IA : clique pour afficher les nouveaux modèles")

    def veille_click(self):
        if not self.assistant: self.flash_hint("Athena est arrêtée : clique sur « Relancer ».")
        elif self.is_busy(): self.flash_hint("Attends la fin de la réponse avant de lancer les News IA.")
        else: threading.Thread(target=self.assistant.process_text, args=("donne-moi les news IA",), daemon=True).start()

    def veille_startup_check(self):
        self.ui_queue.put(("veille_state", "checking"))
        try:
            veille.get_data(force=True)
            self.ui_queue.put(("veille_badge", veille.pending_count()))
        except Exception:
            self.ui_queue.put(("veille_state", "error"))

    # ================================================================== disposition
    def apply_layout(self):
        w = self.root.width() or self.width()
        avail = int(w - (SIDEBAR_W + 1 if self.sidebar_open else 0))
        self.brave_state["avail"] = avail
        self.refresh_brave()
        cw = max(420, min(CONTENT_W, avail - 48))
        side = max(24, (avail - cw) // 2)
        self.chat_lay.setContentsMargins(side, 36, side, 24)
        self.input_bar.setFixedWidth(cw); self.pdf_chip.setFixedWidth(cw)

    def eventFilter(self, obj, ev):
        if obj is self.root and ev.type() == QEvent.Resize:
            r = self.root.rect()
            for ov in (self.drop_overlay, self.scrim, self.audio_modal, self.rem_overlay): ov.setGeometry(r)
            if self.rem_panel.isVisible(): self.position_reminders()
            self.panel.setGeometry(r.width() - 360, 0, 360, r.height())
            self.apply_layout()
        return super().eventFilter(obj, ev)

    def toggle_sidebar(self):
        self.sidebar_open = not self.sidebar_open
        self.sidebar.setVisible(self.sidebar_open); self.side_line.setVisible(self.sidebar_open)
        self._save_ui_pref("sidebar", self.sidebar_open)
        self.apply_layout()

    @staticmethod
    def _save_ui_pref(key, value):
        prefs = engine.load_prefs()
        engine.save_prefs({**prefs, "ui": {**(prefs.get("ui") if isinstance(prefs.get("ui"), dict) else {}), key: value}})

    def bring_to_front(self):
        """Rappel qui sonne : la fenêtre est restaurée si elle est réduite, puis passée devant (sans jamais planter l'interface)."""
        try:
            self.setWindowState((self.windowState() & ~Qt.WindowMinimized) | Qt.WindowActive)
            self.show(); self.raise_(); self.activateWindow()
            QApplication.alert(self, 0)
        except Exception as ex:
            print(f"[UI] mise au premier plan impossible : {ex}")

    # ================================================================== messages venant du moteur
    def handle_ui_message(self, msg_type, data):
        if msg_type == "mode":
            self.mic_on = (data == "oral")
            self.refresh_mic(); self.refresh_hint(); self.refresh_welcome()
        elif msg_type == "tokens":
            running = data.get("state") == "run"
            self.tok_dot.set_color(ACCENT if running else TEXT_2)
            self.tok_count.setText(f"{data.get('tokens', 0)} tokens")
            self.tok_detail.setText(f"{data.get('elapsed', 0):.1f} s" if running else f"{data.get('tps', 0):.1f} tokens/s  ·  {data.get('elapsed', 0):.1f} s")
            self.tokens_box.setVisible(self.show_tokens)
        elif msg_type == "status":
            self.set_status(data)
            thinking = any(k in data for k in THINKING_STATUS)
            if self.routine_active and thinking and self.current_turn is None:
                self.current_turn = self.new_turn()
            if self.current_turn is not None and thinking: self.show_pending(data.replace("...", "…"))
            else: self.hide_pending()
        elif msg_type == "routine":
            self.routine_active = bool(data)
            self.stop_btn.setVisible(self.routine_active)
            if not self.routine_active:
                self.hide_pending(); self.current_turn = None
        elif msg_type == "user_text":
            self.hide_pending(); self.show_chat()
            self.pending_sources, self.pending_actions, self.pending_agenda, self.pending_mails, self.pending_veille, self.pending_note = [], [], None, None, None, None
            self.last_question, self.turn_private = data, False
            self.current_turn = self.new_turn(self.question_text(data))
        elif msg_type == "quit":
            self.shutdown()
        elif msg_type == "action":
            if data in ("thunderbird", "agenda_connect"): self.pending_actions.append(data)
        elif msg_type == "agenda":
            self.pending_agenda = data if self.agenda_ok(data) else None
        elif msg_type == "veille":
            ok_shape = self.veille_ok(data)
            self.pending_veille = data if ok_shape else None
            if ok_shape: self.set_veille_badge(0)
        elif msg_type == "veille_badge":
            self.set_veille_badge(int(data or 0))
        elif msg_type == "veille_state":
            self.set_veille_badge(state=data)
        elif msg_type == "mails":
            self.pending_mails = data if self.mails_ok(data) else None
        elif msg_type == "usage":
            self.brave_state["info"] = data if isinstance(data, dict) else None
            self.refresh_brave()
        elif msg_type == "reminders":
            self.refresh_reminders(data)
        elif msg_type == "reminder":
            self.show_chat()
            self.add_to_chat(self.ai_block(str(data)[:500]))
            self.bring_to_front()
        elif msg_type == "hint":
            self.flash_hint(str(data)[:160])
        elif msg_type == "document":
            if self.pdf_info_ok(data):
                if isinstance(data, dict) and "error" in data:
                    self.flash_hint(data["error"][:160])
                else:
                    self.refresh_pdf(data)
                    if data and data.get("warn"): self.flash_hint(str(data["warn"])[:160])
        elif msg_type == "note":
            self.pending_note = data if data in NOTE_TEXTS else None
        elif msg_type == "private":
            self.turn_private = True
        elif msg_type == "sources":
            self.pending_sources = [s for s in data if isinstance(s, dict) and str(s.get("url", "")).lower().startswith(("http://", "https://"))]
        elif msg_type == "ai_text":
            self.hide_pending(); self.show_chat()
            if self.current_turn is None: self.current_turn = self.new_turn()
            self.current_turn.lay.addWidget(self.ai_block(data, self.pending_sources, self.pending_actions, self.pending_agenda,
                                                         self.pending_mails, self.pending_veille, self.pending_note))
            self.scroll_to_end()
            extra = {"actions": self.pending_actions, "agenda": self.pending_agenda, "mails": self.pending_mails,
                     "veille": self.pending_veille, "note": self.pending_note}
            self.pending_actions, self.pending_agenda, self.pending_mails, self.pending_veille, self.pending_note = [], None, None, None, None
            question, saved, part = self.last_question, data, None
            if question is None and self.routine_active:
                title, sep, rest = data.partition("\n\n")
                question, saved = title.strip()[:80], (rest or data)
                if sep and rest: part = title
            if question is not None:
                self.conv_id = self.store.add_turn(self.conv_id, question, saved, self.pending_sources, private=self.turn_private, extra=extra,
                                                   part=part, keep_private=engine.HISTORY_KEEP_PRIVATE)
                self.refresh_sidebar()
            self.last_question, self.turn_private = None, False
            self.pending_sources = []
            self.current_turn = None
        elif msg_type == "stop":
            self.hide_pending(); self.current_turn = None; self.routine_active = False
            self.stop_btn.setVisible(False)
            self.last_question, self.turn_private = None, False
            self.assistant = None
            self.refresh_pdf(None); self.set_run_button("off"); self.set_status("Hors ligne"); self.refresh_hint(); self.refresh_welcome()
            if self.stack.currentIndex() == 1: self.add_to_chat(self.system_note("Système arrêté."))

    def process_ui_queue(self):
        while True:
            try: msg_type, data = self.ui_queue.get_nowait()
            except queue.Empty: break
            try: self.handle_ui_message(msg_type, data)
            except Exception as ex: print(f"[UI] erreur sur le message {msg_type} : {ex}")

    # ================================================================== actions
    def start_ia(self):
        self.assistant = engine.AssistantEngine(self.callbacks)
        if self.conv_id: self.assistant.restore_history(self.engine_turns(self.conv_id))
        self.set_run_button("on"); self.set_status("Chargement des modèles..."); self.refresh_hint(); self.refresh_welcome()
        threading.Thread(target=self.assistant.start, args=(self.mic_on, self.audio_in or None, self.audio_out or None), daemon=True).start()

    def on_run_click(self):
        if self.assistant is None: self.start_ia()

    def shutdown(self):
        """Ferme Athena proprement : arrête le moteur, libère la VRAM (décharge le modèle d'Ollama), puis ferme la fenêtre."""
        if self.closing: return
        self.closing = True
        self.set_status("Fermeture...")
        a, self.assistant = self.assistant, None
        def work():
            try:
                if a: a.stop()
                engine.unload_model(print)
            finally:
                self.quit_ready.emit()
        threading.Thread(target=work, daemon=True).start()

    def _finish_close(self):
        self._closed_ok = True
        self.close()
        QApplication.quit()

    def closeEvent(self, e):
        if self._closed_ok: e.accept(); return
        e.ignore()                     # la croix passe par shutdown() : arrêt du moteur puis libération de la VRAM
        self.shutdown()

    def set_mic(self, on):
        self.mic_on = on
        self.refresh_mic(); self.refresh_hint(); self.refresh_welcome()
        if self.assistant:
            if on:
                threading.Thread(target=self.assistant.enable_oral, args=(self.audio_in or None, self.audio_out or None), daemon=True).start()
            else:
                self.assistant.disable_oral(); self.set_status("Mode écrit activé")
        if not on: self.text_input.setFocus()

    def toggle_mic(self):
        if self.mic_on: self.set_mic(False)
        elif self.audio_confirmed: self.set_mic(True)
        else: self.open_audio_dialog(lambda: self.set_mic(True))

    # --- fenêtre « Audio »
    def open_audio_dialog(self, on_done):
        devices = engine.list_audio_devices()
        for dd, names, cur in ((self.dd_in, devices["input"], self.audio_in), (self.dd_out, devices["output"], self.audio_out)):
            dd.clear(); dd.addItem("Par défaut de Windows", DEFAULT_KEY)
            for n in names: dd.addItem(n, n)
            i = dd.findData(cur) if cur in names else 0
            dd.setCurrentIndex(max(0, i))
        self.audio_done = on_done
        self.audio_modal.show(); self.audio_modal.raise_()

    def validate_audio(self):
        a, b = self.dd_in.currentData(), self.dd_out.currentData()
        self.audio_in = "" if a in (None, DEFAULT_KEY) else a
        self.audio_out = "" if b in (None, DEFAULT_KEY) else b
        self.audio_confirmed = True
        engine.save_prefs({**engine.load_prefs(), "audio": {"input": self.audio_in, "output": self.audio_out, "confirmed": True}})
        self.audio_modal.hide(); self.refresh_audio_summary()
        done, self.audio_done = self.audio_done, None
        if done: done()

    def cancel_audio(self):
        self.audio_done = None; self.audio_modal.hide()

    def apply_audio_change(self):
        if not self.assistant: return
        a_in, a_out, was_on, a = self.audio_in or None, self.audio_out or None, self.mic_on, self.assistant
        def work():
            if was_on:
                a.disable_oral(); time.sleep(0.5); a.enable_oral(a_in, a_out)
            else:
                a.set_audio_devices(a_in, a_out)
        threading.Thread(target=work, daemon=True).start()

    # --- réglages
    def open_settings(self):
        self.scrim.show(); self.scrim.raise_(); self.panel.show(); self.panel.raise_()

    def close_settings(self):
        self.scrim.hide(); self.panel.hide()

    def toggle_tokens(self, on):
        self.show_tokens = bool(on)
        if not self.show_tokens: self.tokens_box.setVisible(False)
        self._save_ui_pref("tokens", self.show_tokens)

    def toggle_brave(self, on):
        self.show_brave = bool(on)
        self.refresh_brave()
        self._save_ui_pref("brave", self.show_brave)

    # --- saisie et documents
    def send_typed_message(self):
        text = self.text_input.text()
        dropped = documents.document_path_from_text(text) if self.assistant else None
        if dropped:
            self.text_input.clear()
            threading.Thread(target=self.assistant.attach_document, args=(dropped,), daemon=True).start()
        elif text.strip() and self.assistant:
            self.text_input.clear()
            threading.Thread(target=self.assistant.process_text, args=(text,), daemon=True).start()
        elif text.strip():
            self.flash_hint("Athena est arrêtée : clique sur « Relancer ».")
        self.text_input.setFocus()

    def attach_file(self, path):
        """Joint un document (le moteur le lit dans un thread ; rien n'est envoyé sur Internet)."""
        if not self.assistant:
            self.flash_hint("Athena est arrêtée : clique sur « Relancer »."); return False
        path = os.path.normpath(path)             # Qt donne des « / » : Windows attend des « \ »
        threading.Thread(target=self.assistant.attach_document, args=(path,), daemon=True).start()
        return True

    def attach_click(self):
        if not self.assistant:
            self.flash_hint("Athena est arrêtée : clique sur « Relancer »."); return
        exts = " ".join("*." + e.lstrip(".") for e in documents.PICKER_EXT)
        path, _ = QFileDialog.getOpenFileName(self, "Choisir un document", "", f"Documents ({exts})")
        if path: self.attach_file(path)

    def paste_files(self):
        """Ctrl+V : si le presse-papiers contient un fichier copié dans l'Explorateur (et pas du texte), on le joint comme avec le trombone.
        Retourne True si un fichier a été joint (le texte ordinaire se colle normalement)."""
        md = QApplication.clipboard().mimeData()
        if not md or not md.hasUrls(): return False
        paths = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
        paths = [p for p in paths if documents.is_supported_path(p) and os.path.isfile(p)]
        if not paths: return False
        return self.attach_file(paths[0])

    def close_pdf(self):
        if self.assistant: threading.Thread(target=self.assistant.detach_pdf, daemon=True).start()
        else: self.refresh_pdf(None)

    def stop_routine(self):
        if self.assistant: threading.Thread(target=self.assistant.request_stop, daemon=True).start()

    # --- glisser-déposer natif d'un fichier depuis l'Explorateur
    def _dropped_files(self, event):
        md = event.mimeData()
        return [u.toLocalFile() for u in md.urls() if u.isLocalFile()] if md.hasUrls() else []

    def dragEnterEvent(self, e):
        if self._dropped_files(e):
            e.acceptProposedAction(); self.drop_overlay.setGeometry(self.root.rect()); self.drop_overlay.raise_(); self.drop_overlay.show()

    def dragLeaveEvent(self, e): self.drop_overlay.hide()

    def dropEvent(self, e):
        self.drop_overlay.hide()
        files = self._dropped_files(e)
        if not files: return
        e.acceptProposedAction()
        ok = [p for p in files if documents.is_supported_path(p) and os.path.isfile(p)]
        if not ok:
            self.flash_hint("Format non pris en charge (PDF, Word, Excel, PowerPoint, OpenDocument ou texte)."); return
        self.attach_file(ok[0])
        if len(files) > 1: self.flash_hint("Plusieurs fichiers déposés : seul le premier est joint (un document à la fois).")


def main():
    import logs
    logs.install()                       # l'heure en début de chaque ligne de la console
    app = QApplication.instance() or QApplication(sys.argv)
    app.setFont(make_font(14))
    app.setStyleSheet(f"QToolTip {{ background: {PANEL}; color: {TEXT}; border: 1px solid {BORDER}; padding: 6px 8px; font-size: 13px; }}")
    load_icon_font(ASSETS_DIR)
    win = AthenaWindow()
    win.show()
    screen = app.primaryScreen().availableGeometry()           # fenêtre centrée au démarrage
    win.move(screen.center() - win.rect().center())
    win.begin()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
