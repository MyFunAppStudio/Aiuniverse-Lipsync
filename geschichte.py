# -*- coding: utf-8 -*-
"""Geschichte rein, Szenen raus.

Stefan fuegt seinen Text ein. Dieses Modul zerlegt ihn in Szenen und
erzeugt zu jeder Szene ein Bild - mit fester Figur, wenn eine gewaehlt ist.
Danach liegt alles im ganz normalen Szenen-Editor und wird vom selben
Renderer gebaut wie alles andere.
"""
import os
import re
import time

BASIS = os.path.dirname(os.path.abspath(__file__))

ENDE = re.compile(r"(?<=[.!?…])\s+")
KURZ = 5        # weniger Woerter -> mit dem Nachbarn zusammen, wenn es passt
LANG = 16       # mehr Woerter -> am Komma teilen
VOLL = 14       # so lang darf eine Szene nach dem Zusammenlegen hoechstens sein

STILE = [["", "ohne Vorgabe"],
         ["maerchen", "Maerchen, warm gemalt"],
         ["comic", "Comic, klare Linien"],
         ["foto", "fotorealistisch"],
         ["3d", "3D, weich beleuchtet"],
         ["aquarell", "Aquarell"],
         ["dunkel", "dunkel und stimmungsvoll"]]
STIL_TEXT = {
    "maerchen": "Kinderbuch-Illustration, warme Farben, weiches Licht, gemalt",
    "comic": "Comic-Illustration, klare schwarze Linien, kraeftige Flaechen",
    "foto": "fotorealistisch, natuerliches Licht, scharfe Tiefenschaerfe",
    "3d": "3D-Render, weiche Beleuchtung, freundliche Formen",
    "aquarell": "Aquarell, weiche Raender, helles Papier",
    "dunkel": "dunkle Stimmung, harter Schatten, kuehles Licht",
}


def _woerter(s):
    return [w for w in re.split(r"\s+", (s or "").strip()) if w]


KLAMMER = re.compile(r"\(([^()]{2,}?)\)", re.S)


def _sauber(s):
    return " ".join((s or "").split())


def zerlege(text, hoechstens=40):
    """Macht aus einem Text eine Liste von Szenen.

    Drei Stufen, von ausdruecklich zu bequem:
    1. Klammern bestimmen die Szenen, wenn welche gesetzt sind
    2. sonst trennen Leerzeilen die Szenen
    3. sonst wird Satz fuer Satz zerlegt, wie frueher
    """
    ganz = (text or "").replace("\r", "")

    gruppen = [_sauber(g) for g in KLAMMER.findall(ganz)]
    gruppen = [g for g in gruppen if g]
    # Eine einzelne Klammer ist eine Szene. Frueher wurden erst zwei
    # anerkannt, und die eine wurde an Kommas und Punkten zerrissen -
    # der Bildtext wurde dabei zu eigenen Szenen.
    if gruppen:
        return _in_den_clip(gruppen, hoechstens)

    bloecke = [_sauber(b) for b in re.split(r"\n[ \t]*\n", ganz)]
    bloecke = [b for b in bloecke if b]
    if len(bloecke) >= 2:
        return _in_den_clip(bloecke, hoechstens)

    roh = [s.strip() for s in ENDE.split(ganz) if s.strip()]
    # Absatzumbrueche trennen ebenfalls
    teile = []
    for s in roh:
        for t in re.split(r"\n{2,}", s):
            t = " ".join(t.split())
            if t:
                teile.append(t)

    # zu lange Saetze am Komma teilen
    mittel = []
    for s in teile:
        if len(_woerter(s)) <= LANG:
            mittel.append(s)
            continue
        stuecke = [x.strip() for x in re.split(r",\s+", s) if x.strip()]
        if len(stuecke) < 2:
            mittel.append(s)
            continue
        puffer = ""
        for st in stuecke:
            kandidat = (puffer + ", " + st).strip(", ") if puffer else st
            if len(_woerter(kandidat)) > LANG and puffer:
                mittel.append(puffer)
                puffer = st
            else:
                puffer = kandidat
        if puffer:
            mittel.append(puffer)

    # zu kurze Saetze anhaengen, aber nur solange die Szene nicht zu voll wird
    raus = []
    for s in mittel:
        kurz = len(_woerter(s)) < KURZ
        if raus and kurz and len(_woerter(raus[-1])) + len(_woerter(s)) <= VOLL:
            raus[-1] = raus[-1] + " " + s
        else:
            raus.append(s)
    # und falls der erste zu kurz blieb
    if len(raus) > 1 and len(_woerter(raus[0])) < KURZ \
            and len(_woerter(raus[0])) + len(_woerter(raus[1])) <= VOLL:
        raus[1] = raus[0] + " " + raus[1]
        raus.pop(0)
    return _in_den_clip(raus, hoechstens)


_CLIP_ECKIG = re.compile(r"\[([^\[\]]*)\]")
_CLIP_NAME = re.compile(r"^([^:]{1,24}):\s*")


def _in_den_clip(szenen, hoechstens):
    """Jede Szene muss in 15 Sekunden gesprochen sein.

    Was darüber liegt, wird die nächste Szene, mit demselben Bild.
    """
    raus = []
    for s in szenen:
        raus.extend(_clip_stueck(s))
        if len(raus) >= hoechstens:
            break
    return raus[:hoechstens]


def _clip_stueck(satz, grenze=36):
    """Eine Klammer bleibt eine Szene, solange sie in 15 Sekunden passt.

    36 Woerter sind knapp unter 15 Sekunden. Frueher wurden bei 22 Woertern
    und bei zwei Sprechern aus 3 Szenen 6. Mehrere Namen in einer Klammer
    bleiben zusammen.
    """
    ganz = str(satz or "")
    klammern = [k.strip() for k in _CLIP_ECKIG.findall(ganz) if k.strip()]
    rest = _CLIP_ECKIG.sub(" ", ganz)
    auf = rest.find("[")
    if auf >= 0:
        rest = rest[:auf]
    rest = " ".join(rest.split())
    anhang = "".join(" [%s]" % k for k in klammern)
    if len(rest.split()) <= grenze:
        return [(rest + anhang).strip() or ganz]
    # Nicht in eine weitere Szene schneiden. Sonst werden aus 2 Szenen 3,
    # und das Bild des Ereignisses geht dabei verloren.
    return [(rest + anhang).strip() or ganz]


def bildprompt(satz, stil="", figur_name="", zusatz=""):
    """Baut aus einem Erzaehlsatz eine Bildbeschreibung."""
    teile = []
    # eckige Klammern fallen weg, ihr Inhalt bleibt als Beschreibung stehen
    s = " ".join(str(satz or "").replace("[", " ").replace("]", " ").split())
    if figur_name:
        teile.append("%s in dieser Szene: %s" % (figur_name, s))
    else:
        teile.append(s)
    st = STIL_TEXT.get((stil or "").strip().lower())
    if st:
        teile.append(st)
    if (zusatz or "").strip():
        teile.append(zusatz.strip())
    teile.append("keine Schrift im Bild, kein Text, kein Wasserzeichen")
    return ", ".join(teile)


TRENNER = re.compile(r"^[ \t]*#{3,}[ \t]*$", re.M)


def teile_trennen(text):
    """Zerlegt eine Serie an den ###-Zeilen in einzelne Teile."""
    roh = TRENNER.split(text or "")
    return [x.strip() for x in roh if x and x.strip()]


def ist_trenner(satz):
    """Eine Szene, die nur aus ### besteht, ist keine Szene sondern eine Naht."""
    s = (satz or "").strip()
    return bool(s) and set(s) == {"#"} and len(s) >= 3


def aus_paket(paket):
    """Macht aus dem Paket der Text-KI einen Text in Klammerschreibweise.

    Die Text-KI liefert je Szene einen gesprochenen Satz und eine
    Bildbeschreibung. Der Satz kommt in runde Klammern, die Bildbeschreibung
    als Regieanweisung in eckige. Damit ist der Text sofort brauchbar.
    """
    p = paket or {}
    paare = []
    szenen = p.get("szenen") or []
    if szenen:
        for s in szenen:
            if isinstance(s, dict):
                paare.append((_sauber(s.get("text") or ""), _sauber(s.get("bild") or "")))
    else:
        # Rettungsweg: nur skript und bild_prompts gekommen
        saetze = [x for x in ENDE.split(_sauber(p.get("skript") or "")) if x.strip()]
        bildliste = [str(x) for x in (p.get("bild_prompts") or [])]
        for i, satz in enumerate(saetze):
            paare.append((_sauber(satz),
                          _sauber(bildliste[i]) if i < len(bildliste) else ""))
    zeilen = []
    for satz, bild in paare:
        if not satz:
            continue
        if ist_trenner(satz):
            zeilen.append("###")
            continue
        zeilen.append("(%s%s)" % (satz, (" [%s]" % bild) if bild else ""))
    return "\n\n".join(zeilen)


def vorschlag(kanal, thema=""):
    """Laesst die Text-KI schreiben. Gibt den fertigen Text zurueck, nichts wird gespeichert."""
    try:
        import text_generator
    except Exception as e:
        return {"ok": False, "fehler": "Text-Generator nicht nutzbar: %s" % e}
    try:
        paket = text_generator.erzeuge_paket(kanal, (thema or "").strip() or None)
    except Exception as e:
        return {"ok": False, "fehler": str(e)[:300]}
    text = aus_paket(paket)
    if not text:
        return {"ok": False, "fehler": "Die Text-KI hat nichts Brauchbares geliefert"}
    teile = teile_trennen(text)
    return {"ok": True, "text": text,
            "titel": (paket or {}).get("titel") or "",
            "teile": len(teile),
            "szenen": len(zerlege(text))}


def _bild_passt(kanal, pfad, gesprochen):
    """Vor dem Video: zeigt das Bild diesen Satz, oder wird es noch einmal gemalt."""
    import base64
    import json
    import urllib.request
    import bilder
    try:
        key = bilder._xai_key(kanal)
    except Exception:
        return True
    if not isinstance(key, str) or not key or not os.path.exists(pfad):
        return True
    try:
        with open(pfad, "rb") as f:
            roh = base64.b64encode(f.read()).decode("ascii")
    except Exception:
        return True
    if (kanal or {}).get("frei_erfunden"):
        frage = (
            "Ist eine ganze Person, eine Frau oder ein Nachthemd das Hauptmotiv? "
            "Nur Haende zaehlen nicht als Person. Antworte nur JA oder NEIN."
        )
    else:
        frage = (
            "Satz: %s\n"
            "Zeigt das Bild genau diesen Moment, am richtigen Ort, ohne erfundene "
            "Landschaft und ohne Gegenstand, den der Satz nicht nennt? "
            "Nein, wenn es der Moment davor oder danach ist. "
            "Antworte nur JA oder NEIN."
            % (gesprochen or "")[:500]
        )
    daten = json.dumps({
        "model": "grok-4-1-fast-non-reasoning",
        "temperature": 0,
        "max_tokens": 20,
        "messages": [{"role": "user", "content": [
            {"type": "text", "text": frage},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64," + roh}},
        ]}],
    }).encode("utf-8")
    anfrage = urllib.request.Request(
        "https://api.x.ai/v1/chat/completions",
        data=daten,
        headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(anfrage, timeout=60) as r:
            antwort = json.loads(r.read().decode("utf-8"))
        text = (((antwort.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    except Exception as e:
        print("[Bild] Pruefung uebersprungen:", e)
        return True
    urteil = " ".join(str(text).split()).strip()
    print("[Bild] Pruefung: %s" % urteil[:80])
    if (kanal or {}).get("frei_erfunden"):
        return not urteil.upper().startswith("JA")
    return not urteil.upper().startswith("NEIN")


def aufbauen(kanal, text, melde=None):
    """Zerlegt den Text, erzeugt die Bilder, legt die Szenen an.

    melde(nr, gesamt, zustand) wird bei jedem Schritt gerufen, falls gegeben.
    Gibt eine Zusammenfassung zurueck.
    """
    import bilder
    import szenen

    saetze = zerlege(text)
    if not saetze:
        return {"ok": False, "fehler": "Kein Text erkannt"}

    ok, grund = bilder.bereit(kanal)
    if not ok:
        return {"ok": False, "fehler": grund}

    figur = (kanal.get("geschichte_figur") or "").strip()
    referenz = bilder.figur_referenz(kanal, figur) if figur else None
    if figur and not referenz:
        print("[Geschichte] Figur '%s' hat kein Bild - wird ohne Vorlage erzeugt" % figur)
    kann, _feld = bilder.kann_figur(kanal)
    if referenz and not kann:
        print("[Geschichte] Das Bildmodell nimmt keine Vorlage. "
              "Fuer gleiche Figur in jeder Szene ein Modell wie "
              "fal-ai/instant-character eintragen.")

    stil = kanal.get("geschichte_stil") or ""
    zusatz = kanal.get("stil_zusatz") or ""
    seite = kanal.get("format") or "9:16"
    ordner = szenen.ordner(kanal)
    os.makedirs(ordner, exist_ok=True)

    # alte Szenen weg, damit nichts durcheinander geht
    d = szenen.laden(kanal)
    d["szenen"] = []
    d["titelbild"] = ""
    szenen.speichern(kanal, d)

    gemacht, fehlend = 0, 0
    stempel = time.strftime("%H%M%S")
    vorher = ""
    letzte_art = ""
    for i, satz in enumerate(saetze):
        if melde:
            melde(i + 1, len(saetze), "Bild %d von %d" % (i + 1, len(saetze)))
        name = "gs_%s_%02d.png" % (stempel, i + 1)
        ziel = os.path.join(ordner, name)
        gesprochen = " ".join(satz.split("[")[0].split())
        art = _shot_wechseln(satz, gesprochen, letzte_art)
        prompt = flux_anweisung(
            kanal, satz, stil=stil, zusatz=zusatz, vorher=vorher, art_fest=art)
        print("[Bild] Szene %d malt: %s" % (i + 1, " ".join(prompt.split())[:140]))
        p = bilder.erzeuge(kanal, prompt, ziel,
                           referenz=referenz, seite=seite)
        if not p:
            print("[Bild] Szene %d noch einmal, gleiche Beschreibung" % (i + 1))
            p = bilder.erzeuge(kanal, prompt, ziel, referenz=None, seite=seite)
        if p and not _bild_passt(kanal, ziel, gesprochen):
            print("[Bild] Szene %d zeigt nicht den Satz, male sie neu" % (i + 1))
            if kanal.get("frei_erfunden"):
                nochmal = (
                    "Vertical 9:16 expressionist horror illustration, not a photograph. "
                    "No person, no woman, no face, no body, no nightgown. "
                    "Only the object or the place, huge, one poisonous color on black. "
                    + _erfunden_sicht(gesprochen))
            else:
                nochmal = (prompt + " Wrong picture rejected. Show only this moment "
                           "and this place, nothing added: " + gesprochen)
            p = bilder.erzeuge(kanal, nochmal, ziel, referenz=referenz, seite=seite)
        if not p:
            fehlend += 1
            print("[Geschichte] Szene %d ohne Bild uebersprungen" % (i + 1))
            continue
        szenen.hinzufuegen(kanal, name, satz)
        vorher = " ".join(satz.split("[")[0].split())[:160]
        letzte_art = art
        if figur:
            d = szenen.laden(kanal)
            if d["szenen"]:
                d["szenen"][-1]["figur"] = ""      # Figur steckt im Bild, nicht als Aufkleber
                szenen.speichern(kanal, d)
        gemacht += 1

    return {"ok": gemacht > 0, "szenen": gemacht, "ohne_bild": fehlend,
            "saetze": len(saetze),
            "kosten": round(gemacht * bilder.preis_je_bild(kanal), 3)}


# ---------- Nachtrag p35: leeres Themenfeld ----------
# Wer nichts eintippt, will nicht nachdenken muessen. Dann nimmt der
# Schreibknopf das naechste Thema aus der Themenliste des Kanals. Erst wenn
# auch die leer ist, denkt sich die Text-KI selbst etwas aus.

_p35_vorschlag_alt = vorschlag


def vorschlag(kanal, thema=""):
    """Wie bisher, aber mit Thema aus der Liste wenn keins mitkommt."""
    gewaehlt = (thema or "").strip()
    aus_liste = False
    if not gewaehlt:
        try:
            import themen
            gewaehlt = (themen.naechstes(kanal) or "").strip()
            aus_liste = bool(gewaehlt)
        except Exception:
            gewaehlt = ""
    antwort = _p35_vorschlag_alt(kanal, gewaehlt)
    if isinstance(antwort, dict) and antwort.get("ok") and gewaehlt:
        antwort["thema"] = gewaehlt
        antwort["thema_aus_liste"] = aus_liste
    return antwort


# ---------- Nachtrag p84: Bildprompt aus der BILD-Klammer ----------

import re as _p84_re

P84_GANZ = _p84_re.compile(r"\[([^\[\]]{1,2000})\]", _p84_re.S)
P84_OFFEN = _p84_re.compile(r"\[([^\[\]]{1,2000})$", _p84_re.S)
P84_BILD = _p84_re.compile(r"^BILD\s*[:\-]\s*", _p84_re.I)
P84_BEWEG = _p84_re.compile(r"^BEWEGUNG\s*[:\-]\s*", _p84_re.I)

P84_SAUBER = ("keine Schrift im Bild, kein Text, keine Buchstaben, "
              "keine Zahlen, kein Logo, kein Wasserzeichen")


def _p84_klammern(satz):
    """Zerlegt eine Szene in Satz, Bildteile, Bewegungsteile, Namenlose.

    Die fehlende schliessende Klammer wird mitgenommen - die Text-KI
    vergisst sie regelmaessig, und dann stand der halbe Kamerabefehl im
    Bildprompt.
    """
    ganz = str(satz or "")
    roh = [x for x in P84_GANZ.findall(ganz) if x and x.strip()]
    rest = P84_GANZ.sub(" ", ganz)

    offen = P84_OFFEN.search(rest)
    if offen:
        if offen.group(1).strip():
            roh.append(offen.group(1))
        rest = rest[:offen.start()]
    rest = " ".join(rest.replace("[", " ").replace("]", " ").split())

    bild, beweg, ohne = [], [], []
    for x in roh:
        x = " ".join(x.split())
        if P84_BILD.match(x):
            w = P84_BILD.sub("", x).strip()
            if w:
                bild.append(w)
        elif P84_BEWEG.match(x):
            w = P84_BEWEG.sub("", x).strip()
            if w:
                beweg.append(w)
        else:
            ohne.append(x)
    return rest, bild, beweg, ohne


def _platte(kanal):
    """Nur wenn ein Avatar im Video steht, bleibt unten links die Platte frei."""
    try:
        import darsteller
        return bool(darsteller.besetzung(kanal))
    except Exception:
        return False


def _zusatz_tauglich(zusatz):
    """Der alte fotorealistische Anker macht jedes Bild steril."""
    z = (zusatz or "").strip()
    niedrig = z.lower()
    if niedrig.startswith("photorealistic cinematic still"):
        z = (
            "cinematic painted frame, not a photograph, not a sterile studio, "
            "rich color, hard light and deep shadow, texture you can feel, "
            "the subject large and alive, no flat gray, no catalog lighting, "
            "no text, no letters, no numbers")
        niedrig = z.lower()
    if "people charging" in niedrig or "firing or riding" in niedrig:
        return ""
    z = _p84_re.sub(
        r"(?i)\b(wide establishing shot|establishing shot|wide shot|close-up|close up)\b,?",
        "", z)
    return " ".join(z.split()).strip(" ,")


_META_SATZ = _p84_re.compile(
    r"(genau der moment|genau dieser moment|nur belegte|historisch|"
    r"keine späteren|keine spaeteren|ohne spätere|ohne spaetere|"
    r"ohne moderne|keine erfindung|streng nach|"
    r"wie in der überlieferung|wie in der ueberlieferung|"
    r"wie homer|homer es beschreibt|"
    r"ohne jede spätere|oder gewalt|"
    r"natürliche elemente|natuerliche elemente|"
    r"spätere zutat|spaetere zutat|späteren erfindung|spaeteren erfindung)",
    _p84_re.I)


def _bild_nur_kamera(text):
    """Ins Bild gehoert nur, was die Kamera sieht. Keine Anweisung an die KI."""
    roh = " ".join(str(text or "").split())
    if not roh:
        return ""
    teile = _p84_re.split(r"(?<=[.!?])\s+", roh)
    behalten = [t.strip() for t in teile if t.strip() and not _META_SATZ.search(t)]
    return " ".join(behalten).strip()


_ECKE = _p84_re.compile(
    r"(?i)(in der unteren\s+\w+\s+ecke[^.]{0,400}\.)|"
    r"([^.]{0,80}voll sichtbar von kopf[^.]{0,200}\.)|"
    r"([^.]{0,40}stein\s*platte[^.]{0,80}\.)|"
    r"([^.]{0,40}kn[oö]chel[^.]{0,80}\.)|"
    r"([^.]{0,20}dunkelblaue[n]? bluse[^.]{0,80}\.)")


def _ohne_praesentator(text):
    """Die Frau auf der Platte steht in alten Bildtexten. Gemalt wird sie nicht."""
    t = _ECKE.sub(" ", text or "")
    return " ".join(t.split()).strip(" ,.")


_STEIN = _p84_re.compile(
    r"(?i)\b(stein\s*platte|steinplatte|podest|felsblock|fels|boulder|"
    r"kn[oö]chel\s*hoch|unten links eine flache)[^.,]{0,40}")


def _ohne_stein(text):
    return " ".join(_STEIN.sub(" ", text or "").split()).strip(" ,.")


def _flux_vorspann(text):
    """Nur ein Schiff malen, wenn der Satz eines nennt. Eine Explosion ist keines."""
    t = (text or "").lower()
    schiff = any(w in t for w in ("schiff", "flotte", "hafen", "dampfer"))
    if schiff and any(w in t for w in ("ramm", "bug", "kollid", "stoss", "stoß")):
        return ("TWO ships colliding in a narrow harbor, the bow of one steamship "
                "smashing into the hull of the other freighter, both hulls large "
                "and close, sparks at the impact, brick warehouses and wooden "
                "cranes on the quay behind, not one ship, not a distant liner")
    if schiff and any(w in t for w in ("explod", "feuerball", "druckwelle", "blast")):
        return ("a munitions ship exploding in a narrow harbor, a huge white "
                "fireball rising from the ship, a shockwave snapping wooden roofs "
                "and blowing out windows, the ship still visible as the source, "
                "no blood, no severed head")
    return ("the event in this description, large enough to recognize, "
            "not a distant view, no ship, no fleet, no harbor "
            "unless the text names them")


def bildprompt(satz, stil="", figur_name="", zusatz="", mit_platte=False):
    """Nur der Moment dieser Szene. Keine Steinplatte, die wird zum Felsblock."""
    rest, bild, _beweg, ohne = _p84_klammern(satz)
    kern = _ohne_stein(", ".join(bild) or ", ".join(ohne) or rest)
    gesprochen = _ohne_stein(rest)
    if not kern.strip():
        kern = gesprochen
    teile = [_flux_vorspann(kern + " " + gesprochen)]
    st = STIL_TEXT.get((stil or "").strip().lower())
    if st:
        teile.append(st)
    extra = _zusatz_tauglich(zusatz)
    if extra:
        teile.append(extra)
    teile.append(P84_SAUBER)
    teile.append(
        "Only the one action named below. No second event in the same frame. "
        "No person standing in the foreground looking at the camera. "
        "No pedestal, no stone slab, no boulder. "
        "No text, no letters, no numbers, no logo, no watermark.")
    if gesprochen and gesprochen != kern:
        teile.append(gesprochen)
    if kern:
        teile.append(kern)
    return ", ".join(x for x in teile if x)


_MEDIUM = _p84_re.compile(
    r"^(medium shot at eye level|medium shot|halbtotale|wide shot|establishing shot)\s*,?\s*",
    _p84_re.I)


_KAMERA_PRE = _p84_re.compile(r"^(weit|person|nah)\s*[:.\-]\s*", _p84_re.I)
_NAH_WORT = _p84_re.compile(
    r"\b(feuer\w*|kanone\w*|ramm\w*|enter\w*|entert\w*|nahk[aä]mpf\w*|"
    r"k[aä]mpf\w*|erschlug|stuerzte|stürzte|stuerzt|stürzt|sprang\w*|springt|"
    r"schoss|schies\w*|schie\w*|schl[aä]gt|schlaegt|l[aä]uft|faellt|fällt|"
    r"rudert|zieht|wirft|ertrink\w*|reisst|reißt|packt|greift|rennt|steigt|"
    r"sinkt|wirft|taucht|schwimmt|stoesst|stößt|bricht|reitet)\b",
    _p84_re.I)
_SATZANFANG = {
    "die", "der", "das", "den", "dem", "des", "ein", "eine", "einer",
    "einem", "einen", "an", "am", "im", "in", "auf", "aus", "bei", "bis",
    "nach", "vor", "mit", "von", "zu", "zum", "zur", "kurz", "doch", "als",
    "viele", "wenige", "dort", "hier", "dann", "darauf", "danach",
    "spater", "später", "spaeter", "schliesslich", "schließlich", "waehrend",
    "während", "ueber", "über", "seine", "ihre", "so", "und", "aber",
    "denn", "weil", "dass", "heute", "gestern", "morgen", "alle", "beide",
}


def _kamera(kern, gesprochen):
    """Weit, Person oder Nah. Das erste Wort der Bildbeschreibung gewinnt."""
    text = (kern or "").strip()
    m = _KAMERA_PRE.match(text)
    if m:
        return m.group(1).lower(), text[m.end():].strip(" ,.")
    rede = " ".join((gesprochen or "").split())
    erst = rede.split(" ", 1)[0].strip(".,;:!?\"'").lower() if rede else ""
    if erst and erst not in _SATZANFANG and rede[:1].isupper() and len(erst) > 2:
        return "person", text
    if _NAH_WORT.search(rede) or _NAH_WORT.search(text):
        return "nah", text
    return "weit", text


def _kamera_satz(art):
    if art == "person":
        return (
            "Vertical 9:16 photograph, medium shot. "
            "The named person is large enough to recognize, in the middle of the event, "
            "doing this exact action. Not a portrait filling the frame, not a tiny figure in a corner. "
            "Costume and the place stay readable behind them. ")
    if art == "nah":
        return (
            "Vertical 9:16 photograph, close view of the one thing doing the action. "
            "Hands, rope, oar, weapon or the object in the sentence fill the frame. "
            "Not a full man standing at a post. Not the same overview as the last shot. "
            "Not a face filling the frame. ")
    return (
        "Vertical 9:16 photograph, wide shot. "
        "The thing this moment is about fills the frame and is unmistakable. "
        "Only what this sentence names. "
        "Do not add a ship, a fleet, a harbor, a mountain, or a crowd from another story. "
        "Not a face filling the frame. ")


def _shot_wechseln(satz, gesprochen, letzte_art):
    """Dieselbe Entfernung nicht zweimal hintereinander. Sonst sehen fuenf Szenen gleich aus."""
    rest, bild, _beweg, ohne = _p84_klammern(satz or "")
    kern = _bild_nur_kamera(_ohne_praesentator(_ohne_stein(", ".join(bild) or ", ".join(ohne) or "")))
    art, _kern = _kamera(kern, gesprochen or rest)
    if art == (letzte_art or ""):
        art = "nah" if letzte_art != "nah" else "person"
    return art


_ERFUNDEN_PERSON = {
    "frau", "frauen", "mädchen", "maedchen", "madchen", "mann", "männer", "maenner",
    "sie", "ihr", "ihre", "ihrem", "ihren", "nachthemd", "nachthemds", "kleid",
    "hemd", "nachthemd",
}


def _erfunden_sicht(text):
    """Was die Augen sehen. Keine Person, die fuer den Erzaehler im Bild steht."""
    woerter = []
    for w in (text or "").split():
        nackt = w.strip(".,;:!?\"'«»“”()[]").lower()
        if nackt in _ERFUNDEN_PERSON:
            continue
        woerter.append(w.strip())
    return " ".join(woerter)[:320]


def grok_bild_anweisung(kanal, satz, gesprochen="", stil="", zusatz="", vorher="", art_fest=""):
    """Die volle Szenenbeschreibung. Die Einstellung wechselt mit dem Satz."""
    rest, bild, _beweg, ohne = _p84_klammern(satz or "")
    kern = _bild_nur_kamera(_ohne_praesentator(_ohne_stein(", ".join(bild) or ", ".join(ohne) or "")))
    kern = _MEDIUM.sub("", kern).strip(" ,.")
    if not kern:
        kern = _MEDIUM.sub("", _ohne_praesentator(_ohne_stein(rest))).strip(" ,.")
    if not kern:
        kern = _MEDIUM.sub("", _ohne_praesentator(_ohne_stein(gesprochen or ""))).strip(" ,.")
    art, kern = _kamera(kern, gesprochen or rest)
    if art_fest in ("nah", "person", "weit"):
        art = art_fest
    look = STIL_TEXT.get((stil or "").strip().lower()) or (
        "cinematic painted frame, not a photograph, rich color, "
        "hard light and deep shadow, textured, alive")
    extra = _zusatz_tauglich(zusatz)
    aktion = " ".join((gesprochen or rest or "").split())
    if kern and _p84_re.search(r"\b(liegt|liegen|hängt|haengt)\b", kern, _p84_re.I):
        if aktion and aktion not in kern:
            kern = aktion + ". " + kern
    anders = ""
    if vorher:
        anders = (
            "A different photograph, not a copy of the last one. "
            "The last photograph already showed: " + vorher + ". "
            "Different distance and a different thing in the foreground. "
            "Do not repeat that pose or that framing. ")
    if (kanal or {}).get("frei_erfunden"):
        wechsel = ""
        if vorher:
            wechsel = (
                "A different frame, not a copy of the last one. "
                "The last one already showed: " + vorher + ". "
                "Different angle and a different thing huge in front. ")
        teile = [
            wechsel
            + "Vertical 9:16 expressionist horror illustration, not a photograph. "
            "The camera is the narrator's eyes. Draw only what those eyes see. "
            "Do not draw a woman, a nightgown, or any person standing in for the narrator. "
            "The narrator's own body appears only as hands, if the sentence says they touch something. "
            "The one thing named in this sentence is huge and close. "
            "Not the same hole from the same angle as the last picture. "
            "A smell is the rotten thing itself, not a person holding their nose. "
            "Invisible fingers are the mark on the skin, not a woman touching her neck. "
            "One poisonous color against black. "
            "No blood, no corpse, no severed head, no gore. "
            "No readable text, no letters, no numbers, no logo, no watermark.",
        ]
        if kern:
            kern = _erfunden_sicht(kern)
        sicht = _erfunden_sicht(aktion)
        if kern:
            teile.append(kern)
        elif sicht:
            teile.append(sicht)
        return " ".join(x for x in teile if x)
    teile = [
        anders
        + _kamera_satz(art)
        + "No person standing in a corner, no woman or man on a stone slab, no pedestal. "
        "Each person appears once. Do not duplicate the same face. "
        "Render exactly the verb of the sentence and nothing else. "
        "This moment only, not the next moment and not the one before. "
        "Do not add a place, an object or a color the sentence does not name. "
        "If he gives a signal, the flag goes up. If he drowns, he is in the water, going under. "
        "If he dies, he is falling, not a corpse lying as the picture. "
        "No blood as the subject, no severed head, no mutilation, no corpse as the subject. "
        "A fight shows the people and the weapons, not blood. "
        "Do not invent a telescope, a wheeled cannon, a ship, a fleet, a harbor, "
        "or any object the sentence does not name. "
        "Period-accurate. No modern uniform, no flag from a later century, no identical crowd. "
        "Rich color, dramatic light, not a flat stock photo. One action only. "
        "No readable text, no signs, no letters, no numbers, no logo, no watermark.",
        look,
    ]
    if extra:
        teile.append(extra)
    if kern:
        teile.append(kern)
    if aktion:
        teile.append(
            "The frame must show this action and not the step before it: " + aktion)
    return " ".join(x for x in teile if x)


def flux_anweisung(kanal, satz, gesprochen="", stil="", zusatz="", vorher="", art_fest=""):
    """Bildauftrag. Frueher hat ein zweiter Claude-Aufruf auf 40 bis 80 Woerter gekuerzt."""
    return grok_bild_anweisung(
        kanal, satz, gesprochen, stil, zusatz, vorher=vorher, art_fest=art_fest)


# ---------- Nachtrag g2: Thema abhaken ----------
#
# naechstes() liefert immer das oberste offene Thema, aber erledigt()
# wurde nirgends gerufen. Also stand nach dem Schreiben dasselbe Thema
# wieder oben und der Schreibknopf nahm beim naechsten Mal dasselbe.
# Jetzt wird ein Thema aus der Liste nach erfolgreichem Schreiben
# abgehakt und wandert zu "erledigt".

_g2_vorschlag_alt = vorschlag


def vorschlag(kanal, thema=""):
    antwort = _g2_vorschlag_alt(kanal, thema)
    if (isinstance(antwort, dict) and antwort.get("ok")
            and antwort.get("thema_aus_liste") and antwort.get("thema")):
        try:
            import themen
            themen.erledigt(kanal, antwort["thema"])
        except Exception as e:
            print("[Geschichte] Thema nicht abgehakt:", e)
    return antwort


# ---------- Nachtrag g8: Bewegung je Szene mitschreiben ----------
#
# Die Text-KI lieferte je Szene nur Satz und Bild. Die
# Animationsanweisung blieb leer, und Stefan haette sie bei jeder
# einzelnen Szene selbst eintippen muessen. Jetzt wird auch sie
# abgefragt und als eigene, benannte Klammer in den Text geschrieben -
# szenen.r13_trennen() sortiert sie danach ins richtige Feld.

_g8_aus_paket_alt = aus_paket


def aus_paket(paket):
    p = paket or {}
    szenen_ = p.get("szenen") or []
    hat_bewegung = any(isinstance(s, dict) and (s.get("bewegung") or "").strip()
                       for s in szenen_)
    if not hat_bewegung:
        return _g8_aus_paket_alt(paket)

    zeilen = []
    for s in szenen_:
        if not isinstance(s, dict):
            continue
        satz = _sauber(s.get("text") or "")
        if not satz:
            continue
        if ist_trenner(satz):
            zeilen.append("###")
            continue
        bild = _sauber(s.get("bild") or "")
        beweg = _sauber(s.get("bewegung") or "")
        teile = [satz]
        if bild:
            teile.append("[BILD: %s]" % bild)
        if beweg:
            teile.append("[BEWEGUNG: %s]" % beweg)
        zeilen.append("(%s)" % " ".join(teile))
    return "\n\n".join(zeilen)


# ---------- Nachtrag g9: wer im Bild steht mitschreiben ----------
#
# Claude liefert je Szene jetzt auch, welche Figuren zu sehen sind.
# Das wandert als benannte Klammer in den Text, damit es den Weg bis
# in die Szene uebersteht - genauso wie BILD und BEWEGUNG.

_g9_aus_paket_alt = aus_paket


def _g9_wer_text(s):
    w = s.get("wer")
    if isinstance(w, str):
        w = [x.strip() for x in w.split(",")]
    if not isinstance(w, list):
        return None
    namen = [str(x).strip() for x in w if str(x).strip()]
    return ", ".join(namen) if namen else ""


def aus_paket(paket):
    p = paket or {}
    szenen_ = p.get("szenen") or []
    hat_wer = any(isinstance(s, dict) and _g9_wer_text(s) is not None
                  for s in szenen_)
    if not hat_wer:
        return _g9_aus_paket_alt(paket)

    zeilen = []
    for s in szenen_:
        if not isinstance(s, dict):
            continue
        satz = _sauber(s.get("text") or "")
        if not satz:
            continue
        if ist_trenner(satz):
            zeilen.append("###")
            continue
        teile = [satz]
        bild = _sauber(s.get("bild") or "")
        beweg = _sauber(s.get("bewegung") or "")
        wer = _g9_wer_text(s)
        if bild:
            teile.append("[BILD: %s]" % bild)
        if beweg:
            teile.append("[BEWEGUNG: %s]" % beweg)
        if wer is not None:
            teile.append("[IM BILD: %s]" % (wer or "niemand"))
        zeilen.append("(%s)" % " ".join(teile))
    return "\n\n".join(zeilen)


# ---------- Nachtrag: gleicher Knopf, anderer Text ----------
# Bleibt das Thema im Feld stehen, soll der naechste Druck nicht
# dieselbe Fassung noch einmal liefern.

_neu_vorschlag_alt = vorschlag


def vorschlag(kanal, thema="", bisher="", quelle=""):
    alt = " ".join(str(bisher or "").split())
    q = " ".join(str(quelle or "").split())[:8000]
    if isinstance(kanal, dict) and (alt or q):
        kanal = dict(kanal)
        extra = ""
        if q:
            extra += (
                "\n\nQUELLE:\n"
                "Der Nutzer hat einen Text zu diesem Thema hineinkopiert. "
                "Das ist die Faktengrundlage, nicht das Drehbuch und nicht zum Abschreiben.\n"
                "Uebernimm daraus Namen, Orte, Jahreszahlen und Zahlen. "
                "Erfinde keine Zahl und kein Zitat, das weder in der Quelle steht "
                "noch allgemein bekannt ist. Bekannte Fakten, die zur Sache gehoeren "
                "und in der Quelle fehlen, darfst du ergaenzen.\n"
                "Schreibe daraus kurze Szenen. Jede Szene ein eigener Moment.\n"
                "-----\n%s\n-----" % q)
        if alt:
            extra += (
                "\n\nNEUER VERSUCH:\n"
                "Zu diesem Thema liegt schon eine Fassung vor. Schreibe eine andere. "
                "Anderer erster Satz, andere Szenen, andere Formulierungen. "
                "Dieselbe Fassung noch einmal ist falsch. Die Fakten aus der Quelle bleiben.\n"
                "Die alte Fassung, nicht wiederholen:\n" + alt[:1200])
        kanal["prompt"] = (kanal.get("prompt") or "") + extra
    return _neu_vorschlag_alt(kanal, thema)
