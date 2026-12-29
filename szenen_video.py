# -*- coding: utf-8 -*-
"""Baut ein Video aus eigenen Szenen: Bilder, Clips, Texte, Stimme, Musik."""
import json, os, re, subprocess
from pathlib import Path

import szenen

BASIS = os.path.dirname(os.path.abspath(__file__))


def _lauf(befehl):
    return subprocess.run(befehl, capture_output=True, text=True)


def _dauer(pfad):
    r = _lauf(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", str(pfad)])
    try:
        return max(0.0, float((r.stdout or "0").strip()))
    except Exception:
        return 0.0


def _hat_ton(pfad):
    r = _lauf(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries",
               "stream=index", "-of", "csv=p=0", str(pfad)])
    return bool((r.stdout or "").strip())


def _jahr_ziffer(text):
    """Gesprochen bleibt das Jahr ein Wort. Im Untertitel steht 1969."""
    einer = {
        "null": 0, "ein": 1, "eins": 1, "zwei": 2, "drei": 3, "vier": 4,
        "funf": 5, "fuenf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9,
        "zehn": 10, "elf": 11, "zwoelf": 12, "zwolf": 12,
        "dreizehn": 13, "vierzehn": 14, "fuenfzehn": 15, "funfzehn": 15,
        "sechzehn": 16, "siebzehn": 17, "achtzehn": 18, "neunzehn": 19,
    }
    zehner = {
        "zwanzig": 20, "dreissig": 30, "vierzig": 40, "fuenfzig": 50, "funfzig": 50,
        "sechzig": 60, "siebzig": 70, "achtzig": 80, "neunzig": 90,
    }

    def bis99(s):
        if not s:
            return 0
        if s in einer:
            return einer[s]
        if s in zehner:
            return zehner[s]
        for name, wert in (("ein", 1), ("zwei", 2), ("drei", 3), ("vier", 4),
                           ("fuenf", 5), ("funf", 5), ("sechs", 6), ("sieben", 7),
                           ("acht", 8), ("neun", 9)):
            if s.startswith(name + "und") and s[len(name) + 3:] in zehner:
                return wert + zehner[s[len(name) + 3:]]
        return None

    def bis999(s):
        if "hundert" not in s:
            return bis99(s)
        links, rechts = s.split("hundert", 1)
        a = bis99(links) if links else 1
        b = bis99(rechts) if rechts else 0
        if a is None or b is None or not (1 <= a <= 99):
            return None
        return a * 100 + b

    def token(wort):
        kern = wort.strip(".,;:!?\"'“”„")
        s = (kern.lower().replace("ä", "ae").replace("ö", "oe")
             .replace("ü", "ue").replace("ß", "ss"))
        if len(s) < 4 or not s.isalpha():
            return None
        for endung in ("sten", "ten", "ste", "ter"):
            if not s.endswith(endung) or len(s) <= len(endung) + 2:
                continue
            stamm = s[:-len(endung)]
            klein = {
                "ers": 1, "erst": 1, "zwei": 2, "drit": 3, "vier": 4,
                "fuenf": 5, "funf": 5, "sechs": 6, "sieb": 7, "acht": 8,
                "neun": 9, "zehn": 10, "elf": 11, "zwoelf": 12, "zwolf": 12,
                "dreizehn": 13, "vierzehn": 14, "fuenfzehn": 15, "funfzehn": 15,
                "sechzehn": 16, "siebzehn": 17, "achtzehn": 18, "neunzehn": 19,
            }
            n = klein.get(stamm)
            if n is None:
                n = bis99(stamm)
            if n and 1 <= n <= 99:
                return wort.replace(kern, "%d." % n)
            break
        if len(s) < 10:
            return None
        if "tausend" in s:
            links, rechts = s.split("tausend", 1)
            a = bis99(links) if links else 1
            b = bis999(rechts) if rechts else 0
            n = None if a is None or b is None else a * 1000 + b
        elif "hundert" in s:
            n = bis999(s)
        else:
            return None
        if n is None or not (100 <= n <= 2099):
            return None
        return wort.replace(kern, str(n))

    return " ".join(token(w) or w for w in (text or "").split(" "))


def _masse(kanal):
    import video_bauen as vb
    try:
        vb._setze_format(kanal)
    except Exception:
        pass
    return int(getattr(vb, "BREITE", 1080)), int(getattr(vb, "HOEHE", 1920)), int(getattr(vb, "FPS", 30))


# ---------- Bewegung ----------
# (Zoomhub, Schwenk seitlich, Schwenk hoch/runter)
# Die Schwenkwerte sind die Auslenkung um die Bildmitte, nicht von Rand zu Rand.
STAERKE = {"sanft":  (0.12, 0.40, 0.28),
           "mittel": (0.28, 0.42, 0.34),
           "stark":  (0.42, 0.46, 0.40)}


def _zoompan(bewegung, nr, dauer, b, h, fps, staerke="sanft"):
    rahmen = max(2, int(round(dauer * fps)))
    gb, gh = int(b * 1.25) // 2 * 2, int(h * 1.25) // 2 * 2
    vor = "scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d" % (gb, gh, gb, gh)
    if bewegung == "auto":
        bewegung = ["rein", "links", "raus", "rechts", "hoch", "runter"][nr % 6]
    if bewegung == "aus":
        return "%s,scale=%d:%d,setsar=1,fps=%d" % (vor, b, h, fps)
    # weicher Verlauf: langsam anfahren, langsam abbremsen (statt gleichmaessig)
    hub, weit_x, weit_y = STAERKE.get(staerke or "sanft", STAERKE["sanft"])
    lauf = "(on/%d)" % rahmen
    e = "(%s*%s*(3-2*%s))" % (lauf, lauf, lauf)
    # Pendel: laeuft von -1 ueber 0 nach +1, also um die Mitte herum
    pendel = "(2*%s-1)" % e
    mitte_x = "iw/2-(iw/zoom/2)"
    mitte_y = "ih/2-(ih/zoom/2)"
    rand_x = "(iw-iw/zoom)"
    rand_y = "(ih-ih/zoom)"
    if bewegung == "rein":
        zo, x, y = "1.01+%.3f*%s" % (hub, e), mitte_x, mitte_y
    elif bewegung == "raus":
        zo, x, y = "%.3f-%.3f*%s" % (1.01 + hub, hub, e), mitte_x, mitte_y
    else:
        # Schwenk mit leichter Zoomfahrt. Die Mitte bleibt die Mitte, damit
        # bei einer stehenden Figur der Kopf nicht aus dem Bild wandert.
        zo = "%.3f+%.3f*%s" % (1.12 + hub * 0.55, hub * 0.2, e)
        if bewegung == "links":
            x, y = "%s*(0.5-%.3f*%s)" % (rand_x, weit_x, pendel), mitte_y
        elif bewegung == "rechts":
            x, y = "%s*(0.5+%.3f*%s)" % (rand_x, weit_x, pendel), mitte_y
        elif bewegung == "hoch":
            x, y = mitte_x, "%s*(0.5-%.3f*%s)" % (rand_y, weit_y, pendel)
        else:
            x, y = mitte_x, "%s*(0.5+%.3f*%s)" % (rand_y, weit_y, pendel)
    return ("%s,zoompan=z='%s':x='%s':y='%s':d=%d:s=%dx%d:fps=%d,setsar=1"
            % (vor, zo, x, y, rahmen, b, h, fps))


def _ganz(bewegung, nr, dauer, b, h, fps):
    """Bild ganz zeigen, Rand mit weichgezeichneter Vergroesserung fuellen."""
    rahmen = max(2, int(round(dauer * fps)))
    gb, gh = int(b * 1.25) // 2 * 2, int(h * 1.25) // 2 * 2
    if bewegung == "auto":
        bewegung = ["rein", "raus"][nr % 2]
    grund = ("scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,"
             "gblur=sigma=26,eq=brightness=-0.12" % (gb, gh, gb, gh))
    if bewegung == "aus":
        hg = grund + ",scale=%d:%d,setsar=1" % (b, h)
    else:
        z = ("max(1.10-0.00035*on,1.0001)" if bewegung == "raus"
             else "min(1.0001+0.00035*on,1.10)")
        hg = grund + (",zoompan=z='%s':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                      ":d=%d:s=%dx%d:fps=%d,setsar=1" % (z, rahmen, b, h, fps))
    return ("[0:v]split=2[hg][vg];[hg]%s[a];"
            "[vg]scale=%d:%d:force_original_aspect_ratio=decrease,setsar=1[c];"
            "[a][c]overlay=(W-w)/2:(H-h)/2,fps=%d,format=yuv420p[v]" % (hg, b, h, fps))


def _figur_bewegung_filter(hoehe, b, h):
    """Atmen und Wippen fuer ein Standbild, rein per Rechnung, ohne Kosten."""
    atem = max(2, int(hoehe * 0.018))
    dx = max(2, int(b * 0.006))
    dy = max(2, int(h * 0.005))
    skala = ("[1:v]scale=w=-1:h='%d+%d*sin(2*PI*t/2.9)':eval=frame,format=rgba[fig];"
             % (hoehe, atem))
    return skala, "+%d*sin(2*PI*t/3.7)" % dx, "+%d*sin(2*PI*t/2.9)" % dy


def _figur_filter(platz, groesse, b, h, rein, raus, wie="statisch"):
    """Haengt die freigestellte Figur ins Bild. wie: statisch, bewegt, animiert."""
    rand = int(b * 0.045)
    unten = int(h * 0.20)
    hoehe = max(40, int(h * max(10, min(100, groesse)) / 100.0))
    x = {"links_unten": str(rand), "mitte_unten": "(W-w)/2", "rechts_unten": "W-w-%d" % rand,
         "links_oben": str(rand), "rechts_oben": "W-w-%d" % rand,
         "mitte": "(W-w)/2"}.get(platz, "W-w-%d" % rand)
    y = {"links_unten": "H-h-%d" % unten, "mitte_unten": "H-h-%d" % unten,
         "rechts_unten": "H-h-%d" % unten, "links_oben": str(rand),
         "rechts_oben": str(rand), "mitte": "(H-h)/2"}.get(platz, "H-h-%d" % unten)
    skala = ("[1:v]scale=-2:%d:force_original_aspect_ratio=decrease,format=rgba[fig];"
             % hoehe)
    if wie == "bewegt":
        skala, zx, zy = _figur_bewegung_filter(hoehe, b, h)
        x, y = x + zx, y + zy
    return skala + "%s[fig]overlay=%s:%s:format=auto%s" % (rein, x, y, raus)


def _figur_eingang(figur):
    """Wie die Figurdatei als zweiter Eingang geladen wird."""
    if (figur or {}).get("art") == "clip":
        return ["-stream_loop", "-1", "-i", str(figur["pfad"])]
    return ["-loop", "1", "-i", str(figur["pfad"])]


def _p44_masse_der_quelle(pfad):
    """Breite und Hoehe einer Bild- oder Videodatei, sonst None."""
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0",
                            "-show_entries", "stream=width,height",
                            "-of", "csv=p=0:s=x", str(pfad)],
                           capture_output=True, text=True, timeout=20)
        teile = (r.stdout or "").strip().splitlines()[0].split("x")
        b, h = int(teile[0]), int(teile[1])
        return (b, h) if b > 0 and h > 0 else None
    except Exception:
        return None


def _p44_passen(quelle, b, h, wunsch="auto"):
    """fuellen, wenn die Quelle aufs Format passt - sonst ganz zeigen.

    Ein bisschen Toleranz ist drin: bis sechs Prozent Abweichung faellt beim
    Fuellen nichts Wichtiges weg, und ein randloses Bild sieht besser aus.
    Alles darueber wird ganz gezeigt, damit kein Kopf mehr abgeschnitten wird.
    """
    if wunsch in ("ganz", "fuellen"):
        return wunsch
    masse = _p44_masse_der_quelle(quelle)
    if not masse:
        return "fuellen"
    soll = float(b) / float(h)
    ist = float(masse[0]) / float(masse[1])
    weit = abs(ist - soll) / soll
    return "fuellen" if weit <= 0.06 else "ganz"


def _p44_ganz_clip(b, h, fps, pad):
    """Wie _ganz, aber fuer einen Clip: Hintergrund ist der Clip selbst."""
    kette = ("[0:v]split=2[hg][vg];"
             "[hg]scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,"
             "gblur=sigma=26,eq=brightness=-0.12,setsar=1[a];"
             "[vg]scale=%d:%d:force_original_aspect_ratio=decrease,setsar=1[c];"
             "[a][c]overlay=(W-w)/2:(H-h)/2,fps=%d[v]"
             % (b, h, b, h, b, h, fps))
    return _mit_pad(kette, pad)


def _ffmpeg(befehl):
    """Wie _lauf, aber ein Fehlschlag steht im Log und nicht nur als Abbruch."""
    r = _lauf(befehl)
    if r.returncode:
        print("[Szenen] ffmpeg:", " ".join(str(x) for x in befehl[:8]),
              (r.stderr or "ohne Text")[-400:])
    return r


def _pad_sekunden(quelle, dauer):
    """Nur die fehlenden Sekunden anhaengen, nicht die ganze Laenge noch einmal."""
    ist = _dauer(quelle)
    if ist <= 0.05:
        return max(0.0, float(dauer))
    return max(0.0, float(dauer) - ist)


def _mit_pad(kette, pad):
    if pad <= 0.04:
        return kette
    return kette.replace(
        "[v]",
        ",tpad=stop_mode=clone:stop_duration=%.3f[v]" % pad,
        1)


def _stueck_bild(quelle, ziel, bewegung, nr, dauer, b, h, fps, passen="auto", figur=None,
                 staerke="sanft"):
    b, h = int(b) // 2 * 2, int(h) // 2 * 2
    passen = _p44_passen(quelle, b, h, passen)
    if passen == "ganz":
        grund = _ganz(bewegung, nr, dauer, b, h, fps)
    else:
        grund = "[0:v]" + _zoompan(bewegung, nr, dauer, b, h, fps, staerke) + "[v]"
    # zoompan mit d=alle Rahmen darf kein -loop haben, sonst bricht ffmpeg ab.
    vorn = ["ffmpeg", "-y", "-loglevel", "error"]
    if "zoompan" not in grund:
        vorn += ["-loop", "1"]
    vorn += ["-i", str(quelle)]
    if figur and os.path.exists(figur.get("pfad") or ""):
        vorn += _figur_eingang(figur)
        stelle = grund.rfind("[v]")
        grund = (grund[:stelle] + "[v0];"
                 + _figur_filter(figur.get("platz"), figur.get("groesse", 55), b, h, "[v0]", "[v]",
                                 figur.get("wie", "statisch")))
    rahmen = max(2, int(round(float(dauer) * fps)))
    ende = ["-frames:v", str(rahmen)] if "zoompan" in grund else ["-t", "%.3f" % dauer]
    return _ffmpeg(vorn + ["-filter_complex", grund, "-map", "[v]"] + ende + [
        "-r", str(fps), "-pix_fmt", "yuv420p", "-c:v", "libx264",
        "-preset", "veryfast", "-crf", "22", "-an", str(ziel)]).returncode == 0


def _stueck_clip(quelle, ziel, dauer, b, h, fps, figur=None, passen="auto"):
    b, h = int(b) // 2 * 2, int(h) // 2 * 2
    pad = _pad_sekunden(quelle, dauer)
    if _p44_passen(quelle, b, h, passen) == "ganz":
        grund = _p44_ganz_clip(b, h, fps, pad)
    else:
        grund = ("[0:v]scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,"
                 "setsar=1,fps=%d[v]" % (b, h, b, h, fps))
        grund = _mit_pad(grund, pad)
    vorn = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(quelle)]
    if figur and os.path.exists(figur.get("pfad") or ""):
        vorn += _figur_eingang(figur)
        grund = (grund[:grund.rfind("[v]")] + "[v0];"
                 + _figur_filter(figur.get("platz"), figur.get("groesse", 55), b, h, "[v0]", "[v]",
                                 figur.get("wie", "statisch")))
    return _ffmpeg(vorn + ["-filter_complex", grund, "-map", "[v]", "-t", "%.3f" % dauer,
                           "-r", str(fps), "-pix_fmt", "yuv420p", "-c:v", "libx264",
                           "-preset", "veryfast", "-crf", "22", "-an", str(ziel)]).returncode == 0


ANFUEHRUNG = '"\u201e\u201c\u201d\u00bb\u00ab'


def _ohne_anfuehrung(text):
    """Nimmt die Anfuehrungszeichen raus.

    Sie sind eine Anweisung an den Code, keine Schrift fuer den Zuschauer:
    sie sagen, wer spricht. Im Bild stehen sie nur im Weg.
    """
    roh = "".join(" " if z in ANFUEHRUNG else z for z in (text or ""))
    return " ".join(roh.split())


GRUNDFARBE = "#FFFFFF"      # Wort, das noch nicht dran ist
AKTIVFARBE = "#FFD400"      # Wort, das gerade gesprochen wird


def _ass_farbe(wert, ersatz):
    """#RRGGBB -> &H00BBGGRR, wie das Untertitelformat es haben will."""
    s = str(wert or "").strip().lstrip("#")
    if len(s) != 6:
        s = str(ersatz).lstrip("#")
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except Exception:
        return "&H00FFFFFF"
    return "&H00%02X%02X%02X" % (b, g, r)


def _ass_kopf(fs, rand, schatten, ml, mv, schrift, vorn, hinten, breite, hoehe):
    """Kopf der Untertiteldatei. vorn faerbt das gesprochene Wort, hinten den Rest."""
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n"
        "PlayResX: %d\n"
        "PlayResY: %d\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: TT,%s,%d,%s,%s,&H00000000,&H96000000,"
        "-1,0,0,0,100,100,0,0,1,%d,%d,2,%d,%d,%d,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
        % (breite, hoehe, schrift, fs, vorn, hinten, rand, schatten, ml, ml, mv))


def _karaoke(worte, dauer):
    """Teilt die Zeit nach Wortlaenge auf und setzt die Umfaerbe-Marken.

    Die Stimme sagt nicht, wann welches Wort kommt - deshalb geschaetzt nach
    Laenge. Bei zwei bis drei Woertern je Einblendung passt das gut.
    """
    laengen = [max(1, len(w)) for w in worte]
    ganz = float(sum(laengen))
    rest = int(round(max(0.1, dauer) * 100))
    stuecke = []
    for i, w in enumerate(worte):
        if i == len(worte) - 1:
            cs = rest
        else:
            cs = int(round(max(0.1, dauer) * 100 * laengen[i] / ganz))
            cs = max(1, min(cs, rest - (len(worte) - 1 - i)))
        rest -= cs
        stuecke.append("{\\k%d}%s" % (max(1, cs), w))
    return " ".join(stuecke)


# ---------- Untertitel ----------
def _ass(plan, ziel, b, h, kanal=None):
    import video_bauen as vb
    k = kanal or {}
    gewaehlt = (k.get("untertitel_schrift") or "auto")
    schrift = vb._tt_schrift() if gewaehlt in ("", "auto") else gewaehlt
    try:
        groesse = max(20.0, min(120.0, float(k.get("untertitel_groesse") or 48)))
    except Exception:
        groesse = 48.0
    try:
        woerter = int(k.get("untertitel_woerter") or 3)
    except Exception:
        woerter = 3
    woerter = max(1, min(6, woerter))
    caps = k.get("untertitel_caps") is not False
    mitlauf = k.get("untertitel_mitlauf") is not False
    vorn = _ass_farbe(k.get("untertitel_farbe_aktiv"), AKTIVFARBE)
    hinten = _ass_farbe(k.get("untertitel_farbe"), GRUNDFARBE)
    if not mitlauf:
        hinten = vorn
    fs = max(24, int(h * 0.046 * groesse / 48.0))
    rand = max(3, int(fs * 0.11))
    schatten = max(2, int(fs * 0.07))
    ml = int(b * 0.085)
    mv = int(h * 0.17)
    zeilen = [_ass_kopf(fs, rand, schatten, ml, mv, schrift, vorn, hinten, b, h)]
    for s in plan:
        if not s["untertitel"] or not (s["text"] or "").strip():
            continue
        stuecke = vb._tt_stuecke(_ohne_anfuehrung(s["text"]),
                                 max_w=woerter, max_z=max(10, woerter * 6))
        if not stuecke:
            continue
        zeichen = [max(1, len(" ".join(x))) for x in stuecke]
        summe = float(sum(zeichen))
        t = s["start"]
        for st, z in zip(stuecke, zeichen):
            d = max(0.45, s["dauer"] * z / summe)
            worte = [w.replace("{", "(").replace("}", ")") for w in st]
            if caps:
                worte = [w.upper() for w in worte]
            text = _karaoke(worte, d) if mitlauf else " ".join(worte)
            zeilen.append("Dialogue: 0,%s,%s,TT,,0,0,0,,{\\fad(90,90)}%s\n"
                          % (vb._tt_zeit(t), vb._tt_zeit(min(t + d, s["start"] + s["dauer"])), text))
            t += d
    with open(ziel, "w", encoding="utf-8") as f:
        f.write("".join(zeilen))
    return ziel


# ---------- Musik ----------
MINDESTLUECKE = 2.5


def _stufen(plan, leise, laut, anheben=True):
    """Lautstaerke je Szene: eigener Wert, sonst automatisch."""
    lang = [False] * len(plan)
    i = 0
    while i < len(plan):
        if plan[i]["stimme"]:
            i += 1
            continue
        j = i
        while j < len(plan) and not plan[j]["stimme"]:
            j += 1
        laenge = sum(plan[x]["dauer"] for x in range(i, j))
        if laenge >= MINDESTLUECKE:
            for x in range(i, j):
                lang[x] = True
        i = j
    raus = []
    for nr, s in enumerate(plan):
        eigen = s.get("musik", "auto")
        if eigen not in (None, "", "auto"):
            try:
                raus.append(max(0.0, min(1.5, float(eigen) / 100.0)))
                continue
            except Exception:
                pass
        if not s["stimme"] and anheben and lang[nr]:
            raus.append(laut)
        else:
            raus.append(leise)
    return raus


def _musik_ausdruck(plan, leise, laut, anheben=True, rampe=0.45):
    """Stufenkurve mit weichen Uebergaengen als ffmpeg-Ausdruck."""
    stufen = _stufen(plan, leise, laut, anheben)
    if not stufen:
        return "%.3f" % leise
    teile = ["%.4f" % stufen[0]]
    for i in range(1, len(stufen)):
        unterschied = stufen[i] - stufen[i - 1]
        if abs(unterschied) < 0.005:
            continue
        ab = max(0.0, plan[i]["start"] - rampe / 2.0)
        teile.append("(%.4f)*max(0,min(1,(t-%.3f)/%.2f))" % (unterschied, ab, rampe))
    return "+".join(teile)


def _stille(ziel, dauer):
    return _lauf(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
                  "-i", "anullsrc=channel_layout=stereo:sample_rate=48000",
                  "-t", "%.3f" % dauer, "-c:a", "pcm_s16le", str(ziel)]).returncode == 0


def _auf_mass_db(quelle, ziel, dauer, db):
    """Wie _auf_mass, nur mit festem Lautstaerkeversatz und Begrenzer."""
    return _lauf(["ffmpeg", "-y", "-loglevel", "error", "-i", str(quelle),
                  "-af", "aresample=48000,volume=%.2fdB,alimiter=limit=0.95,apad" % db,
                  "-ac", "2", "-t", "%.3f" % dauer,
                  "-c:a", "pcm_s16le", str(ziel)]).returncode == 0


def _stimmen_angleichen(plan, arbeit):
    """Jede Szene auf den Pegel der lautesten Stimme. Grok bleibt, fal wird lauter."""
    zeilen = []
    mess = []
    for i, s in enumerate(plan):
        w = arbeit / ("a%02d.wav" % i)
        quelle = s.get("ton")
        if not quelle and s.get("typ") == "clip" and _hat_ton(s.get("quelle")):
            quelle = s["quelle"]
        zeilen.append((w, quelle, float(s.get("dauer") or 0)))
        mess.append(_lautheit(quelle) if quelle else None)
    sprach = [m for m in mess if m is not None and m > -45]
    ziel = -16.0
    if sprach:
        ziel = min(-13.0, max(-18.0, max(sprach)))
    toene = []
    for (w, quelle, dauer), ist in zip(zeilen, mess):
        if quelle and ist is not None and ist > -45:
            db = max(-8.0, min(16.0, ziel - ist))
            print("[Szenen] Szene-Ton %.1f LUFS, %+0.1f dB" % (ist, db))
            _auf_mass_db(quelle, w, dauer, db)
        elif quelle:
            _auf_mass(quelle, w, dauer)
        if not w.exists() or _dauer(w) <= 0:
            _stille(w, dauer)
        toene.append(w)
    return toene


def _liste(dateien, ziel):
    with open(ziel, "w", encoding="utf-8") as f:
        for d in dateien:
            f.write("file '%s'\n" % str(d).replace("'", "'\\''"))
    return ziel


def _zusammen(dateien, liste_pfad, ziel, kopie=True):
    _liste(dateien, liste_pfad)
    befehl = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
              "-i", str(liste_pfad)]
    befehl += (["-c", "copy"] if kopie else [])
    befehl += [str(ziel)]
    return _lauf(befehl).returncode == 0


def _figur_fuer(kanal, s):
    """Welche Figur in welcher Pose kommt in diese Szene."""
    name = (s.get("figur") or "").strip()
    if not name:
        return None
    wie = (s.get("figur_bewegung") or "").strip().lower()
    try:
        import figuren
        if not wie:
            f = figuren.holen(kanal, name) or {}
            wie = (f.get("bewegung") or "bewegt").strip().lower()
        info = figuren.pose_info(kanal, name, s.get("pose"), wie)
    except Exception as e:
        print("[Szenen] Figur nicht nutzbar:", e)
        return None
    if not info or not info.get("pfad") or not os.path.exists(info["pfad"]):
        return None
    if wie not in ("statisch", "bewegt", "animiert"):
        wie = "bewegt"
    if wie == "animiert" and info.get("art") != "clip":
        wie = "bewegt"          # keine Schleife da, dann wenigstens beleben
    if wie != "animiert" and info.get("art") == "clip":
        wie = "animiert"        # eine Schleife laeuft immer als Schleife
    return {"pfad": info["pfad"], "art": info.get("art", "bild"), "wie": wie,
            "platz": s.get("platz", "rechts_unten"),
            "groesse": s.get("figur_groesse", 55)}


ZITAT = '"\u201e\u201c\u201d\u00bb\u00ab\u2019\u2018'


def _nach_anfuehrung(text):
    """Zerlegt einen Satz in Stuecke: (gehoert_der_figur, text).

    Jedes Anfuehrungszeichen schaltet um. Was dazwischen steht, spricht die
    Figur, der Rest der Erzaehler.
    """
    stuecke, puffer, drin = [], "", False
    for z in (text or ""):
        if z in ZITAT:
            if puffer.strip():
                stuecke.append((drin, puffer.strip()))
            puffer, drin = "", not drin
        else:
            puffer += z
    if puffer.strip():
        stuecke.append((drin, puffer.strip()))
    return [(a, b) for a, b in stuecke if b]


def _ton_kleben(teile, ziel):
    """Haengt mehrere Tonstuecke zu einem zusammen."""
    teile = [x for x in teile if x and os.path.exists(x) and os.path.getsize(x) > 400]
    if not teile:
        return None
    if len(teile) == 1:
        return teile[0]
    liste = str(ziel) + ".txt"
    with open(liste, "w", encoding="utf-8") as f:
        for x in teile:
            f.write("file '%s'\n" % str(x).replace("'", "'\\''"))
    r = _lauf(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
               "-i", liste, "-c:a", "libmp3lame", "-q:a", "4", str(ziel)])
    try:
        os.remove(liste)
    except Exception:
        pass
    return str(ziel) if r.returncode == 0 and os.path.exists(ziel) else None


def _r7_sprecher(kanal, s):
    """Wer in dieser Szene spricht.

    Das ist der erste Avatar der Szene. Die Stimme wird danach wie bisher
    ueber den Namen in der Stimmenliste des Kanals gesucht - heisst dort
    ein Eintrag "Mara", bekommt jede Szene mit Mara vorn diese Stimme.

    Steht in der Szene kein Avatar, bleibt es beim Erzaehler, also der
    Kanalstimme. Das gilt auch fuer Szenen ohne Avatare im Bild: ob jemand
    zu sehen ist, entscheidet der Schalter, wer redet diese Liste. Eine
    Figur kann also ueber einem Standbild weitersprechen.

    Heute bekommt eine Szene genau eine Figurenstimme. Fuer einen
    Wortwechsel mit zwei verschiedenen Stimmen in DERSELBEN Szene muesste
    der Text sagen, wer welchen Satz hat - das kann er noch nicht.
    """
    wer = s.get("wer")
    if isinstance(wer, list) and [x for x in wer if str(x or "").strip()]:
        try:
            import darsteller
            leute = darsteller.besetzung(kanal, [str(x) for x in wer])
            if leute:
                return leute[0]["name"]
        except Exception as e:
            print("[Stimme] Avatar nicht gefunden: %s" % str(e)[:100])
    # Altes Feld und Geschichten-Modus weiter bedienen
    return ((s.get("figur") or "").strip()
            or (kanal.get("geschichte_figur") or "").strip())

def _stimme_fuer(kanal, figur):
    """Sucht die Stimme einer Figur in der Stimmenliste des Kanals."""
    name = (figur or "").strip().lower()
    if not name:
        return None
    try:
        import figuren
        f = figuren.holen(kanal, name)
        if f and (f.get("stimme") or "").strip():
            return f["stimme"].strip()
    except Exception:
        pass
    for e in (kanal.get("stimmen") or []):
        if isinstance(e, dict) and (e.get("name") or "").strip().lower() == name:
            return (e.get("id") or "").strip() or None
    return None


TEMPO = [["ruhig", "ruhig, lange Bilder", 0.0],
         ["normal", "normal", 6.5],
         ["schnell", "schnell, wie Erklaervideos", 3.2],
         ["sehr_schnell", "sehr schnell, wie Fakten-Clips", 2.3]]
TEMPO_GRENZE = {a[0]: a[2] for a in TEMPO}


def _tempo_grenze(kanal):
    """Hoechste Dauer einer Einstellung in Sekunden. 0 heisst: nicht teilen."""
    w = (kanal.get("tempo") or "normal").strip().lower()
    return TEMPO_GRENZE.get(w, 6.5)


def _schnitte(dauer, hoechst):
    """Teilt eine lange Szene in mehrere Einstellungen gleicher Laenge."""
    if hoechst <= 0.1 or dauer <= hoechst * 1.35:
        return [dauer]
    n = int(dauer / hoechst)
    if dauer - n * hoechst > 1e-6:
        n += 1
    n = max(2, min(12, n))
    s = dauer / float(n)
    return [s] * n


def _knackspur(kanal, arbeit, gesamt, schnitte):
    """Frueher ein Geraeusch je Bildwechsel. Abgeschafft - am Fernseher
    kommt beim Schnitt ja auch kein Ton. Bleibt als leere Huelle stehen,
    damit alte Kanaleinstellungen mit schnitt_ton nichts kaputtmachen."""
    return None


NACHLAUF = 0.9      # Sekunden, die nach dem letzten Wort noch stehenbleiben


REGIE = re.compile(r"\[([^\[\]]{1,400})\]", re.S)


def _regie_trennen(text):
    """Trennt die Regieanweisung vom gesprochenen Text.

    Alles in eckigen Klammern ist Regie: es wird nicht gesprochen, steht in
    keinem Untertitel und geht nur an das Modell, das die Szene bewegt.
    Gibt (gesprochener Text, Regieanweisung) zurueck.
    """
    ganz = text or ""
    anweisung = " | ".join(" ".join(x.split()) for x in REGIE.findall(ganz)
                           if x and x.strip())
    rest = " ".join(REGIE.sub(" ", ganz).split())
    return rest, anweisung


def _sprech_aus(s, kanal):
    """Weitere Sprache nimmt ihren eigenen Text. Sonst den normalen."""
    code = str((kanal or {}).get("_bau_sprache") or "").strip()
    sp = (kanal or {}).get("sprachen") or ["de"]
    haupt = str(sp[0]) if isinstance(sp, list) and sp else "de"
    if code and code != haupt:
        fremd = str((s or {}).get("text_" + code) or "").strip()
        if fremd:
            return fremd
        print("[Sprache] Szene ohne Text fuer %s, nehme die Hauptsprache" % code)
    return (s or {}).get("text") or ""


def _fremd_stimme(kanal):
    code = str((kanal or {}).get("_bau_sprache") or "").strip()
    if not code:
        return ""
    return str((kanal or {}).get("stimme_" + code) or "").strip()


def plan_bauen(kanal, ordner):
    """Pro Szene: Stimme erzeugen, Dauer messen, Startzeit festlegen."""
    import medien
    daten = szenen.fuer_anzeige(kanal)
    plan, zeit = [], 0.0
    for nr, s in enumerate(daten["szenen"]):
        quelle = szenen.datei_pfad(kanal, s["datei"])
        # Nachtrag r7: ein im Dashboard abgenommener Clip schlaegt das
        # Standbild. Er ist schon bezahlt, darum wird er in _ki_animieren
        # auch nicht noch einmal durch die Animation geschickt - das
        # uebernimmt dort die Abfrage auf typ == "clip".
        if s.get("clip"):
            _r7_pfad = szenen.datei_pfad(kanal, s["clip"])
            if os.path.exists(_r7_pfad):
                quelle = _r7_pfad
                s["typ"] = "clip"
                s["bewegung"] = "aus"
                print("[Szenen] Szene %d nimmt den abgenommenen Clip %s"
                      % (nr + 1, s["clip"]))
        if not os.path.exists(quelle):
            print("[Szenen] uebersprungen, Datei fehlt: %s" % s["datei"])
            continue
        text, regie = _regie_trennen(_sprech_aus(s, kanal))
        ton, dauer, teile_info = None, 0.0, []
        grok_behaelt = False
        try:
            import animation as _an
            import darsteller as _ds
            grok_behaelt = (
                s.get("typ") == "clip"
                and _an.grok_ist((_an.ref_slot(kanal) or {}).get("url"))
                and not _ds.nur_sprecher(
                    kanal, text, s.get("modus") or "", s.get("wer")))
        except Exception:
            grok_behaelt = False
        if grok_behaelt:
            print("[Stimme] Szene %d behaelt den Grok-Ton, fal spricht nicht"
                  % (nr + 1))
        elif s["gesprochen"] and text:
            ton = os.path.join(ordner, "sz_%02d.mp3" % (nr + 1))
            k2 = dict(kanal)
            if s.get("stimmung") and s["stimmung"] in szenen.ENERGIE:
                k2["stimme_energie"] = szenen.ENERGIE[s["stimmung"]]
            figur_name = _r7_sprecher(kanal, s)
            eigene = _stimme_fuer(kanal, figur_name) or _gewaehlte_sprecherstimme(kanal)
            if not eigene:
                eigene = _fremd_stimme(kanal) or None

            def _sprich(wort, stimme, wohin):
                try:
                    medien.erzeuge_stimme(k2, wort, wohin, stimme_id=stimme)
                except TypeError:
                    medien.erzeuge_stimme(k2, wort, wohin)
                except Exception as e:
                    print("[Stimme] %s" % str(e).split("\n")[0][:240])
                    return None
                return wohin if os.path.exists(wohin) else None

            # Nachtrag r15: jede Zeile kann ihre eigene Figur nennen
            # ("Mara: ..."). Ohne Namen wie bisher an den
            # Anfuehrungszeichen, mit figur_name als Sprecher.
            stuecke = _r15_zerlegen(text, _r15_namen(kanal), figur_name)
            # Auch ohne eigene Figurenstimme wird getrennt gesprochen: der
            # Avatar braucht das Stueck der Figur als eigene Datei.
            geteilt = len(stuecke) > 1 and any(a for a, _b in stuecke)
            if geteilt:
                gemacht = []
                for j, (wer_name, wort) in enumerate(stuecke):
                    teil = os.path.join(ordner, "sz_%02d_%d.mp3" % (nr + 1, j))
                    stimme = _stimme_fuer(kanal, wer_name) if wer_name else None
                    if not stimme:
                        stimme = _gewaehlte_sprecherstimme(kanal) or _fremd_stimme(kanal)
                    fertig_teil = _sprich(wort, stimme, teil)
                    gemacht.append(fertig_teil)
                    if fertig_teil:
                        teile_info.append((bool(wer_name), fertig_teil,
                                           _dauer(fertig_teil)))
                if None in gemacht:
                    teile_info = []
                zusammen = _ton_kleben(gemacht, ton)
                if zusammen:
                    ton = zusammen
                    print("[Stimme] Szene %d: %s"
                          % (nr + 1, ", ".join((a or "Erzaehler") for a, _b in stuecke)))
                else:
                    teile_info = []
                    _sprich(text, eigene, ton)
            else:
                _sprich(text, eigene, ton)
            dauer = _dauer(ton)
            if dauer <= 0.05:
                print("[Szenen] Stimme fehlgeschlagen bei Szene %d" % (nr + 1))
                ton, dauer, teile_info = None, 0.0, []
        if dauer <= 0.05:
            ton = None
            if s["typ"] == "clip":
                dauer = _dauer(quelle) or float(s["sekunden"] or s["vorschlag"])
            else:
                dauer = float(s["sekunden"] or s["vorschlag"] or 3.0)
        dauer = max(0.8, min(120.0, dauer))
        plan.append({"nr": nr, "quelle": quelle, "typ": s["typ"], "text": _jahr_ziffer(text),
                     "stuecke": teile_info, "regie": regie,
                     "untertitel": bool(s["untertitel"]), "stimme": ton is not None,
                     "ton": ton, "bewegung": _m1_bewegung(s), "musik": s.get("musik", "auto"),
                     "modus": s.get("modus", "still"),
                     "passen": s.get("passen") or "auto",
                     "stimmung": s.get("stimmung", ""), "figur": s.get("figur", ""),
                     "pose": s.get("pose", ""), "platz": s.get("platz", "rechts_unten"),
                     "figur_groesse": s.get("figur_groesse", 55),
                     "start": zeit, "dauer": dauer})
        zeit += dauer

    # Der letzte Satz soll noch stehenbleiben, bevor das Bild weg ist.
    if plan:
        try:
            zu = float(kanal.get("nachlauf", NACHLAUF))
        except Exception:
            zu = NACHLAUF
        zu = max(0.0, min(5.0, zu))
        if zu > 0.01:
            plan[-1]["dauer"] = plan[-1]["dauer"] + zu
            print("[Szenen] %.1f s Nachlauf am Schluss" % zu)
    return plan, daten


BEWEGUNG_GRUND = ("die Figur bewegt sich lebendig: Gewicht verlagert sich, Haare und Kleidung schwingen mit, kleine Gesten mit den Haenden, Kopf dreht sich leicht, Blick zur Kamera, Kamera bleibt ruhig")


def _bewegungs_text(kanal, szene):
    """Was Kling in dieser Szene bewegen soll.

    Ohne Satz wird es bei jeder Szene dieselbe Bewegung - deshalb geht der
    Satz der Szene mit, damit Szene 4 anders aussieht als Szene 1.
    """
    regie = (szene.get("regie") or "").strip()
    if regie:
        # Ausdrueckliche Regieanweisung schlaegt alles andere
        return regie[:900]
    eigen = (kanal.get("kling_prompt") or "").strip()
    grund = eigen or BEWEGUNG_GRUND
    satz = (szene.get("text") or "").strip()
    if satz:
        return ("%s. In dieser Szene: %s" % (grund, satz))[:900]
    return grund[:900]


def _avatar_szene(kanal, s, i, arbeit, grund_text=""):
    """Baut eine Szene, in der die Figur redet.

    Jedes Tonstueck wird ein eigenes Videostueck: das der Figur kommt vom
    Avatar (Mund passt zum Text), das des Erzaehlers bleibt ein Standbild mit
    Kamerafahrt. Danach hintereinandergehaengt. So liegt der bewegte Mund
    genau auf den Woertern der Figur und nicht auf denen des Erzaehlers.
    """
    import animation
    stuecke = list(s.get("stuecke") or [])
    if not stuecke or not any(a for a, _p, _d in stuecke):
        return None, 0.0
    b, h, fps = _masse(kanal)
    # Rundungsreste beim Zusammenkleben landen im letzten Stueck
    summe = sum(max(0.2, d) for _a, _p, d in stuecke)
    rest = float(s.get("dauer") or summe) - summe
    teile, bezahlt = [], 0.0
    for j, (ist_figur, ton, d) in enumerate(stuecke):
        d = max(0.2, float(d or 0))
        if j == len(stuecke) - 1 and rest > 0:
            d += rest
        ziel = arbeit / ("av_%02d_%d.mp4" % (i, j))
        if ist_figur:
            roh = arbeit / ("avroh_%02d_%d.mp4" % (i, j))
            pfad = animation.erzeuge_avatar(kanal, s["quelle"], ton, str(roh),
                                            grund_text)
            if not pfad:
                return None, 0.0
            bezahlt += animation.preis_je_avatar(kanal, d)
            if not _stueck_clip(pfad, ziel, d, b, h, fps):
                return None, 0.0
        else:
            if not _stueck_bild(s["quelle"], ziel, s.get("bewegung") or "auto",
                                i * 10 + j, d, b, h, fps, s.get("passen") or "auto",
                                None, kanal.get("bewegung_staerke") or "sanft"):
                return None, 0.0
        teile.append(ziel)
    ganz = arbeit / ("avganz_%02d.mp4" % i)
    if not _zusammen(teile, arbeit / ("av%02d.txt" % i), ganz):
        return None, 0.0
    return str(ganz), bezahlt


def _ki_animieren(kanal, plan, arbeit):
    """Macht aus ausgewaehlten Standbildern bewegte Clips. Kostet Geld."""
    try:
        import animation
    except Exception as e:
        print("[Szenen] Animation nicht nutzbar:", e)
        return plan
    manuell = set(i for i, s in enumerate(plan) if s.get("ki_animation"))
    avatar_ok, avatar_grund = animation.avatar_bereit(kanal)
    anteil = kanal.get("kling_anteil", 0)

    def _redet_hier(s):
        return (s.get("typ") != "clip"
                and any(a for a, _p, _d in (s.get("stuecke") or [])))

    # Der Schalter bei der Szene entscheidet, nicht mehr allein die Frage,
    # ob geredet wird. "Avatare im Bild" holt den Avatar, "Nur Bild
    # animieren" einen Clip ohne jemanden darin, die zwei anderen gar nichts.
    redner = set(i for i, s in enumerate(plan)
                 if _redet_hier(s) and (s.get("modus") or "") == "avatare")
    nur_bild = set(i for i, s in enumerate(plan)
                   if (s.get("modus") or "") == "bild_ki" and s.get("typ") != "clip")

    # Der Prozentsatz greift nur noch dort, wo der Schalter nichts
    # vorgibt - er darf keine Szene bewegen, die auf Standbild steht.
    if avatar_ok and redner:
        uebrig = [i for i, s in enumerate(plan)
                  if i not in redner and s.get("typ") != "clip"]
        teilplan = [plan[i] for i in uebrig]
        auto = set(uebrig[j] for j in animation.auswahl(teilplan, anteil))
        wunsch = sorted(manuell | redner | auto)
    else:
        auto = set(animation.auswahl(plan, anteil))
        wunsch = sorted(manuell | auto)
    wunsch = sorted((set(wunsch) | nur_bild) - set(
        i for i, x in enumerate(plan)
        if (x.get("modus") or "") in ("bewegt", "still") and not x.get("ki_animation")))
    if not wunsch:
        return plan

    ok, grund = animation.bereit(kanal)
    if not ok and not avatar_ok:
        print("[Szenen] Animation uebersprungen: %s" % grund)
        return plan
    if not ok:
        # Nur der Avatar ist eingerichtet: dann eben nur die Sprechszenen
        print("[Szenen] Nur Sprechszenen bewegt, denn: %s" % grund)
        wunsch = [i for i in wunsch if i in redner]
        if not wunsch:
            return plan
    seite = kanal.get("format") or "9:16"
    gesagt = False
    gemacht, geredet, kosten = 0, 0, 0.0
    for i in wunsch:
        s = plan[i]
        if s.get("typ") == "clip":
            continue
        hinweis = _bewegungs_text(kanal, s)
        redet = (any(a for a, _p, _d in (s.get("stuecke") or []))
                 and (s.get("modus") or "") != "bild_ki")
        if redet:
            if avatar_ok:
                pfad, bezahlt = _avatar_szene(kanal, s, i, arbeit, hinweis)
                if pfad:
                    s["quelle"] = pfad
                    s["typ"] = "clip"
                    s["bewegung"] = "aus"
                    geredet += 1
                    kosten += bezahlt
                    continue
                print("[Szenen] Szene %d: Avatar ging nicht, nehme die Animation"
                      % (i + 1))
            elif not gesagt:
                gesagt = True
                print("[Szenen] Figur redet, aber %s" % avatar_grund)
        if not ok:
            print("[Szenen] Szene %d bleibt ein Standbild" % (i + 1))
            continue
        ziel = arbeit / ("ki_%02d.mp4" % i)
        pfad = animation.erzeuge(kanal, s["quelle"], hinweis, s["dauer"],
                                 str(ziel), seite)
        if pfad:
            s["quelle"] = pfad
            s["typ"] = "clip"
            s["bewegung"] = "aus"
            gemacht += 1
            kosten += animation.preis_je_clip(kanal, 5)
        else:
            print("[Szenen] Szene %d bleibt ein Standbild" % (i + 1))
    if geredet:
        print("[Szenen] %d Sprechszene(n) mit Avatar, Mund passt zum Text" % geredet)
    if gemacht:
        print("[Szenen] %d Szene(n) per KI animiert" % gemacht)
    if kosten:
        print("[Szenen] Bewegte Szenen zusammen etwa %.2f USD" % kosten)
    return plan


def _p52_farbe(wert, ersatz="#FFD400"):
    """#RRGGBB in das Format, das Untertitel brauchen: &H00BBGGRR."""
    s = str(wert or "").strip().lstrip("#")
    if len(s) != 6:
        s = str(ersatz).lstrip("#")
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except Exception:
        return "&H0000D4FF"
    return "&H00%02X%02X%02X" % (b, g, r)


def _p52_zeit(s):
    m, s = divmod(max(0.0, float(s)), 60)
    st, m = divmod(int(m), 60)
    return "%d:%02d:%05.2f" % (st, m, s)


def _abspann_ton(quelle, ziel, dauer):
    """Holt den Ton aus der Abspanndatei. Hat sie keinen, wird es still.

    Der Abspann klingt so, wie du ihn gemacht hast. Die Kanalmusik endet
    vorher, mit der letzten Szene - sonst laege sie ueber deinem eigenen
    Ton und beide wuerden sich in die Quere kommen.
    """
    r = _lauf(["ffmpeg", "-y", "-loglevel", "error", "-i", str(quelle),
               "-vn", "-t", "%.3f" % dauer,
               "-af", "apad=whole_dur=%.3f" % dauer,
               "-ac", "2", "-ar", "48000", "-c:a", "pcm_s16le", str(ziel)])
    if r.returncode == 0 and os.path.exists(str(ziel)) and _dauer(ziel) > 0.05:
        return True
    _stille(ziel, dauer)
    return False

def _p52_abspann(kanal, arbeit, b, h, fps):
    """Gibt (Pfad, Dauer, Quelldatei) zurueck, oder (None, 0, None).

    Der Abspann kommt ausschliesslich aus der Abspann-Bibliothek: entweder
    ein fertiges Video, dann gilt seine eigene Laenge, oder ein Standbild,
    dann gilt die Sekundenzahl, die daneben steht. Einen vom Code gebauten
    Textabspann gibt es nicht mehr - ist nichts hochgeladen, haengt auch
    nichts ans Video.
    """
    try:
        import abspann as _ab
        eigen, dauer = _ab.naechster(kanal)
    except Exception as e:
        print("[Szenen] Abspann-Bibliothek ging nicht: %s" % str(e)[:120])
        return None, 0.0, None
    if not eigen or not os.path.exists(eigen):
        return None, 0.0, None
    dauer = float(dauer or 0)
    if dauer <= 0:
        return None, 0.0, None

    ziel = Path(arbeit) / "abspann.mp4"
    if eigen.lower().endswith((".mp4", ".mov", ".m4v", ".webm", ".mkv")):
        ok = _stueck_clip(eigen, ziel, dauer, b, h, fps)
        art = "Video"
    else:
        ok = _stueck_bild(eigen, ziel, "aus", 0, dauer, b, h, fps, "auto")
        art = "Standbild"
    if ok and ziel.exists():
        print("[Szenen] Abspann (%s) %s, %.1f s"
              % (art, os.path.basename(eigen), dauer))
        return str(ziel), dauer, eigen
    print("[Szenen] Abspanndatei %s liess sich nicht verarbeiten"
          % os.path.basename(eigen))
    return None, 0.0, None


def _vorspann_text(kanal):
    """Die Ueberschrift ist das Thema, Wort fuer Wort. Kein gekuerzter Titel."""
    k = kanal or {}
    code = str(k.get("_bau_sprache") or "").strip()
    sp = k.get("sprachen") or ["de"]
    haupt = str(sp[0]) if isinstance(sp, list) and sp else "de"
    thema = " ".join(str(k.get("geschichte_thema") or "").replace("%", " ").split())
    if code and code != haupt:
        fremd = " ".join(
            str(k.get("geschichte_vorspann_" + code) or "").replace("%", " ").split())
        return (fremd or thema).strip(" .")
    if thema:
        return thema.strip(" .")
    return " ".join(
        str(k.get("geschichte_vorspann") or "").replace("%", " ").split()).strip(" .")


def _vorspann_font(groesse):
    ordner = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schriften")
    try:
        from PIL import ImageFont
        for datei in ("Oswald-Bold.ttf", "Montserrat-ExtraBold.ttf"):
            pfad = os.path.join(ordner, datei)
            if os.path.isfile(pfad):
                return ImageFont.truetype(pfad, int(groesse))
    except Exception:
        pass
    return None


def _vorspann_breit(font, groesse, text):
    if font is not None:
        try:
            return float(font.getlength(text))
        except Exception:
            pass
    return len(text) * float(groesse) * 0.72


def _vorspann_layout(text, b, h):
    """Zeilen und Schrift. Jedes Wort bleibt im Bild, nichts wird abgeschnitten."""
    worte = [w.upper() for w in str(text or "").split() if w]
    if not worte:
        return [], 36
    kurz = {
        "DER", "DIE", "DAS", "DEN", "DEM", "DES", "EIN", "EINE", "EINER",
        "UND", "ODER", "VON", "ZU", "ZUM", "ZUR", "IM", "AM", "AN", "IN",
        "AUF", "MIT", "VOR", "NACH", "BEI", "AUS", "ÜBER", "UEBER", "FÜR",
        "FUER", "ALS", "THE", "OF", "A", "AND",
    }
    nutz_b = max(80, int(b) - int(int(b) * 0.14))
    nutz_h = int(int(h) * 0.62)

    def pack(fs):
        font = _vorspann_font(fs)
        zeilen, akt = [], ""
        for w in worte:
            probe = (akt + " " + w).strip()
            if akt and _vorspann_breit(font, fs, probe) > nutz_b:
                zeilen.append(akt)
                akt = w
            else:
                akt = probe
        if akt:
            zeilen.append(akt)
        zu_breit = any(_vorspann_breit(font, fs, z) > nutz_b * 1.02 for z in zeilen)
        teile = [z.split() for z in zeilen]
        allein = len(worte) > 1 and any(
            len(t) == 1 and (t[0].strip(".,") in kurz or len(t[0].strip(".,")) < 8)
            for t in teile)
        return zeilen, zu_breit or allein

    ober = max(40, int(int(h) * 0.072))
    for fs in range(ober, 25, -2):
        zeilen, schlecht = pack(fs)
        if schlecht:
            continue
        if int(fs * 1.22) * len(zeilen) <= nutz_h:
            return zeilen, fs
    zeilen, _zu = pack(26)
    return zeilen, 26


def _vorspann_zeilen(kanal):
    """Kompatibel: der ganze Titel, noch nicht umbrochen."""
    text = _vorspann_text(kanal)
    return [text] if text else []


def _vorspann_jahr(zeile):
    z = str(zeile or "").strip()
    return bool(re.search(r"\d", z)) and len(z) <= 18


def _schluessel_szene(plan):
    """Der Moment, in dem es knallt. Nicht der ruhige Anfang und nicht der Schluss."""
    bilder = [s for s in plan or []
              if isinstance(s, dict) and s.get("quelle") and s.get("typ") != "clip"]
    if not bilder:
        bilder = [s for s in plan or [] if isinstance(s, dict) and s.get("quelle")]
    if not bilder:
        return None
    if len(bilder) == 1:
        return bilder[0]
    mitte = bilder[1:-1] if len(bilder) > 2 else bilder
    return mitte[len(mitte) // 2]


def _titel_prompt(kanal, text):
    """Nur die Szene plus der Anker und der Negativ dieses Kanals."""
    kern = " ".join(re.sub(r"\[[^\]]*\]", " ", text or "").split())
    lage = " ".join(str((kanal or {}).get("geschichte_thema") or "").split())
    try:
        import geschichte
        look = geschichte.STIL_TEXT.get(
            str((kanal or {}).get("geschichte_stil") or "").strip().lower()) or ""
        extra = geschichte._zusatz_tauglich((kanal or {}).get("stil_zusatz") or "")
        negativ = geschichte._zusatz_tauglich((kanal or {}).get("bild_negativ") or "")
    except Exception:
        look, extra, negativ = "", "", ""
    teile = [
        "Vertical frame. One still from the middle of this story.",
        "No readable text, no letters, no numbers, no logo, no watermark.",
        look,
        extra,
    ]
    if negativ:
        teile.append("Do not show: " + negativ)
    if lage:
        teile.append(lage)
    if kern:
        teile.append(kern[:500])
    return " ".join(x for x in teile if x)


def _titel_bild(kanal, plan):
    """Eigenes Bild der Schlüsselszene. Einmal malen, dann wiederverwenden."""
    try:
        d = szenen.laden(kanal)
        gespeichert = str(d.get("titelbild") or "")
        if gespeichert:
            pf = szenen.datei_pfad(kanal, gespeichert)
            if os.path.exists(pf) and os.path.getsize(pf) > 1024:
                return pf
    except Exception as e:
        print("[Szenen] Titelbild nicht lesbar: %s" % str(e)[:120])
        d = {}
    szene = _schluessel_szene(plan)
    if not szene:
        return None
    try:
        import bilder
        import time as _zeit
        ziel = os.path.join(
            szenen.ordner(kanal), "titel_%s.png" % _zeit.strftime("%H%M%S"))
        prompt = _titel_prompt(kanal, szene.get("text") or "")
        print("[Szenen] Titelbild wird gemalt, eine Schlüsselszene")
        p = bilder.erzeuge(kanal, prompt, ziel, seite=(kanal or {}).get("format") or "9:16")
        if p and os.path.exists(p) and os.path.getsize(p) > 1024:
            d = szenen.laden(kanal)
            d["titelbild"] = os.path.basename(p)
            szenen.speichern(kanal, d)
            return p
    except Exception as e:
        print("[Szenen] Titelbild nicht gemalt: %s" % str(e)[:160])
    quelle = szene.get("quelle")
    if quelle and os.path.exists(str(quelle)):
        print("[Szenen] Titelbild: Schlüsselszene aus dem Film, ohne neues Bild")
        return quelle
    return None


def _vorspann_ass(pfad, text, b, h):
    """Filmtitel in Oswald, Gold mit schwarzem Rand. Jedes Wort bleibt im Bild."""
    _montserrat, ordner = _cap_schrift("titel")
    schrift = "Oswald Bold" if os.path.isfile(os.path.join(ordner, "Oswald-Bold.ttf")) else _montserrat
    zeilen, fs = _vorspann_layout(text, b, h)
    if not zeilen:
        zeilen, fs = [str(text or "").upper()], 36
    abstand = int(fs * 1.12)
    block = abstand * max(0, len(zeilen) - 1) + fs
    y = int(h * 0.46) - block // 2
    rand = max(5, int(fs * 0.07))
    kopf = (
        "[Script Info]\nScriptType: v4.00+\nWrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\nPlayResX: %d\nPlayResY: %d\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: TT,%s,%d,&H005AC5F5,&H005AC5F5,&H00000000,&H00000000,"
        "0,0,0,0,100,100,1,0,1,%d,1,5,70,70,0,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        % (int(b), int(h), schrift, fs, rand))
    zeilen_ass = [kopf]
    mitte = int(b) // 2

    def _sicher(z):
        return z.replace("\\", "").replace("{", "(").replace("}", ")")

    for i, z in enumerate(zeilen):
        yy = y + i * abstand
        wort = _sicher(z)
        zeilen_ass.append(
            "Dialogue: 0,0:00:00.00,0:00:02.00,TT,,0,0,0,,"
            "{\\an5\\pos(%d,%d)\\blur0.4}%s\n" % (mitte, yy, wort))
    with open(pfad, "w", encoding="utf-8") as f:
        f.write("".join(zeilen_ass))
    print("[Szenen] Vorspann Gold %d, %d Zeilen: %s" % (fs, len(zeilen), " | ".join(zeilen)))


def _vorspann_stueck(kanal, plan, arbeit, b, h, fps):
    """Zwei Sekunden, eigenes Bild, keine Stimme. Pro Kanal abschaltbar."""
    if (kanal or {}).get("titelbild_an") is False:
        print("[Szenen] Erstes Bild ist aus")
        return None
    text = _vorspann_text(kanal)
    if not text or not plan:
        print("[Szenen] Vorspann ausgelassen, kein Titel")
        return None
    quelle = _titel_bild(kanal, plan)
    if not quelle or not os.path.exists(str(quelle)):
        print("[Szenen] Vorspann ausgelassen, kein Titelbild")
        return None
    bild = quelle
    if str(quelle).lower().endswith((".mp4", ".mov", ".m4v", ".webm", ".mkv")):
        stand = arbeit / "vorspann_bild.png"
        if _lauf(["ffmpeg", "-y", "-loglevel", "error", "-i", str(quelle),
                  "-frames:v", "1", str(stand)]).returncode != 0:
            return None
        bild = stand
    roh = arbeit / "vorspann_roh.mp4"
    if not _stueck_bild(bild, roh, "rein", 0, 2.0, b, h, fps, "fuellen", None, "mittel"):
        print("[Szenen] Vorspann-Bild ging nicht")
        return None
    textpfad = arbeit / "vorspann.ass"
    _vorspann_ass(textpfad, text, b, h)
    ziel = arbeit / "vorspann.mp4"
    r = _lauf(["ffmpeg", "-y", "-loglevel", "error", "-i", str(roh),
               "-vf", "vignette=angle=PI/5," + _cap_ass_filter("", textpfad, ""),
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
               "-pix_fmt", "yuv420p", "-an", str(ziel)])
    if r.returncode != 0 or not ziel.exists():
        print("[Szenen] Vorspann-Schrift ging nicht:", (r.stderr or "")[-180:])
        return None
    print("[Szenen] Vorspann 2 s: %s" % text)
    return str(ziel)


def baue(kanal, ziel_pfad, ordner=None):
    """Baut das Video aus den eigenen Szenen. Gibt den Pfad zurueck oder None."""
    import musik
    ordner = Path(ordner or os.path.dirname(str(ziel_pfad)))
    ordner.mkdir(parents=True, exist_ok=True)
    arbeit = ordner / "szenen_teile"
    arbeit.mkdir(exist_ok=True)
    b, h, fps = _masse(kanal)

    plan, daten = plan_bauen(kanal, str(arbeit))
    if not plan:
        print("[Szenen] Keine brauchbaren Szenen")
        return None
    gesamt = sum(s["dauer"] for s in plan)
    print("[Szenen] %d Szenen, zusammen %.1f Sekunden" % (len(plan), gesamt))
    if (kanal or {}).get("_bau_sprache"):
        print("[Szenen] Weitere Sprache, Bilder bleiben, keine neue Animation")
    else:
        plan = _ki_animieren(kanal, plan, arbeit)

    # 1. Videostuecke. Lange Bilder werden in mehrere Einstellungen geteilt,
    #    damit das Schnitttempo stimmt.
    grenze = _tempo_grenze(kanal)
    teile, schnittzeiten, uhr, sn = [], [], 0.0, 0
    ruhig = kanal.get("bewegung_an") is False
    if ruhig:
        print("[Szenen] Bewegung im Bild ist aus, Standbilder stehen still")
    for i, s in enumerate(plan):
        fig = _figur_fuer(kanal, s)
        bew = "aus" if ruhig else (s.get("bewegung") or "auto")
        if s["typ"] == "clip" or bew != "auto":
            stuecke = [s["dauer"]]
        else:
            stuecke = _schnitte(s["dauer"], grenze)
        for j, d in enumerate(stuecke):
            ziel = arbeit / ("v%02d_%02d.mp4" % (i, j))
            ok = (_stueck_clip(s["quelle"], ziel, d, b, h, fps, fig) if s["typ"] == "clip"
                  else _stueck_bild(s["quelle"], ziel, bew, sn, d, b, h, fps,
                                    s.get("passen") or "auto", fig,
                                    kanal.get("bewegung_staerke") or "sanft"))
            if not ok or not ziel.exists():
                print("[Szenen] Stueck %d fehlgeschlagen" % (i + 1))
                return None
            teile.append(ziel)
            if uhr > 0.05:
                schnittzeiten.append(uhr)
            uhr += d
            sn += 1
    vorspann = _vorspann_stueck(kanal, plan, arbeit, b, h, fps)
    if vorspann:
        teile.insert(0, Path(vorspann))
        for s in plan:
            s["start"] = float(s.get("start") or 0) + 2.0
        schnittzeiten = [t + 2.0 for t in schnittzeiten]
        gesamt += 2.0
    if len(teile) > len(plan):
        print("[Szenen] %d Einstellungen aus %d Szenen (Tempo: %s)"
              % (len(teile), len(plan), (kanal.get("tempo") or "normal")))
    abspann, ab_dauer, ab_quelle = _p52_abspann(kanal, arbeit, b, h, fps)
    if abspann:
        teile.append(Path(abspann))
    stumm = arbeit / "ohne_ton.mp4"
    if not _zusammen(teile, arbeit / "v.txt", stumm):
        print("[Szenen] Zusammenhaengen fehlgeschlagen")
        return None

    # 2. Sprachspur. Grok und die Sprecherstimme auf denselben Pegel.
    toene = _stimmen_angleichen(plan, arbeit)
    if vorspann:
        w = arbeit / "a_vorspann.wav"
        _stille(w, 2.0)
        toene.insert(0, w)
    musik_bis = gesamt          # Die Musik endet mit der letzten Szene
    if abspann:
        w = arbeit / "a_abspann.wav"
        # Schlussbild ohne den Dialog, der in der Datei schon drinsteckt.
        _stille(w, ab_dauer)
        print("[Szenen] Abspann ohne eigenen Dialog")
        toene.append(w)
        gesamt += ab_dauer
    stimme = arbeit / "stimme.wav"
    if not _zusammen(toene, arbeit / "a.txt", stimme):
        print("[Szenen] Tonspur fehlgeschlagen")
        return None
    return _fertig(kanal, plan, daten, stumm, stimme, arbeit, ziel_pfad, gesamt,
                   b, h, musik, schnittzeiten, musik_bis=musik_bis)


def _musikdatei(kanal, daten, gesamt, arbeit, musik):
    """Eigenes Lied aus den Szenen, sonst der normale Weg."""
    eigen = daten.get("musik")
    if eigen:
        p = szenen.datei_pfad(kanal, eigen)
        if os.path.exists(p):
            return p
    try:
        return musik.hole_musik(kanal, gesamt, str(arbeit))
    except Exception as e:
        print("[Szenen] Keine Musik:", e)
        return None


def _lautheit(pfad):
    """Gemessene Lautheit in LUFS, oder None."""
    r = _lauf(["ffmpeg", "-hide_banner", "-nostats", "-i", str(pfad),
               "-af", "ebur128=framelog=quiet", "-f", "null", "-"])
    treffer = re.findall(r"I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", r.stderr or "")
    try:
        return float(treffer[-1]) if treffer else None
    except Exception:
        return None


def _einblendung_filter(kanal, gesamt, b, h, quelle):
    """Baut den Filter fuer die Folgen/Like/Abo-Grafik. (Filter, Eingaenge)."""
    if not (kanal.get("cta_anfang") or kanal.get("cta_mitte") or kanal.get("cta_ende")):
        return None, []
    try:
        import einblendung
    except Exception as e:
        print("[Szenen] Einblendung nicht nutzbar:", e)
        return None, []

    def zahl(name, standard, kleinst, groesst):
        try:
            return max(kleinst, min(groesst, float(kanal.get(name, standard))))
        except Exception:
            return standard

    hoehe = max(30, int(h * zahl("eb_groesse", 7.0, 3.0, 20.0) / 100.0))
    text = kanal.get("eb_text")
    if text is None:
        text = "FOLGEN"
    pfad = einblendung.datei(kanal.get("eb_art") or "folgen", text, hoehe,
                             kanal.get("eb_farbe") or "")
    if not pfad:
        return None, []
    fenster = einblendung.zeiten(kanal, gesamt, zahl("eb_dauer", 2.6, 0.8, 8.0))
    if not fenster:
        return None, []
    platz = kanal.get("eb_platz") or "links_unten"
    rand = int(b * 0.05)
    unten = int(h * 0.30)
    oben = int(h * 0.11)
    links = platz.startswith("links")
    mitte = platz.startswith("mitte")
    hoch = platz.endswith("_oben")
    y0 = str(oben) if hoch else "H-h-%d" % unten
    teile = ["[2:v]format=rgba,split=%d%s" % (len(fenster),
             "".join("[e%d]" % i for i in range(len(fenster))))]
    rein = quelle
    for i, (a, e) in enumerate(fenster):
        pp = (r"min(min(1\,max(0\,(t-%.3f)/0.30))\,min(1\,max(0\,(%.3f-t)/0.30)))"
              % (a, e))
        if mitte:
            x = "(W-w)/2"
            y = "%s+h*(1-%s)" % (y0, pp)
        elif links:
            x = "%d-w*(1-%s)" % (rand, pp)
            y = y0
        else:
            x = "W-w-%d+w*(1-%s)" % (rand, pp)
            y = y0
        raus = "[vout]" if i == len(fenster) - 1 else "[eo%d]" % i
        teile.append("%s[e%d]overlay=x='%s':y='%s':format=auto:"
                     r"enable='between(t\,%.3f\,%.3f)'%s"
                     % (rein, i, x, y, a, e, raus))
        rein = raus
    print("[Szenen] Einblendung %dx eingeblendet" % len(fenster))
    return ";".join(teile), ["-i", str(pfad)]


def _fertig(kanal, plan, daten, stumm, stimme, arbeit, ziel_pfad, gesamt, b, h,
            musik, schnitte=None, musik_bis=None):
    """musik_bis: wann die Kanalmusik endet. Ohne Angabe laeuft sie bis zum
    Schluss; mit Abspann endet sie mit der letzten Szene, damit der Abspann
    mit seinem eigenen Ton dasteht."""
    ziel_pfad = Path(ziel_pfad)
    ziel_pfad.parent.mkdir(parents=True, exist_ok=True)

    def zahl(name, standard, kleinst, groesst):
        try:
            return max(kleinst, min(groesst, float(kanal.get(name, standard))))
        except Exception:
            return standard

    leise = zahl("musik_leise", 12.0, 0.0, 150.0) / 100.0
    laut = zahl("musik_laut", 75.0, 0.0, 150.0) / 100.0
    ziel_lufs = zahl("lautheit", -14.0, -30.0, -6.0)
    ein = zahl("musik_ein", 1.0, 0.0, 10.0)
    aus = zahl("musik_aus", 1.5, 0.0, 10.0)
    mus_ende = gesamt if musik_bis is None else max(0.5, min(gesamt, float(musik_bis)))
    ein = min(ein, max(0.0, mus_ende / 3.0))
    aus = min(aus, max(0.0, mus_ende / 3.0))
    anheben = kanal.get("musik_anheben", True) is not False

    lied = _musikdatei(kanal, daten, gesamt, arbeit, musik)
    knack = _knackspur(kanal, arbeit, gesamt, schnitte)
    knack_pegel = zahl("schnitt_laut", 35.0, 0.0, 150.0) / 100.0

    # 1. Ton mischen: Stimme, Musik mit Lautstaerkekurve, Schnittgeraeusche
    ton = arbeit / "ton.wav"
    befehl = ["ffmpeg", "-y", "-loglevel", "error", "-i", str(stimme)]
    stufen, quellen, nr = [], ["[0:a]"], 1
    if lied:
        befehl += ["-stream_loop", "-1", "-i", str(lied)]
        blenden = ""
        if ein > 0.05:
            blenden += ",afade=t=in:st=0:d=%.2f" % ein
        if aus > 0.05:
            blenden += ",afade=t=out:st=%.3f:d=%.2f" % (max(0.0, mus_ende - aus), aus)
        stufen.append("[%d:a]atrim=0:%.3f,asetpts=N/SR/TB,volume='%s':eval=frame%s[mus]"
                      % (nr, mus_ende, _musik_ausdruck(plan, leise, laut, anheben), blenden))
        quellen.append("[mus]")
        nr += 1
    if knack and knack_pegel > 0.01:
        befehl += ["-i", str(knack)]
        stufen.append("[%d:a]volume=%.3f[knk]" % (nr, knack_pegel))
        quellen.append("[knk]")
        nr += 1
    if len(quellen) < 2:
        graph = "[0:a]anull[o]"
    else:
        graph = (";".join(stufen) + ";" + "".join(quellen)
                 + "amix=inputs=%d:duration=first:dropout_transition=0:normalize=0[o]"
                 % len(quellen))
    befehl += ["-filter_complex", graph, "-map", "[o]", "-ac", "2", "-ar", "48000",
               "-c:a", "pcm_s16le", "-t", "%.3f" % gesamt, str(ton)]
    r = _lauf(befehl)
    if r.returncode or not ton.exists():
        print("[Szenen] Tonmischung:", (r.stderr or "")[-300:])
        return None

    # 2. Lautheit messen und mit festem Faktor angleichen
    ist = _lautheit(ton)
    gewinn = 0.0
    if ist is not None and ist > -70:
        gewinn = max(-20.0, min(20.0, ziel_lufs - ist))
        print("[Szenen] Lautheit %.1f LUFS, angeglichen um %+.1f dB" % (ist, gewinn))

    # 3. Video, Ton und Untertitel zusammenfuehren
    ass = _ass(plan, str(arbeit / "ut.ass"), b, h, kanal)
    hat_ut = any(s["untertitel"] and s["text"] for s in plan)
    filter_teile = ["[1:a]volume=%.2fdB,alimiter=limit=0.97[ton]" % gewinn]
    v = "[0:v]"
    _lk = _p56_look(kanal)
    if _lk:
        filter_teile.append("%s%s[lk]" % (v, _lk))
        v = "[lk]"
        print("[Szenen] Bildstimmung: %s" % bildstimmung(kanal))
    if hat_ut:
        filter_teile.append(_cap_ass_filter(v, ass, "[vid]"))
        v = "[vid]"
    eb_filter, eb_ein = _einblendung_filter(kanal, gesamt, b, h, v)
    if eb_filter:
        filter_teile.append(eb_filter)
        v = "[vout]"
    befehl = (["ffmpeg", "-y", "-loglevel", "error", "-i", str(stumm), "-i", str(ton)]
              + eb_ein
              + ["-filter_complex", ";".join(filter_teile), "-map", v, "-map", "[ton]",
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-pix_fmt", "yuv420p",
              "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
              "-t", "%.3f" % gesamt, str(ziel_pfad)])
    r = _lauf(befehl)
    if r.returncode or not ziel_pfad.exists():
        print("[Szenen] ffmpeg:", (r.stderr or "")[-400:])
        return None
    print("[Szenen] fertig: %s (%.1f s)" % (ziel_pfad.name, _dauer(ziel_pfad)))
    try:
        import shutil
        shutil.rmtree(str(arbeit), ignore_errors=True)
    except Exception:
        pass
    return str(ziel_pfad)


# ---------- Nachtrag p55: Untertitel-Stile ----------

P55_STILE = ("klassisch", "kino", "fett")

_p55_ass_alt = _ass


def _p55_kopf(b, h, schrift, fs, vorn, aussen, fett, spacing,
              rand, schatten, ml, mv):
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n"
        "PlayResX: %d\n"
        "PlayResY: %d\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: TT,%s,%d,%s,&H00FFFFFF,%s,&H96000000,"
        "%d,0,0,0,100,100,%d,0,1,%d,%d,2,%d,%d,%d,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
        % (b, h, schrift, fs, vorn, aussen, fett, spacing,
           rand, schatten, ml, ml, mv))


def _ass(plan, ziel, b, h, kanal=None):
    """Wie bisher, aber mit waehlbarem Stil."""
    k = kanal or {}
    stil = str(k.get("untertitel_stil") or "klassisch").strip().lower()
    if stil not in P55_STILE or stil == "klassisch":
        return _p55_ass_alt(plan, ziel, b, h, kanal)

    import video_bauen as vb
    gewaehlt = (k.get("untertitel_schrift") or "auto")
    try:
        schrift = vb._tt_schrift() if gewaehlt in ("", "auto") else gewaehlt
    except Exception:
        schrift = "DejaVu Sans"
    try:
        groesse = max(20.0, min(120.0, float(k.get("untertitel_groesse") or 48)))
    except Exception:
        groesse = 48.0
    try:
        woerter = int(k.get("untertitel_woerter") or 3)
    except Exception:
        woerter = 3
    woerter = max(1, min(6, woerter))
    caps = k.get("untertitel_caps") is not False

    if stil == "kino":
        fs = max(18, int(h * 0.032 * groesse / 48.0))
        spacing = max(3, int(fs * 0.24))
        vorn, aussen = "&H28FFFFFF", "&HB4000000"
        fett = 0
        rand, schatten = max(2, int(fs * 0.10)), 0
        mv = int(h * 0.47)
        blende = "\\fad(260,260)"
        caps = True
    else:
        fs = max(28, int(h * 0.058 * groesse / 48.0))
        spacing = 0
        vorn, aussen = "&H00FFFFFF", "&H00000000"
        fett = -1
        rand, schatten = max(4, int(fs * 0.14)), max(2, int(fs * 0.06))
        mv = int(h * 0.30)
        blende = "\\fad(60,60)"

    ml = int(b * 0.075)
    zeilen = [_p55_kopf(b, h, schrift, fs, vorn, aussen, fett, spacing,
                        rand, schatten, ml, mv)]
    for s in plan:
        if not s["untertitel"] or not (s["text"] or "").strip():
            continue
        stuecke = vb._tt_stuecke(_ohne_anfuehrung(s["text"]),
                                 max_w=woerter, max_z=max(10, woerter * 6))
        if not stuecke:
            continue
        zeichen = [max(1, len(" ".join(x))) for x in stuecke]
        summe = float(sum(zeichen))
        zeit = s["start"]
        for st, z in zip(stuecke, zeichen):
            d = max(0.45, s["dauer"] * z / summe)
            text = " ".join(st).replace("{", "(").replace("}", ")")
            if caps:
                text = text.upper()
            zeilen.append("Dialogue: 0,%s,%s,TT,,0,0,0,,{%s}%s\n"
                          % (vb._tt_zeit(zeit),
                             vb._tt_zeit(min(zeit + d, s["start"] + s["dauer"])),
                             blende, text))
            zeit += d
    with open(ziel, "w", encoding="utf-8") as f:
        f.write("".join(zeilen))
    print("[Szenen] Untertitel-Stil: %s" % stil)
    return ziel


# ---------- Nachtrag p56: einheitlicher Look ----------

P56_STILE = {
    "aus": "",
    "kalt": ("eq=contrast=1.10:saturation=0.80:gamma=0.97,"
             "colorbalance=rs=-0.03:gs=-0.01:bs=0.07:rm=-0.02:bm=0.05,"
             "vignette=a=PI/4.5"),
    "warm": ("eq=contrast=1.08:saturation=0.94:gamma=0.99,"
             "colorbalance=rs=0.05:gs=0.01:bs=-0.05:rm=0.03:bm=-0.02,"
             "vignette=a=PI/5"),
    "hart": ("eq=contrast=1.26:saturation=0.50:gamma=1.04,"
             "colorbalance=bs=0.04,"
             "vignette=a=PI/4"),
}

P56_KORN = True


def _p56_look(kanal):
    """Die Filterkette fuer den Look, oder leer wenn keiner gewuenscht ist."""
    k = kanal or {}
    if k.get("look_an") is False:
        return ""
    stil = str(k.get("look_stil") or "kalt").strip().lower()
    kette = P56_STILE.get(stil)
    if kette is None:
        kette = P56_STILE["kalt"]
    if not kette:
        return ""
    try:
        korn = int(max(0, min(30, float(k.get("look_korn", 7)))))
    except Exception:
        korn = 7
    if korn and P56_KORN:
        kette += ",noise=alls=%d:allf=t+u" % korn
    return kette + ",format=yuv420p"


# ---------- Nachtrag p57: Untertitel Wort fuer Wort ----------

_p57_ass_alt = _ass


def _p57_kopf(b, h, schrift, fs, rand, ml, mv):
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n"
        "PlayResX: %d\n"
        "PlayResY: %d\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: TT,%s,%d,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,"
        "-1,0,0,0,100,100,0,0,1,%d,0,2,%d,%d,%d,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n" % (b, h, schrift, fs, rand, ml, ml, mv))


def _ass(plan, ziel, b, h, kanal=None):
    """Wort fuer Wort, sonst wie bisher."""
    k = kanal or {}
    stil = str(k.get("untertitel_stil") or "klassisch").strip().lower()
    if stil != "wortweise":
        return _p57_ass_alt(plan, ziel, b, h, kanal)

    import video_bauen as vb
    gewaehlt = (k.get("untertitel_schrift") or "auto")
    try:
        schrift = vb._tt_schrift() if gewaehlt in ("", "auto") else gewaehlt
    except Exception:
        schrift = "DejaVu Sans"
    try:
        groesse = max(20.0, min(120.0, float(k.get("untertitel_groesse") or 48)))
    except Exception:
        groesse = 48.0
    try:
        woerter = int(k.get("untertitel_woerter") or 3)
    except Exception:
        woerter = 3
    woerter = max(1, min(3, woerter - 1))

    gross = max(30, int(h * 0.050 * groesse / 48.0))
    klein = max(20, int(gross * 0.72))
    rand = max(3, int(gross * 0.10))
    ml = int(b * 0.055)
    mv = int(h * 0.47)
    hell, grau = "&HFFFFFF&", "&HB4B4B4&"

    zeilen = [_p57_kopf(b, h, schrift, gross, rand, ml, mv)]
    for s in plan:
        if not s["untertitel"] or not (s["text"] or "").strip():
            continue
        stuecke = vb._tt_stuecke(_ohne_anfuehrung(s["text"]),
                                 max_w=woerter, max_z=max(9, woerter * 7))
        if not stuecke:
            continue
        zeichen = [max(1, len(" ".join(x))) for x in stuecke]
        summe = float(sum(zeichen))
        zeit = s["start"]
        ende = s["start"] + s["dauer"]
        for st, z in zip(stuecke, zeichen):
            d = max(0.40, s["dauer"] * z / summe)
            worte = [w.replace("{", "(").replace("}", ")").upper() for w in st]
            laengen = [max(1, len(w)) for w in worte]
            gesamt = float(sum(laengen))
            w_zeit = zeit
            for j, w in enumerate(worte):
                w_dauer = max(0.18, d * laengen[j] / gesamt)
                teile = []
                for i, wort in enumerate(worte):
                    if i == j:
                        teile.append("{\\fs%d\\1c%s}%s" % (gross, hell, wort))
                    else:
                        teile.append("{\\fs%d\\1c%s}%s" % (klein, grau, wort))
                zeilen.append(
                    "Dialogue: 0,%s,%s,TT,,0,0,0,,{\\blur5}%s\n"
                    % (vb._tt_zeit(w_zeit),
                       vb._tt_zeit(min(w_zeit + w_dauer, ende)),
                       " ".join(teile)))
                w_zeit += w_dauer
            zeit += d
    with open(ziel, "w", encoding="utf-8") as f:
        f.write("".join(zeilen))
    print("[Szenen] Untertitel-Stil: wortweise")
    return ziel


# ---------- Nachtrag p58: Untertitel an der echten Stimme ----------

import re as _p58_re
import subprocess as _p58_sub

_p58_ass_alt = _ass

P58_STILE = ("kino", "fett", "wortweise")


def _p58_segmente(pfad, dauer):
    """Wo in dieser Tondatei wirklich gesprochen wird.

    Gibt [(von, bis), ...] in Sekunden, oder None wenn es nicht geht.
    """
    if not pfad or not os.path.exists(str(pfad)) or dauer <= 0.05:
        return None
    try:
        r = _p58_sub.run(["ffmpeg", "-v", "info", "-i", str(pfad), "-af",
                          "silencedetect=noise=-33dB:d=0.16", "-f", "null", "-"],
                         capture_output=True, text=True, timeout=90)
    except Exception:
        return None
    txt = (r.stderr or "") + (r.stdout or "")
    marken = [(m.group(1), float(m.group(2))) for m in
              _p58_re.finditer(r"silence_(start|end):\s*(-?\d+(?:\.\d+)?)", txt)]
    seg, pos = [], 0.0
    for art, wert in marken:
        wert = max(0.0, min(dauer, wert))
        if art == "start":
            if pos is not None and wert - pos > 0.04:
                seg.append((pos, wert))
            pos = None
        else:
            pos = wert
    if pos is not None and dauer - pos > 0.04:
        seg.append((pos, dauer))
    gesamt = sum(b - a for a, b in seg)
    # Nichts erkannt, alles Stille, oder kaum Pausen: dann lohnt es nicht
    if not seg or gesamt < 0.25 * dauer:
        return None
    return seg


def _p58_gewicht(wort):
    """Wie lange dieses Wort ungefaehr zu sprechen dauert."""
    silben = len(_p58_re.findall(r"[aeiouäöüyAEIOUÄÖÜY]+", wort)) or 1
    return float(silben) + 0.12 * len(wort)


def _p58_uhr(seg, t):
    """Rechnet reine Sprechzeit in echte Zeit in der Szene um."""
    rest = max(0.0, t)
    for a, b in seg:
        d = b - a
        if rest <= d:
            return a + rest
        rest -= d
    return seg[-1][1] if seg else t


def _p58_wortzeiten(s, worte):
    """Startzeit je Wort, an der echten Stimme ausgerichtet.

    Faellt auf die alte, gleichmaessige Verteilung zurueck, wenn die Tondatei
    fehlt oder nichts zu messen ist.
    """
    start = float(s.get("start") or 0.0)
    dauer = float(s.get("dauer") or 0.0)
    gew = [_p58_gewicht(w) for w in worte]
    summe = sum(gew) or 1.0
    seg = _p58_segmente(s.get("ton"), dauer)
    if not seg:
        zeiten, lauf = [], 0.0
        for g in gew:
            zeiten.append(start + lauf)
            lauf += dauer * g / summe
        return zeiten + [start + dauer], False
    sprech = sum(b - a for a, b in seg)
    zeiten, lauf = [], 0.0
    for g in gew:
        zeiten.append(start + _p58_uhr(seg, lauf))
        lauf += sprech * g / summe
    return zeiten + [start + dauer], True


def _p58_stil(k, h, b):
    """Die Masse fuer einen der drei Stile."""
    stil = str(k.get("untertitel_stil") or "").strip().lower()
    try:
        groesse = max(20.0, min(120.0, float(k.get("untertitel_groesse") or 48)))
    except Exception:
        groesse = 48.0
    if stil == "kino":
        fs = max(18, int(h * 0.032 * groesse / 48.0))
        return dict(stil=stil, gross=fs, klein=fs, spacing=max(3, int(fs * 0.24)),
                    vorn="&H28FFFFFF", aussen="&HB4000000", fett=0,
                    rand=max(2, int(fs * 0.10)), schatten=0, mv=int(h * 0.47),
                    ml=int(b * 0.075), blende="\\fad(260,260)", caps=True,
                    wortweise=False, wrap=0)
    if stil == "fett":
        fs = max(28, int(h * 0.058 * groesse / 48.0))
        return dict(stil=stil, gross=fs, klein=fs, spacing=0,
                    vorn="&H00FFFFFF", aussen="&H00000000", fett=-1,
                    rand=max(4, int(fs * 0.14)), schatten=max(2, int(fs * 0.06)),
                    mv=int(h * 0.30), ml=int(b * 0.075),
                    blende="\\fad(60,60)", caps=None, wortweise=False, wrap=0)
    fs = max(30, int(h * 0.050 * groesse / 48.0))
    return dict(stil="wortweise", gross=fs, klein=max(20, int(fs * 0.72)),
                spacing=0, vorn="&H00FFFFFF", aussen="&H00000000", fett=-1,
                rand=max(3, int(fs * 0.10)), schatten=0, mv=int(h * 0.47),
                ml=int(b * 0.055), blende="", caps=True, wortweise=True, wrap=2)


def _p58_kopf(b, h, schrift, m):
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "WrapStyle: %d\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n"
        "PlayResX: %d\n"
        "PlayResY: %d\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: TT,%s,%d,%s,&H00FFFFFF,%s,&H00000000,"
        "%d,0,0,0,100,100,%d,0,1,%d,%d,2,%d,%d,%d,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
        % (m["wrap"], b, h, schrift, m["gross"], m["vorn"], m["aussen"],
           m["fett"], m["spacing"], m["rand"], m["schatten"],
           m["ml"], m["ml"], m["mv"]))


def _ass(plan, ziel, b, h, kanal=None):
    """Untertitel, an den Sprechpausen ausgerichtet."""
    k = kanal or {}
    stil = str(k.get("untertitel_stil") or "klassisch").strip().lower()
    if stil not in P58_STILE or k.get("untertitel_takt") is False:
        return _p58_ass_alt(plan, ziel, b, h, kanal)

    import video_bauen as vb
    gewaehlt = (k.get("untertitel_schrift") or "auto")
    try:
        schrift = vb._tt_schrift() if gewaehlt in ("", "auto") else gewaehlt
    except Exception:
        schrift = "DejaVu Sans"
    try:
        woerter = int(k.get("untertitel_woerter") or 3)
    except Exception:
        woerter = 3
    woerter = max(1, min(6, woerter))
    m = _p58_stil(k, h, b)
    if m["wortweise"]:
        woerter = max(1, min(3, woerter - 1))
    caps = m["caps"]
    if caps is None:
        caps = k.get("untertitel_caps") is not False

    zeilen = [_p58_kopf(b, h, schrift, m)]
    gemessen, gesamt = 0, 0
    for s in plan:
        if not s["untertitel"] or not (s["text"] or "").strip():
            continue
        stuecke = vb._tt_stuecke(_ohne_anfuehrung(s["text"]),
                                 max_w=woerter, max_z=max(10, woerter * 6))
        if not stuecke:
            continue
        gesamt += 1
        flach = [w for st in stuecke for w in st]
        zeiten, echt = _p58_wortzeiten(s, flach)
        if echt:
            gemessen += 1
        i = 0
        for st in stuecke:
            n = len(st)
            worte = [w.replace("{", "(").replace("}", ")") for w in st]
            if caps:
                worte = [w.upper() for w in worte]
            if m["wortweise"]:
                for j in range(n):
                    teile = []
                    for q, wort in enumerate(worte):
                        if q == j:
                            teile.append("{\\fs%d\\1c&HFFFFFF&}%s" % (m["gross"], wort))
                        else:
                            teile.append("{\\fs%d\\1c&HB4B4B4&}%s" % (m["klein"], wort))

                    zeilen.append("Dialogue: 0,%s,%s,TT,,0,0,0,,{\\blur5}%s\n"
                                  % (vb._tt_zeit(zeiten[i + j]),
                                     vb._tt_zeit(max(zeiten[i + j] + 0.12, zeiten[i + j + 1])),
                                     " ".join(teile)))
            else:
                zeilen.append("Dialogue: 0,%s,%s,TT,,0,0,0,,{%s}%s\n"
                              % (vb._tt_zeit(zeiten[i]),
                                 vb._tt_zeit(max(zeiten[i] + 0.2, zeiten[i + n])),
                                 m["blende"], " ".join(worte)))
            i += n
    with open(ziel, "w", encoding="utf-8") as f:
        f.write("".join(zeilen))
    print("[Szenen] Untertitel-Stil: %s, %d von %d Szenen an der Stimme ausgerichtet"
          % (m["stil"], gemessen, gesamt))
    return ziel


# ---------- Nachtrag p60: kein halber Bildschirm, Tiefen anheben ----------

P60_GRENZE = 0.30

_p60_passen_alt = _p44_passen
_p60_look_alt = _p56_look


def _p60_passen(quelle, b, h, wunsch="auto"):
    """Wie bisher, aber bei grosser Abweichung lieber beschneiden."""
    if wunsch in ("ganz", "fuellen"):
        return wunsch
    masse = _p44_masse_der_quelle(quelle)
    if not masse:
        return "fuellen"
    try:
        soll = float(b) / float(h)
        ist = float(masse[0]) / float(masse[1])
    except Exception:
        return "fuellen"
    ab = abs(ist - soll) / soll
    if ab > P60_GRENZE:
        # Der Rahmen wuerde mehr als ein Viertel des Schirms fressen
        return "fuellen"
    return _p60_passen_alt(quelle, b, h, wunsch)


_p44_passen = _p60_passen


def _p56_look(kanal):
    """Wie bisher, dazu ein leichtes Anheben der Tiefen."""
    kette = _p60_look_alt(kanal)
    if not kette:
        return kette
    k = kanal or {}
    try:
        hoch = max(0, min(20, int(float(k.get("look_schatten", 4)))))
    except Exception:
        hoch = 4
    if not hoch:
        return kette
    lift = hoch / 100.0
    kurve = "curves=all='0/%.3f 0.5/0.5 1/1'" % lift
    # vor Korn und format, damit das Korn nicht mit angehoben wird
    if ",noise=" in kette:
        a, b2 = kette.split(",noise=", 1)
        return a + "," + kurve + ",noise=" + b2
    if kette.endswith(",format=yuv420p"):
        return kette[:-len(",format=yuv420p")] + "," + kurve + ",format=yuv420p"
    return kette + "," + kurve


# ---------- Nachtrag p61: Untertitel laeuft nicht in den Nachlauf ----------

_p61_wortzeiten_alt = _p58_wortzeiten


def _p61_tonlaenge(s):
    """Wie lang die Tondatei dieser Szene wirklich ist."""
    pfad = s.get("ton")
    if not pfad:
        return 0.0
    try:
        d = float(_dauer(pfad) or 0.0)
    except Exception:
        return 0.0
    return d if d > 0.05 else 0.0


def _p61_wortzeiten(s, worte):
    """Wie bisher, aber gemessen wird die Tonspur, nicht die Szenendauer.

    Das letzte Wort bleibt bis zum Szenenende stehen.
    """
    start = float(s.get("start") or 0.0)
    dauer = float(s.get("dauer") or 0.0)
    ton = _p61_tonlaenge(s)
    if ton <= 0.05 or dauer <= 0.05 or ton >= dauer - 0.05:
        return _p61_wortzeiten_alt(s, worte)
    # Nur die gesprochene Zeit zum Verteilen benutzen
    kurz = dict(s)
    kurz["dauer"] = ton
    zeiten, echt = _p61_wortzeiten_alt(kurz, worte)
    # ... das letzte Wort aber bis zum Szenenende stehenlassen
    zeiten = list(zeiten)
    zeiten[-1] = start + dauer
    return zeiten, echt


_p58_wortzeiten = _p61_wortzeiten


# ---------- Nachtrag p62: Wortzahl gilt, zwei neue Stile ----------

_p62_ass_alt = _ass

P62_STILE = ("kino", "fett", "wortweise", "knall", "karaoke")


def _p62_farbe(wert, ersatz="#FFD400"):
    """#RRGGBB in das Format, das Untertitel brauchen: &H00BBGGRR."""
    s = str(wert or "").strip().lstrip("#")
    if len(s) != 6:
        s = str(ersatz).lstrip("#")
    try:
        r, g, b = int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)
    except Exception:
        return "&H0000D4FF&"
    return "&H00%02X%02X%02X&" % (b, g, r)


def _p62_mass(k, h, b, stil, n):
    """Masse fuer einen Stil, abhaengig von der Wortzahl."""
    try:
        groesse = max(20.0, min(120.0, float(k.get("untertitel_groesse") or 48)))
    except Exception:
        groesse = 48.0
    # je mehr Woerter nebeneinander, desto kleiner, sonst laeuft es raus
    schrumpf = {1: 1.12, 2: 1.0, 3: 0.88, 4: 0.78, 5: 0.70, 6: 0.64}.get(n, 0.78)
    vorn = _p62_farbe(k.get("untertitel_farbe_aktiv"))

    if stil == "kino":
        fs = max(18, int(h * 0.032 * groesse / 48.0 * (0.92 + 0.08 * schrumpf)))
        return dict(gross=fs, klein=fs, spacing=max(3, int(fs * 0.24)),
                    prim="&H28FFFFFF", aussen="&HB4000000", fett=0,
                    rand=max(2, int(fs * 0.10)), schatten=0,
                    mv=int(h * 0.47), ml=int(b * 0.075), wrap=0,
                    blende="\\fad(260,260)", caps=True, art="ganz", vorn=vorn)
    if stil == "fett":
        fs = max(28, int(h * 0.058 * groesse / 48.0 * schrumpf))
        return dict(gross=fs, klein=fs, spacing=0,
                    prim="&H00FFFFFF", aussen="&H00000000", fett=-1,
                    rand=max(4, int(fs * 0.14)), schatten=max(2, int(fs * 0.06)),
                    mv=int(h * 0.30), ml=int(b * 0.075), wrap=0,
                    blende="\\fad(60,60)", caps=None, art="ganz", vorn=vorn)
    if stil == "knall":
        fs = max(30, int(h * 0.056 * groesse / 48.0 * schrumpf))
        return dict(gross=fs, klein=fs, spacing=0,
                    prim="&H00FFFFFF", aussen="&H00000000", fett=-1,
                    rand=max(4, int(fs * 0.15)), schatten=max(2, int(fs * 0.07)),
                    mv=int(h * 0.34), ml=int(b * 0.055), wrap=2,
                    blende="", caps=True, art="wort", vorn=vorn)
    if stil == "karaoke":
        fs = max(28, int(h * 0.050 * groesse / 48.0 * schrumpf))
        return dict(gross=fs, klein=fs, spacing=0,
                    prim="&H00FFFFFF", aussen="&H00000000", fett=-1,
                    rand=max(3, int(fs * 0.13)), schatten=0,
                    mv=int(h * 0.40), ml=int(b * 0.055), wrap=2,
                    blende="", caps=True, art="fuellen", vorn=vorn)
    fs = max(30, int(h * 0.050 * groesse / 48.0 * schrumpf))
    return dict(gross=fs, klein=max(20, int(fs * 0.72)), spacing=0,
                prim="&H00FFFFFF", aussen="&H00000000", fett=-1,
                rand=max(3, int(fs * 0.10)), schatten=0,
                mv=int(h * 0.47), ml=int(b * 0.055), wrap=2,
                blende="", caps=True, art="gross", vorn=vorn)


def _p62_kopf(b, h, schrift, m):
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "WrapStyle: %d\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n"
        "PlayResX: %d\n"
        "PlayResY: %d\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: TT,%s,%d,%s,&H00FFFFFF,%s,&H00000000,"
        "%d,0,0,0,100,100,%d,0,1,%d,%d,2,%d,%d,%d,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
        % (m["wrap"], b, h, schrift, m["gross"], m["prim"], m["aussen"],
           m["fett"], m["spacing"], m["rand"], m["schatten"],
           m["ml"], m["ml"], m["mv"]))


P62_POP = "{\\fscx88\\fscy88\\t(0,110,\\fscx100\\fscy100)}"


def _ass(plan, ziel, b, h, kanal=None):
    """Untertitel in fuenf Stilen, an den Sprechpausen ausgerichtet."""
    k = kanal or {}
    stil = str(k.get("untertitel_stil") or "klassisch").strip().lower()
    if stil not in P62_STILE or k.get("untertitel_takt") is False:
        return _p62_ass_alt(plan, ziel, b, h, kanal)

    import video_bauen as vb
    gewaehlt = (k.get("untertitel_schrift") or "auto")
    try:
        schrift = vb._tt_schrift() if gewaehlt in ("", "auto") else gewaehlt
    except Exception:
        schrift = "DejaVu Sans"
    try:
        n = int(k.get("untertitel_woerter") or 3)
    except Exception:
        n = 3
    n = max(1, min(6, n))
    m = _p62_mass(k, h, b, stil, n)
    caps = m["caps"]
    if caps is None:
        caps = k.get("untertitel_caps") is not False

    zeilen = [_p62_kopf(b, h, schrift, m)]
    gemessen, gesamt = 0, 0
    for s in plan:
        if not s["untertitel"] or not (s["text"] or "").strip():
            continue
        stuecke = vb._tt_stuecke(_ohne_anfuehrung(s["text"]),
                                 max_w=n, max_z=max(10, n * 7))
        if not stuecke:
            continue
        gesamt += 1
        flach = [w for st in stuecke for w in st]
        zeiten, echt = _p58_wortzeiten(s, flach)
        if echt:
            gemessen += 1
        i = 0
        for st in stuecke:
            anz = len(st)
            worte = [w.replace("{", "(").replace("}", ")") for w in st]
            if caps:
                worte = [w.upper() for w in worte]

            if m["art"] == "ganz":
                zeilen.append("Dialogue: 0,%s,%s,TT,,0,0,0,,{%s}%s\n"
                              % (vb._tt_zeit(zeiten[i]),
                                 vb._tt_zeit(max(zeiten[i] + 0.2, zeiten[i + anz])),
                                 m["blende"], " ".join(worte)))
                i += anz
                continue

            for j in range(anz):
                teile = []
                for q, wort in enumerate(worte):
                    if m["art"] == "gross":
                        if q == j:
                            teile.append("{\\fs%d\\1c&HFFFFFF&}%s" % (m["gross"], wort))
                        else:
                            teile.append("{\\fs%d\\1c&HB4B4B4&}%s" % (m["klein"], wort))
                    elif m["art"] == "wort":
                        if q == j:
                            teile.append("{\\1c%s}%s" % (m["vorn"], wort))
                        else:
                            teile.append("{\\1c&HFFFFFF&}%s" % wort)
                    else:   # fuellen
                        if q <= j:
                            teile.append("{\\1c%s}%s" % (m["vorn"], wort))
                        else:
                            teile.append("{\\1c&HFFFFFF&}%s" % wort)
                vorn_tag = P62_POP if (j == 0 and m["art"] in ("wort", "fuellen")) else ""
                zeilen.append("Dialogue: 0,%s,%s,TT,,0,0,0,,%s%s\n"
                              % (vb._tt_zeit(zeiten[i + j]),
                                 vb._tt_zeit(max(zeiten[i + j] + 0.10, zeiten[i + j + 1])),
                                 vorn_tag, " ".join(teile)))
            i += anz
    with open(ziel, "w", encoding="utf-8") as f:
        f.write("".join(zeilen))
    print("[Szenen] Untertitel-Stil: %s, %d Woerter, %d von %d Szenen an der Stimme"
          % (stil, n, gemessen, gesamt))
    return ziel


# ---------- Nachtrag p65: beide Farben aus dem Kanal ----------

_p65_mass_alt = _p62_mass


def _p65_ruhe(k, stil):
    """Farbe der nicht gesprochenen Woerter."""
    standard = "#B4B4B4" if stil == "wortweise" else "#FFFFFF"
    return _p62_farbe(k.get("untertitel_farbe_ruhe"), standard)


def _p65_aktiv(k, stil):
    """Farbe des gesprochenen Wortes."""
    standard = "#FFFFFF" if stil == "wortweise" else "#FFD400"
    return _p62_farbe(k.get("untertitel_farbe_aktiv"), standard)


def _p62_mass(k, h, b, stil, n):
    m = _p65_mass_alt(k, h, b, stil, n)
    m["vorn"] = _p65_aktiv(k or {}, stil)
    m["ruhe"] = _p65_ruhe(k or {}, stil)
    return m


_p65_ass_alt = _ass


def _ass(plan, ziel, b, h, kanal=None):
    """Wie bisher, aber mit den beiden eingestellten Farben."""
    k = kanal or {}
    stil = str(k.get("untertitel_stil") or "klassisch").strip().lower()
    if stil not in ("wortweise", "knall", "karaoke") or k.get("untertitel_takt") is False:
        return _p65_ass_alt(plan, ziel, b, h, kanal)

    import video_bauen as vb
    gewaehlt = (k.get("untertitel_schrift") or "auto")
    try:
        schrift = vb._tt_schrift() if gewaehlt in ("", "auto") else gewaehlt
    except Exception:
        schrift = "DejaVu Sans"
    try:
        n = int(k.get("untertitel_woerter") or 3)
    except Exception:
        n = 3
    n = max(1, min(6, n))
    m = _p62_mass(k, h, b, stil, n)
    caps = m["caps"]
    if caps is None:
        caps = k.get("untertitel_caps") is not False
    vorn, ruhe = m["vorn"], m["ruhe"]

    zeilen = [_p62_kopf(b, h, schrift, m)]
    gemessen, gesamt = 0, 0
    for s in plan:
        if not s["untertitel"] or not (s["text"] or "").strip():
            continue
        stuecke = vb._tt_stuecke(_ohne_anfuehrung(s["text"]),
                                 max_w=n, max_z=max(10, n * 7))
        if not stuecke:
            continue
        gesamt += 1
        flach = [w for st in stuecke for w in st]
        zeiten, echt = _p58_wortzeiten(s, flach)
        if echt:
            gemessen += 1
        i = 0
        for st in stuecke:
            anz = len(st)
            worte = [w.replace("{", "(").replace("}", ")") for w in st]
            if caps:
                worte = [w.upper() for w in worte]
            for j in range(anz):
                teile = []
                for q, wort in enumerate(worte):
                    if m["art"] == "gross":
                        gr = m["gross"] if q == j else m["klein"]
                        fb = vorn if q == j else ruhe
                        teile.append("{\\fs%d\\1c%s}%s" % (gr, fb, wort))
                    elif m["art"] == "wort":
                        teile.append("{\\1c%s}%s" % (vorn if q == j else ruhe, wort))
                    else:   # fuellen
                        teile.append("{\\1c%s}%s" % (vorn if q <= j else ruhe, wort))
                kopf = P62_POP if (j == 0 and m["art"] in ("wort", "fuellen")) else ""
                zeilen.append("Dialogue: 0,%s,%s,TT,,0,0,0,,%s%s\n"
                              % (vb._tt_zeit(zeiten[i + j]),
                                 vb._tt_zeit(max(zeiten[i + j] + 0.10, zeiten[i + j + 1])),
                                 kopf, " ".join(teile)))
            i += anz
    with open(ziel, "w", encoding="utf-8") as f:
        f.write("".join(zeilen))
    print("[Szenen] Untertitel-Stil: %s, %d Woerter, %d von %d Szenen an der Stimme"
          % (stil, n, gemessen, gesamt))
    return ziel


# ---------- Nachtrag p67: Hoehe, Rand, Schatten, Leuchten ----------

_p67_ass_alt = _ass

# Die Felder einer Style-Zeile, von 0 an gezaehlt, nach "Style: "
P67_AUSSEN, P67_RAND, P67_SCHATTEN, P67_MV = 5, 16, 17, 21


def _p67_zahl(k, feld, kleinst, groesst):
    """Eine Einstellung als Zahl, oder None wenn sie nicht gesetzt ist."""
    w = (k or {}).get(feld)
    if w is None or w == "":
        return None
    try:
        return max(kleinst, min(groesst, float(w)))
    except Exception:
        return None


def _p67_nachziehen(ziel, k, h):
    """Zieht die eingestellten Werte in der fertigen Untertiteldatei nach.

    Style-Zeile: Rand, Schatten, Hoehe und die Randfarbe.
    Dialogue-Zeilen: das Weichzeichnen, das den Schein ergibt. ASS zeichnet
    mit \\blur Kante und Schatten weich, die Fuellung bleibt scharf - genau
    das ist das Leuchten, und zwar in der Randfarbe.
    """
    k = k or {}
    hoehe = _p67_zahl(k, "untertitel_hoehe", 3.0, 92.0)
    rand = _p67_zahl(k, "untertitel_rand", 0.0, 30.0)
    schatten = _p67_zahl(k, "untertitel_schatten", 0.0, 40.0)
    leuchten = _p67_zahl(k, "untertitel_leuchten", 0.0, 40.0)
    farbe = str(k.get("untertitel_randfarbe") or "").strip().lstrip("#")
    if len(farbe) != 6:
        farbe = ""
    if hoehe is None and rand is None and schatten is None \
            and not leuchten and not farbe:
        return 0, 0

    def skala(wert):
        return int(round(wert * h / 1920.0))

    try:
        roh = open(ziel, encoding="utf-8").read()
    except Exception:
        return 0, 0

    stile, zeilen_n, raus = 0, 0, []
    for z in roh.splitlines(True):
        if z.startswith("Style:"):
            ende = "\n" if z.endswith("\n") else ""
            f = z.rstrip("\n").split(",")
            if len(f) > P67_MV:
                if farbe:
                    f[P67_AUSSEN] = _p62_farbe(farbe, "000000")
                if rand is not None:
                    f[P67_RAND] = str(skala(rand))
                if schatten is not None:
                    f[P67_SCHATTEN] = str(skala(schatten))
                if hoehe is not None:
                    f[P67_MV] = str(int(h * hoehe / 100.0))
                z = ",".join(f) + ende
                stile += 1
        elif leuchten and z.startswith("Dialogue:"):
            f = z.split(",", 9)
            if len(f) == 10:
                f[9] = "{\\blur%.1f}" % (leuchten * h / 1920.0) + f[9]
                z = ",".join(f)
                zeilen_n += 1
        raus.append(z)

    if stile or zeilen_n:
        with open(ziel, "w", encoding="utf-8") as f:
            f.write("".join(raus))
    return stile, zeilen_n


def _ass(plan, ziel, b, h, kanal=None):
    """Wie bisher, danach Hoehe, Rand, Schatten und Leuchten nachziehen."""
    r = _p67_ass_alt(plan, ziel, b, h, kanal)
    try:
        stile, zeilen_n = _p67_nachziehen(ziel, kanal or {}, h)
    except Exception as e:
        print("[Szenen] Untertitel nachziehen ging nicht: %s" % e)
        return r
    if stile or zeilen_n:
        print("[Szenen] Untertitel nachgezogen: %d Stil, %d Zeilen mit Schein"
              % (stile, zeilen_n))
    return r


# ---------- Nachtrag p72: Leuchten als eigene Ebene ----------

import re as _p72_re

_p72_nach_alt = _p67_nachziehen
_p72_ass_alt = _ass

# ASS-Farben haben nach &H acht Stellen: zwei fuer die Durchsicht, sechs
# fuer Blau, Gruen, Rot. Darum hier keine feste Anzahl.
P72_FARBE = _p72_re.compile(r"\\1c(&H[0-9A-Fa-f]+&)")


def _p67_nachziehen(ziel, k, h):
    """Wie bisher, aber ohne das alte Weichzeichnen der Kante.

    Das Leuchten macht jetzt die Ebene darunter. Wuerde hier zusaetzlich
    weichgezeichnet, waere der Text selbst unscharf.
    """
    k2 = dict(k or {})
    k2.pop("untertitel_leuchten", None)
    return _p72_nach_alt(ziel, k2, h)


def _p72_wortfarben(k):
    """Die beiden Wortfarben als ASS-Wert, genau wie sie im Text stehen."""
    stil = str((k or {}).get("untertitel_stil") or "klassisch").strip().lower()
    aktiv = _p62_farbe((k or {}).get("untertitel_farbe_aktiv"),
                       "FFFFFF" if stil == "wortweise" else "FFD400")
    ruhe = _p62_farbe((k or {}).get("untertitel_farbe_ruhe"),
                      "B4B4B4" if stil == "wortweise" else "FFFFFF")
    return aktiv, ruhe


def _p72_leuchtebene(ziel, k, h):
    """Legt unter jede Untertitelzeile eine zweite, die nur leuchtet."""
    ruhe = _p67_zahl(k, "untertitel_leuchten", 0.0, 40.0) or 0.0
    aktiv = _p67_zahl(k, "untertitel_leuchten_aktiv", 0.0, 40.0)
    if aktiv is None:
        aktiv = ruhe
    if not ruhe and not aktiv:
        return 0

    def gr(w):
        """Staerke in Bildpunkten, mitskaliert auf die Bildhoehe."""
        return 0.0 if not w else max(0.6, w * h / 1920.0)

    f_aktiv, f_ruhe = _p72_wortfarben(k)

    try:
        roh = open(ziel, encoding="utf-8").read()
    except Exception:
        return 0

    prim = "&H00FFFFFF&"
    for z in roh.splitlines():
        if z.startswith("Style:"):
            s = z.split(",")
            if len(s) > 3 and s[3].strip().startswith("&H"):
                # in der Stil-Zeile steht die Farbe ohne das schliessende &
                prim = s[3].strip().rstrip("&") + "&"
            break

    def ersetz(m):
        c = m.group(1)
        g = gr(aktiv if c == f_aktiv else ruhe)
        return "\\3c%s\\bord%.1f\\blur%.1f" % (c, g, g)

    raus, n = [], 0
    for z in roh.splitlines(True):
        if not z.startswith("Dialogue:"):
            raus.append(z)
            continue
        f = z.rstrip("\n").split(",", 9)
        if len(f) != 10:
            raus.append(z)
            continue
        text = f[9]

        if P72_FARBE.search(text):
            g0, c0 = gr(ruhe), f_ruhe        # Wort fuer Wort, Knall, Karaoke
        else:
            g0, c0 = gr(max(ruhe, aktiv)), prim   # ganze Zeile auf einmal

        kopf = ("{\\1a&HFF&\\4a&HFF&\\shad0\\3c%s\\bord%.1f\\blur%.1f}"
                % (c0, g0, g0))
        schein = list(f)
        schein[0] = "Dialogue: 0"
        schein[9] = kopf + P72_FARBE.sub(ersetz, text)
        oben = list(f)
        oben[0] = "Dialogue: 1"

        raus.append(",".join(schein) + "\n")
        raus.append(",".join(oben) + "\n")
        n += 1

    with open(ziel, "w", encoding="utf-8") as f2:
        f2.write("".join(raus))
    return n


def _ass(plan, ziel, b, h, kanal=None):
    """Wie bisher, danach die Leuchtebene darunterlegen."""
    r = _p72_ass_alt(plan, ziel, b, h, kanal)
    try:
        n = _p72_leuchtebene(ziel, kanal or {}, h)
    except Exception as e:
        print("[Szenen] Leuchtebene ging nicht: %s" % e)
        return r
    if n:
        print("[Szenen] Leuchtebene unter %d Zeilen gelegt" % n)
    return r


# ---------- Nachtrag p74: seitlich, Winkel, Schattenrichtung ----------

import math as _p74_math

_p74_ass_alt = _ass

# Felder der Stil-Zeile, von 0 an gezaehlt
P74_ABSTAND, P74_WINKEL = 13, 14
P74_LINKS, P74_RECHTS, P74_SCHATTEN = 19, 20, 17


def _p74_breite(roh):
    """Die Breite, auf die sich die Untertiteldatei bezieht."""
    for z in roh.splitlines():
        if z.startswith("PlayResX:"):
            try:
                return int(z.split(":", 1)[1].strip())
            except Exception:
                return 1080
        if z.startswith("[V4+"):
            break
    return 1080


def _p74_dazu(ziel, k, h):
    """Schreibt die vier neuen Werte in die fertige Untertiteldatei."""
    seitlich = _p67_zahl(k, "untertitel_seitlich", -45.0, 45.0)
    winkel = _p67_zahl(k, "untertitel_winkel", -30.0, 30.0)
    richtung = _p67_zahl(k, "untertitel_schattenwinkel", 0.0, 359.0)
    abstand = _p67_zahl(k, "untertitel_abstand", 0.0, 30.0)
    if seitlich is None and winkel is None and richtung is None \
            and abstand is None:
        return 0, 0

    try:
        roh = open(ziel, encoding="utf-8").read()
    except Exception:
        return 0, 0

    b = _p74_breite(roh)
    schatten = 0.0
    stile, zeilen_n, raus = 0, 0, []

    for z in roh.splitlines(True):
        if not z.startswith("Style:"):
            raus.append(z)
            continue
        ende = "\n" if z.endswith("\n") else ""
        f = z.rstrip("\n").split(",")
        if len(f) <= P74_RECHTS:
            raus.append(z)
            continue
        try:
            schatten = float(f[P74_SCHATTEN])
        except Exception:
            schatten = 0.0
        if winkel is not None:
            # Plus hebt das Zeilenende an, minus senkt es - so herum
            # gedreht, weil ASS andersherum zaehlt.
            f[P74_WINKEL] = "%.1f" % (-winkel)
        if abstand is not None:
            f[P74_ABSTAND] = str(int(round(abstand * h / 1920.0)))
        if seitlich is not None:
            v = int(b * seitlich / 100.0)
            try:
                li, re = int(float(f[P74_LINKS])), int(float(f[P74_RECHTS]))
            except Exception:
                li = re = 0
            f[P74_LINKS] = str(max(0, li + v))
            f[P74_RECHTS] = str(max(0, re - v))
        raus.append(",".join(f) + ende)
        stile += 1

    # Schattenrichtung: nur auf der obersten Ebene, nie auf der Leuchtebene
    if richtung is not None and schatten > 0:
        text = "".join(raus)
        oben = "Dialogue: 1" if "Dialogue: 1" in text else "Dialogue: 0"
        bogen = _p74_math.radians(richtung)
        xs = schatten * _p74_math.cos(bogen)
        ys = schatten * _p74_math.sin(bogen)
        marke = "{\\xshad%.1f\\yshad%.1f}" % (xs, ys)
        neu = []
        for z in raus:
            if z.startswith(oben):
                f = z.rstrip("\n").split(",", 9)
                if len(f) == 10:
                    f[9] = marke + f[9]
                    z = ",".join(f) + "\n"
                    zeilen_n += 1
            neu.append(z)
        raus = neu

    if stile or zeilen_n:
        with open(ziel, "w", encoding="utf-8") as f2:
            f2.write("".join(raus))
    return stile, zeilen_n


def _ass(plan, ziel, b, h, kanal=None):
    """Wie bisher, danach seitlich, Winkel, Abstand und Schattenrichtung."""
    r = _p74_ass_alt(plan, ziel, b, h, kanal)
    try:
        stile, zeilen_n = _p74_dazu(ziel, kanal or {}, h)
    except Exception as e:
        print("[Szenen] Lage des Untertitels ging nicht: %s" % e)
        return r
    if stile or zeilen_n:
        print("[Szenen] Lage gesetzt: %d Stil, %d Zeilen mit Schattenrichtung"
              % (stile, zeilen_n))
    return r


# ---------- Nachtrag p78: nichts laeuft mehr aus dem Bild ----------

import re as _p78_re

_p78_ass_alt = _ass

P78_BLOCK = _p78_re.compile(r"\{[^}]*\}")
P78_FS = _p78_re.compile(r"\\fs([0-9.]+)")
P78_KLEINST = 40          # weiter als auf 40 % wird nie verkleinert
_p78_schriften = {}
_p78_dateien = {}


def _p78_datei(name):
    """Pfad zur Schriftdatei, die fontconfig fuer diesen Namen nimmt."""
    if name in _p78_dateien:
        return _p78_dateien[name]
    pfad = ""
    try:
        r = subprocess.run(["fc-match", "-f", "%{file}", name],
                           capture_output=True, text=True, timeout=10)
        pfad = (r.stdout or "").strip()
    except Exception:
        pfad = ""
    _p78_dateien[name] = pfad
    return pfad


def _p78_schrift(pfad, groesse):
    """Geladene Schrift und ihre Umrechnung, gemerkt.

    PIL und ASS meinen mit "Schriftgroesse" nicht dasselbe. PIL meint das
    Em-Quadrat, ASS meint Oberlaenge plus Unterlaenge. Bei Inter Display
    Black sind das 21 Prozent Unterschied - ungepruefte Messungen waeren
    also durchweg zu breit, und es wuerde staendig grundlos verkleinert.
    Nachgemessen gegen echte libass-Bilder: mit dieser Umrechnung stimmt
    es auf etwa ein Prozent.
    """
    schluessel = (pfad, int(groesse))
    if schluessel not in _p78_schriften:
        from PIL import ImageFont
        f = ImageFont.truetype(pfad, int(groesse))
        try:
            oben, unten = f.getmetrics()
            um = float(groesse) / float(oben + unten) if (oben + unten) else 1.0
        except Exception:
            um = 1.0
        _p78_schriften[schluessel] = (f, um)
    return _p78_schriften[schluessel]


def _p78_messen(text, pfad, grund_fs, abstand):
    """Breite der Zeile in Bildpunkten, mit allem was Platz braucht.

    Geht den Text durch und merkt sich, welche Schriftgroesse gerade
    gilt - bei Wort fuer Wort ist das gesprochene Wort ja groesser als
    die uebrigen.
    """
    breite, zeichen, fs = 0.0, 0, float(grund_fs)
    rest = text
    while rest:
        m = P78_BLOCK.search(rest)
        if m is None:
            stueck, rest = rest, ""
        else:
            stueck, marken, rest = rest[:m.start()], m.group(0), rest[m.end():]
        if stueck:
            f, um = _p78_schrift(pfad, fs)
            breite += f.getlength(stueck) * um
            zeichen += len(stueck)
        if m is not None:
            f = P78_FS.findall(marken)
            if f:
                try:
                    fs = float(f[-1])
                except Exception:
                    pass
    return breite + abstand * max(0, zeichen - 1)


def _p78_passend(ziel, b):
    """Verkleinert jede Zeile, die sonst aus dem Bild liefe."""
    try:
        roh = open(ziel, encoding="utf-8").read()
    except Exception:
        return 0, []

    schrift, fs, abstand, rand = "", 0.0, 0.0, 0.0
    li, re_ = 0, 0
    for z in roh.splitlines():
        if z.startswith("Style:"):
            f = z.split(",")
            if len(f) > 20:
                schrift = f[1].strip()
                try:
                    fs = float(f[2]); abstand = float(f[13])
                    rand = float(f[16]); li = int(float(f[19])); re_ = int(float(f[20]))
                except Exception:
                    return 0, []
            break
    if not schrift or fs <= 0:
        return 0, []

    pfad = _p78_datei(schrift)
    if not pfad or not os.path.exists(pfad):
        print("[Szenen] Schriftdatei fuer '%s' nicht gefunden, Breite ungeprueft"
              % schrift)
        return 0, []

    platz = max(80.0, b - li - re_ - 2 * rand)
    raus, eng, zu_lang = [], 0, []

    for z in roh.splitlines(True):
        if not z.startswith("Dialogue:"):
            raus.append(z)
            continue
        f = z.rstrip("\n").split(",", 9)
        if len(f) != 10:
            raus.append(z)
            continue
        text = f[9]
        try:
            breit = _p78_messen(text, pfad, fs, abstand)
        except Exception:
            raus.append(z)
            continue
        if breit <= platz or breit <= 0:
            raus.append(z)
            continue

        anteil = platz / breit
        prozent = max(P78_KLEINST, int(anteil * 100))
        faktor = prozent / 100.0
        if prozent <= P78_KLEINST:
            nackt = " ".join(P78_BLOCK.sub("", text).split())
            if nackt and nackt not in zu_lang:
                zu_lang.append(nackt)

        if P78_FS.search(text):
            text = P78_FS.sub(
                lambda m: "\\fs%d" % max(8, int(round(float(m.group(1)) * faktor))),
                text)
        else:
            text = "{\\fs%d}" % max(8, int(round(fs * faktor))) + text
        f[9] = text
        raus.append(",".join(f) + "\n")
        eng += 1

    if eng:
        with open(ziel, "w", encoding="utf-8") as f2:
            f2.write("".join(raus))
    return eng, zu_lang


def _ass(plan, ziel, b, h, kanal=None):
    """Wie bisher, danach nachmessen und zu breite Zeilen einpassen."""
    r = _p78_ass_alt(plan, ziel, b, h, kanal)
    try:
        eng, zu_lang = _p78_passend(ziel, b)
    except Exception as e:
        print("[Szenen] Breite nicht geprueft: %s" % e)
        return r
    if eng:
        print("[Szenen] %d Zeile(n) verkleinert, damit sie ins Bild passen" % eng)
    for w in zu_lang:
        print("[Szenen] ACHTUNG zu lang auch nach dem Verkleinern: %s" % w)
        print("[Szenen]   -> im Text kuerzer schreiben oder Wortzahl senken")
    return r


# ---------- Nachtrag p79: lieber umbrechen als schrumpfen ----------

P79_ZEILEN = 3            # mehr als drei Zeilen ist kein Untertitel mehr
P79_KLEINST = 65          # und verkleinert wird hoechstens auf 65 Prozent

_p79_messen_alt = _p78_messen


def _p78_messen(text, pfad, grund_fs, abstand):
    """Wie bisher - bei umgebrochenen Zeilen zaehlt aber die breiteste.

    Ohne das wuerde der Schrumpfschritt nach dem Umbrechen die Breite
    aller Zeilen zusammenzaehlen und alles noch einmal verkleinern,
    obwohl laengst jede Zeile passt.
    """
    if "\\N" not in text:
        return _p79_messen_alt(text, pfad, grund_fs, abstand)
    return max(_p79_messen_alt(s, pfad, grund_fs, abstand)
               for s in text.split("\\N"))


def _p79_luecken(text):
    """Stellen, an denen man umbrechen darf: Leerzeichen ausserhalb {}."""
    raus, tief = [], 0
    for i, z in enumerate(text):
        if z == "{":
            tief += 1
        elif z == "}":
            tief = max(0, tief - 1)
        elif z == " " and not tief:
            raus.append(i)
    return raus


def _p79_trennen(wort, passt, mass):
    """Trennt ein zu langes Wort mit Bindestrich in Stuecke, die passen."""
    stuecke, rest = [], wort
    while rest and mass(rest) > passt:
        nimm = 0
        for i in range(3, len(rest) - 2):
            if mass(rest[:i] + "-") <= passt:
                nimm = i
            else:
                break
        if nimm < 3:
            break
        if len(rest) - nimm <= 2:      # einen Rest von 1-2 Zeichen vermeiden
            nimm = max(3, nimm - 2)
        stuecke.append(rest[:nimm] + "-")
        rest = rest[nimm:]
        if len(stuecke) >= P79_ZEILEN - 1:
            break
    stuecke.append(rest)
    return stuecke


def _p79_umbrechen(text, platz, pfad, fs, abstand):
    """Bricht die Zeile um, bis sie passt. Gibt (Text, passt_jetzt)."""

    def mass(s):
        return _p78_messen(s, pfad, fs, abstand)

    if mass(text) <= platz:
        return text, True

    # Schritt 2: an der Wortgrenze trennen, moeglichst gleichmaessig
    luecken = _p79_luecken(text)
    if luecken:
        bestes, beste_stelle = None, -1
        for i in luecken:
            links, rechts = text[:i], text[i + 1:]
            schlimmer = max(mass(links), mass(rechts))
            if bestes is None or schlimmer < bestes:
                bestes, beste_stelle = schlimmer, i
        if beste_stelle >= 0 and bestes <= platz:
            return text[:beste_stelle] + "\\N" + text[beste_stelle + 1:], True
        if beste_stelle >= 0 and bestes < mass(text):
            links = text[:beste_stelle]
            rechts = text[beste_stelle + 1:]
            l2, lok = _p79_umbrechen(links, platz, pfad, fs, abstand)
            r2, rok = _p79_umbrechen(rechts, platz, pfad, fs, abstand)
            neu = l2 + "\\N" + r2
            if neu.count("\\N") < P79_ZEILEN:
                return neu, (lok and rok)

    # Schritt 3: ein einzelnes Wort ist zu lang - mit Bindestrich trennen
    marken, wort = "", text
    while wort.startswith("{"):
        zu = wort.find("}")
        if zu < 0:
            break
        marken += wort[:zu + 1]
        wort = wort[zu + 1:]
    if wort and "{" not in wort and " " not in wort:
        stuecke = _p79_trennen(wort, platz, mass)
        if len(stuecke) > 1:
            # Die Farbmarke muss auf jedes Stueck, sonst faellt die zweite
            # Zeile auf die Standardfarbe zurueck.
            neu = "\\N".join(marken + s for s in stuecke)
            return neu, all(mass(marken + s) <= platz for s in stuecke)
    return text, False


_p78_passend_alt = _p78_passend


def _p78_passend(ziel, b):
    """Erst umbrechen, dann - nur wenn es sein muss - verkleinern."""
    try:
        roh = open(ziel, encoding="utf-8").read()
    except Exception:
        return 0, []

    schrift, fs, abstand, rand = "", 0.0, 0.0, 0.0
    li, re_ = 0, 0
    for z in roh.splitlines():
        if z.startswith("Style:"):
            f = z.split(",")
            if len(f) > 20:
                schrift = f[1].strip()
                try:
                    fs = float(f[2]); abstand = float(f[13])
                    rand = float(f[16]); li = int(float(f[19])); re_ = int(float(f[20]))
                except Exception:
                    return 0, []
            break
    if not schrift or fs <= 0:
        return 0, []
    pfad = _p78_datei(schrift)
    if not pfad or not os.path.exists(pfad):
        return _p78_passend_alt(ziel, b)

    platz = max(80.0, b - li - re_ - 2 * rand)
    raus, gebrochen = [], 0

    for z in roh.splitlines(True):
        if not z.startswith("Dialogue:"):
            raus.append(z)
            continue
        f = z.rstrip("\n").split(",", 9)
        if len(f) != 10 or "\\N" in f[9]:
            raus.append(z)
            continue
        try:
            neu, _ok = _p79_umbrechen(f[9], platz, pfad, fs, abstand)
        except Exception:
            raus.append(z)
            continue
        if neu != f[9]:
            f[9] = neu
            z = ",".join(f) + "\n"
            gebrochen += 1
        raus.append(z)

    if gebrochen:
        with open(ziel, "w", encoding="utf-8") as f2:
            f2.write("".join(raus))
        print("[Szenen] %d Zeile(n) umgebrochen statt verkleinert" % gebrochen)

    # Was auch nach dem Umbrechen nicht passt, wird verkleinert - aber die
    # Untergrenze liegt jetzt bei 65 statt 40 Prozent.
    alt = globals().get("P78_KLEINST", 40)
    globals()["P78_KLEINST"] = P79_KLEINST
    try:
        eng, zu_lang = _p78_passend_alt(ziel, b)
    finally:
        globals()["P78_KLEINST"] = alt
    return eng, zu_lang


# ---------- Nachtrag p83: Klammer ohne Ende ----------

import re as _p83_re

# [ bis zum passenden ], sonst bis zum Schluss
P83_GANZ = _p83_re.compile(r"\[([^\[\]]{1,400})\]", _p83_re.S)
P83_OFFEN = _p83_re.compile(r"\[([^\[\]]{1,400})$", _p83_re.S)
P83_REST = _p83_re.compile(r"[\[\]]")

_p83_regie_alt = _regie_trennen


def _regie_trennen(text):
    """Trennt die Regie ab - auch wenn die schliessende Klammer fehlt."""
    ganz = text or ""
    teile = [" ".join(x.split()) for x in P83_GANZ.findall(ganz) if x and x.strip()]
    rest = P83_GANZ.sub(" ", ganz)

    offen = P83_OFFEN.search(rest)
    if offen:
        w = " ".join(offen.group(1).split())
        if w:
            teile.append(w)
        rest = rest[:offen.start()]

    # verirrte einzelne Klammern haben im gesprochenen Text nichts verloren
    rest = " ".join(P83_REST.sub(" ", rest).split())
    return rest, " | ".join(teile)


# ---------- Nachtrag p84: eine Bildbeschreibung ist kein Kamerabefehl ----------

import re as _p84_re_sv

P84_TEIL = _p84_re_sv.compile(r"\s*\|\s*")
P84_SV_BILD = _p84_re_sv.compile(r"^BILD\s*[:\-]\s*", _p84_re_sv.I)
P84_SV_BEWEG = _p84_re_sv.compile(r"^BEWEGUNG\s*[:\-]\s*", _p84_re_sv.I)

_p84_bewegung_alt = _bewegungs_text


def _bewegungs_text(kanal, szene):
    """Wie bisher - aber nur der BEWEGUNG-Teil zaehlt als Anweisung.

    Vorher ging die ganze Klammer an das Bewegungsmodell. Steht dort eine
    Bildbeschreibung ("tausend Muenzen auf schwarzem Tisch"), versucht das
    Modell daraus eine Kamerabewegung zu machen und erfindet Bewegung, die
    im Bild gar nicht angelegt ist.
    """
    regie = (szene.get("regie") or "").strip()
    if not regie:
        return _p84_bewegung_alt(kanal, szene)

    beweg, ohne = [], []
    for x in P84_TEIL.split(regie):
        x = x.strip()
        if not x:
            continue
        if P84_SV_BEWEG.match(x):
            w = P84_SV_BEWEG.sub("", x).strip()
            if w:
                beweg.append(w)
        elif P84_SV_BILD.match(x):
            continue
        else:
            ohne.append(x)

    if beweg:
        return ", ".join(beweg)[:900]
    if ohne:
        return ", ".join(ohne)[:900]
    # Es stand nur eine Bildbeschreibung da - zurueck zur Grundbewegung.
    leer = dict(szene)
    leer["regie"] = ""
    return _p84_bewegung_alt(kanal, leer)


# ---------- Nachtrag r9: ein Untertitelstil, und er sitzt ----------
#
# Zwei Dinge auf einmal, weil sie dasselbe Ergebnis betreffen:
#
# 1. Ein fester Stil statt sechzehn Feldern. Ein bis zwei Woerter, EINE
#    Groesse, weiss, dicker schwarzer Rand, gemischte Schreibweise, mittig.
#    Keine grauen Reste von schon Gesagtem, keine Groessenspruenge in der
#    Zeile - genau das war das Problem: eine Zeile, die bei jedem Wort die
#    Hoehe wechselt, zwingt das Auge jedesmal neu scharfzustellen.
#
# 2. Die Zeiten werden gemessen statt geschaetzt. medien.py fordert bei
#    fal Zeitstempel je Wort an und legt sie neben die Tonspur. Hier werden
#    sie eingesammelt. Kommen keine, bleibt es bei der alten Schaetzung.

_r9_plan_alt = plan_bauen
_r9_ass_alt = _ass

R9_WOERTER = 8          # eine Zeile, nicht zwei einzelne Woerter
R9_ZEICHEN = 46
R9_WEISS = "&H00FFFFFF"
R9_MINDEST = 0.40       # kuerzer als das steht keine Einblendung


def _r9_worte_einsammeln(eintrag, ordner):
    """Die gemessenen Wortzeiten einer Szene, relativ zu ihrem Anfang.

    Eine Szene kann aus mehreren Tonstuecken bestehen (Erzaehler und Figur
    im Wechsel). Dann werden die Zeiten der Stuecke aneinandergehaengt und
    um die Laenge der vorherigen verschoben.
    """
    try:
        import medien
    except Exception:
        return []
    if not hasattr(medien, "worte_lesen"):
        return []
    stuecke = eintrag.get("stuecke") or []
    if stuecke:
        raus, versatz = [], 0.0
        for _figur, pfad, dauer in stuecke:
            for w, a, e in medien.worte_lesen(pfad):
                raus.append((w, a + versatz, e + versatz))
            versatz += float(dauer or 0)
        return raus
    if eintrag.get("ton"):
        return medien.worte_lesen(eintrag["ton"])
    return []


def plan_bauen(kanal, ordner):
    """Wie bisher, haengt aber die gemessenen Wortzeiten an jede Szene."""
    plan, daten = _r9_plan_alt(kanal, ordner)
    gemessen = 0
    for e in plan:
        e["worte"] = _r9_worte_einsammeln(e, ordner)
        if e["worte"]:
            gemessen += 1
    if plan:
        print("[Untertitel] %d von %d Szenen mit gemessenen Wortzeiten%s"
              % (gemessen, len(plan),
                 "" if gemessen else " - es wird geschaetzt"))
    return plan, daten


def _r9_gruppen(worte_zeiten, max_w=R9_WOERTER, max_z=R9_ZEICHEN):
    """Teilt gemessene Woerter in Haeppchen und gibt (Text, Anfang, Ende).

    Getrennt wird an Satzzeichen und wenn es zu lang wird - und zusaetzlich
    an einer echten Sprechpause: steht zwischen zwei Woertern mehr als eine
    Drittelsekunde Stille, war dort ein Komma oder ein Atemzug, und die
    Einblendung soll dort auch wechseln.
    """
    gruppen, akt = [], []
    for i, (w, a, e) in enumerate(worte_zeiten):
        probe = akt + [(w, a, e)]
        zu_viel = akt and (len(probe) > max_w
                           or len(" ".join(x[0] for x in probe)) > max_z)
        if zu_viel:
            gruppen.append(akt)
            akt = [(w, a, e)]
        else:
            akt = probe
        pause = (i + 1 < len(worte_zeiten)
                 and worte_zeiten[i + 1][1] - e > 0.33)
        if akt and (w[-1:] in ".!?:;" or pause):
            gruppen.append(akt)
            akt = []
    if akt:
        gruppen.append(akt)
    return [(" ".join(x[0] for x in g), g[0][1], g[-1][2]) for g in gruppen if g]


def _ass(plan, ziel, b, h, kanal=None):
    """Ein Stil, eine Groesse, gemessene Zeiten wo vorhanden."""
    import video_bauen as vb
    k = kanal or {}
    if k.get("untertitel_an") is False:
        with open(ziel, "w", encoding="utf-8") as f:
            f.write("")
        return ziel

    # Nur noch zwei Stellschrauben: Groesse und Hoehe, je drei Stufen.
    stufen = {"klein": 0.85, "normal": 1.0, "gross": 1.18}
    gr = stufen.get(str(k.get("untertitel_groesse") or "normal"), 1.0)
    hoehen = {"tief": 0.13, "normal": 0.19, "hoch": 0.27}
    hv = hoehen.get(str(k.get("untertitel_hoehe") or "normal"), 0.19)

    schrift = vb._tt_schrift()
    fs = max(26, int(h * 0.052 * gr))
    rand = max(5, int(fs * 0.16))      # dicker Rand statt Schatten: haelt
    schatten = 0                       # auf jedem Hintergrund stand
    ml = int(b * 0.085)
    mv = int(h * hv)

    # vorn und hinten gleich: nichts wird grau, nichts springt
    zeilen = [_ass_kopf(fs, rand, schatten, ml, mv, schrift,
                        R9_WEISS, R9_WEISS, b, h)]

    for s in plan:
        if not s.get("untertitel") or not (s.get("text") or "").strip():
            continue
        gemessen = s.get("worte") or []
        if gemessen:
            gruppen = [(t, s["start"] + a, s["start"] + e)
                       for t, a, e in _r9_gruppen(gemessen)]
        else:
            # Kein Zeitstempel bekommen - wie bisher nach Laenge schaetzen
            stuecke = vb._tt_stuecke(_ohne_anfuehrung(s["text"]),
                                     max_w=R9_WOERTER, max_z=R9_ZEICHEN)
            if not stuecke:
                continue
            zeichen = [max(1, len(" ".join(x))) for x in stuecke]
            summe = float(sum(zeichen))
            t, gruppen = s["start"], []
            for st, z in zip(stuecke, zeichen):
                d = max(R9_MINDEST, s["dauer"] * z / summe)
                gruppen.append((" ".join(st), t, min(t + d, s["start"] + s["dauer"])))
                t += d
        for text, anf, ende in gruppen:
            if ende - anf < R9_MINDEST:
                ende = anf + R9_MINDEST
            text = text.replace("{", "(").replace("}", ")")
            zeilen.append("Dialogue: 0,%s,%s,TT,,0,0,0,,{\\fad(70,70)}%s\n"
                          % (vb._tt_zeit(anf), vb._tt_zeit(ende), text))

    with open(ziel, "w", encoding="utf-8") as f:
        f.write("".join(zeilen))
    return ziel


# ---------- Nachtrag p62: eine Bildstimmung statt vier Feldern ----------
#
# Frueher: look_an (Schalter) + look_stil + look_schatten + look_korn.
# Vier Felder, von denen drei niemand einstellen will. Jetzt ein Feld
# "bildstimmung" mit vier Stellungen; Tiefen und Korn haengen fest dran.
# Alte Kanaldateien ohne das neue Feld werden umgerechnet.

P62_STIMMUNGEN = [
    ["aus",  "aus",  None],
    ["kalt", "kalt", {"look_korn": 7, "look_schatten": 4}],
    ["warm", "warm", {"look_korn": 6, "look_schatten": 5}],
    ["hart", "hart", {"look_korn": 9, "look_schatten": 3}],
]
P62_FEST = {a[0]: a[2] for a in P62_STIMMUNGEN}


def bildstimmung(kanal):
    """Welche Stimmung gilt. Nimmt alte Kanaele mit."""
    k = kanal or {}
    w = str(k.get("bildstimmung") or "").strip().lower()
    if w in P62_FEST:
        return w
    if k.get("look_an") is False:
        return "aus"
    w = str(k.get("look_stil") or "kalt").strip().lower()
    return w if w in P62_FEST else "kalt"


_p62_look_alt = _p56_look


def _p56_look(kanal):
    """Filterkette aus der einen Stimmung."""
    w = bildstimmung(kanal)
    fest = P62_FEST.get(w)
    if not fest:
        return ""
    k = dict(kanal or {})
    k["look_an"] = True
    k["look_stil"] = w
    k.update(fest)
    return _p62_look_alt(k)


# ---------- Nachtrag p63: Einblendung abgeschafft ----------
#
# Die Folgen/Like/Abo-Grafik ist raus. Der Schalter dafuer ist aus dem
# Dashboard verschwunden; damit alte Kanaldateien mit cta_ende=True
# nicht doch noch eine Grafik ins Bild kleben, gibt der Filter
# grundsaetzlich nichts mehr zurueck. einblendung.py bleibt liegen,
# wird aber nicht mehr aufgerufen.

def _einblendung_filter(kanal, gesamt, b, h, quelle):
    return None, []


# ---------- Nachtrag r12: die drei Felder der Szene benutzen ----------
#
# Die Regie kam bisher nur aus den eckigen Klammern im Textfeld. Das
# Feld "regie" am Szenenobjekt gab es zwar, gelesen hat es beim Bauen
# niemand. Jetzt gilt: steht im Feld etwas, schlaegt es die Klammern.
# Die Klammern bleiben als zweiter Weg erhalten, damit von Claude
# geschriebene Texte weiter funktionieren.

_r12_plan_alt = plan_bauen


def plan_bauen(kanal, ordner):
    plan, daten = _r12_plan_alt(kanal, ordner)
    try:
        roh = szenen.laden(kanal)["szenen"]
    except Exception:
        return plan, daten
    for e in plan:
        try:
            s = roh[e["nr"]]
        except Exception:
            continue
        eigen = (s.get("regie") or "").strip()
        if eigen:
            e["regie"] = eigen
    return plan, daten


# ---------- Nachtrag r15: Dialog mit Namen davor ----------
#
# Bisher ging ALLES in Anfuehrungszeichen an den ersten Avatar der
# Szene. Ein Dialog zwischen zwei Figuren war damit unmoeglich - beide
# Saetze bekamen dieselbe Stimme. Jetzt entscheidet jede Zeile selbst:
#
#   Mara: "Da vorne liegt die Kueste."
#   Jonas: Das kann unmoeglich Indien sein.
#
# Anfuehrungszeichen sind dabei egal, der Name vorne zaehlt. Steht in
# einem Text gar kein Name, gilt der alte Weg ueber die
# Anfuehrungszeichen weiter - alte Szenen gehen also unveraendert.

import re as _r15_re

R15_NAME = _r15_re.compile(r"^\s*([A-Za-zÄÖÜäöüß][\w .'-]{0,28}?)\s*:\s*(.+)$")


def _r15_namen(kanal):
    """Alle Namen, die als Sprecher in Frage kommen."""
    namen = []
    try:
        import darsteller
        for x in darsteller.laden(kanal).get("darsteller") or []:
            n = (x.get("name") or "").strip()
            if n:
                namen.append(n)
    except Exception:
        pass
    try:
        for x in (kanal or {}).get("stimmen") or []:
            n = (x.get("name") or "").strip()
            if n and n not in namen:
                namen.append(n)
    except Exception:
        pass
    return namen


def _r15_passt(wort, namen):
    for n in namen:
        if wort.lower() == n.lower():
            return n
    return ""


def _r15_zerlegen(text, namen, standard=""):
    """[(Name oder '', Text), ...] - '' heisst Erzaehler bzw. Vorgabe."""
    roh = [z.strip() for z in (text or "").replace("\r", "").split("\n")]
    roh = [z for z in roh if z]
    stuecke, gefunden = [], False
    for zeile in roh:
        m = R15_NAME.match(zeile)
        name = _r15_passt(m.group(1), namen) if m else ""
        if name:
            gefunden = True
            rest = m.group(2).strip().strip('"„“”«»').strip()
            if rest:
                stuecke.append((name, rest))
        else:
            stuecke.append(("", zeile))
    if gefunden:
        # Mehrere Zeilen derselben Stimme hintereinander zusammenfassen
        zus = []
        for name, wort in stuecke:
            if zus and zus[-1][0] == name:
                zus[-1] = (name, zus[-1][1] + " " + wort)
            else:
                zus.append((name, wort))
        return zus
    # Kein Name gefunden: wie bisher an den Anfuehrungszeichen trennen
    return [(standard if ist else "", wort)
            for ist, wort in _nach_anfuehrung(text or "")]


# ---------- Nachtrag r16v: Namen auch mitten im Text finden ----------
#
# r15 hat nur am Zeilenanfang nach "Name:" gesucht. Auf dem Weg vom
# Paket in die Szene werden Zeilenumbrueche aber zusammengefaltet -
# aus zwei Zeilen wird eine, und der zweite Name stand ploetzlich
# mitten im Satz. Dann bekam Jonas' Zeile Maras Stimme. Jetzt wird
# ueberall nach Namen gesucht, auch mitten drin.

def _r16v_muster(namen):
    teile = [_r15_re.escape(n) for n in sorted(namen, key=len, reverse=True) if n]
    if not teile:
        return None
    return _r15_re.compile(r"(?:(?<=^)|(?<=[\s“„\"'(\-–—]))(%s)\s*:\s*"
                           % "|".join(teile), _r15_re.I)


def _r15_zerlegen(text, namen, standard=""):
    roh = " ".join((text or "").split())
    muster = _r16v_muster(namen)
    if not roh:
        return []
    if muster:
        treffer = list(muster.finditer(roh))
        if treffer:
            stuecke = []
            vor = roh[:treffer[0].start()].strip()
            if vor:
                stuecke.append(("", vor))
            for i, m in enumerate(treffer):
                ende = treffer[i + 1].start() if i + 1 < len(treffer) else len(roh)
                wort = roh[m.end():ende].strip()
                wort = wort.strip('"„“”«»').strip()
                if not wort:
                    continue
                name = _r15_passt(m.group(1), namen) or m.group(1)
                if stuecke and stuecke[-1][0] == name:
                    stuecke[-1] = (name, stuecke[-1][1] + " " + wort)
                else:
                    stuecke.append((name, wort))
            if stuecke:
                return stuecke
    return [(standard if ist else "", wort)
            for ist, wort in _nach_anfuehrung(roh)]


# ---------- Nachtrag r18: Stimme zuerst beim Avatar suchen ----------
#
# Die Stimme steht jetzt beim Avatar selbst, im Reiter "Avatare und
# Sprecher". Die alte Stimmenliste bleibt als Rueckfall, damit nichts
# kaputtgeht, was schon eingerichtet ist.

_r18_stimme_alt = _stimme_fuer


def _stimme_fuer(kanal, figur):
    name = (figur or "").strip()
    code = str((kanal or {}).get("_bau_sprache") or "").strip()
    sp = (kanal or {}).get("sprachen") or ["de"]
    haupt = str(sp[0]) if isinstance(sp, list) and sp else "de"
    if name:
        try:
            import darsteller
            if code and code != haupt:
                eigene = darsteller.stimme_von(kanal, name, code)
            else:
                eigene = darsteller.stimme_von(kanal, name)
            if eigene:
                return eigene
        except Exception as e:
            print("[Stimme] Avatarstimme nicht lesbar:", e)
    if code and code != haupt:
        return ""
    return _r18_stimme_alt(kanal, figur)


def _gewaehlte_sprecherstimme(kanal):
    """Stimme der angehakten Sprecherin, wenn bei der Zeile niemand steht.

    Leer heisst: bei ihr ist weiter Kanalstimme eingestellt. Dann bleibt
    es bei der Kanalstimme, absichtlich.
    """
    ids = [str(x) for x in ((kanal or {}).get("sprecher_an") or [])]
    if not ids:
        return None
    try:
        import darsteller
        for f in darsteller.laden(kanal).get("darsteller") or []:
            if str(f.get("id") or "") not in ids:
                continue
            if (f.get("art") or "") != "sprecher":
                continue
            code = str((kanal or {}).get("_bau_sprache") or "").strip()
            sp = (kanal or {}).get("sprachen") or ["de"]
            haupt = str(sp[0]) if isinstance(sp, list) and sp else "de"
            sid = ""
            if code and code != haupt:
                sid = (f.get("stimme_" + code) or "").strip()
            if not sid:
                sid = (f.get("stimme") or "").strip()
            if sid:
                return sid
    except Exception as e:
        print("[Stimme] Sprecherin nicht lesbar:", e)
    return None


# Reine Sprecher sollen in Texten als Name erkannt werden, obwohl sie
# nie im Bild stehen. _r15_namen liest schon alle Darsteller - damit
# sind sie automatisch dabei.


# ---------- Nachtrag m1: "still" heisst wirklich still ----------
#
# Bei jeder Szene stehen drei Schalter: "Avatare im Bild", "Nur Bild,
# bewegt", "Nur Bild, still". Gelesen wurde davon nur der erste - er
# entscheidet, ob ein Clip mit den Avataren erzeugt wird. Ob sich ein
# Standbild bewegt, kam dagegen allein aus der Kanaleinstellung und aus
# der Animationsanweisung der Szene. "bewegt" und "still" haben deshalb
# genau dasselbe getan.
#
# Jetzt entscheidet der Schalter bei der Szene:
#   still   -> das Bild steht, egal was sonst eingestellt ist
#   bewegt  -> es bewegt sich; steht in der Szene eine Richtung, gilt die
#   avatare -> wie bisher, der Clip kommt vom Videomodell
#
# Die Kanaleinstellung "Bewegung im Bild: aus" bleibt der Hauptschalter
# und sticht alles - sonst haette man zwei Stellen, die sich streiten.

def _m1_bewegung(s):
    bew = (s.get("bewegung") or "auto")
    modus = (s.get("modus") or "")
    if modus == "still":
        return "aus"
    if modus == "bewegt" and bew == "aus":
        return "auto"
    return bew


# ---------- Nachtrag m10: Zwischenstuecke schneller kodieren ----------
#
# Jede Szene wird einzeln kodiert, danach wird alles aneinandergehaengt
# und NOCH EINMAL kodiert. Die Zwischenstuecke landen also nie im
# fertigen Video - trotzdem wurden sie mit "veryfast" und crf 22
# gerechnet, als waeren sie das Endergebnis.
#
# "ultrafast" mit crf 20 ist deutlich schneller und verliert nichts,
# was man am Ende noch sehen koennte: die Qualitaet des fertigen Videos
# entscheidet der letzte Durchgang. Die Zwischendateien werden groesser,
# aber sie fliegen danach ohnehin weg.
#
# Auf einem Droplet mit einem Rechenkern ist das der Unterschied
# zwischen Warten und laenger Warten.

M10_SCHNELL = ["-preset", "ultrafast", "-crf", "20"]


def _m10_tausch(befehl):
    raus, i = [], 0
    while i < len(befehl):
        if befehl[i] == "-preset" and i + 1 < len(befehl):
            raus += M10_SCHNELL
            i += 2
            continue
        if befehl[i] == "-crf" and i + 1 < len(befehl):
            i += 2            # steckt schon in M10_SCHNELL
            continue
        raus.append(befehl[i])
        i += 1
    return raus


_m10_lauf_alt = _lauf
_M10_STUECKE = ("v%02d_", "ki_", "sz_")


def _lauf(befehl, *a, **k):
    try:
        ziel = str(befehl[-1])
        if (befehl and befehl[0] == "ffmpeg"
                and "-preset" in befehl
                and os.path.basename(ziel).startswith(("v0", "v1", "v2", "v3",
                                                       "v4", "v5", "v6", "v7",
                                                       "v8", "v9"))):
            befehl = _m10_tausch(befehl)
    except Exception:
        pass
    return _m10_lauf_alt(befehl, *a, **k)


# ---------- Nachtrag m13: wo die Zeit hingeht ----------
#
# "Warum dauert das so lange" liess sich bisher nur raten. Jeder
# ffmpeg-Aufruf wird jetzt gestoppt; dauert einer laenger als fuenf
# Sekunden, steht er im Log, und am Ende kommt eine Zusammenfassung
# nach Art des Schrittes.
#
# Nur Messen, kein Eingriff: der Bau laeuft genau wie vorher.

import time as _m13_time

_M13_ZEITEN = {}


def _m13_art(befehl):
    try:
        ziel = os.path.basename(str(befehl[-1]))
    except Exception:
        return "sonst"
    if ziel.startswith("v") and ziel[1:3].isdigit():
        return "Stueck (Bild/Clip)"
    if ziel.startswith("ki_"):
        return "KI-Clip holen"
    if "unter" in ziel or ziel.startswith("ut"):
        return "Untertitel einbrennen"
    if ziel.startswith("ton") or ziel.endswith(".mp3") or ziel.endswith(".m4a"):
        return "Ton"
    if "fertig" in ziel or ziel == "video.mp4":
        return "Endvideo"
    return ziel


def m13_bericht():
    if not _M13_ZEITEN:
        return
    zeilen = sorted(_M13_ZEITEN.items(), key=lambda x: -x[1][0])
    gesamt = sum(v[0] for _k, v in zeilen)
    print("[Zeit] ffmpeg gesamt %.0f s:" % gesamt)
    for art, (sek, mal) in zeilen:
        print("[Zeit]   %-22s %6.0f s  (%d Aufrufe)" % (art, sek, mal))


_m13_lauf_alt = _lauf


def _lauf(befehl, *a, **k):
    t0 = _m13_time.time()
    r = _m13_lauf_alt(befehl, *a, **k)
    try:
        if befehl and befehl[0] == "ffmpeg":
            d = _m13_time.time() - t0
            art = _m13_art(befehl)
            alt = _M13_ZEITEN.get(art, (0.0, 0))
            _M13_ZEITEN[art] = (alt[0] + d, alt[1] + 1)
            if d > 5:
                print("[Zeit] %s: %.0f s" % (art, d))
    except Exception:
        pass
    return r


_m13_baue_alt = baue


def baue(kanal, ziel_pfad, ordner=None):
    _M13_ZEITEN.clear()
    t0 = _m13_time.time()
    try:
        return _m13_baue_alt(kanal, ziel_pfad, ordner)
    finally:
        print("[Zeit] Bau insgesamt %.0f s" % (_m13_time.time() - t0))
        m13_bericht()


# ---------- Nachtrag m17: keine Sprechernamen im Untertitel ----------
#
# Die Tonspur wird je Sprecher getrennt, die Namen werden dabei
# abgeschnitten - gesprochen wird nur der Satz. Die Untertitel nehmen
# aber den rohen Szenentext, und darin steht "Mara:" und "Jonas:" noch
# drin. Im Video stand der Name damit auf dem Bild, ohne dass ihn
# jemand sagt.
#
# Entfernt werden nur bekannte Namen der Besetzung, damit ein Doppel-
# punkt mitten im Satz stehen bleiben darf.


def _m17_ohne_namen(text, kanal):
    """Namen vor dem Doppelpunkt bleiben der Stimme, nicht dem Zuschauer."""
    t = " ".join((text or "").split())
    if not t:
        return t
    try:
        namen = _r15_namen(kanal)
        stuecke = _r15_zerlegen(t, namen, "")
        if stuecke and any(n for n, _w in stuecke):
            t = " ".join(w for _n, w in stuecke if w)
    except Exception:
        pass
    t = re.sub(
        r"(?:(?<=^)|(?<=\s))"
        r"([A-ZÄÖÜ][A-Za-zÄÖÜäöüß'’-]{1,30}"
        r"(?:\s+[A-ZÄÖÜ][A-Za-zÄÖÜäöüß'’-]{1,30}){0,2})\s*:\s*",
        "",
        t,
    )
    return re.sub(r"\s{2,}", " ", t).strip()


def _saetze(text):
    """Ein Untertitel ist ein Satz, nicht ein abgeschnittenes Wort."""
    teile = re.split(r"(?<=[.!?])\s+", (text or "").strip())
    raus = []
    for t in teile:
        t = t.strip()
        if not t:
            continue
        if len(t.split()) <= 12:
            raus.append(t)
            continue
        stueck = re.split(r"(?<=[,;:])\s+", t)
        puffer = ""
        for s in stueck:
            kandidat = (puffer + " " + s).strip() if puffer else s
            if puffer and len(kandidat.split()) > 12:
                raus.append(puffer)
                puffer = s
            else:
                puffer = kandidat
        if puffer:
            raus.append(puffer)
    return raus or ([text.strip()] if (text or "").strip() else [])


def _zwei_zeilen(satz):
    """Umbruch in der Mitte, nie nach zwei Woertern."""
    worte = satz.split()
    if len(satz) <= 32 or len(worte) < 5:
        return satz
    halb = len(satz) / 2.0
    beste, lauf = None, 0
    for i, w in enumerate(worte[:-2]):
        lauf += len(w) + 1
        if i < 1:
            continue
        if beste is None or abs(lauf - halb) < abs(beste[0] - halb):
            beste = (lauf, i)
    if not beste:
        return satz
    i = beste[1]
    return " ".join(worte[:i + 1]) + "\\N" + " ".join(worte[i + 1:])


def _gewichte_deckel(zeilen):
    """Ein langer Zahlensatz darf nicht die halbe Szene fressen."""
    roh = []
    for z in zeilen:
        g = sum(_p58_gewicht(w) for w in z.split()) or 1.0
        roh.append(g)
    if not roh:
        return roh
    mittel = sum(roh) / float(len(roh))
    return [min(mittel * 1.35, max(mittel * 0.75, g)) for g in roh]


def _halten(paare, start, ende):
    """Eine Zeile nach der anderen. Nie zwei Texte gleichzeitig."""
    raus = []
    for i, (text, a, e) in enumerate(paare):
        a = max(start, float(a))
        if i + 1 < len(paare):
            e = min(float(e), float(paare[i + 1][1]) - 0.04)
        else:
            e = min(ende - 0.02, max(float(e), a + 0.45))
        if e < a + 0.28:
            e = a + 0.28
        e = min(e, ende - 0.02)
        if e > a:
            raus.append((text, a, e))
    return raus


def _aus_gemessen(worte, start, text):
    flach = (text or "").split()
    if not worte or abs(len(worte) - len(flach)) > max(2, len(flach) // 4):
        return None
    saetze, akt = [], []
    for w, a, e in worte:
        akt.append((w, a, e))
        if w[-1:] in ".!?" or len(akt) >= 12:
            saetze.append(akt)
            akt = []
    if akt:
        saetze.append(akt)
    return [(" ".join(x[0] for x in g), start + g[0][1], start + g[-1][2])
            for g in saetze if g]


def _aus_sprache(zeilen, s):
    """Legt jeden Satz auf die echte Sprechzeit, nicht auf die Buchstaben."""
    start = float(s.get("start") or 0)
    dauer = float(s.get("dauer") or 0)
    pfad = s.get("ton")
    if not pfad and s.get("typ") == "clip":
        pfad = s.get("quelle")
    seg = _p58_segmente(pfad, dauer) if pfad else None
    if seg and len(seg) == len(zeilen):
        return [(z, start + a, start + b) for z, (a, b) in zip(zeilen, seg)]
    gew = _gewichte_deckel(zeilen)
    summe = sum(gew) or 1.0
    if seg:
        sprech = sum(b - a for a, b in seg)
        lauf, out = 0.0, []
        for z, g in zip(zeilen, gew):
            a = _p58_uhr(seg, lauf)
            lauf += sprech * g / summe
            e = _p58_uhr(seg, min(sprech, lauf))
            out.append((z, start + a, start + max(a + 0.4, e)))
        return out
    nutz = max(0.4, dauer * 0.9)
    lauf = start + min(0.15, dauer * 0.05)
    out = []
    for z, g in zip(zeilen, gew):
        d = nutz * g / summe
        out.append((z, lauf, lauf + d))
        lauf += d
    return out


def _fal_key(kanal):
    """Der fal-Schluessel aus der Umgebung oder aus den Kanaleintraegen."""
    try:
        import schluessel
    except Exception:
        return ""
    k = schluessel.aus_umgebung("fal")
    if k:
        return k
    apis = (kanal or {}).get("apis") or {}
    if isinstance(apis, dict):
        for liste in apis.values():
            for x in liste or []:
                if schluessel.anbieter((x or {}).get("url")) == "fal":
                    kk = schluessel.fuer(kanal, x)
                    if kk:
                        return kk
    return ""


def _ton_kurz(pfad, ziel):
    """Kleine Tonspur, nur zum Mithoeren. Das Video selbst bleibt."""
    r = _lauf(["ffmpeg", "-y", "-v", "error", "-i", str(pfad),
               "-vn", "-ac", "1", "-ar", "16000", "-b:a", "64k", str(ziel)])
    if r.returncode == 0 and os.path.exists(ziel) and os.path.getsize(ziel) > 800:
        return ziel
    return None


def _gehoerte_gruppen(chunks, start):
    """Wortzeiten zu lesbaren Saetzen. Die Zeiten bleiben die echten."""
    worte = []
    for c in chunks or []:
        if not isinstance(c, dict):
            continue
        text = " ".join(str(c.get("text") or "").split())
        ts = c.get("timestamp") or []
        if not text or not isinstance(ts, (list, tuple)) or len(ts) < 2:
            continue
        if ts[0] is None:
            continue
        a = float(ts[0])
        e = float(ts[1]) if ts[1] is not None else a + 0.3
        worte.append((text, a, max(a + 0.05, e)))
    if not worte:
        return None
    lang = sum(len(t.split()) for t, _a, _e in worte) / float(len(worte))
    if lang > 3:
        roh = [(t, a, e) for t, a, e in worte]
    else:
        roh, akt = [], []
        for t, a, e in worte:
            akt.append((t, a, e))
            satzende = t[-1:] in ".!?"
            if len(akt) >= 8 or (satzende and len(akt) >= 5):
                roh.append((" ".join(x[0] for x in akt), akt[0][1], akt[-1][2]))
                akt = []
        if akt:
            roh.append((" ".join(x[0] for x in akt), akt[0][1], akt[-1][2]))
    roh = _binden(roh)
    return [(t, start + a, start + e) for t, a, e in roh]


def _hoeren(s, kanal, arbeit, nummer):
    """Was in dieser Szene wirklich gesagt wird, mit den echten Zeiten."""
    pfad = s.get("ton")
    if not pfad and s.get("typ") == "clip":
        pfad = s.get("quelle")
    if not pfad or not os.path.exists(str(pfad)):
        return None
    key = _fal_key(kanal)
    if not key:
        print("[Untertitel] Kein fal-Schluessel, Zeiten bleiben geschaetzt")
        return None
    ton = _ton_kurz(pfad, Path(arbeit) / ("hoer_%02d.mp3" % nummer))
    if not ton:
        return None
    try:
        import animation
        import medien
        url = animation.m18_hochladen(str(ton), key)
        if not url:
            return None
        sprache = str((kanal or {}).get("_bau_sprache") or "").strip()
        if not sprache:
            sp = (kanal or {}).get("sprachen") or []
            if isinstance(sp, list) and sp:
                sprache = str(sp[0] or "")
            elif isinstance(sp, str):
                sprache = sp
        daten = {"audio_url": url, "task": "transcribe", "chunk_level": "word",
                 "version": "3"}
        if sprache and len(sprache) <= 5:
            daten["language"] = sprache
        antwort = medien._fal_anfrage("fal-ai/whisper", daten, key)
    except Exception as e:
        print("[Untertitel] Mithoeren ging nicht: %s" % str(e)[:180])
        return None
    start = float(s.get("start") or 0)
    gruppen = _gehoerte_gruppen((antwort or {}).get("chunks"), start)
    if gruppen:
        print("[Untertitel] Szene %d gehoert, %d Zeilen an der Stimme"
              % (nummer + 1, len(gruppen)))
    return gruppen


def _binden(paare):
    """Kurze Fetzen an den naechsten Satz. Sonst steht 'Am 28.' allein."""
    paare = list(paare or [])
    raus, i = [], 0
    while i < len(paare):
        t, a, e = paare[i]
        w = t.split()
        if len(w) < 5 and i + 1 < len(paare):
            t2, a2, e2 = paare[i + 1]
            if a2 - e < 0.7 and len(w) + len(t2.split()) <= 16:
                paare[i + 1] = ((t + " " + t2).strip(), a, e2)
                i += 1
                continue
        raus.append((t, a, e))
        i += 1
    return raus


def _karten(text, zeichen):
    """Bricht so um, dass keine Zeile ueber den Bildrand laeuft.

    Hoechstens eine Zeile, hoechstens vier Woerter. Das naechste Wort
    kommt auf die naechste Karte, nie abgeschnitten.
    """
    worte = [w for w in (text or "").split() if w]
    if not worte:
        return []
    karten, akt = [], []
    for w in worte:
        if akt and len(akt) >= 4:
            karten.append(" ".join(akt))
            akt = [w]
        else:
            akt.append(w)
    if akt:
        karten.append(" ".join(akt))
    return karten


def _karten_zeiten(text, a, e, zeichen):
    karten = _karten(text, zeichen)
    if len(karten) <= 1:
        return [(karten[0] if karten else text, a, e)]
    gewichte = [max(1, len(k.replace("\\N", " ").split())) for k in karten]
    summe = float(sum(gewichte)) or 1.0
    lauf, raus = a, []
    spanne = max(0.4, e - a)
    for k, g in zip(karten, gewichte):
        d = spanne * g / summe
        raus.append((k, lauf, lauf + d))
        lauf += d
    return raus


def _cap_schrift(welche="titel"):
    """Titel bleibt Montserrat. Die Karten nutzen die schmalere Oswald."""
    ordner = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schriften")
    if welche == "karte":
        datei = os.path.join(ordner, "Montserrat-Black.ttf")
        if os.path.isfile(datei):
            return "Montserrat Black", ordner
    datei = os.path.join(ordner, "Montserrat-ExtraBold.ttf")
    if os.path.isfile(datei):
        return "Montserrat ExtraBold", ordner
    import video_bauen as vb
    return vb._tt_schrift(), ""


def _cap_ass_filter(v, ass_pfad, aus):
    """ffmpeg-Stück für die Untertitel, mit der mitgelieferten Schrift."""
    def esc(p):
        return str(p).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")
    extra = ""
    _name, ordner = _cap_schrift()
    if ordner:
        extra = ":fontsdir='%s'" % esc(ordner)
    return "%sass='%s'%s%s" % (v, esc(ass_pfad), extra, aus)


_CAP_KLEBER = frozenset(
    "der die das den dem des ein eine einer einem eines einen "
    "und oder aber denn weil dass "
    "für fuer vor mit von zu zur zum an auf aus in im am bei nach "
    "über ueber ohne als vom beim ins ans durch fürs fuers".split())
_CAP_GOLD = "{\\1c&H004AE1FF&}"
_CAP_WEISS = "{\\1c&H00FFFFFF&}"


def _cap_nackt(wort):
    return str(wort or "").strip(".,;:!?\"'«»“”()[]").lower()


def _cap_klebt(wort):
    """Hinter so einem Wort darf die Karte nicht umspringen. Sonst steht '6.' allein."""
    if re.fullmatch(r"\d+\.", str(wort or "").strip()):
        return True
    return _cap_nackt(wort) in _CAP_KLEBER


def _cap_rein(text, kanal):
    t = _m17_ohne_namen(text or "", kanal)
    t = re.sub(r"\[[^\]]*\]", " ", t)
    return _cap_jahr_en(" ".join(t.split()))


_EN_JAHR = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
    "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16,
    "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}


def _cap_jahr_en(text):
    """fifteen eighteen wird 1518. Ein einzelnes eighteen bleibt eighteen."""
    worte = (text or "").split()
    if len(worte) < 2:
        return text or ""
    raus = []
    i = 0

    def kern(w):
        return w.strip(".,;:!?\"'“”„").lower()

    def zahl(w):
        k = kern(w)
        if k.isdigit():
            return int(k)
        return _EN_JAHR.get(k)

    while i < len(worte):
        a = zahl(worte[i])
        b = zahl(worte[i + 1]) if i + 1 < len(worte) else None
        c = zahl(worte[i + 2]) if i + 2 < len(worte) else None
        if a and b and 10 <= a <= 19 and 0 <= b <= 99 and (a * 100 + b) >= 1000:
            if c is not None and 1 <= c <= 9 and b in (20, 30, 40, 50, 60, 70, 80, 90):
                jahr = a * 100 + b + c
                ende = worte[i + 2][-1] if worte[i + 2][-1:] in ".,;:!?" else ""
                raus.append(str(jahr) + ende)
                i += 3
                continue
            jahr = a * 100 + b
            ende = worte[i + 1][-1] if worte[i + 1][-1:] in ".,;:!?" else ""
            raus.append(str(jahr) + ende)
            i += 2
            continue
        if kern(worte[i]) in ("two", "2") and i + 1 < len(worte) and kern(worte[i + 1]) == "thousand":
            j = i + 2
            if j < len(worte) and kern(worte[j]) == "and":
                j += 1
            rest = 0
            genommen = 0
            if j < len(worte) and zahl(worte[j]) and 1 <= zahl(worte[j]) <= 999:
                rest = zahl(worte[j])
                genommen = 1
                if (j + 1 < len(worte) and rest in (20, 30, 40, 50, 60, 70, 80, 90)
                        and zahl(worte[j + 1]) and 1 <= zahl(worte[j + 1]) <= 9):
                    rest += zahl(worte[j + 1])
                    genommen = 2
            if genommen and 2000 + rest <= 2099:
                letztes = worte[j + genommen - 1]
                ende = letztes[-1] if letztes[-1:] in ".,;:!?" else ""
                raus.append(str(2000 + rest) + ende)
                i = j + genommen
                continue
        raus.append(worte[i])
        i += 1
    return " ".join(raus)


def _cap_jahr_zeiten(worte):
    """Jahreszahl als Ziffer. Anfang und Ende bleiben die der gesprochenen Wörter."""
    roh = []
    for w, a, e in worte or []:
        gezeigt = _jahr_ziffer(str(w))
        teile = gezeigt.split()
        roh.append((teile[0] if len(teile) == 1 else str(w), float(a), float(e)))

    def kern(w):
        return w.strip(".,;:!?\"'“”„").lower()

    def zahl(w):
        k = kern(w)
        if k.isdigit():
            return int(k)
        return _EN_JAHR.get(k)

    def ende_von(w):
        return w[-1] if w[-1:] in ".,;:!?" else ""

    raus, i, n = [], 0, len(roh)
    while i < n:
        w0, a0, e0 = roh[i]
        b = zahl(roh[i + 1][0]) if i + 1 < n else None
        c = zahl(roh[i + 2][0]) if i + 2 < n else None
        a = zahl(w0)
        if a and b and 10 <= a <= 19 and 0 <= b <= 99 and (a * 100 + b) >= 1000:
            if c is not None and 1 <= c <= 9 and b in (20, 30, 40, 50, 60, 70, 80, 90):
                raus.append((str(a * 100 + b + c) + ende_von(roh[i + 2][0]), a0, roh[i + 2][2]))
                i += 3
                continue
            raus.append((str(a * 100 + b) + ende_von(roh[i + 1][0]), a0, roh[i + 1][2]))
            i += 2
            continue
        if kern(w0) in ("two", "2") and i + 1 < n and kern(roh[i + 1][0]) == "thousand":
            j = i + 2
            if j < n and kern(roh[j][0]) == "and":
                j += 1
            rest, genommen = 0, 0
            if j < n and zahl(roh[j][0]) and 1 <= zahl(roh[j][0]) <= 999:
                rest = zahl(roh[j][0])
                genommen = 1
                if (j + 1 < n and rest in (20, 30, 40, 50, 60, 70, 80, 90)
                        and zahl(roh[j + 1][0]) and 1 <= zahl(roh[j + 1][0]) <= 9):
                    rest += zahl(roh[j + 1][0])
                    genommen = 2
            if genommen and 2000 + rest <= 2099:
                letztes = roh[j + genommen - 1]
                raus.append((str(2000 + rest) + ende_von(letztes[0]), a0, letztes[2]))
                i = j + genommen
                continue
        raus.append((w0, a0, e0))
        i += 1
    return raus


def _cap_roemisch(wort):
    """II. ist eine Zahl im Namen, kein Satzende. Ein einzelnes I ohne Punkt nicht."""
    roh = str(wort or "").strip()
    kern = _cap_nackt(roh).upper()
    if not kern or len(kern) > 8:
        return False
    if not re.fullmatch(
            r"M{0,4}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})", kern):
        return False
    if len(kern) == 1:
        return roh.endswith(".")
    return True


def _cap_satzende(wort):
    """Punkt, Frage oder Ausrufezeichen. Nicht die 29. im Datum und nicht II."""
    w = str(wort or "").strip()
    if not w or w[-1] not in ".!?":
        return False
    if _cap_roemisch(w):
        return False
    kern = w[:-1].strip("\"'«»“”()[]")
    if w[-1] == "." and re.fullmatch(r"\d+", kern):
        return False
    if w[-1] == "." and kern.lower() in {"dr", "prof", "bzw", "usw", "ca", "nr", "st", "z", "v", "chr"}:
        return False
    return True


def _cap_pause(wort):
    if _cap_roemisch(wort):
        return False
    w = str(wort or "").strip()
    return _cap_satzende(w) or w.endswith((",", ";", ":"))


def _cap_packen(texte, breite, zeilen_max=2):
    """Wörter auf höchstens zeilen_max Zeilen. Gibt die Zeilen und wie viele Wörter passten."""
    zeilen = [[]]
    used = 0
    for wort in texte:
        if not zeilen[-1] or len(" ".join(zeilen[-1] + [wort])) <= breite:
            zeilen[-1].append(wort)
            used += 1
            continue
        if len(zeilen) >= zeilen_max:
            break
        rueck = []
        while len(zeilen[-1]) > 1 and _cap_klebt(zeilen[-1][-1]):
            rueck.append(zeilen[-1].pop())
        zeilen.append(list(reversed(rueck)))
        if len(" ".join(zeilen[-1] + [wort])) > breite:
            break
        zeilen[-1].append(wort)
        used += 1
    return [z for z in zeilen if z], used


def _cap_gruppen(worte, breite):
    """Eine Karte ist zwei Zeilen. Ein Rest von höchstens drei Wörtern bleibt dabei."""
    gruppen, i, n = [], 0, len(worte)
    while i < n:
        j = i
        while j < n:
            texte = [str(worte[k][0]) for k in range(i, j + 1)]
            _zeilen, used = _cap_packen(texte, breite)
            if used < len(texte):
                break
            j += 1
            if _cap_satzende(texte[-1]):
                break
            if _cap_pause(texte[-1]) and len(texte) >= 5:
                break
        if j == i:
            j += 1
        elif (j - i) > 2 and _cap_klebt(worte[j - 1][0]) and not _cap_pause(worte[j - 1][0]):
            while (j - i) > 2 and _cap_klebt(worte[j - 1][0]) and not _cap_pause(worte[j - 1][0]):
                j -= 1
        gruppen.append(worte[i:j])
        i = j
    gruppen = [g for g in gruppen if g]
    k = 1
    while k < len(gruppen):
        if len(gruppen[k]) <= 2:
            zusammen = gruppen[k - 1] + gruppen[k]
            texte = [str(w[0]) for w in zusammen]
            _zeilen, used = _cap_packen(texte, breite, 2)
            if used == len(texte):
                gruppen[k - 1] = zusammen
                del gruppen[k]
                continue
        k += 1
    return gruppen


def _cap_umbrueche(gruppe, breite):
    texte = [str(w) for w, _a, _e in gruppe]
    zeilen, _used = _cap_packen(texte, breite, 2)
    brueche, lauf = set(), 0
    for z in zeilen[:-1]:
        lauf += len(z)
        brueche.add(lauf)
    return brueche


def _cap_zeile(gruppe, aktiv, breite):
    brueche = _cap_umbrueche(gruppe, breite)
    teile = []
    for i, (wort, _a, _e) in enumerate(gruppe):
        if i in brueche:
            teile.append("\\N")
        elif i:
            teile.append(" ")
        sicher = str(wort).replace("\\", "").replace("{", "(").replace("}", ")")
        if i == aktiv:
            teile.append("{\\alpha&HFF&}%s{\\alpha&H00&}" % sicher)
        else:
            teile.append(sicher)
    return "".join(teile)


def _cap_stift(fs):
    from PIL import ImageFont
    ordner = os.path.join(os.path.dirname(os.path.abspath(__file__)), "schriften")
    for name in ("Montserrat-Black.ttf", "Montserrat-ExtraBold.ttf"):
        pfad = os.path.join(ordner, name)
        if os.path.isfile(pfad):
            return ImageFont.truetype(pfad, fs)
    return None


def _cap_mitten(worte, font):
    """Mitte jedes Wortes, relativ zur Zeilenmitte."""
    if not worte:
        return []
    if font is None:
        return [0.0] * len(worte)
    space = font.getlength(" ")
    breiten = [font.getlength(w) for w in worte]
    gesamt = sum(breiten) + space * max(0, len(worte) - 1)
    cursor = -gesamt / 2.0
    mitten = []
    for bw in breiten:
        mitten.append(cursor + bw / 2.0)
        cursor += bw + space
    return mitten


def _cap_hoer_worte(s, kanal, arbeit, nummer):
    """Was wirklich gesagt wird, Wort für Wort. Leer, wenn fal nicht mithört."""
    pfad = s.get("ton")
    if not pfad and s.get("typ") == "clip":
        pfad = s.get("quelle")
    if not pfad or not os.path.exists(str(pfad)):
        return []
    key = _fal_key(kanal)
    if not key:
        print("[Untertitel] Kein fal-Schlüssel, Zeiten bleiben geschätzt")
        return []
    ton = _ton_kurz(pfad, Path(arbeit) / ("hoer_%02d.mp3" % nummer))
    if not ton:
        return []
    try:
        import animation
        import medien
        url = animation.m18_hochladen(str(ton), key)
        if not url:
            return []
        sprache = str((kanal or {}).get("_bau_sprache") or "").strip()
        if not sprache:
            sp = (kanal or {}).get("sprachen") or []
            if isinstance(sp, list) and sp:
                sprache = str(sp[0] or "")
            elif isinstance(sp, str):
                sprache = sp
        daten = {"audio_url": url, "task": "transcribe", "chunk_level": "word",
                 "version": "3"}
        if sprache and len(sprache) <= 5:
            daten["language"] = sprache
        antwort = medien._fal_anfrage("fal-ai/whisper", daten, key)
    except Exception as e:
        print("[Untertitel] Mithören ging nicht: %s" % str(e)[:180])
        return []
    start = float(s.get("start") or 0)
    worte = []
    for c in (antwort or {}).get("chunks") or []:
        if not isinstance(c, dict):
            continue
        text = " ".join(str(c.get("text") or "").split())
        ts = c.get("timestamp") or []
        if not text or not isinstance(ts, (list, tuple)) or len(ts) < 2 or ts[0] is None:
            continue
        a = float(ts[0])
        e = float(ts[1]) if ts[1] is not None else a + 0.18
        teile = text.split()
        gew = [max(1, len(t)) for t in teile] or [1]
        summe = float(sum(gew)) or 1.0
        spanne = max(0.05 * len(teile), e - a)
        lauf = a
        for teil, g in zip(teile, gew):
            d = spanne * g / summe
            worte.append((teil, start + lauf, start + max(lauf + 0.05, lauf + d)))
            lauf += d
    if worte:
        print("[Untertitel] Szene %d gehört, %d Wörter" % (nummer + 1, len(worte)))
    return worte


def _cap_gemessen(s):
    start = float(s.get("start") or 0)
    raus = []
    for eintrag in s.get("worte") or []:
        if not isinstance(eintrag, (list, tuple)) or len(eintrag) < 3:
            continue
        wort = " ".join(str(eintrag[0]).split())
        if not wort:
            continue
        raus.append((wort, start + float(eintrag[1]), start + float(eintrag[2])))
    return raus


def _cap_schaetz(text, s):
    """Nur wenn niemand zugehört hat. Die letzte Karte endet mit dem Wort, nicht mit der Szene."""
    worte = [w for w in (text or "").split() if w]
    if not worte:
        return []
    start = float(s.get("start") or 0)
    dauer = float(s.get("dauer") or 0)
    ton = _p61_tonlaenge(s)
    nutz = ton if ton > 0.4 else max(0.4, dauer * 0.9)
    lauf = start + min(0.06, dauer * 0.02)
    gew = [max(1, len(_cap_nackt(w)) or 1) for w in worte]
    summe = float(sum(gew)) or 1.0
    raus = []
    for wort, g in zip(worte, gew):
        d = max(0.12, nutz * g / summe)
        raus.append((wort, lauf, lauf + d))
        lauf += d
    return raus


def _cap_nah(a, b):
    """Ob zwei Wörter dasselbe gesprochene Wort sind, auch bei einem Hörfehler."""
    na, nb = _cap_nackt(a), _cap_nackt(b)
    if not na or not nb:
        return False
    if na == nb or na.rstrip(".") == nb.rstrip("."):
        return True
    if abs(len(na) - len(nb)) > 3:
        return False
    vor = list(range(len(nb) + 1))
    for i, ca in enumerate(na, 1):
        jetzt = [i]
        for j, cb in enumerate(nb, 1):
            jetzt.append(min(vor[j] + 1, jetzt[-1] + 1, vor[j - 1] + (ca != cb)))
        vor = jetzt
    grenze = 1 if max(len(na), len(nb)) <= 4 else max(2, int(0.34 * max(len(na), len(nb))))
    return vor[-1] <= grenze


def _cap_ausrichten(skript, gehoert):
    """Jedes Wort des Textes bekommt die Zeit des Wortes, das wirklich gesagt wurde."""
    n, m = len(skript), len(gehoert)
    if n == 0 or m == 0:
        return []
    punkte = [[0] * (m + 1) for _ in range(n + 1)]
    her = [[None] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        punkte[i][0] = -i
        her[i][0] = (i - 1, 0, "s")
    for j in range(1, m + 1):
        punkte[0][j] = -j
        her[0][j] = (0, j - 1, "h")
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            treffer = _cap_nah(skript[i - 1], gehoert[j - 1][0])
            kandidaten = (
                (punkte[i - 1][j - 1] + (4 if treffer else -2), (i - 1, j - 1, "m" if treffer else "x")),
                (punkte[i - 1][j] - 1, (i - 1, j, "s")),
                (punkte[i][j - 1] - 1, (i, j - 1, "h")),
            )
            punkte[i][j], her[i][j] = max(kandidaten, key=lambda x: x[0])
    paar, i, j = {}, n, m
    while i or j:
        pi, pj, art = her[i][j]
        if art == "m":
            paar[i - 1] = j - 1
        i, j = pi, pj
    if len(paar) * 2 < min(n, m):
        return _cap_skript_auf_zeit(skript, gehoert)
    zeiten = [None] * n
    for si, hj in paar.items():
        a = float(gehoert[hj][1])
        e = float(gehoert[hj][2])
        zeiten[si] = (a, a + 0.05 if e <= a else e)
    anker = [i for i, z in enumerate(zeiten) if z]
    if not anker:
        return _cap_skript_auf_zeit(skript, gehoert)

    def _fuellen(von, bis, a0, e1):
        if bis <= von:
            return
        n = bis - von
        if e1 <= a0:
            e1 = a0 + 0.04 * n
        gew = [max(1, len(_cap_nackt(skript[k])) or 1) for k in range(von, bis)]
        summe = float(sum(gew)) or 1.0
        spanne = e1 - a0
        lauf = a0
        for i, (k, g) in enumerate(zip(range(von, bis), gew)):
            if i == n - 1:
                e = e1 if e1 > lauf else lauf + 0.02
            else:
                e = lauf + spanne * g / summe
            zeiten[k] = (lauf, e)
            lauf = e

    erster = anker[0]
    _fuellen(0, erster, float(gehoert[0][1]), zeiten[erster][0])
    for links, rechts in zip(anker, anker[1:]):
        _fuellen(links + 1, rechts, zeiten[links][1], zeiten[rechts][0])
    letzter = anker[-1]
    _fuellen(letzter + 1, n, zeiten[letzter][1], float(gehoert[-1][2]))
    raus, lauf = [], float(gehoert[0][1])
    for i, wort in enumerate(skript):
        a, e = zeiten[i] or (lauf, lauf + 0.08)
        a = max(lauf, a)
        if e <= a:
            e = a + 0.05
        raus.append((wort, a, e))
        lauf = e
    return raus


def _cap_skript_auf_zeit(skript, gehoert):
    """Die Wörter bleiben die des Textes. Die Zeitspanne kommt vom Gehörten."""
    a0 = float(gehoert[0][1])
    e1 = float(gehoert[-1][2])
    if e1 <= a0:
        e1 = a0 + 0.16 * len(skript)
    gew = [max(1, len(_cap_nackt(w)) or 1) for w in skript]
    summe = float(sum(gew)) or 1.0
    lauf = a0
    spanne = e1 - a0
    n = len(skript)
    raus = []
    for i, (wort, g) in enumerate(zip(skript, gew)):
        if i == n - 1:
            e = e1 if e1 > lauf else lauf + 0.04
        else:
            e = lauf + spanne * g / summe
        if e <= lauf:
            e = lauf + 0.02
        raus.append((wort, lauf, e))
        lauf = e
    return raus


def _cap_zeiten_glatt(worte):
    """Einzelbuchstaben wieder zu Wörtern. Normale Wortlisten bleiben."""
    worte = list(worte or [])
    if len(worte) < 4:
        return worte
    kurz = sum(1 for w, _a, _e in worte if len(str(w).strip()) <= 1)
    if kurz * 3 < len(worte) * 2:
        return worte
    raus, wort, a0, e0 = [], "", None, None
    for w, a, e in worte:
        t = str(w)
        if not t.strip():
            if wort.strip():
                raus.append((wort, a0, e0))
            wort, a0, e0 = "", None, None
            continue
        if a0 is None:
            a0 = float(a)
        wort += t
        e0 = float(e)
    if wort.strip():
        raus.append((wort, a0, e0))
    return raus or worte


def _cap_direkt(skript, gehoert):
    """Gleiche Anzahl: jedes geschriebene Wort kriegt genau seine Sprechzeit.

    1628 und sechzehnhundertachtundzwanzig sind dabei dasselbe Wort.
    """
    if not skript or len(skript) != len(gehoert):
        return None
    treffer = sum(1 for a, b in zip(skript, gehoert) if _cap_nah(a, b[0]))
    if treffer + 1 < len(skript) and treffer * 4 < len(skript) * 3:
        return None
    raus, lauf = [], float(gehoert[0][1])
    for wort, eintrag in zip(skript, gehoert):
        a, e = float(eintrag[1]), float(eintrag[2])
        a = max(lauf, a)
        if e <= a:
            e = a + 0.03
        raus.append((wort, a, e))
        lauf = e
    return raus


def _cap_worte(s, kanal, arbeit, nummer, text):
    """Die gesprochenen Wörter, zu der Zeit, in der sie gesagt werden. Nichts schätzen."""
    gemessen = _cap_zeiten_glatt(_cap_gemessen(s))
    if gemessen:
        print("[Untertitel] Szene %d: %d Wörter auf der Sprechzeit"
              % (nummer + 1, len(gemessen)))
        return _cap_jahr_zeiten(gemessen)
    gehoert = _cap_hoer_worte(s, kanal, arbeit, nummer)
    if gehoert:
        print("[Untertitel] Szene %d: %d gehörte Wörter" % (nummer + 1, len(gehoert)))
        return _cap_jahr_zeiten(gehoert)
    print("[Untertitel] Szene %d: keine Sprechzeit, kein Untertitel" % (nummer + 1))
    return []


def _ass(plan, ziel, b, h, kanal=None):
    """Montserrat Black. Weiß mit schwarzem Rand, das gesprochene Wort im gelben Kasten."""
    import video_bauen as vb
    k = kanal or {}
    if k.get("untertitel_an") is False:
        with open(ziel, "w", encoding="utf-8") as f:
            f.write("")
        return ziel
    schrift, _ordner = _cap_schrift("karte")
    fs = max(72, int(h * 0.060))
    ml = int(b * 0.13)
    mv = int(h * 0.16)
    rand = max(8, int(fs * 0.10))
    kasten = max(14, int(fs * 0.18))
    zeichen = 0.56
    breite = max(12, int((b - 2 * ml) / (fs * zeichen)))
    kopf = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n"
        "PlayResX: %d\n"
        "PlayResY: %d\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: TT,%s,%d,&H00FFFFFF,&H00FFFFFF,&H00000000,&H96000000,"
        "-1,0,0,0,100,100,0,0,1,%d,2,2,%d,%d,%d,1\n"
        "Style: BX,%s,%d,&H00000000,&H00000000,&H0000D4FF,&H0000D4FF,"
        "-1,0,0,0,100,100,0,0,3,%d,0,2,%d,%d,%d,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
        % (b, h, schrift, fs, rand, ml, ml, mv, schrift, fs, kasten, ml, ml, mv))
    zeilen = [kopf]
    arbeit = os.path.dirname(str(ziel)) or "."
    x = b // 2
    y = h - mv
    print("[Untertitel] Montserrat Black, gelber Kasten")
    stift = _cap_stift(fs)
    karten = []
    for nummer, s in enumerate(plan):
        if not isinstance(s, dict) or not s.get("untertitel"):
            continue
        roh = _cap_rein(s.get("text") or "", kanal)
        if not roh:
            continue
        for gruppe in _cap_gruppen(_cap_worte(s, k, arbeit, nummer, roh), breite):
            karten.append(gruppe)
    for gi, gruppe in enumerate(karten):
        danach = None
        if gi + 1 < len(karten) and karten[gi + 1]:
            danach = float(karten[gi + 1][0][1])
        for aktiv, a, bis in _cap_scheiben(gruppe, None, danach):
            brueche = _cap_umbrueche(gruppe, breite)
            zeilen_worte = [[]]
            for i, (wort, _a, _e) in enumerate(gruppe):
                if i in brueche:
                    zeilen_worte.append([])
                sicher = str(wort).replace("\\", "").replace("{", "(").replace("}", ")")
                zeilen_worte[-1].append((i, sicher))
            zeilen_worte = [z for z in zeilen_worte if z][:2]
            schritt = int(fs * 1.28)
            for li, worte in enumerate(zeilen_worte):
                yy = y - (len(zeilen_worte) - 1 - li) * schritt
                mitten = _cap_mitten([w for _i, w in worte], stift)
                teile = []
                kasten_wort = None
                for (idx, wort), mitte in zip(worte, mitten):
                    if teile:
                        teile.append(" ")
                    if idx == aktiv:
                        teile.append("{\\alpha&HFF&}%s{\\alpha&H00&}" % wort)
                        kasten_wort = (wort, mitte)
                    else:
                        teile.append(wort)
                zeilen.append(
                    "Dialogue: 0,%s,%s,TT,,0,0,0,,{\\an2\\pos(%d,%d)}%s\n"
                    % (vb._tt_zeit(a), vb._tt_zeit(bis), x, yy, "".join(teile)))
                if kasten_wort:
                    zeilen.append(
                        "Dialogue: 1,%s,%s,BX,,0,0,0,,{\\an2\\pos(%d,%d)}%s\n"
                        % (vb._tt_zeit(a), vb._tt_zeit(bis),
                           int(x + kasten_wort[1]), yy, kasten_wort[0]))
    with open(ziel, "w", encoding="utf-8") as f:
        f.write("".join(zeilen))
    return ziel


def _cap_scheiben(gruppe, szenen_ende, naechster=None):
    """Jede Scheibe ist ein Wort. Die Karte bleibt, bis die nächste kommt."""
    scheiben = []
    grenze = (float(szenen_ende) - 0.02) if szenen_ende else None
    for j, (_w, a, e) in enumerate(gruppe):
        a = max(0.0, float(a))
        if j + 1 < len(gruppe):
            bis = float(gruppe[j + 1][1])
        elif naechster is not None:
            bis = float(naechster) - 0.02
        elif grenze is not None:
            bis = grenze
        else:
            bis = float(e) + 0.08
        if grenze is not None:
            if a >= grenze:
                continue
            bis = min(bis, grenze)
        if bis <= a:
            bis = a + 0.04
            if grenze is not None:
                bis = min(bis, grenze)
        if bis > a:
            scheiben.append((j, a, bis))
    return scheiben

