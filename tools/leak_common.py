"""Gemeinsame Funktionen fuer leak_hashes.py und leak_check.py.

Wichtig: Diese Funktionen geben nie Namen aus. Alle Meldungen, die Namen
betreffen koennten, nennen hoechstens Dateien und Zeilennummern.
"""

import bisect
import hashlib
import html
import re
import unicodedata

MAX_WOERTER = 4
# Mindestlaenge (Buchstaben) fuer die Zusammenschreibung mehrteiliger Eintraege;
# kuerzere Formen fielen zu oft mit gewoehnlichen Woertern zusammen.
MIN_ZUSAMMEN = 6
# Mindestlaenge (Buchstaben) fuer die Genitivform mit -s; bei kuerzeren Eintraegen
# entstuende zu oft ein anderes Wort oder ein anderer Name ("Han" -> "Hans").
MIN_GENITIV = 4
# Formatversion der Hash-Datei. Erhoehen, sobald leak_hashes.py neue Arten von
# Hashes erzeugt, damit leak_check vor aelteren Dateien warnt.
HASH_VERSION = 3
_KOPF_VERSION = re.compile(r"#\s*leak_hashes v([0-9]{1,9})\b")
_HASH = re.compile(r"[0-9a-f]{64}")

# Ein Wort besteht nur aus Buchstaben (keine Ziffern, kein Unterstrich).
_BUCHSTABEN = r"[^\W\d_]+"
# Variante A: Bindestrich- und Apostroph-Verbindungen bleiben ein Wort
# ("Jean-Luc", "O'Brien").
_WORT_VERBUND = re.compile(_BUCHSTABEN + r"(?:['’\-]" + _BUCHSTABEN + r")*")
# Variante B: reine Buchstabenfolgen, zusaetzlich an CamelCase-Grenzen geteilt
# ("npc_MaxMustermann" -> "npc", "Max", "Mustermann").
_WORT_EINFACH = re.compile(_BUCHSTABEN)
# Benachbarte Woerter aus Variante B werden auf alle Arten verbunden, damit
# "jean_luc" oder "JeanLuc" auch den Listeneintrag "Jean-Luc" trifft.
_TRENNER = (" ", "-", "'")
# Typografische Apostrophe und Unicode-Bindestriche -> ASCII (Zeichen fuer
# Zeichen, damit Offsets und Zeilennummern gleich bleiben).
_NACH_ASCII = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u02bc": "'", "\uff07": "'",
    "\u2010": "-", "\u2011": "-", "\ufe63": "-", "\uff0d": "-",
})
# Umschrift fuer Dateinamen und Bezeichner. Nur fuer Listeneintraege (nach
# normalisiere, daher reichen Kleinbuchstaben). Die zweite Fassung deckt
# "JÖRG WEISS" ab: nur ß wird ersetzt, die Umlaute bleiben.
_UMSCHRIFTEN = (
    str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}),
    str.maketrans({"ß": "ss"}),
)
# \uXXXX wie in JSON, C# und GDScript; ein Surrogatpaar zaehlt als ein Zeichen.
_ESCAPE = re.compile(
    r"\\u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][c-fC-F][0-9a-fA-F]{2})|\\u([0-9a-fA-F]{4})"
)
# \n, \r und \t als Zeichenfolge in JSON-, C#- und GDScript-Strings.
_KURZ_ESCAPE = re.compile(r"\\[nrt]")
# XML-/HTML-Zeichenreferenzen (&#228; &#xE4; &auml;), nur mit Semikolon. Die Laenge
# ist begrenzt, weil int() bei sehr langen Ziffernfolgen abbricht.
_REFERENZ = re.compile(r"&(?:#[0-9]{1,32}|#[xX][0-9a-fA-F]{1,32}|[a-zA-Z][a-zA-Z0-9]{0,31});")


def _escape_zeichen(treffer):
    hoch, tief, einzeln = treffer.groups()
    if einzeln is None:
        return chr(0x10000 + ((int(hoch, 16) - 0xD800) << 10) + int(tief, 16) - 0xDC00)
    code = int(einzeln, 16)
    if 0xD800 <= code <= 0xDFFF:
        return "\ufffd"  # einzelnes Surrogat: nicht als UTF-8 kodierbar
    if code == 0x0A:
        return " "  # sonst verschieben sich die Zeilennummern
    return chr(code)


def _referenz_zeichen(treffer):
    # Zeilenumbruch -> Leerzeichen, sonst verschieben sich die Zeilennummern.
    return html.unescape(treffer.group()).replace("\n", " ")


def normalisiere(text):
    """Unicode NFC, Kleinschreibung, Leerraum zu einem Leerzeichen zusammengefasst."""
    text = unicodedata.normalize("NFC", text)
    text = text.lower()
    text = unicodedata.normalize("NFC", text)
    return " ".join(text.split())


def nach_ascii(text):
    """Typografische Apostrophe und Unicode-Bindestriche durch "'" und '-' ersetzen."""
    return text.translate(_NACH_ASCII)


def lies_salt(pfad):
    with open(pfad, "rb") as f:
        salt = f.read().strip()
    if not salt:
        raise ValueError("Salt-Datei ist leer: %s" % pfad)
    return salt


def hash_name(salt, normalisierter_name):
    return hashlib.sha256(salt + normalisierter_name.encode("utf-8")).hexdigest()


def lies_liste(pfad):
    """Liefert (zeilennummer, normalisierter_eintrag) fuer jede nicht-leere,
    nicht auskommentierte Zeile. Eintraege mit typografischen Apostrophen oder
    Bindestrichen kommen zusaetzlich in ASCII-Schreibweise vor, Eintraege mit
    Umlauten oder ß zusaetzlich als ae/oe/ue/ss und nur mit ss (gleiche Zeilennummer).
    Das Original bleibt noetig: U+02BC ist ein Buchstabe, am Wortrand findet
    kandidaten den Namen nur damit, ein "'" gehoert dort nicht zum Wort."""
    eintraege = []
    with open(pfad, encoding="utf-8-sig") as f:
        for nr, zeile in enumerate(f, 1):
            if zeile.lstrip().startswith("#"):
                continue
            norm = normalisiere(zeile)
            if norm:
                fassungen = {norm, nach_ascii(norm)}
                fassungen |= {f.translate(t) for f in fassungen for t in _UMSCHRIFTEN}
                eintraege.extend((nr, fassung) for fassung in sorted(fassungen))
    return eintraege


def lies_hashes(pfad):
    """Liefert (hashes, formatversion); die Version ist None ohne Kopfzeile."""
    hashes = set()
    version = None
    with open(pfad, encoding="utf-8-sig") as f:
        for nr, zeile in enumerate(f, 1):
            zeile = zeile.strip().lower()
            if not zeile or zeile.startswith("#"):
                kopf = _KOPF_VERSION.match(zeile)
                if kopf and version is None:
                    version = int(kopf.group(1))
                continue
            if not _HASH.fullmatch(zeile):
                # Ohne Zeileninhalt: er koennte ein Name im Klartext sein.
                raise ValueError("%s, Zeile %d: kein SHA-256-Hash (64 Hex-Zeichen)" % (pfad, nr))
            hashes.add(zeile)
    return hashes, version


def _zeilenanfaenge(text):
    anfaenge = [0]
    pos = text.find("\n")
    while pos != -1:
        anfaenge.append(pos + 1)
        pos = text.find("\n", pos + 1)
    return anfaenge


def _camel_teile(wort, start):
    """Teilt ein Wort an CamelCase-Grenzen. Liefert (offset, teilwort)."""
    teile = []
    anfang = 0
    for i in range(1, len(wort)):
        vorher, jetzt = wort[i - 1], wort[i]
        naechstes = wort[i + 1] if i + 1 < len(wort) else ""
        if (vorher.islower() and jetzt.isupper()) or (
            vorher.isupper() and jetzt.isupper() and naechstes.islower()
        ):
            teile.append((start + anfang, wort[anfang:i]))
            anfang = i
    teile.append((start + anfang, wort[anfang:]))
    return teile


def _token_folgen(text):
    """Liefert zwei Token-Listen [(offset, wort), ...] fuer die beiden Varianten."""
    verbund = [(m.start(), m.group()) for m in _WORT_VERBUND.finditer(text)]
    einfach = []
    for m in _WORT_EINFACH.finditer(text):
        einfach.extend(_camel_teile(m.group(), m.start()))
    return verbund, einfach


def _fassungen(text):
    """Die zu pruefenden Schreibweisen des Textes, alle mit denselben Zeilen. Anzahl
    und Reihenfolge sind fest, gleiche Fassungen koennen mehrfach vorkommen."""
    text = unicodedata.normalize("NFC", text)
    # NFC erneut: Escapes und Referenzen koennen kombinierende Zeichen ergeben.
    fassungen = [text, unicodedata.normalize("NFC", _ESCAPE.sub(_escape_zeichen, text))]
    # Leerzeichen statt Umbruch, sonst verschieben sich die Zeilennummern.
    fassungen += [_KURZ_ESCAPE.sub(" ", t) for t in fassungen]
    fassungen += [unicodedata.normalize("NFC", _REFERENZ.sub(_referenz_zeichen, t)) for t in fassungen]
    return [v for t in fassungen for v in (t, nach_ascii(t))]


def kandidaten(text, max_woerter=MAX_WOERTER):
    """Liefert die Menge (zeile, normalisierte_wortfolge) aller Wortfolgen aus
    1 bis max_woerter Woertern. Wortfolgen duerfen ueber Zeilenumbrueche gehen;
    gemeldet wird die Zeile des ersten Wortes.

    Reine Buchstabenfolgen werden mit Leerzeichen, '-' und "'" verbunden.
    Typografische Apostrophe und Bindestriche werden zusaetzlich zur
    Originalschreibweise auch als ASCII geprueft. Ebenso wird der Text mit
    aufgeloesten \\uXXXX-Escapes, mit \\n, \\r und \\t als Leerzeichen und/oder mit
    aufgeloesten XML-/HTML-Zeichenreferenzen zusaetzlich zum Original geprueft."""
    return set(iter_kandidaten(text, max_woerter))


def iter_kandidaten(text, max_woerter=MAX_WOERTER, uebertrag=None, erste=1):
    """Wie kandidaten, aber einzeln erzeugt, damit nicht alle Wortfolgen
    gleichzeitig im Speicher liegen. Paare koennen mehrfach vorkommen.

    Fuer die blockweise Pruefung: erste ist die Zeilennummer des Textanfangs.
    uebertrag (anfangs {}) nimmt je Schreibweise die letzten max_woerter - 1
    Woerter auf; der naechste Aufruf setzt damit die Wortfolgen fort."""
    uebertrag = {} if uebertrag is None else uebertrag
    zerlegt, erledigt = {}, set()
    for nr, variante in enumerate(_fassungen(text)):
        if variante not in zerlegt:
            # Offsets gelten nur innerhalb der jeweiligen Variante.
            anfaenge = _zeilenanfaenge(variante)
            # Einmal je Wort normalisieren statt je Wortfolge (Laufzeit).
            zerlegt[variante] = [
                ([erste - 1 + bisect.bisect_right(anfaenge, o) for o, _ in tokens],
                 [normalisiere(w) for _, w in tokens])
                for tokens in _token_folgen(variante)
            ]
        for art, trenner in enumerate(((" ",), _TRENNER)):
            vorher_zeilen, vorher_woerter = uebertrag.get((nr, art), ((), ()))
            zeilen = [*vorher_zeilen, *zerlegt[variante][art][0]]
            woerter = [*vorher_woerter, *zerlegt[variante][art][1]]
            rest = max(0, len(woerter) - max_woerter + 1)
            uebertrag[nr, art] = (tuple(zeilen[rest:]), tuple(woerter[rest:]))
            schluessel = (art, variante, vorher_zeilen, vorher_woerter)
            if schluessel in erledigt:
                continue
            erledigt.add(schluessel)
            for i, zeile in enumerate(zeilen):
                folgen = [woerter[i]]
                yield zeile, woerter[i]
                for wort in woerter[i + 1:i + max_woerter]:
                    folgen = [f + t + wort for f in folgen for t in trenner]
                    for folge in folgen:
                        yield zeile, folge


def ist_auffindbar(normalisierter_name):
    """Prueft, ob leak_check diesen Namen ueberhaupt finden kann."""
    return any(k == normalisierter_name for _, k in iter_kandidaten(normalisierter_name))


def nicht_auffindbare_zeilen(eintraege):
    """Sortierte Zeilennummern aus lies_liste, in denen leak_check keine
    Schreibweise finden kann; eine auffindbare je Zeile genuegt."""
    auffindbar = {nr for nr, name in eintraege if ist_auffindbar(name)}
    return sorted({nr for nr, _ in eintraege} - auffindbar)


def mit_zusammenschreibung(namen):
    """Liefert die normalisierten Namen und zu jedem mehrteiligen zusaetzlich die
    Form ohne Leerzeichen, Bindestriche und Apostrophe ("max mustermann" ->
    "maxmustermann"), sofern sie mindestens MIN_ZUSAMMEN Buchstaben hat und
    leak_check sie finden kann."""
    ergebnis = set(namen)
    for name in list(ergebnis):
        zusammen = re.sub(r"[ '\-]", "", name.translate(_NACH_ASCII))
        if zusammen != name and len(zusammen) >= MIN_ZUSAMMEN and ist_auffindbar(zusammen):
            ergebnis.add(zusammen)
    return ergebnis


def mit_genitiv(namen):
    """Liefert die normalisierten Namen und dazu die deutsche Genitivform mit -s
    ("max mustermann" -> "max mustermanns"), sofern der Name mindestens
    MIN_GENITIV Buchstaben hat, nicht auf s, ß, x oder z endet und leak_check
    die Form finden kann. Nach mit_zusammenschreibung anwenden, damit auch
    "maxmustermanns" entsteht."""
    ergebnis = set(namen)
    for name in list(ergebnis):
        if (sum(z.isalpha() for z in name) >= MIN_GENITIV and name[-1].isalpha()
                and name[-1] not in "sßxz" and ist_auffindbar(name + "s")):
            ergebnis.add(name + "s")
    return ergebnis
