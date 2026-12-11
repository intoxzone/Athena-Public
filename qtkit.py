"""Briques graphiques (PySide6) de l'interface d'Athena : palette, icônes Material, cartes, boutons ronds, interrupteur, texte tronqué.
Ce module ne connaît ni le moteur ni l'historique : il ne fait que dessiner. Les couleurs sont celles de l'ancienne interface (Flet)."""
import os

from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QFontDatabase, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QLayout, QSizePolicy, QVBoxLayout, QWidget

# --- Palette : gris anthracite + accent orange (maquette validée) ---
BG        = "#2A2C30"
LINE      = "#3A3D43"
SURFACE   = "#33363B"
SURFACE_2 = "#3F434A"
BORDER    = "#464A51"
PANEL     = "#2F3237"
TEXT      = "#ECEDEF"
TEXT_2    = "#A9AEB6"
ANSWER    = "#E3E5E8"
ACCENT    = "#F55A0D"
ON_ACCENT = "#1B1C1F"
DOT_OFF   = "#7C828B"
ICON_GREY = "#C3C7CD"
AGENDA_MINE   = "#F55A0D"
AGENDA_SHARED = "#6FA8DC"
AGENDA_BG     = ("#303338", "#363A40")
VEILLE_FIT_COLORS = {"ok": "#8BC48A", "limit": "#E6C26A", "no": "#E08A8A", "unknown": "#7C828B"}
VEILLE_FIT_LABELS = {"ok": "tient", "limit": "limite", "no": "trop gros", "unknown": "taille ?"}
MAIL_COLORS   = ("#6FA8DC", "#8BC48A", "#C9A0DC", "#E6C26A", "#E08A8A", "#7FC8C8")
FONT = "Segoe UI"

# Icônes Material : codes lus dans la police elle-même (assets\\MaterialIcons-Regular.otf, licence Apache 2.0).
# Attention : ce ne sont PAS les nombres de Flet (ils indexent une table interne de Flet), mais les vrais codes de caractère de la police.
ICONS = {"attach_file": 0xe0b1, "description_outlined": 0xefae, "close": 0xe16a, "stop_circle_outlined": 0xf3e9, "settings": 0xe57f, "menu": 0xe3dc,
         "newspaper": 0xf0541, "mic": 0xe3e1, "mic_off": 0xe3e5, "arrow_upward": 0xe0a0, "refresh": 0xe514, "content_copy": 0xe190, "check": 0xe156,
         "info_outline": 0xe33d, "auto_stories": 0xe0bf, "open_in_new": 0xe45c, "place_outlined": 0xf2ac, "mail_outline": 0xe3c4, "event_repeat": 0xf04fb,
         "star": 0xe5f9, "add": 0xe047, "push_pin": 0xe4f4, "push_pin_outlined": 0xf2d7, "delete_outline": 0xe1bb,
         "alarm_outlined": 0xee66, "edit_outlined": 0xf00d, "timer_outlined": 0xf44a, "expand_more": 0xe246}
_icon_family = "Material Icons"


def load_icon_font(assets_dir):
    """Charge la police des icônes ; retourne True si elle est disponible (sinon les icônes restent vides, rien ne plante)."""
    global _icon_family
    path = os.path.join(assets_dir, "MaterialIcons-Regular.otf")
    if not os.path.isfile(path): return False
    fid = QFontDatabase.addApplicationFont(path)
    fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
    if fams: _icon_family = fams[0]
    return bool(fams)


def make_font(size, weight=400, family=None):
    f = QFont(family or FONT)
    f.setPixelSize(int(size))
    f.setWeight(QFont.Weight(max(100, min(900, int(weight)))))
    return f


def _qcolor(c):
    return QColor(c) if isinstance(c, str) else c


# ----------------------------------------------------------------------------------------------- texte
class Text(QLabel):
    """Texte simple (jamais interprété comme du HTML). `sel` : sélectionnable à la souris ; `wrap` : retour à la ligne."""
    def __init__(self, text="", size=14, color=TEXT, weight=400, sel=False, wrap=False, align=None, family=None):
        super().__init__()
        self.setTextFormat(Qt.PlainText)
        self._size, self._weight, self._family = size, weight, family
        self.setFont(make_font(size, weight, family))
        self.set_color(color)
        self.setText(text)
        self.setWordWrap(wrap)
        self.setSizePolicy(QSizePolicy.Preferred if wrap else QSizePolicy.Preferred, QSizePolicy.Minimum)
        if wrap: self.setMinimumWidth(1); self._expand = True
        if align: self.setAlignment(align)
        if sel:
            self.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.setCursor(Qt.IBeamCursor)

    def set_color(self, color):
        self.setStyleSheet(f"color: {color}; background: transparent; selection-background-color: {ACCENT}; selection-color: {ON_ACCENT};")


class ElideLabel(QWidget):
    """Texte sur 1 ou N lignes, terminé par « … » s'il est trop long (équivalent de max_lines + ellipsis)."""
    def __init__(self, text="", size=14, color=TEXT, weight=400, max_lines=1):
        super().__init__()
        self._text, self._color, self._max = text, color, max_lines
        self._font = make_font(size, weight)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
        self.setMinimumWidth(1)
        self._expand = True

    def setText(self, t): self._text = t; self.updateGeometry(); self.update()
    def text(self): return self._text

    def _lines(self, width):
        fm = QFontMetrics(self._font)
        width = max(10, width)
        words = self._text.replace("\n", " ").split()
        lines, i = [], 0
        while i < len(words):
            if len(lines) == self._max - 1:                    # dernière ligne autorisée : tout le reste, tronqué avec « … » si besoin
                lines.append(" ".join(words[i:]))
                break
            cur = words[i]; i += 1
            while i < len(words) and fm.horizontalAdvance(cur + " " + words[i]) <= width:
                cur += " " + words[i]; i += 1
            lines.append(cur)
        return [fm.elidedText(l, Qt.ElideRight, width) for l in lines] or [""]

    def heightForWidth(self, w): return max(1, len(self._lines(w))) * QFontMetrics(self._font).lineSpacing()
    def hasHeightForWidth(self): return self._max > 1
    def sizeHint(self):
        fm = QFontMetrics(self._font)
        return QSize(fm.horizontalAdvance(self._text) + 2, fm.lineSpacing())
    def minimumSizeHint(self): return QSize(1, QFontMetrics(self._font).lineSpacing())

    def paintEvent(self, _):
        p = QPainter(self)
        p.setFont(self._font); p.setPen(_qcolor(self._color))
        fm = QFontMetrics(self._font)
        y = max(0, (self.height() - fm.lineSpacing()) // 2) if self._max == 1 else 0       # une ligne : centrée verticalement
        for line in self._lines(self.width()):
            p.drawText(QRect(0, y, self.width(), fm.lineSpacing()), Qt.AlignLeft | Qt.AlignVCenter, line)
            y += fm.lineSpacing()


class Icon(QLabel):
    """Icône Material dessinée avec la police d'icônes (même taille et même couleur que dans Flet)."""
    def __init__(self, name, size=20, color=TEXT):
        super().__init__()
        self._size = size
        self.setFixedSize(size, size)
        self.setAlignment(Qt.AlignCenter)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.set_icon(name); self.set_color(color)

    def set_icon(self, name): self.setText(chr(ICONS.get(name, 0xE88E)))
    def set_color(self, color):
        self.setStyleSheet(f"color: {color}; background: transparent; font-family: '{_icon_family}'; font-size: {self._size}px;")


# ----------------------------------------------------------------------------------------------- cartes et boutons
class Box(QFrame):
    """Rectangle arrondi (fond, filet, éventuel halo) : tout est dessiné ici, sans feuille de style, pour un rendu identique partout."""
    def __init__(self, bg=None, border=None, radius=0, bw=1, sides=None):
        super().__init__()
        self._bg, self._border, self._radius, self._bw, self._sides = bg, border, radius, bw, sides   # sides : "l", "r", "t", "b" = filet d'un seul côté
        self.setAttribute(Qt.WA_StyledBackground, False)

    def style(self, bg="__keep__", border="__keep__", radius=None):
        if bg != "__keep__": self._bg = bg
        if border != "__keep__": self._border = border
        if radius is not None: self._radius = radius
        self.update()

    def glow(self, color=None, blur=10):
        """Halo léger autour de la boîte (alerte du compteur Brave) ; color=None l'enlève."""
        if color is None:
            self.setGraphicsEffect(None); return
        fx = QGraphicsDropShadowEffect(self)
        c = QColor(color); c.setAlphaF(0.35)
        fx.setBlurRadius(blur * 2); fx.setOffset(0, 0); fx.setColor(c)
        self.setGraphicsEffect(fx)

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        if self._sides:                                              # un seul filet (séparation d'en-tête, de barre latérale…)
            if self._bg: p.fillRect(self.rect(), _qcolor(self._bg))
            p.setPen(QPen(_qcolor(self._border), self._bw))
            w, h = self.width(), self.height()
            for s in self._sides:
                {"l": lambda: p.drawLine(0, 0, 0, h), "r": lambda: p.drawLine(w - 1, 0, w - 1, h),
                 "t": lambda: p.drawLine(0, 0, w, 0), "b": lambda: p.drawLine(0, h - 1, w, h - 1)}[s]()
            return
        if self._border: r = r.adjusted(self._bw / 2, self._bw / 2, -self._bw / 2, -self._bw / 2)
        p.setPen(QPen(_qcolor(self._border), self._bw) if self._border else Qt.NoPen)
        p.setBrush(_qcolor(self._bg) if self._bg else Qt.NoBrush)
        p.drawRoundedRect(r, self._radius, self._radius)


class Clickable(Box):
    """Boîte cliquable : curseur main, léger voile clair au survol (comme l'effet « ink » de Flet)."""
    clicked = Signal()

    def __init__(self, bg=None, border=None, radius=0, bw=1, hover=True):
        super().__init__(bg, border, radius, bw)
        self._hover, self._hovering, self._down = hover, False, False
        self.setCursor(Qt.PointingHandCursor)
        self.setAttribute(Qt.WA_Hover, True)

    def enterEvent(self, e): self._hovering = True; self.update()
    def leaveEvent(self, e): self._hovering = False; self._down = False; self.update()
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton: self._down = True
    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton and self._down and self.rect().contains(e.position().toPoint()) and self.isEnabled():
            self._down = False
            self.clicked.emit()
        self._down = False

    def paintEvent(self, e):
        super().paintEvent(e)
        if self._hover and self._hovering:
            p = QPainter(self)
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen); p.setBrush(QColor(255, 255, 255, 18))
            p.drawRoundedRect(QRectF(self.rect()), self._radius, self._radius)


def row(*items, spacing=8, margins=(0, 0, 0, 0), align=Qt.AlignVCenter):
    """Ligne horizontale ; un entier dans `items` ajoute un espace de cette largeur, None un étirement."""
    w = QWidget(); l = QHBoxLayout(w)
    l.setContentsMargins(*margins); l.setSpacing(spacing)
    for it in items:
        if it is None: l.addStretch(1)
        elif isinstance(it, int): l.addSpacing(it)
        elif getattr(it, "_expand", False): l.addWidget(it, 1)
        else: l.addWidget(it, 0, align)
    if not any(it is None or getattr(it, "_expand", False) for it in items):
        l.addStretch(1)                       # comme une ligne Flet « tight » : les éléments restent collés à gauche
    return w


def column(*items, spacing=8, margins=(0, 0, 0, 0)):
    w = QWidget(); l = QVBoxLayout(w)
    l.setContentsMargins(*margins); l.setSpacing(spacing)
    for it in items: l.addWidget(it)
    return w


class IconButton(Clickable):
    """Bouton rond avec une icône (réglages, menu, épingler, fermer…)."""
    def __init__(self, icon, size=22, color=TEXT_2, box=40, tooltip=""):
        super().__init__(radius=box // 2)
        self.setFixedSize(box, box)
        self._icon = Icon(icon, size, color)
        l = QHBoxLayout(self); l.setContentsMargins(0, 0, 0, 0); l.addWidget(self._icon, 0, Qt.AlignCenter)
        if tooltip: self.setToolTip(tooltip)

    def set_icon(self, name, color=None):
        self._icon.set_icon(name)
        if color: self._icon.set_color(color)


class CircleButton(Clickable):
    """Bouton rond de 48 px de la barre de saisie (trombone, micro, envoi)."""
    def __init__(self, icon, bg=SURFACE_2, size=22, color=ICON_GREY, tooltip=""):
        super().__init__(bg=bg, radius=24)
        self.setFixedSize(48, 48)
        self._icon = Icon(icon, size, color)
        l = QHBoxLayout(self); l.setContentsMargins(0, 0, 0, 0); l.addWidget(self._icon, 0, Qt.AlignCenter)
        if tooltip: self.setToolTip(tooltip)

    def set(self, icon, bg, color):
        self._icon.set_icon(icon); self._icon.set_color(color); self.style(bg=bg)


class Dot(Box):
    def __init__(self, size=8, color=TEXT_2):
        super().__init__(bg=color, radius=size / 2)
        self.setFixedSize(size, size)
    def set_color(self, c): self.style(bg=c)


class Badge(Box):
    """Pastille ronde avec un chiffre (numéro d'une source)."""
    def __init__(self, text, size=18, font=10, bg=BORDER, color=TEXT):
        super().__init__(bg=bg, radius=size / 2)
        self.setFixedSize(size, size)
        l = QHBoxLayout(self); l.setContentsMargins(0, 0, 0, 0)
        l.addWidget(Text(text, font, color, 600, align=Qt.AlignCenter))


class Spinner(QWidget):
    """Anneau de progression qui tourne (attente de réponse, vérification des News IA)."""
    def __init__(self, size=16, stroke=2, color=ACCENT):
        super().__init__()
        self.setFixedSize(size, size)
        self._stroke, self._color, self._angle = stroke, color, 0
        self._timer = QTimer(self); self._timer.timeout.connect(self._step)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)

    def _step(self): self._angle = (self._angle - 8) % 360; self.update()
    def showEvent(self, e): self._timer.start(25)
    def hideEvent(self, e): self._timer.stop()

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        pen = QPen(_qcolor(self._color), self._stroke); pen.setCapStyle(Qt.RoundCap)
        p.setPen(pen)
        m = self._stroke / 2 + 0.5
        p.drawArc(QRectF(m, m, self.width() - 2 * m, self.height() - 2 * m), self._angle * 16, 270 * 16)


class Switch(QWidget):
    """Interrupteur (vert/orange Flet : orange Athena quand il est allumé)."""
    toggled = Signal(bool)

    def __init__(self, value=False):
        super().__init__()
        self._on = bool(value)
        self.setFixedSize(46, 26)
        self.setCursor(Qt.PointingHandCursor)

    def value(self): return self._on
    def setValue(self, v): self._on = bool(v); self.update()
    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._on = not self._on; self.update(); self.toggled.emit(self._on)

    def paintEvent(self, _):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(_qcolor(ACCENT if self._on else SURFACE_2))
        p.drawRoundedRect(QRectF(1, 1, 44, 24), 12, 12)
        p.setBrush(_qcolor(ON_ACCENT if self._on else TEXT_2))
        x = 24 if self._on else 4
        p.drawEllipse(QRectF(x, 4, 18, 18))


class FlowLayout(QLayout):
    """Dispose les éléments en ligne et passe à la ligne suivante quand la place manque (cartes Sources)."""
    def __init__(self, spacing=12):
        super().__init__()
        self._items, self._sp = [], spacing

    def addItem(self, item): self._items.append(item)
    def count(self): return len(self._items)
    def itemAt(self, i): return self._items[i] if 0 <= i < len(self._items) else None
    def takeAt(self, i): return self._items.pop(i) if 0 <= i < len(self._items) else None
    def hasHeightForWidth(self): return True
    def heightForWidth(self, w): return self._do(QRect(0, 0, w, 0), True)
    def setGeometry(self, rect): super().setGeometry(rect); self._do(rect, False)
    def sizeHint(self): return self.minimumSize()
    def expandingDirections(self): return Qt.Orientation(0)
    def minimumSize(self):
        s = QSize()
        for it in self._items: s = s.expandedTo(it.minimumSize())
        return s

    def _do(self, rect, test):
        x, y, line_h = rect.x(), rect.y(), 0
        for it in self._items:
            w, h = it.sizeHint().width(), it.sizeHint().height()
            if x + w > rect.right() + 1 and line_h > 0:
                x, y, line_h = rect.x(), y + line_h + self._sp, 0
            if not test: it.setGeometry(QRect(x, y, w, h))
            x += w + self._sp
            line_h = max(line_h, h)
        return y + line_h - rect.y()
