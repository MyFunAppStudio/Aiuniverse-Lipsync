# ============================================
# Text-Generator: Skript, Titel, Beschreibung
# ============================================
import json
import urllib.request
from pathlib import Path
import config
import einstellungen

ZEICHEN_PRO_SEKUNDE = 9.0  # ZPS_KORRIGIERT (vorher 15.0)  # gesprochene Zeichen pro Sekunde


def _grok_rohtext(ergebnis):
    """Text aus Chat-Completions oder aus der Responses-Antwort."""
    if not isinstance(ergebnis, dict):
        return ""
    direkt = ergebnis.get("output_text")
    if isinstance(direkt, str) and direkt.strip():
        return direkt
    wahl = (((ergebnis.get("choices") or [{}])[0].get("message") or {}).get("content") or "")
    if isinstance(wahl, str) and wahl.strip():
        return wahl
    teile = []
    for block in ergebnis.get("output") or []:
        if not isinstance(block, dict):
            continue
        inhalt = block.get("content")
        if isinstance(inhalt, str) and inhalt.strip():
            teile.append(inhalt)
        elif isinstance(inhalt, list):
            for c in inhalt:
                if isinstance(c, dict) and c.get("text"):
                    teile.append(str(c["text"]))
                elif isinstance(c, str) and c.strip():
                    teile.append(c)
        elif block.get("text"):
            teile.append(str(block["text"]))
    return "\n".join(teile).strip()


def _grok_holen(url, key, koerper):
    anfrage = urllib.request.Request(
        url,
        data=json.dumps(koerper).encode(),
        headers={
            "Authorization": "Bearer " + key,
            "content-type": "application/json",
        },
    )
    with urllib.request.urlopen(anfrage, timeout=600) as antwort:
        return json.loads(antwort.read().decode())


def _thema_aus_prompt(prompt):
    import re
    m = re.search(r"=== DAS THEMA DIESES VIDEOS ===\s*(.+)", prompt or "")
    if not m:
        return ""
    zeile = m.group(1).strip().split("\n")[0].strip()
    if not zeile or "Waehle selbst" in zeile:
        return ""
    return zeile[:500]


def _grok_mit_suche(auftrag, max_tokens, key):
    """Ein Aufruf mit Netzsuche. None, wenn kein Modell mitmacht."""
    modelle = ["grok-4.20", "grok-4.1-fast", "grok-4.7"]
    letzter = None
    for modell in modelle:
        koerper = {
            "model": modell,
            "temperature": 0.3,
            "max_output_tokens": min(int(max_tokens or 4000), 16000),
            "input": [{"role": "user", "content": auftrag}],
            "tools": [{"type": "web_search"}],
        }
        try:
            ergebnis = _grok_holen("https://api.x.ai/v1/responses", key, koerper)
        except urllib.error.HTTPError as f:
            letzter = "%s: %s" % (f.code, f.read().decode()[:160])
            print("[Text] Suche %s %s" % (modell, letzter))
            if f.code in (400, 404, 422):
                continue
            return None
        except Exception as e:
            print("[Text] Suche:", e)
            return None
        text = _grok_rohtext(ergebnis)
        if not text.strip():
            print("[Text] Suche %s lieferte keinen Text" % modell)
            continue
        usage = ergebnis.get("usage") or {}
        details = usage.get("server_side_tool_usage_details") or {}
        print("[Text] Netz: %s, Suchen %s" % (modell, details.get("web_search_calls", "?")))
        return text
    print("[Text] Netzsuche ging nicht. %s" % (letzter or ""))
    return None


def _grok_drehbuch(auftrag, max_tokens, key):
    """Drehbuch aus der Recherche, ohne neue Suche."""
    modelle = ["grok-4.20", "grok-4.1-fast", "grok-4-1-fast-non-reasoning"]
    for modell in modelle:
        daten = {
            "model": modell,
            "temperature": 0.4,
            "max_tokens": min(int(max_tokens or 4000), 16000),
            "messages": [{"role": "user", "content": auftrag}],
        }
        try:
            ergebnis = _grok_holen("https://api.x.ai/v1/chat/completions", key, daten)
        except urllib.error.HTTPError as f:
            print("[Text] Drehbuch %s %s" % (modell, f.code))
            if f.code in (400, 404, 422):
                continue
            return None
        except Exception as e:
            print("[Text] Drehbuch:", e)
            return None
        text = _grok_rohtext(ergebnis)
        if text.strip():
            print("[Text] Drehbuch: %s" % modell)
            return text
    return None


def _grok_nachsehen(prompt, max_tokens, key):
    """Erst nachforschen und die Szenen legen, dann das Drehbuch."""
    import re
    thema = _thema_aus_prompt(prompt) or "das Thema im Auftrag"
    zahl = re.search(r"genau (\d+) Szenen", prompt or "")
    n = zahl.group(1) if zahl else "die verlangte Zahl"
    recherche_auftrag = (
        "Thema: %s\n\n"
        "Erst suchen, dann das Ereignis erzaehlen. Noch kein Drehbuch und kein JSON.\n"
        "Suche, was passiert ist oder ueberliefert ist, in der echten Reihenfolge. "
        "Leute, Ort, Gebaeude, Fahrzeuge, Gegenstaende nur, wenn du sie findest. "
        "Was du nicht findest, weglassen.\n"
        "Dann erzaehlst du es in normalen Saetzen, so wie man es jemandem erzaehlt. "
        "Der Anfang, was dann passiert, wie es ausgeht. "
        "Das ist das Ereignis, nicht die Arbeit an einem Gegenstand. "
        "Eine Vorbereitung hoechstens ein Satz. Genau %s Saetze, einer pro Szene. "
        "Kein Sprung zurueck. Keine Links.\n"
        % (thema, n)
    )
    recherche = _grok_mit_suche(recherche_auftrag, 2500, key)
    if not recherche or len(recherche.strip()) < 200:
        return None
    print("[Text] Recherche da, schreibe das Drehbuch")
    drehbuch = _grok_drehbuch(
        prompt
        + "\n\nRECHERCHE, DAS GILT:\n"
        "Das Thema ist schon nachgesehen. Schreibe nur daraus. "
        "Das zwischen den Linien ist die Erzaehlung. Jeder Satz wird eine Szene, in dieser Reihenfolge. "
        "Erzaehl das Ereignis. Mach daraus keine Anleitung und keine zusaetzlichen Handgriffe. "
        "Erfinde keine Person, kein Aussehen, kein Gebaeude und keinen Gegenstand, der hier fehlt. "
        "Was unter Unbekannt steht, kommt nicht vor. "
        "Jede Szene ist eine sichtbare Handlung, nicht eine Rede. "
        "Der gesprochene Satz sagt, was sich aendert, nicht wie jemand aussieht. "
        "Dieselbe Vorbereitung nicht auf mehrere Szenen verteilen. "
        "Zwei Szenen hintereinander nicht dieselbe Einstellung. "
        "Das Bild zeigt nur, was die Kamera sieht, ohne Satz ueber die Quelle.\n"
        "-----\n%s\n-----\n"
        "Antworte NUR mit dem JSON aus dem Auftrag oben.\n"
        % recherche.strip()[:6000],
        max_tokens, key)
    return drehbuch or None


def _grok_text(prompt, max_tokens, kanal, suchen=False):
    """Geschichten schreibt Grok. Claude erfindet zur selben Szene ein anderes Bild."""
    try:
        import bilder
        key = bilder._xai_key(kanal or {})
    except Exception as e:
        print("[Text] Grok nicht erreichbar:", e)
        key = ""
    if not key:
        return None
    if suchen:
        gefunden = _grok_nachsehen(prompt, max_tokens, key)
        if gefunden:
            return gefunden
        print("[Text] Schreibe ohne Nachschlagen")
    modelle = ["grok-4.20", "grok-4.1-fast", "grok-4-1-fast-non-reasoning"]
    letzter = None
    for modell in modelle:
        daten = {
            "model": modell,
            "temperature": 0.9 if (kanal or {}).get("frei_erfunden") else 0.4,
            "max_tokens": min(int(max_tokens or 4000), 16000),
            "messages": [{"role": "user", "content": prompt}],
        }
        try:
            ergebnis = _grok_holen("https://api.x.ai/v1/chat/completions", key, daten)
            text = _grok_rohtext(ergebnis)
            if text.strip():
                print("[Text] Modell: %s" % modell)
                return text
        except urllib.error.HTTPError as f:
            letzter = "%s: %s" % (f.code, f.read().decode()[:160])
            print("[Text] %s %s" % (modell, letzter))
            if f.code in (400, 404, 422):
                continue
            break
        except Exception as e:
            print("[Text] Grok:", e)
            break
    print("[Text] Grok ausgefallen, Claude springt ein. %s" % (letzter or ""))
    return None


def _claude_anfrage(prompt, max_tokens=20000, kanal=None, suchen=False):
    """Fragt zuerst Grok, sonst Claude. Key kommt aus dem Dashboard."""
    grok = _grok_text(prompt, max_tokens, kanal, suchen=suchen)
    if grok:
        return grok
    api = einstellungen.aktive_api(kanal, "text") if kanal else None
    schluessel = ((api or {}).get("key") or config.ANTHROPIC_KEY or "").strip()
    basis = ((api or {}).get("url") or "https://api.anthropic.com").strip()
    if not schluessel:
        raise RuntimeError("Kein Anthropic-Key im Dashboard eingetragen (Kanal -> APIs -> TEXT)")
    modelle = ["claude-sonnet-4-5", "claude-opus-4-5", "claude-haiku-4-5",
               "claude-3-5-sonnet-latest"]
    letzter = None
    for modell in modelle:
        daten = json.dumps({
            "model": modell,
            "max_tokens": max_tokens,
            "temperature": 1,
            "messages": [{"role": "user", "content": prompt}]
        }).encode()
        anfrage = urllib.request.Request(
            basis.rstrip("/") + "/v1/messages",
            data=daten,
            headers={
                "x-api-key": schluessel,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            }
        )
        try:
            with urllib.request.urlopen(anfrage, timeout=600) as antwort:
                ergebnis = json.loads(antwort.read().decode())
            print(f"[Text] Modell: {modell}")
            return ergebnis["content"][0]["text"]
        except urllib.error.HTTPError as f:
            leib = f.read().decode()[:200]
            letzter = f"{f.code}: {leib}"
            if f.code in (404, 400, 503):
                continue
            raise RuntimeError(f"Anthropic Fehler {letzter}")
    raise RuntimeError(f"Kein Modell nutzbar. Letzter Fehler: {letzter}")


def lade_prompt(kanal):
    """Laedt den Master-Prompt aus dem regeln-Ordner."""
    datei = config.ORDNER_REGELN / f"prompt_{kanal['id']}.txt"
    if datei.exists():
        return datei.read_text(encoding="utf-8")
    return f"Du bist Erzaehler fuer den Kanal {kanal['name']}."


def lade_regeln(kanal):
    """Laedt die Regeln aus dem regeln-Ordner."""
    datei = config.ORDNER_REGELN / f"regeln_{kanal['id']}.txt"
    if datei.exists():
        return datei.read_text(encoding="utf-8")
    return ""


def _test_paket(kanal):
    """Platzhalter-Text fuer den Testmodus."""
    return {
        "titel": f"[TEST] Beispiel-Titel fuer {kanal['name']}",
        "skript": (
            "Das ist ein Testskript. Es simuliert was Claude spaeter schreibt. "
            "Hook in den ersten Sekunden. Dann der Aufbau. "
            "Dann die Wendung. Am Ende der Aufruf zu folgen."
        ),
        "bild_prompts": [
            "Test-Bild 1: dunkle Strasse bei Nacht",
            "Test-Bild 2: verlassenes Haus",
            "Test-Bild 3: Nahaufnahme eines Briefes",
        ],
        "beschreibung_youtube": "[TEST] YouTube Beschreibung mit Hook und CTA.",
        "beschreibung_tiktok": "[TEST] TikTok Text #test #fyp",
        "beschreibung_instagram": "[TEST] Instagram Caption #test",
        "hashtags": ["#test", "#beispiel", "#fyp"],
        "pinned_comment": "[TEST] Welches Thema als naechstes?",
    }


def erzeuge_paket(kanal, eigenes_thema=None):
    """Erzeugt das komplette Text-Paket fuer EIN Video."""
    if config.TESTMODUS:
        print(f"[Text] {kanal['name']}: TESTMODUS -> Platzhalter")
        return _test_paket(kanal)

    laenge = einstellungen.laenge_in_minuten(kanal)
    if kanal.get("szenen_soll"):
        anzahl_bilder = max(1, int(kanal["szenen_soll"]))
    else:
        anzahl_bilder = max(1, int(round(laenge * kanal["bilder_pro_minute"])))
    _sek, _worte, _grok = _clip_deckel(kanal)
    _avatar = _grok and _hat_avatar(kanal)
    _spanne = (laenge * 60.0) / max(1, anzahl_bilder)
    # Bei einem festen Animationsclip muss der Satz in den Clip passen.
    # Ein Standbild dauert so lange wie der Satz, deshalb wird hier nichts abgezogen.
    _je = min(float(_sek) - 1.0, _spanne) if _avatar else _spanne
    _je = max(8.0 if _avatar else 4.0, _je)
    _wps = _p37_wps(kanal)
    if _avatar:
        _unten = max(8, int(_je * _wps * 0.75))
        _oben = max(_unten + 1, min(_worte, int(_je * _wps)))
    else:
        _unten = max(8, int(_je * _wps * 0.9))
        _oben = max(_unten + 1, int(_je * _wps * 1.1))
    _saetze = ("ein oder zwei Saetzen ueber denselben Moment"
               if _avatar else "genau einem Satz")
    _zeit = ("Der Clip wird so lang bestellt, wie der Satz braucht, plus knapp eine Sekunde. "
             "Mindestens 4, hoechstens 15 Sekunden. Nicht auf 10 oder 15 auffuellen. "
             "Der Satz fuellt diese Zeit, das letzte Wort kommt kurz vor dem Schluss. "
             if _grok else
             "Der Clip ist 10 Sekunden und kann nicht laenger. ")

    _codes = kanal.get("sprachen") or ["de"]
    _code = str(_codes[0] if isinstance(_codes, list) and _codes else "de")
    _sprache = {"de": "Deutsch", "en": "Englisch", "es": "Spanisch",
                "pt": "Portugiesisch", "fr": "Franzoesisch", "it": "Italienisch",
                "pl": "Polnisch", "tr": "Tuerkisch", "nl": "Niederlaendisch",
                "ar": "Arabisch", "hi": "Hindi", "id": "Indonesisch"}.get(_code, _code)
    prompt = f"""{lade_prompt(kanal)}

REGELN:
{lade_regeln(kanal)}

AUFGABE:
Erstelle EIN komplettes Video-Paket.
Sprache: {_sprache}
Laenge: ca. {laenge*60:.0f} Sekunden gesprochen\n{_tl_hinweis(kanal)}Das SKRIPT hat genau {anzahl_bilder} Szenen. Jede Szene hat {_unten} bis {_oben} Woerter, in {_saetze}. Das sind etwa {_je:.0f} Sekunden gesprochen. {_zeit}Was nicht in 15 Sekunden passt, wird die naechste Szene, nicht derselbe Satz. SPRECHTEXT IST EINE BELEGTE SACHE, nicht das ganze Ereignis von vorn bis hinten. Der erste Satz ist der Anfang dieser Sache, die erste Handlung. Jede folgende Szene ist der naechste Moment, in der echten Zeit. Kein Sprung zurueck. Falsch: erst der Mast, dann jemand, der das vorher erklaert hat. Der letzte Satz ist die Folge. Ein Punkt, keine Frage. Die meisten Bilder sind Handlung: jemand schlaegt, laeuft, faellt, rudert, zieht, wirft oder geht unter. Das Bild zeigt genau den Satz dieser Szene, nicht den Moment davor oder danach. Weit hoechstens einmal. Keine Frau und kein Mann in der Ecke, keine Steinplatte, kein Podest. Dieselbe Person nur einmal im Bild. Erfinde nichts. Ist es eine Sage oder ein Gott, sagt der erste Satz, dass es die Ueberlieferung ist, und nennt im selben Satz die erste Handlung. Nicht: Die Ueberlieferung zeigt wie. Normales {_sprache}, ganze Woerter.
{P49_THEMA % eigenes_thema if eigenes_thema else "Waehle selbst ein passendes Thema."}

Bildbeschreibungen konkret, nicht ein Stichwort.\n\nBILDER: bild hat 400 bis 700 Zeichen und beschreibt nur das Ereignis dieser Szene. Das erste Wort ist Weit, Person oder Nah, mit Punkt. Danach detailgetreu: die Handlung, wer was womit tut. Die Gegenstaende mit Material und Form, Bronzekanone, Ruder, Enterhaken, nicht nur Waffen. Die Sache an den Merkmalen, an denen man sie erkennt. Die Leute in Kleidung ihrer Zeit und ihrer Seite, mit dem, was sie in der Hand haben. Keine moderne Uniform, keine Flagge aus einer spaeteren Zeit. Bist du dir bei einem Detail nicht sicher, lass es weg. Nie zweimal hintereinander dieselbe Einstellung. Keine Person in der Ecke, keine Steinplatte, kein Podest. Dieselbe Person nur einmal. Kein Blut als Motiv, kein abgetrennter Kopf, keine Leiche als Bild. Ertrinkt jemand, ist er im Wasser. Stirbt jemand, stuerzt er.\n\nBEWEGUNG: Ein kurzer Satz, was sich in der Szene bewegt. Nicht eine Frau, die mit den Haenden zeigt. Nicht die Kamera.

TITEL: Das Feld titel ist die Ueberschrift auf dem ersten Bild, zwei Sekunden, ohne Stimme. Zwei Zeilen, getrennt durch einen Zeilenumbruch. Zeile 1 nennt das Ereignis in hoechstens drei Worten, so konkret wie moeglich. Schlacht von Lepanto, nicht nur Lepanto. Mount Everest bleibt Mount Everest, weil der Berg die Sache ist. Zeile 2 nur das Jahr in Ziffern, zum Beispiel 1571. Kein Satz, kein Punkt, keine Frage.
ABLAUF: Jede neue Geschichte gleich. Eine belegte Sache, die der Titel nicht schon sagt. Der erste Satz ist der Anfang, die erste Handlung. Danach nur der naechste Moment, kein Sprung zurueck. Zuletzt die Folge, ein Punkt, keine Frage. Sage und Goetter sind Ueberlieferung. Das sagt der erste Satz, zusammen mit der ersten Handlung. Nicht: Die Ueberlieferung zeigt wie.
BILD: Die meisten Szenen sind Handlung, nicht Lage. Nah oder Person: jemand schlaegt, laeuft, faellt, rudert, zieht, wirft oder geht unter. Weit hoechstens einmal, nur wenn man die Sache sonst nicht erkennt. Nie zweimal hintereinander dieselbe Totale. Keine Frau und kein Mann in der Ecke.

Antworte NUR mit JSON, ohne Erklaerung, ohne Markdown.
Teile die Geschichte in {anzahl_bilder} SZENEN. Jede Szene hat ihren eigenen
Text UND das Bild das GENAU dazu passt. Das Bild zeigt was in diesem Moment
erzaehlt wird - nicht irgendein allgemeines Motiv.

{{
  "titel": "...",
  "szenen": [
    {{"text": "gesprochener Text dieser Szene",
      "bild": "genaue Bildbeschreibung, 400 bis 700 Zeichen, Ort, Leute, Handlung, Kleidung, Licht",
      "bewegung": "Gesten: ein Avatar zwei Handbewegungen, mehrere je Zeile Name: Geste",
      "wer": ["Namen der Figuren, die in diesem Bild zu sehen sind, sonst leere Liste"]}}
  ],
  "beschreibung_youtube": "...",
  "beschreibung_tiktok": "...",
  "beschreibung_instagram": "...",
  "hashtags": ["#...", "#..."],
  "pinned_comment": "..."
}}"""

    if (kanal or {}).get("frei_erfunden"):
        prompt += (
            "\n\nDIESER KANAL IST GRUSEL, FREI ERFUNDEN. Das steht ueber jedem Text oben "
            "ueber Geschichte, Quellen, Uniformen, Jahre und belegte Ereignisse. "
            "Ignoriere den Masterprompt, wenn er von echten Ereignissen redet. "
            "Erfinde eine Gruselgeschichte. Nicht nachschlagen. Keine echte Person, kein echter Fall. "
            "Kein Jahr. "
            "Jede Geschichte hat dieselbe Form, egal welches Thema. "
            "Der erste Satz zeigt schon, was falsch ist, und man sieht es. "
            "Danach tut die Person eine Sache. Die naechste Szene ist ein anderer Ort "
            "oder ein anderer Gegenstand, nicht noch einmal derselbe Blick. "
            "Der letzte Satz ist der Preis. Die Sache laesst sich nicht rueckgaengig machen. Danach ist Schluss. "
            "Ein Satz, in dem nur die Stimme lauter wird, die Furcht waechst, ein Geruch kommt, "
            "etwas lockt, eine unsichtbare Kraft zieht, jemand fluestert oder jemand starrt, ist verboten. "
            "Jede Szene aendert etwas, das man anfassen kann. "
            "Kein Blut, keine Leiche, kein abgetrennter Koerperteil. "
            "Der Titel ist die Ueberschrift, zwei bis vier Worte, kein Satz, kein Jahr. "
            "Der gesprochene Text ist Ich. Das Bild ist, was Ich sieht. "
            "Nie eine fremde Frau und nie ein Nachthemd. "
            "Nichts erfinden gilt hier nicht.\n"
        )
    print(f"[Text] {kanal['name']}: frage Claude...")
    antwort = _claude_anfrage(
        prompt, kanal=kanal, suchen=not (kanal or {}).get("frei_erfunden"))
    antwort = antwort.strip()
    if "```" in antwort:
        teile = antwort.split("```")
        if len(teile) > 1:
            antwort = teile[1]
        if antwort.startswith("json"):
            antwort = antwort[4:]
    antwort = antwort.strip()
    a, b = antwort.find("{"), antwort.rfind("}")
    if a >= 0 and b > a:
        antwort = antwort[a:b+1]
    def _aus_szenen(d):
        """Baut skript und bild_prompts aus den Szenen."""
        sz = d.get("szenen") or []
        if sz:
            d["skript"] = " ".join((x.get("text") or "").strip() for x in sz).strip()
            d["bild_prompts"] = [(x.get("bild") or "").strip() for x in sz if x.get("bild")]
        d.setdefault("skript", "")
        d.setdefault("bild_prompts", [])
        return d

    try:
        return _aus_szenen(_p40_json(antwort))
    except json.JSONDecodeError as f:
        print("[Text] JSON unvollstaendig - versuche Rettung...")
        import re
        d = {}
        for feld in ["titel","skript","beschreibung_youtube","beschreibung_tiktok",
                     "beschreibung_instagram","pinned_comment"]:
            t = re.search(r'"' + feld + r'"\s*:\s*"((?:[^"\\]|\\.)*)"', antwort)
            if t:
                d[feld] = t.group(1).replace('\\n','\n').replace('\\"','"')
        b = re.search(r'"bild_prompts"\s*:\s*\[(.*?)\]', antwort, re.S)
        d["bild_prompts"] = re.findall(r'"((?:[^"\\]|\\.)*)"', b.group(1)) if b else []
        h = re.search(r'"hashtags"\s*:\s*\[(.*?)\]', antwort, re.S)
        d["hashtags"] = re.findall(r'"((?:[^"\\]|\\.)*)"', h.group(1)) if h else ["#fyp"]
        for feld in ["titel","skript","beschreibung_youtube","beschreibung_tiktok",
                     "beschreibung_instagram","pinned_comment"]:
            d.setdefault(feld, "")
        if not d["titel"] or not d["skript"] or not d["bild_prompts"]:
            print("[Text] Rettung fehlgeschlagen. Ende der Antwort:", antwort[-150:])
            raise
        print(f"[Text] Gerettet: {len(d['bild_prompts'])} Bilder")
        return d


if __name__ == "__main__":
    print("=" * 45)
    print("TEXT-GENERATOR TEST")
    print("=" * 45)
    for k in config.KANAELE:
        paket = erzeuge_paket(k)
        print(f"\n{k['emoji']} {k['name']}")
        print(f"  Titel:  {paket['titel']}")
        print(f"  Bilder: {len(paket['bild_prompts'])} Prompts")
        print(f"  Skript: {paket['skript'][:60]}...")
    print("\n" + "=" * 45)


# ===== Themenliste (Patch T1) =====
import themen as _tl

_erzeuge_paket_tl = erzeuge_paket


def _tl_hinweis(kanal):
    try:
        return _tl.hinweis(kanal)
    except Exception:
        return ""


def erzeuge_paket(kanal, eigenes_thema=None):
    gewaehlt = (eigenes_thema or "").strip() or None
    if not gewaehlt:
        gewaehlt = _tl.naechstes(kanal)
        if gewaehlt:
            print("  Thema aus der Liste: %s" % gewaehlt)
        else:
            print("  Themenliste leer - Claude waehlt frei")
    d = _erzeuge_paket_tl(kanal, gewaehlt)
    try:
        if d and gewaehlt:
            _tl.erledigt(kanal, gewaehlt)
            rest = len(_tl.laden(kanal)["offen"])
            print("  Thema abgehakt, noch %d offen" % rest)
    except Exception as ex:
        print("  Themenliste: %s" % ex)
    return d


# ---------- Nachtrag p33: Serien ----------
# Ein Fall wird am Stueck geschrieben und danach getrennt. Die KI kennt beim
# Schreiben das Ende und kann die Nahtstellen dahin legen, wo es wehtut.

_p33_prompt_alt = lade_prompt

SERIE_SATZ = """SERIE: Dieser Fall wird in %d Teile geteilt.
Schreibe alle Teile am Stueck, als eine durchgehende Geschichte.
Setze zwischen zwei Teile eine eigene Szene, deren Text nur ### ist
und die keine Bildbeschreibung hat.
Jeder Teil beginnt mit einem eigenen Haken, nicht mit einer Zusammenfassung
des vorigen. Jeder Teil endet mitten im Geschehen, an einer Stelle, wo gerade
etwas Neues aufgetaucht ist.
Teil 1 muss fuer sich allein verstaendlich sein - er bringt die Reichweite.
Jeder Teil ist mindestens 70 Sekunden gesprochen, also kein Teil darf kurz sein."""


def lade_prompt(kanal):
    """Wie bisher, plus Serienanweisung wenn der Kanal eine Serie baut."""
    text = _p33_prompt_alt(kanal)
    try:
        n = int((kanal or {}).get("serie_teile") or 1)
    except Exception:
        n = 1
    if n > 1 and "SERIE:" not in text:
        text = text + "\n\n" + (SERIE_SATZ % n)
    return text


# ---------- Nachtrag p36: Masterprompt aus dem Dashboard + Serie ----------
# Steht absichtlich als letztes in der Datei. Was hier definiert wird, gilt.

_p36_alt_prompt = lade_prompt
try:
    _p36_alt_regeln = lade_regeln
except NameError:
    _p36_alt_regeln = None

P36_FIGUR = ("Wenn %s etwas sagt, schreibe es in Anfuehrungszeichen mitten in "
             "den Satz. Alles ohne Anfuehrungszeichen spricht der Erzaehler.")

P36_SERIE = """=== SERIE: DIESER FALL WIRD IN %(n)d TEILE GETEILT ===
Das ist die wichtigste Regel dieses Auftrags.

Schreibe alle %(n)d Teile am Stueck als EINE durchgehende Geschichte.

Zwischen zwei Teilen steht eine eigene, zusaetzliche Szene als Trenner:
- ihr gesprochener Text ist genau ### und sonst gar nichts
- ihre Bildbeschreibung ist genau: black screen
Anzahl dieser Trennerszenen: %(t)d. Ohne sie ist der Auftrag nicht
erfuellt. Schreibe sonst nirgends ### hin.

Jeder Teil faengt mit einem eigenen Haken an, nicht mit einer
Zusammenfassung des vorigen, und endet mitten im Geschehen an einer
Stelle, wo gerade etwas Neues aufgetaucht ist.
Teil 1 muss fuer sich allein verstaendlich sein - er bringt die Reichweite.
Jeder Teil ist mindestens 70 Sekunden gesprochen. Kein Teil darf kurz sein."""


def _p36_teile(kanal):
    try:
        n = int((kanal or {}).get("serie_teile") or 1)
    except Exception:
        n = 1
    return n if n > 1 else 1


def lade_prompt(kanal):
    """Dashboard-Feld schlaegt Datei schlaegt Notnagel, dann Figur, dann Serie."""
    k = kanal or {}
    text = (k.get("prompt") or "").strip()
    if not text:
        try:
            text = (_p36_alt_prompt(k) or "").strip()
        except Exception:
            text = ""
    if not text:
        text = "Du bist Erzaehler fuer den Kanal %s." % (k.get("name") or "")

    figur = (k.get("geschichte_figur") or "").strip()
    if figur and "nfuehrungszeichen" not in text and "nf\u00fchrungszeichen" not in text:
        text = text + "\n\n" + (P36_FIGUR % figur)

    n = _p36_teile(k)
    if n > 1 and "SERIE" not in text:
        text = text + "\n\n" + (P36_SERIE % {"n": n, "t": n - 1})
    return text


def lade_regeln(kanal):
    """Regeln: Dashboard-Feld schlaegt Datei."""
    k = kanal or {}
    text = (k.get("regeln") or "").strip()
    if text:
        return text
    if _p36_alt_regeln is None:
        return ""
    try:
        return _p36_alt_regeln(k) or ""
    except Exception:
        return ""


# ---------- Nachtrag p37: Woerter je Sekunde ----------
# 1,8 war geraten. An einem fertigen Video gemessen: 2,65 Woerter je Sekunde
# Video. 2,5 als Vorgabe laesst etwas Luft nach oben, damit ein Teil eher
# zu lang als zu kurz wird. Im Kanal unter woerter_pro_sekunde aenderbar.

P37_STANDARD = 2.5


def _p37_wps(kanal):
    try:
        wert = float((kanal or {}).get("woerter_pro_sekunde") or P37_STANDARD)
    except Exception:
        wert = P37_STANDARD
    if wert < 1.2 or wert > 4.0:
        wert = P37_STANDARD
    return wert


def _clip_deckel(kanal):
    """Wie lang ein Clip sein darf, und wie viele Woerter reinpassen.

    Grok nimmt jede ganze Sekunde von 4 bis 15. Kling und MiniMax bleiben
    bei 10. Der Puffer muss noch in den Clip passen, sonst wird gesperrt.
    """
    try:
        import animation
        grok = animation.grok_ist((animation.ref_slot(kanal) or {}).get("url"))
    except Exception:
        grok = False
    sek = 15 if grok else 10
    try:
        puff = float((kanal or {}).get("nachlauf"))
    except Exception:
        puff = 0.9
    if puff != puff or puff < 0 or puff > 5:
        puff = 0.9
    worte = max(12, int((sek - puff) * _p37_wps(kanal)))
    return sek, worte, grok


# ---------- Nachtrag p40: JSON mit Anfuehrungszeichen retten ----------
# Ein gerades " mitten in einem Text beendet dort den JSON-Wert. Wir gehen
# Zeichen fuer Zeichen durch und ersetzen nur die Anfuehrungszeichen, auf
# die KEIN Komma, Doppelpunkt oder Klammerende folgt - das sind die, die
# im Text stehen und nicht zum JSON gehoeren.

import json as _p40_json_modul

_P40_STRUKTUR = ":,}]"


def _p40_flicken(text):
    raus = []
    im_string = False
    auf = True
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if not im_string:
            raus.append(c)
            if c == chr(34):
                im_string = True
            i += 1
            continue
        if c == chr(92):
            raus.append(text[i:i + 2])
            i += 2
            continue
        if c == chr(34):
            j = i + 1
            while j < n and text[j] in " \t\r\n":
                j += 1
            if j >= n or text[j] in _P40_STRUKTUR:
                raus.append(c)
                im_string = False
            else:
                raus.append("\u00bb" if auf else "\u00ab")
                auf = not auf
            i += 1
            continue
        raus.append(c)
        i += 1
    return "".join(raus)


def _p40_json(antwort):
    """Erst normal einlesen, bei Bruch einmal flicken und nochmal."""
    try:
        return _p40_json_modul.loads(antwort)
    except Exception:
        pass
    geflickt = _p40_flicken(antwort)
    try:
        d = _p40_json_modul.loads(geflickt)
        print("[Text] Anfuehrungszeichen im JSON geflickt")
        return d
    except Exception:
        raise _p40_json_modul.JSONDecodeError(
            "JSON auch nach dem Flicken unlesbar", antwort, 0)


# ---------- Nachtrag p49: das Thema durchsetzen ----------
# Eine Zeile reicht nicht, wenn drumherum 6000 Zeichen stehen. Der Absatz
# steht an derselben Stelle wie vorher, nimmt sich aber mehr Platz und sagt
# klar, dass das Thema die Geschichte bestimmt - nicht nur anregt.

P49_THEMA = """=== DAS THEMA DIESES VIDEOS ===
%s

Die Geschichte handelt von genau diesem Thema. Ort, Titel und Geschehen
muessen dazu passen. Steht im Thema ein Ort - ein Moor, ein See, ein
Bahnhof -, dann spielt die Geschichte dort und nicht woanders.
Weiche nicht auf ein anderes Thema aus, auch nicht auf ein aehnliches.
Faellt dir zu einem Detail nichts Belegtes ein, lass es weg. Erfinde keine Einzelheit."""


# ---------- Nachtrag p80: zwei Regeln in den Masterprompt ----------

P80_WOERTER = """WOERTER:
Benutze keine Woerter mit mehr als 14 Buchstaben. Lange zusammengesetzte
Woerter schreibst du auseinander: statt "Haftpflichtversicherungsbeitrag"
schreibst du "Beitrag fuer die Haftpflicht", statt "Lebenshaltungskosten"
schreibst du "was das Leben kostet". Das gilt fuer jeden gesprochenen Satz.
Kurze Woerter versteht man beim Hoeren besser und sie passen in den
Untertitel, ohne dass er getrennt werden muss."""

P80_EINTEILIG = """ENDE:
Diese Geschichte ist mit diesem einen Video zu Ende. Erzaehle sie fertig.
Kuendige keinen naechsten Teil an, schreibe kein "Fortsetzung folgt", kein
"mehr dazu im naechsten Video" und kein offenes Ende. Die letzte Szene
loest auf, worum es ging."""

_p80_prompt_alt = lade_prompt


def lade_prompt(kanal):
    """Wie bisher, dazu die Wortregel - und bei einem Teil die Endregel."""
    text = _p80_prompt_alt(kanal)
    # Auf den genauen Satz pruefen, nicht auf ein Allerweltswort -
    # "Buchstaben" kann in jedem Prompt stehen.
    if "mehr als 14 Buchstaben" not in text:
        text = text + "\n\n" + P80_WOERTER
    try:
        teile = _p36_teile(kanal)
    except Exception:
        teile = 1
    # Bei einem Teil kommt die Endregel immer. Steht im Prompt noch ein
    # Serienrest von frueher, soll sie ihn gerade ueberstimmen - sie steht
    # hinten und gilt damit zuletzt.
    if teile <= 1 and "Kuendige keinen naechsten Teil" not in text:
        text = text + "\n\n" + P80_EINTEILIG
    return text


# ---------- Nachtrag p82: Regieanweisung in den Masterprompt ----------

P82_REGIE = """REGIEANWEISUNG
Hinter jeden gesprochenen Satz setzt du eine Anweisung in eckige Klammern.
Sie wird nicht gesprochen und steht in keinem Untertitel. Sie sagt dem
Modell, das die Szene bewegt, was sich im Bild ruehren soll.

In die Klammern kommt nur, was ein Bild-zu-Video-Modell sauber kann:
Kamera - langsam heranfahren, langsam zurueck, sanft zur Seite ziehen.
Umgebung - Nebel, Rauch, Staub im Licht, Regen, Schnee, Blaetter, Funken.
Licht - flackern, langsam heller werden, Schatten wandert, ein Blitz.
Stoff und Haare - ein Vorhang bewegt sich, ein Mantel weht, Haare im Wind.
Wasser - Wellen, Tropfen, eine Spiegelung zittert.

In die Klammern kommt nie: Personen, die gehen, greifen, sich umdrehen,
die Haende bewegen, den Kopf drehen oder reden. Keine Gesichtsausdruecke.
Menschen im Bild bleiben ruhig - bewegt wird alles um sie herum. Steht
eine Figur im Bild, wird sie in der Klammer nicht erwaehnt.

Eine Klammer je Szene, hoechstens zwoelf Woerter.
Beispiel: Er hatte den Brief nie geoeffnet. [Kamera faehrt langsam heran,
Staub schwebt im Lichtstrahl]"""

_p82_prompt_alt = lade_prompt


def lade_prompt(kanal):
    """Wie bisher, dazu der Regieblock."""
    text = _p82_prompt_alt(kanal)
    if "REGIEANWEISUNG" not in text:
        text = text + "\n\n" + P82_REGIE
    return text


# ---------- Nachtrag p85: Beweisbilder statt Stimmungsbilder ----------

P85_BILD = """BILD UND BEWEGUNG
Hinter jeden gesprochenen Satz setzt du eine Bildbeschreibung in eckige
Klammern, mit BILD davor. Sie wird nicht gesprochen und steht in keinem
Untertitel. Sie ist das, was gemalt wird - also muss sie ein Bild sein und
nicht der Satz noch einmal.

Beispiel: Drei Euro am Tag sind tausend im Jahr.
[BILD: tausend Ein-Euro-Muenzen flach ausgebreitet auf schwarzem Tisch,
von oben, randlos bis zum Bildrand]

SO BAUST DU EIN BILD
Ein Gegenstand, nah dran. Keine Szene mit mehreren Dingen darin.
Die Menge macht die Aussage: nicht eine Muenze, sondern tausend. Nicht
ein Becher, sondern dreihundertfuenfundsechzig. Nicht ein Blatt, sondern
ein kniehoher Stapel.
Nenne Material und Licht: Blech, Papier, nasser Asphalt, Sonne von der
Seite, Neonlicht von oben, eine Lampe im Dunkeln.
Nenne den Blickwinkel: von oben, dicht ueber dem Tisch, aus der Hocke,
von unten.
Acht bis zwanzig Woerter. Jede Szene ein anderer Gegenstand.

WAS NIE INS BILD KOMMT
Keine Schrift, keine Buchstaben, keine Zahlen, keine Logos, keine
Preisschilder, keine Zeitungen, keine Bildschirme mit Text. Daraus werden
unleserliche Zeichen.
Keine Sinnbilder: kein Muenzstapel, kein Sparschwein, keine Kurve, die
nach oben zeigt, kein Eurozeichen, keine Gluehbirne, keine Waage, keine
Hand, die Geldscheine faechert. Das sieht nach Baukasten aus und wird
weggescrollt.
Nichts Abstraktes: Freiheit, Druck, Sicherheit, Zukunft kann man nicht
malen. Nenne den Gegenstand, an dem man es sieht.
Menschen nur, wenn der Satz von einem Menschen handelt - dann ein
Koerperteil nah dran, kein Gesicht, keine ganze Person.

ZWOELF GEGENSTAENDE ALS RICHTUNG
eine offene leere Geldboerse auf einem Beifahrersitz
ein kniehoher Stapel Kontoauszuege, danebengekippt
Pappbecher in Reihen auf dem Boden einer leeren Wohnung
ein Einkaufswagen mit einem einzigen Artikel darin
eine Stechuhr-Karte, durchgestempelt bis nach unten
ein Kassenzettel, zerknuellt auf nassem Asphalt
ein Schluesselbund an einem Nagel in einer kahlen Wand
ein Umzugskarton, halb gepackt, im Flur
zwei Paar Schuhe nebeneinander, eines neu, eines durchgelaufen
Finger auf einer einzigen Zeile im Kleingedruckten
ein Kuehlschrank von innen, fast leer, Licht an
ein Briefkasten, ueberquellend, von unten gesehen

BEWEGUNG
Nur wenn sich im Video etwas ruehren soll, setzt du eine zweite Klammer
mit BEWEGUNG davor. Laesst du sie weg, bleibt das Bild stehen - bei
solchen Bildern ist das meist das Bessere.
In die Bewegungsklammer kommt nur, was ein Bild-zu-Video-Modell sauber
kann: Kamera langsam heran oder zurueck, Staub im Licht, Rauch, Regen,
Licht das flackert, ein Vorhang der sich bewegt, Wasser das zittert.
Nie Personen, die gehen, greifen, sich umdrehen oder reden - daraus wird
Matsch. Hoechstens zwoelf Woerter.

Beispiel mit beidem: Er hatte den Brief nie geoeffnet.
[BILD: ein ungeoeffneter Brief auf einem Holzboden, Staub, Licht von
schraeg oben] [BEWEGUNG: Kamera faehrt langsam heran, Staub schwebt]"""

_p85_prompt_alt = lade_prompt


def lade_prompt(kanal):
    """Wie bisher - der Regieblock aus p82 weicht dem neuen Bildblock.

    Der alte Block verlangte einen Kamerabefehl in denselben Klammern, in
    denen jetzt die Bildbeschreibung steht. Zwei Anweisungen fuer eine
    Klammer waeren ein Widerspruch, darum wird der alte herausgenommen.
    """
    text = _p85_prompt_alt(kanal)
    alt = globals().get("P82_REGIE") or ""
    if alt and alt in text:
        text = text.replace("\n\n" + alt, "")
        text = text.replace(alt, "")
    if "BILD UND BEWEGUNG" not in text:
        text = text.rstrip() + "\n\n" + P85_BILD
    return text


# ---------- Nachtrag p87: vollstaendiger Prompt steht fuer sich ----------

P87_MARKE = "=== AIU PROFI-FORMAT"

_p87_alt = lade_prompt


def lade_prompt(kanal):
    """Traegt der Prompt die Marke, wird nichts mehr angehaengt."""
    k = kanal or {}
    eigen = k.get("prompt") or ""
    if P87_MARKE not in eigen:
        return _p87_alt(k)

    text = eigen.rstrip()

    # Figur und Serie haengen am Kanal, nicht am Format - die bleiben.
    figur = (k.get("geschichte_figur") or "").strip()
    if figur and "nfuehrungszeichen" not in text and "nführungszeichen" not in text:
        try:
            text = text + "\n\n" + (P36_FIGUR % figur)
        except Exception:
            pass
    try:
        n = _p36_teile(k)
    except Exception:
        n = 1
    if n > 1 and "SERIE" not in text:
        try:
            text = text + "\n\n" + (P36_SERIE % {"n": n, "t": n - 1})
        except Exception:
            pass
    return text


# ---------- Nachtrag t2: keine Serienteile mehr ----------
#
# Die Einstellung "Serie: Teile" ist aus dem Dashboard raus. In den
# Kanaldateien steht serie_teile aber noch drin, und solange der
# Generator das liest, schreibt Claude weiter zwei Folgen und der
# Text landet geteilt im Feld. Ein Video ist ein Video.

def _p36_teile(kanal):
    return 1


# ---------- Nachtrag t3: JSON aus der Antwort herausschaelen ----------
#
# "JSON auch nach dem Flicken unlesbar: line 1 column 1 (char 0)"
# heisst: schon das erste Zeichen passt nicht. Das passiert, wenn das
# Modell seine Antwort in einen Markdown-Block packt (```json ... ```)
# oder einen Satz davorstellt - trotz der Bitte, nur JSON zu
# schicken. Vorher ist der ganze Lauf daran gescheitert.
#
# Also: Zaun wegnehmen, und notfalls von der ersten geschweiften
# Klammer bis zur letzten schneiden.

_t3_json_alt = _p40_json


def _t3_schaelen(text):
    s = (text or "").strip()
    if s.startswith("```"):
        z = s.split("\n")
        if z and z[0].startswith("```"):
            z = z[1:]
        while z and not z[-1].strip().startswith("```"):
            if z[-1].strip():
                break
            z = z[:-1]
        if z and z[-1].strip().startswith("```"):
            z = z[:-1]
        s = "\n".join(z).strip()
    a, b = s.find("{"), s.rfind("}")
    if a > 0 or (a == 0 and b < len(s) - 1):
        if a >= 0 and b > a:
            s = s[a:b + 1]
    return s


def _p40_json(antwort):
    try:
        return _t3_json_alt(antwort)
    except Exception:
        pass
    geschaelt = _t3_schaelen(antwort)
    if geschaelt and geschaelt != (antwort or "").strip():
        print("[Text] Antwort war verpackt - JSON herausgeschaelt")
        return _t3_json_alt(geschaelt)
    raise _p40_json_modul.JSONDecodeError(
        "Die Text-KI hat kein JSON geschickt. Anfang der Antwort: %r"
        % ((antwort or "")[:120],), antwort or "", 0)


# ---------- Nachtrag t4: die Besetzung vor dem Schreiben ----------
#
# Claude wusste beim Schreiben nichts von Mara und Jonas. Also konnte
# es keinen Dialog fuer sie schreiben und nicht entscheiden, wer in
# welcher Szene zu sehen ist. Beides wird jetzt mitgeschickt.
#
# Gibt es keine angehakten Avatare, bleibt alles wie bisher: ein
# Erzaehler, keine Namen, keine Besetzungszeile.

def _t4_besetzung(kanal):
    try:
        import darsteller
        d = darsteller.laden(kanal)
        dabei = [x for x in (d.get("darsteller") or [])
                 if x.get("id") in (d.get("besetzung") or [])]
        return [(x.get("name") or "").strip() for x in dabei
                if (x.get("name") or "").strip()]
    except Exception as e:
        print("[Text] Besetzung nicht lesbar:", e)
        return []


def _t4_sprecher(kanal):
    ids = [str(x) for x in ((kanal or {}).get("sprecher_an") or [])]
    if not ids:
        return []
    try:
        import darsteller
        d = darsteller.laden(kanal)
        return [(x.get("name") or "").strip()
                for x in (d.get("darsteller") or [])
                if str(x.get("id") or "") in ids and (x.get("art") == "sprecher")
                and (x.get("name") or "").strip()]
    except Exception as e:
        print("[Text] Sprecher nicht lesbar:", e)
        return []


def _t4_anweisung(namen, kanal=None, sprecher=None):
    if not namen and not sprecher:
        return ""
    sprecher = sprecher or []
    mehrere = len(namen) > 1
    if namen and sprecher:
        lage = (
            "Es gibt ZWEI Arten von Szenen, nie beide in derselben Szene.\n"
            "Avatar-Szene: nur %s redet und steht im Bild. \"wer\" enthaelt %s. "
            "Grok spricht.\n"
            "Sprecher-Szene: nur %s redet, niemand im Bild, \"wer\": [].\n"
            % (", ".join(namen),
               "alle diese Namen" if mehrere else "diesen Namen",
               ", ".join(sprecher)))
        if mehrere:
            lage += ("In einer Avatar-Szene stehen alle zusammen, ohne Podest, "
                     "und reden nacheinander.\n")
    elif mehrere:
        lage = (
            "ALLE stehen in jeder Avatar-Szene zusammen, ohne Podest, "
            "und reden nacheinander. \"wer\" enthaelt immer: %s.\n"
            % ", ".join(namen))
    elif namen:
        links = bool((kanal or {}).get("podest_an")) and str(
            (kanal or {}).get("figur_stand") or "") != "szene"
        lage = (
            ("%s steht in jeder Avatar-Szene links auf einem flachen Podest. "
             "\"wer\" ist [\"%s\"]. Nimmt man die Person aus dem Bild, "
             "redet sie weiter aus dem Off, dieselbe Stimme.\n")
            if links else
            ("%s steht in jeder Avatar-Szene im Bild, ohne Podest. "
             "\"wer\" ist [\"%s\"]. Nimmt man die Person aus dem Bild, "
             "redet sie weiter aus dem Off, dieselbe Stimme.\n")
        ) % (namen[0], namen[0])
    else:
        lage = (
            "Niemand ist im Bild. Es spricht nur der Sprecher aus dem Off. "
            "Das Feld \"wer\" ist immer [].\n")
    wer = namen + [n for n in sprecher if n not in namen]
    liste = ", ".join(wer)
    return (
        "\n\nBESETZUNG - SEHR WICHTIG:\n"
        "Zu sehen oder zu hoeren: %s.\n"
        "Schreib den Text jeder Szene als Zeilen mit dem Namen davor:\n"
        "  %s: Erster Satz.\n"
        "%s"
        "%s"
        "Die Figuren fuehren durch das Thema. Sie sind keine Zeitzeugen.\n"
        "%s"
        % (liste,
           wer[0],
           ("  %s: Antwort darauf.\n" % wer[1]) if len(wer) > 1 else "",
           ("Sie reden nacheinander. Keiner redet gleichzeitig.\n")
           if len(namen) > 1 else "",
           lage)
    )


_t4_erzeuge_alt = erzeuge_paket


def erzeuge_paket(kanal, eigenes_thema=None):
    if (kanal or {}).get("frei_erfunden"):
        k2 = dict(kanal or {})
        k2["prompt"] = (k2.get("prompt") or "") + (
            "\n\nEINE STIMME. Der Sprecher erzaehlt. "
            "Keine Avatare reden abwechselnd. Keine Zeile beginnt mit einem Namen. "
            "Nicht Eine Frau, nicht Ein Mann, nicht Frau und Mann im Wechsel. "
            "Das Feld wer ist immer leer. "
            "Zuerst die Ueberschrift, zwei bis vier Worte, dann die Geschichte.\n")
        return _t4_erzeuge_alt(k2, eigenes_thema)
    namen = _t4_besetzung(kanal)
    stimmen = _t4_sprecher(kanal)
    if not namen and not stimmen:
        return _t4_erzeuge_alt(kanal, eigenes_thema)
    k2 = dict(kanal or {})
    k2["prompt"] = (k2.get("prompt") or "") + _t4_anweisung(namen, kanal, stimmen)
    return _t4_erzeuge_alt(k2, eigenes_thema)


# ---------- Nachtrag p88: Orte und Ereignisse statt Gegenstaende ----------
#
# Der Bildblock aus p85 stammt vom True-Crime- und Finanzkanal. Er
# verlangt woertlich "Ein Gegenstand, nah dran. Keine Szene mit mehreren
# Dingen darin" und verbietet ganze Personen. Fuer einen Geschichtskanal
# ist das genau verkehrt: Zu "Die Schlacht bei Waterloo" kam ein
# Nahaufnahme-Foto von verkohltem Papier auf nassem Stein.
#
# Hat der Kanal eine Besetzung, ist es ein Erzaehlkanal - dann gilt der
# Block hier: der Ort, das Ereignis, die Menschen, weit statt nah. Ohne
# Besetzung bleibt es beim alten Block, damit der Finanzkanal weiter
# seine Gegenstaende bekommt.

P88_BILD = """TON
Kein Lexikon, kein Schulbuch, keine Anleitung. Jemand soll bleiben und nicht weiterwischen.
Erzaehl das Ereignis oder die Ueberlieferung. Der Anfang, was dann passiert, wie es ausgeht. So, wie man es jemandem erzaehlt.
Nicht das ganze Ereignis. Eine belegte Sache, die der Titel nicht schon sagt.
Nicht die Arbeitsschritte an einem Gegenstand. Eine Vorbereitung hoechstens eine Szene.
Kein Sprung zurueck. Ein Punkt, keine Frage.
Falsch: Erst schneiden, dann kneten, dann stopfen.
Richtig: Das Ereignis, vom Anfang bis wie es ausgeht. Bei einer Sage sagt der erste Satz, dass es die Ueberlieferung ist.
Jede Szene ein fertiger Satz, eine Handlung, ein Punkt. Nie mitten im Satz aufhoeren. Nie das Jahr als eigene Szene.
Nenne Leute beim Namen, wenn der Name belegt ist. Das Jahr nur einmal, als Wort.
Keine Floskel: Schicksal, fuer immer, unangefochten. Nichts erfinden.
Steinzeit, altes Griechenland, roemisches Reich, Mittelalter, fruehe und juengere Geschichte gehen gleich.
Ist es eine Sage oder ein Gott, sagt der erste Satz, dass es die Ueberlieferung ist, nicht ein Ereignis, das so passiert ist. Erfinde keine neue Sage.

DIE SZENEN
Die Szenen sind diese Erzaehlung, eine Szene pro Satz. Nicht die Handgriffe der Vorbereitung.
Weit hoechstens einmal, und nur wenn man die Sache sonst nicht erkennt. Kein stehender Mann, der mit der Hand zeigt.
Steht im Thema nur ein Stichwort, nimm die eine belegte Sache, die der Titel nicht schon sagt.
Bist du dir bei einer Einzelheit nicht sicher, lass sie weg. Erfinde keine Zahlen, keine Namen und keine Zitate.

BILD UND BEWEGUNG
Hinter jeden gesprochenen Satz setzt du eine Bildbeschreibung in eckige
Klammern, mit BILD davor. Sie wird nicht gesprochen und steht in keinem
Untertitel. Sie steht nur in der eckigen Klammer, niemals im gesprochenen Text.
Der gesprochene Text enthaelt kein Wort BILD. Schreib sie in der
Sprache des Videos, nicht auf Englisch, ausser das Video ist englisch.
Schreib sie AUSFUEHRLICH, 400 bis 700 Zeichen. Kurze Beschreibungen geben
beliebige Bilder.

DAS BILD ZEIGT NUR DIESEN AUGENBLICK
Der gesprochene Satz und das Bild sind dasselbe. Die meisten Bilder sind Nah oder Person, jemand in Bewegung. Weit hoechstens einmal, nur wenn man die Sache sonst nicht erkennt. Nicht jede Szene ist dieselbe Totale.

Beginne die Bildbeschreibung mit genau einem Wort und einem Punkt:
Weit. Der Satz zeigt den Ort oder die Sache: der Berg, die Schiffe, der Platz. Die Sache fuellt das Bild und ist eindeutig erkennbar.
Person. Eine Person wird mit Namen genannt und tut etwas. Sie ist gross genug, dass man sie erkennt, mitten in der Sache, bei genau dieser Handlung. Kein Portraet, das das ganze Bild fuellt. Die Sache bleibt hinter ihr sichtbar.
Nah. Der Satz ist eine Handlung. Nah genug, dass man genau diese Handlung sieht, nicht noch einmal die ganze Uebersicht.

Zwei Szenen hintereinander nie dieselbe Einstellung. Keine Person, die nur in der Ecke steht und in die Kamera schaut. Kein Podest, keine Steinplatte, kein Fels. Der Avatar wird nicht ins Standbild gemalt, auch wenn einer ausgewaehlt ist.
Das Bild zeigt genau das Verb des Satzes und sonst nichts. Gibt er das Signal, geht die Flagge hoch. Ertrinkt er, ist er im Wasser und geht unter. Stirbt er, stuerzt er. Er liegt nicht als Leiche, und sein Kopf ist nicht abgetrennt. Nur Dinge, die es in diesem Jahr gab. Ein Fernrohr, eine Kanone mit Raedern auf dem Deck, eine Flagge aus einer spaeteren Zeit: weglassen, wenn du es nicht sicher weisst.
Kein Blut als Motiv. Kein abgetrennter Kopf, keine Verstuemmelung, keine Leiche als das Bild. Ein Kampf zeigt die Leute und die Waffen, nicht das Blut. Im gesprochenen Text kein abgetrennter Kopf, auch wenn es so ueberliefert ist. Sag, dass er stirbt. Keine Grossaufnahme, die nur ein Gesicht zeigt.

WAS IN DIE BESCHREIBUNG GEHOERT
Detailgetreu und genau, nicht ungefähr.
Handlung: wer tut was, womit, wohin. Nicht "es wird gekämpft".
Gegenstand: der eine Gegenstand, den man sehen muss, mit Material und Form. Eine Bronzekanone, ein Eichenruder, ein Enterhaken. Nicht "Waffen".
Sache: woran man sie erkennt. Das weiße Segel mit dem roten Kreuz, der Berg mit der Eiswand, nicht "ein Schiff" und nicht "ein Berg".
Leute: Kleidung dieser Zeit und dieser Seite, Alter, was sie in der Hand haben. Keine moderne Uniform. Keine Flagge aus einer späteren Zeit.
Gebaeude, Fahrzeuge und Gegenstaende nur so, wie sie in diesem Jahr an diesem Ort aussahen: Material und Form. Was du dafuer nicht belegt hast, weglassen.
Bist du dir bei einem Detail nicht sicher, lass es weg. Erfinde nichts dazu.
Keine Frau und kein Mann unten links. Keine Steinplatte, kein Fels, kein Block.
Deutsche Zusammensetzungen in einem Wort: Dampfschiff, Luftschiff, Landetau.
Keine Schrift, keine Zahlen, keine Karten. Keine Grossaufnahme, die nur ein Gesicht zeigt.
Kein Blut als Motiv. Kein abgetrennter Kopf, keine Leiche als das Bild.

BEISPIELE
[BILD: Weit. Das Luftschiff Hindenburg im Landeanflug ueber Lakehurst, Abendlicht, der Anlegemast voraus, Arbeiter am Boden an den Tauen, das Schiff gross, niemand in der Ecke, keine Steinplatte.]

[BILD: Nah. Eine Bronzekanone auf dem Vorderdeck einer Galeere, der Lauf nach vorn, ein Soldat in Lederwams und Eisenhelm hält die Lunte an das Zündloch, Pulverrauch direkt vor der Mündung, das gegnerische Ruderblatt quer im Wasser, nah genug dass man Kanone, Lunte und Ruder erkennt.]

[BILD: Person. Der Kommandant auf dem Laufsteg der Hindenburg, gross genug dass man Gesicht und Mantel erkennt, hinter ihm die Huelle und der Mast, Abendlicht, kein Portraet.]

BEWEGUNG
Zu JEDER Szene eine Klammer [BEWEGUNG: ...]. Sie wird nicht gesprochen.
Nur was sich in der Szene bewegt, hoechstens zwanzig Woerter. Keine Haende einer Frau, kein Podest.
[BEWEGUNG: Die Flamme am Heck waechst, die Huelle darueber wellt sich.]"""


_p88_prompt_alt = lade_prompt


def lade_prompt(kanal):
    text = _p88_prompt_alt(kanal)
    try:
        if not _t4_besetzung(kanal):
            return text
    except Exception:
        return text
    alt = globals().get("P85_BILD") or ""
    if alt and alt in text:
        return text.replace(alt, P88_BILD)
    if "BILD UND BEWEGUNG" not in text:
        return text.rstrip() + "\n\n" + P88_BILD
    return text


# ---------- Nachtrag t5: Dialog mit Inhalt ----------
#
# Der Besetzungsauftrag zeigte als Beispiel "Mara: Erster Satz. / Jonas:
# Antwort darauf." - zwei leere Halbsaetze - und verbot im selben Atemzug
# "zwei Leute, die abwechselnd Fakten aufsagen". Gemeint war: kein
# Ablesen. Gelesen hat es die KI als: keine Fakten. Herausgekommen ist
# Geplauder ohne Inhalt.
#
# Das Gespraech ist die Form, nicht der Inhalt. In jedem Beitrag steckt
# eine Angabe, und das Beispiel zeigt jetzt, wie das aussieht.


def _t4_anweisung(namen, kanal=None, sprecher=None):
    if not namen and not sprecher:
        return ""
    sprecher = sprecher or []
    mehrere = len(namen) > 1
    if mehrere:
        sek, worte, grok = _clip_deckel(kanal) if kanal else (15, 35, True)
        boden = 12 if len(namen) >= 3 else 10
        try:
            puff = float((kanal or {}).get("nachlauf"))
        except Exception:
            puff = 0.9
        if puff != puff or puff < 0 or puff > 5:
            puff = 0.9
        mindest_worte = max(12, int((boden - puff) * _p37_wps(kanal)))
        zeilen = "\n".join(
            "  %s: Ein ganzer Satz mit einer harten Angabe." % n for n in namen[:3])
        lage = (
            "ALLE Avatare stehen in JEDER Avatar-Szene zusammen und reden "
            "NACHEINANDER IN DERSELBEN Szene. Nicht jeder in einer eigenen "
            "Szene und nicht gleichzeitig.\n"
            "Schreib alle Zeilen in den Text dieser einen Szene:\n%s\n"
            "Jeder sagt mindestens einen ganzen Satz, nicht drei Woerter. "
            "Mindestens %d Woerter, hoechstens %d. Der Clip ist %d bis %d Sekunden%s. Nie 4 Sekunden.\n"
            "Das Feld \"wer\" enthaelt immer alle Avatar-Namen: %s.\n"
            "Die Animationsanweisung ist je Avatar eine Zeile mit einer deutlichen Geste, "
            "Haende hoch, zeigen, nicken, nicht stillstehen: %s: zeigt mit beiden Haenden auf den Kampf. %s: nickt und ballt die Faust.\n"
            % (zeilen, mindest_worte, worte, boden, sek,
               ", bei Grok jede ganze Sekunde von 8 bis 15" if grok else "",
               ", ".join(namen), namen[0], namen[1]))
    elif namen:
        lage = (
            "%s steht in JEDER Szene im Bild und spricht sie selbst, "
            "zwei oder drei Saetze, nicht nur einen. Keine Szene ohne %s. "
            "Keine Szene nur mit Sprecher. Eine Stimme, kein Wechsel.\n"
            "Jede Zeile beginnt mit %s:. Das Feld \"wer\" ist [\"%s\"].\n"
            "Die Animationsanweisung nennt zwei Gesten: zeigen, zaehlen, nicken, "
            "Oberkoerper leicht drehen. Die Arme haengen nicht herunter.\n"
            % (namen[0], namen[0], namen[0], namen[0]))
    else:
        lage = (
            "Niemand ist im Bild. Es spricht nur der Sprecher. "
            "Das Feld \"wer\" ist immer [].\n")
    if namen and sprecher:
        lage += (
            "Der Sprecher aus dem Off wird in diesem Video nicht benutzt. "
            "Sonst gibt es zwei Stimmen. Jede Szene gehoert %s.\n"
            % ", ".join(namen))
    wer = namen + [n for n in sprecher if n not in namen]
    return (
        "\n\nBESETZUNG - SEHR WICHTIG:\n"
        "Zu sehen oder zu hoeren: %s.\n"
        "Jede Zeile beginnt mit dem Namen. Avatare duerfen in einer Szene "
        "nacheinander reden.\n"
        "%s"
        % (", ".join(wer), lage))


# ---------- Nachtrag t6: kaputtes JSON flicken und richtig melden ----------
#
# Seit die Szenen mehrere Saetze haben duerfen, schreibt die Text-KI die
# Sprecherzeilen untereinander:
#     "text": "Mara: Erster Satz.
#              Jonas: Zweiter Satz."
# In JSON darf in einem String kein echter Zeilenumbruch stehen - die
# Antwort war damit unlesbar, obwohl inhaltlich alles stimmte.
#
# Zwei Dinge: der Umbruch wird vor dem Lesen escaped, und wenn es dann
# immer noch nicht geht, steht der echte Grund in der Meldung. Vorher
# stand dort immer "line 1 column 1 (char 0)", weil die Stelle beim
# Weiterreichen auf 0 gesetzt wurde - damit war nicht zu erkennen, wo es
# klemmt.


def _t6_flicken(s):
    """Rohe Steuerzeichen innerhalb von JSON-Strings escapen."""
    ersatz = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}
    raus, drin, esc = [], False, False
    for ch in (s or ""):
        if esc:
            raus.append(ch)
            esc = False
            continue
        if ch == "\\":
            raus.append(ch)
            esc = True
            continue
        if ch == '"':
            drin = not drin
            raus.append(ch)
            continue
        if drin and ch in ersatz:
            raus.append(ersatz[ch])
            continue
        raus.append(ch)
    return "".join(raus)


_t6_json_alt = _p40_json


def _p40_json(antwort):
    try:
        return _t6_json_alt(antwort)
    except Exception:
        pass
    roh = _t3_schaelen(antwort) or (antwort or "")
    for versuch in (_t6_flicken(roh), _t6_flicken(antwort or "")):
        if not versuch:
            continue
        try:
            d = _t3_json_alt(versuch)
            print("[Text] Zeilenumbrueche im JSON geflickt")
            return d
        except Exception as e:
            letzter = e
    raise _p40_json_modul.JSONDecodeError(
        "Die Text-KI hat kaputtes JSON geschickt - %s. Anfang der Antwort: %r"
        % (str(letzter)[:90], (antwort or "")[:120]), antwort or "", 0)


# ---------- Nachtrag t7: Szenen auf die Stufen des Modells legen ----------
#
# Bisher lief es andersherum: der Sprechtext bestimmte die Szenenlaenge,
# und der Clip wurde auf die naechste Stufe aufgerundet. Eine Szene von
# 8 Sekunden hat damit 10 bestellt und 2 verschenkt - und war sie laenger
# als die groesste Stufe, endete sie mit einem stehenden Bild.
#
# Jetzt wird die Szenenzahl so gewaehlt, dass jede Szene genau auf einer
# Stufe des Modells landet. Genommen wird die Stufe, die der bisherigen
# Szenenlaenge am naechsten kommt - die Einstellung des Kanals aendert
# sich also im Gefuehl nicht, es passt nur genau.
#
# Kennt das Modell keine Stufen (Kling nimmt jede ganze Sekunde), bleibt
# alles wie bisher.


def _t7_stufen(kanal):
    try:
        import animation
        e = animation.ref_slot(kanal) or {}
        url = (e.get("url") or "").strip().lower()
        if not url:
            return []
        stufen = animation.m9_zahlen(animation.m9_laden().get(url) or {})
        if not stufen and animation.m7_ist_h3(url):
            stufen = list(getattr(animation, "M7_STUFEN", []) or [])
        return stufen
    except Exception as e:
        print("[Text] Modellstufen nicht lesbar:", e)
        return []


_t7_erzeuge_alt = erzeuge_paket

import re as _clip_re
_CLIP_NAME = _clip_re.compile(r"^([^:]{1,24}):\s*")
_CLIP_KLAMMER = _clip_re.compile(r"\[[^\[\]]*\]")
_CLIP_SPRECHER = _clip_re.compile(
    r"(?:^|\s)([A-Za-zÄÖÜäöüß]+(?:\s+[A-Za-zÄÖÜäöüß]+){0,2}):\s+")


def _clip_sprecher(text):
    """[(Name, Satz), ...] wenn mindestens zwei Leute reden."""
    ms = [m for m in _CLIP_SPRECHER.finditer(text or "")
          if len(m.group(1).split()) <= 3]
    if len(ms) < 2:
        return []
    raus = []
    for i, m in enumerate(ms):
        ende = ms[i + 1].start() if i + 1 < len(ms) else len(text)
        wort = (text[m.end():ende] or "").strip(" .")
        if wort:
            raus.append((m.group(1).strip(), wort))
    return raus if len(raus) >= 2 else []


def _clip_beide_kurz(beide, grenze=20):
    """Beide bleiben in derselben Szene. Zu langer Text wird gekuerzt."""
    teile = [(n, w.split()) for n, w in beide]
    if sum(len(w) for _n, w in teile) <= grenze:
        return [(n, " ".join(w)) for n, w in teile]
    topf, raus = grenze, []
    rest = len(teile)
    for name, ww in teile:
        rest -= 1
        nimm = topf if rest == 0 else max(4, topf // (rest + 1))
        nimm = min(len(ww), topf, nimm)
        raus.append((name, " ".join(ww[:max(1, nimm)])))
        topf -= max(1, nimm)
    return raus


def _clip_gruppen(beide, grenze=20):
    """Mehrere Sprecher bleiben zusammen, solange der Clip das fasst."""
    gruppen, paket, zahl = [], [], 0
    for name, wort in beide:
        ww = (wort or "").split()
        if not ww:
            continue
        if zahl and zahl + len(ww) > grenze:
            gruppen.append(paket)
            paket, zahl = [], 0
        while ww:
            platz = grenze - zahl
            if platz <= 0:
                gruppen.append(paket)
                paket, zahl = [], 0
                platz = grenze
            stueck, ww = ww[:platz], ww[platz:]
            paket.append((name, " ".join(stueck)))
            zahl += len(stueck)
            if ww:
                gruppen.append(paket)
                paket, zahl = [], 0
    if paket:
        gruppen.append(paket)
    return gruppen


def _clip10(paket, grenze=35):
    """Keine Szene darf laenger gesprochen sein, als der Clip dauert.

    grenze ist die Wortzahl, die inklusive Puffer in den Clip passt.
    Bei Grok sind das bis zu 15 Sekunden, sonst 10. Was darueber liegt,
    wird zur naechsten Szene.
    """
    if not isinstance(paket, dict):
        return paket
    szenen = paket.get("szenen")
    if not isinstance(szenen, list):
        return paket
    neu = []
    for s in szenen:
        if not isinstance(s, dict):
            neu.append(s)
            continue
        roh = _CLIP_KLAMMER.sub(" ", s.get("text") or "")
        auf = roh.find("[")
        if auf >= 0:
            roh = roh[:auf]
        roh = " ".join(roh.split())
        beide = _clip_sprecher(roh)
        if len(beide) >= 2:
            # Dieselbe Person steht vor jedem Satz ("Frau: ... Frau: ...").
            # Das ist ein Erzaehler, kein Dialog. Nichts davon wird gekuerzt.
            # Auch bei zwei echten Sprechern bleibt jeder Satz ganz.
            # Abschneiden hat "vor der." und "weil die." erzeugt.
            namen = []
            for n, _w in beide:
                if n not in namen:
                    namen.append(n)
            woerter = roh.split()
            if len(woerter) > grenze:
                print("[Text] Szene hat %d Woerter, Grenze %d. "
                      "Der Satz bleibt ganz, nichts wird abgeschnitten."
                      % (len(woerter), grenze))
            s2 = dict(s)
            s2["text"] = roh
            s2["wer"] = namen
            neu.append(s2)
            continue
        name = ""
        m = _CLIP_NAME.match(roh)
        if m and len(m.group(1).split()) <= 3:
            name = m.group(1).strip()
            roh = roh[m.end():].strip()
        woerter = roh.split()
        if len(woerter) > grenze:
            print("[Text] Szene hat %d Woerter, Grenze %d. Sie bleibt eine Szene, "
                  "damit aus zwei Szenen nicht drei werden."
                  % (len(woerter), grenze))
        s2 = dict(s)
        s2["text"] = (name + ": " + roh).strip(": ").strip() if name else roh
        if name:
            s2["wer"] = [name]
        neu.append(s2)
    if len(neu) != len(szenen):
        print("[Text] Zu lang fuer %d Woerter: %d Szenen werden %d"
              % (grenze, len(szenen), len(neu)))
    raus = dict(paket)
    raus["szenen"] = neu
    return raus


def _paket_worte(paket):
    n = 0
    for s in (paket or {}).get("szenen") or []:
        if isinstance(s, dict):
            n += len(str(s.get("text") or "").split())
    return n


def _hat_avatar(kanal):
    try:
        import darsteller
        return bool(darsteller.besetzung(kanal))
    except Exception:
        return False


def _plan_laenge(kanal):
    """Wie viele Szenen in die Videolaenge passen.

    Ohne Avatar etwa alle 6 Sekunden eine Szene, eine Handlung pro Bild.
    Mit Avatar bleiben die Szenen laenger, sonst steht die Figur stumm.
    """
    minuten = einstellungen.laenge_in_minuten(kanal or {})
    gesamt = max(4.0, minuten * 60.0)
    sek, _worte, grok = _clip_deckel(kanal)
    avatar = grok and _hat_avatar(kanal)
    mind = 8.0 if avatar else 5.0
    ziel = 12.0 if avatar else 6.0
    if mind > sek:
        mind = sek
    n_min = max(1, int((gesamt + sek - 1) // sek))
    n_max = max(1, int(gesamt // mind))
    if n_max < n_min:
        n, je = 1, min(sek, gesamt)
    elif avatar:
        n = n_min
        while n < n_max and gesamt / n > sek - 2:
            n += 1
        je = gesamt / n
    else:
        n = max(n_min, min(n_max, int(round(gesamt / ziel))))
        je = gesamt / n
    wps = _p37_wps(kanal)
    worte = max(8, int(round(gesamt * wps)))
    return gesamt, n, je, sek, worte


def _ganze_saetze(text, worte_je):
    """Nur ganze Saetze. Nie 'vor der.' oder 'weil die.'."""
    ww = (text or "").split()
    if len(ww) <= worte_je:
        return " ".join(ww)
    genommen, gut = [], None
    for w in ww:
        genommen.append(w)
        if w[-1:] in ".!?":
            if len(genommen) <= worte_je:
                gut = list(genommen)
            else:
                break
    if gut:
        return " ".join(gut)
    return " ".join(ww)


def _auf_soll(paket, n, worte_je):
    """Mehr Szenen als die Videolaenge hergibt, werden zusammengezogen."""
    if not isinstance(paket, dict) or n < 1:
        return paket
    sz = [s for s in (paket.get("szenen") or []) if isinstance(s, dict)]
    if len(sz) <= n:
        return paket
    gruppen = [[] for _ in range(n)]
    for i, s in enumerate(sz):
        gruppen[min(n - 1, i * n // len(sz))].append(s)
    neu = []
    for g in gruppen:
        s0 = dict(g[0])
        texte, bilder = [], []
        for x in g:
            t = str(x.get("text") or "").strip()
            if t:
                texte.append(t)
            b = str(x.get("bild") or "").strip()
            if b and b not in bilder:
                bilder.append(b)
        kern = _CLIP_KLAMMER.sub(" ", " ".join(texte))
        klammern = _CLIP_KLAMMER.findall(" ".join(texte))
        ww = kern.split()
        if len(ww) > worte_je:
            kern = _ganze_saetze(kern, worte_je)
        else:
            kern = " ".join(ww)
        if klammern:
            kern = (kern + " " + " ".join("[%s]" % k for k in klammern[:2])).strip()
        s0["text"] = kern
        if bilder:
            s0["bild"] = bilder[0]
        neu.append(s0)
    raus = dict(paket)
    raus["szenen"] = neu
    print("[Text] %d Szenen waren zu viel, es bleiben %d" % (len(sz), n))
    return raus


def _eine_stimme(kanal, paket):
    """Steht ein Avatar in der Besetzung, spricht er jede Szene. Sonst zwei Stimmen."""
    if not isinstance(paket, dict):
        return paket
    namen = _t4_besetzung(kanal)
    if not namen:
        return paket
    fremd = [n for n in _t4_sprecher(kanal) if n not in namen]
    for s in paket.get("szenen") or []:
        if not isinstance(s, dict):
            continue
        text = " ".join(str(s.get("text") or "").split())
        for n in fremd:
            text = _clip_re.sub(
                r"(?<![\wÄÖÜäöüß])" + _clip_re.escape(n) + r"\s*:",
                namen[0] + ":", text)
        if not any(_clip_re.search(
                r"(?<![\wÄÖÜäöüß])" + _clip_re.escape(n) + r"\s*:", text)
                for n in namen):
            text = ("%s: %s" % (namen[0], text)).strip()
        if "[IM BILD:" not in text.upper():
            text = text.rstrip() + " [IM BILD: %s]" % ", ".join(namen)
        s["text"] = text
        s["wer"] = list(namen)
    return paket


_HAENGER = frozenset(
    "der die das den dem des ein eine einer einem eines "
    "und oder aber denn weil dass "
    "für fuer vor mit von zu zur zum an auf aus in im am bei nach "
    "über ueber ohne als vom beim ins ans durch fürs fuers".split())


_ZIFFERWORT = {
    "null": 0, "eins": 1, "ein": 1, "zwei": 2, "drei": 3, "vier": 4,
    "fünf": 5, "funf": 5, "sechs": 6, "sieben": 7, "acht": 8, "neun": 9,
}
_KLEIN = ["", "ein", "zwei", "drei", "vier", "fünf", "sechs", "sieben", "acht", "neun"]
_ZEHN = ["zehn", "elf", "zwölf", "dreizehn", "vierzehn", "fünfzehn",
         "sechzehn", "siebzehn", "achtzehn", "neunzehn"]
_ZEHNER = ["", "", "zwanzig", "dreißig", "vierzig", "fünfzig",
           "sechzig", "siebzig", "achtzig", "neunzig"]


def _bis100(n):
    if n < 10:
        return _KLEIN[n]
    if n < 20:
        return _ZEHN[n - 10]
    z, e = divmod(n, 10)
    if not e:
        return _ZEHNER[z]
    return _KLEIN[e] + "und" + _ZEHNER[z]


def _bis1000(n):
    if n < 100:
        return _bis100(n)
    h, r = divmod(n, 100)
    return _KLEIN[h] + "hundert" + (_bis100(r) if r else "")


def _jahrwort(n):
    if n < 1000:
        return _bis1000(n)
    t, r = divmod(n, 1000)
    kopf = "eintausend" if t == 1 else _KLEIN[t] + "tausend"
    return kopf + (_bis1000(r) if r else "")


def _jahre_aus_worten(text):
    """'drei eins zwei' wird dreihundertzwölf. Drei Ziffernwörter hintereinander."""
    teile = (text or "").split()
    raus, i = [], 0
    while i < len(teile):
        lauf, j = [], i
        while j < len(teile):
            nackt = teile[j].strip(".,;:!?\"'“”").lower()
            if nackt not in _ZIFFERWORT:
                break
            lauf.append(_ZIFFERWORT[nackt])
            j += 1
        if len(lauf) >= 3:
            zahl = 0
            for z in lauf:
                zahl = zahl * 10 + z
            ende = ""
            if teile[j - 1][-1:] in ".!?,;:":
                ende = teile[j - 1][-1]
            raus.append(_jahrwort(zahl) + ende)
            i = j
        else:
            raus.append(teile[i])
            i += 1
    return " ".join(raus)


def _jahr_sprechen(n):
    """1571 wird fuenfzehnhunderteinundsiebzig."""
    if 1100 <= n <= 1999:
        h, rest = divmod(n, 100)
        return _bis100(h) + "hundert" + (_bis100(rest) if rest else "")
    return _jahrwort(n)


def _ordinal(n):
    sonder = {1: "ersten", 3: "dritten", 7: "siebten", 8: "achten"}
    if n in sonder:
        return sonder[n]
    stamm = _bis100(n)
    if not stamm:
        return ""
    if stamm.endswith("ig"):
        return stamm + "sten"
    return stamm + "ten"


_MONATE = (
    "januar|februar|märz|maerz|april|mai|juni|juli|august|"
    "september|oktober|november|dezember"
)


def _daten_im_text(text):
    """'am 7. Oktober' wird 'am siebten Oktober'."""
    def tausch(m):
        vorsilbe = m.group(1) or ""
        try:
            tag = int(m.group(2))
        except ValueError:
            return m.group(0)
        if not 1 <= tag <= 31:
            return m.group(0)
        wort = _ordinal(tag)
        if not wort:
            return m.group(0)
        return "%s%s %s" % (vorsilbe, wort, m.group(3))

    return _clip_re.sub(
        r"(?i)\b((?:am|den|vom)\s+)?([0-3]?\d)\.\s*(" + _MONATE + r")\b",
        tausch, text or "")


def _ziffern_im_text(text):
    """'1571' im gesprochenen Satz wird ein Wort. Hinter einer Klammer bleibt die Ziffer."""
    roh = text or ""
    klammer = roh.find("[")
    kopf, rest = (roh, "") if klammer < 0 else (roh[:klammer], roh[klammer:])
    kopf = _daten_im_text(kopf)

    def jahr(m):
        n = int(m.group(1))
        if not 1000 <= n <= 2099:
            return m.group(0)
        return _jahr_sprechen(n) + (m.group(2) or "")

    kopf = _clip_re.sub(r"\b(1[0-9]{3}|20[0-9]{2})([.,;:!?]?)", jahr, kopf)
    return kopf + rest


def _jahre_im_text(text):
    """Ziffern und 'drei eins zwei' werden ein gesprochenes Wort."""
    return _ziffern_im_text(_jahre_aus_worten(text))


def _gesprochen(text):
    return _clip_re.sub(r"\[[^\]]*\]", " ", text or "").strip()


_DATUM_FUELL = frozenset("am im jahr den der des dem um vom".split())
_MONAT_WORT = frozenset(
    "januar februar märz maerz april mai juni juli august "
    "september oktober november dezember".split())


def _datum_rest(text):
    """Nur ein abgerissenes Datum. 'Oktober 1571.' oder das Jahr allein."""
    worte = _clip_re.findall(r"[A-Za-zÄÖÜäöüß0-9]+", _gesprochen(text))
    if not worte or len(worte) > 5:
        return False
    for w in worte:
        wl = w.lower()
        if wl in _DATUM_FUELL or wl in _MONAT_WORT or w.isdigit() or "hundert" in wl:
            continue
        return False
    return True


def _bricht_ab(text):
    """Der Satz hoert auf einem Artikel oder einem Tagesdatum auf, nicht auf dem Jahr."""
    roh = _gesprochen(text).rstrip()
    worte = _clip_re.findall(r"[A-Za-zÄÖÜäöüß0-9]+", roh)
    if not worte:
        return False
    letztes = worte[-1]
    if letztes.lower() in _HAENGER:
        return True
    return letztes.isdigit() and len(letztes) <= 2


def _brocken_kleben(paket):
    """'am 7.' und danach 'Oktober 1571.' werden wieder ein Satz."""
    if not isinstance(paket, dict):
        return paket
    szenen = [s for s in (paket.get("szenen") or []) if isinstance(s, dict)]
    if len(szenen) < 2:
        return paket
    neu = [dict(szenen[0])]
    geklebt = 0
    for s in szenen[1:]:
        if _datum_rest(s.get("text")) or _bricht_ab(neu[-1].get("text")):
            alt = neu[-1]
            alt["text"] = (str(alt.get("text") or "").rstrip() + " "
                           + str(s.get("text") or "").lstrip()).strip()
            geklebt += 1
            continue
        neu.append(dict(s))
    if geklebt:
        paket["szenen"] = neu
        print("[Text] %d abgerissene Szenen an den Satz davor geklebt" % geklebt)
    return paket


def _satz_kaputt(text):
    """True, wenn ein Satz auf einem Artikel endet oder eine Zahl ziffernweise steht."""
    roh = _clip_re.sub(r"\[[^\]]*\]", " ", text or "")
    roh = _clip_re.sub(r"\b[A-ZÄÖÜ][\wÄÖÜäöüß'’-]{0,24}\s*:", " ", roh)
    if _clip_re.search(
            r"\b(null|eins|zwei|drei|vier|fünf|funf|sechs|sieben|acht|neun)\s+"
            r"(null|eins|zwei|drei|vier|fünf|funf|sechs|sieben|acht|neun)\b",
            roh.lower()):
        return True
    for satz in _clip_re.split(r"(?<=[.!?])\s+", roh.strip()):
        worte = _clip_re.findall(r"[A-Za-zÄÖÜäöüß0-9]+", satz)
        if worte and worte[-1].lower() in _HAENGER:
            return True
    return False


def _sprechtext_heilen(kanal, paket):
    """Abgeschnittene Sätze werden zu Ende geschrieben. Fertige Sätze bleiben."""
    if not isinstance(paket, dict):
        return paket
    _brocken_kleben(paket)
    szenen = [s for s in (paket.get("szenen") or []) if isinstance(s, dict)]
    for s in szenen:
        alt = " ".join(str(s.get("text") or "").split())
        neu = _jahre_im_text(alt)
        if neu != alt:
            s["text"] = neu
            print("[Text] Jahreszahl ausgeschrieben")
    idx = [i for i, s in enumerate(szenen) if _satz_kaputt(s.get("text") or "")]
    if not idx:
        return paket
    bloecke = []
    for n, i in enumerate(idx, 1):
        s = szenen[i]
        bloecke.append("SZENE %d\nTEXT: %s\nBILD: %s" % (
            n, " ".join(str(s.get("text") or "").split()),
            " ".join(str(s.get("bild") or "").split())[:700]))
    auftrag = (
        "Diese Sprechtexte sind abgeschnitten oder eine Jahreszahl steht als einzelne Ziffern. "
        "Ergaenze nur das fehlende Satzende, anhand der Bildzeile. "
        "Streiche kein Wort. Schreibe keinen Satz um. Erfinde keine neue Handlung. "
        "Jahreszahlen als ein Wort: dreihundertzwoelf, nicht drei eins zwei. "
        "Der Name vor dem Doppelpunkt bleibt stehen.\n"
        "Antworte NUR mit JSON {\"texte\": [\"...\", ...]} mit genau %d Eintraegen, "
        "in derselben Reihenfolge.\n\n%s"
        % (len(idx), "\n\n".join(bloecke)))
    try:
        roh = _claude_anfrage(auftrag, max_tokens=2500, kanal=kanal)
    except Exception as e:
        print("[Text] Sprechtext nicht heilbar:", e)
        return paket
    m = _clip_re.search(r"\{.*\}", roh or "", _clip_re.S)
    texte = []
    if m:
        try:
            texte = json.loads(m.group(0)).get("texte") or []
        except Exception:
            texte = []
    if len(texte) != len(idx):
        print("[Text] Heilung unbrauchbar, Texte bleiben")
        return paket
    for n, i in enumerate(idx):
        neu = " ".join(str(texte[n] or "").split())
        alt = " ".join(str(szenen[i].get("text") or "").split())
        if len(neu.split()) * 2 < len(alt.split()):
            print("[Text] Szene %d wurde kuerzer, bleibt" % (i + 1))
            continue
        if _satz_kaputt(neu):
            print("[Text] Szene %d immer noch abgeschnitten, bleibt" % (i + 1))
            continue
        szenen[i]["text"] = neu
        print("[Text] Szene %d Sprechtext ergaenzt" % (i + 1))
    return paket


def _bild_angleichen(kanal, paket):
    """Sprechtext und Bildbeschreibung muessen dieselbe Handlung zeigen."""
    if not isinstance(paket, dict):
        return paket
    szenen = [s for s in (paket.get("szenen") or []) if isinstance(s, dict)]
    if not szenen:
        return paket
    bloecke = []
    for i, s in enumerate(szenen):
        bloecke.append(
            "SZENE %d\nSATZ: %s\nBILD: %s"
            % (i + 1,
               " ".join(str(s.get("text") or "").split()),
               " ".join(str(s.get("bild") or "").split())[:700]))
    auftrag = (
        "Satz und Bild sind dieselbe Handlung von Menschen.\n"
        "Der Satz erzaehlt, was die Leute tun. Das Bild zeigt diese Leute dabei, gross.\n"
        "Ist der Satz nur eine Bildunterschrift, ist er falsch und wird umgeschrieben. "
        "Falsch: 'Ein Loeffel liegt neben einem Loch.' 'Drei Koepfe liegen auf einem Tisch.' "
        "'Ein Schild liegt vor dem Eingang.'\n"
        "Richtig: 'Frank Morris schabt mit dem Loeffel das Loch in die Wand.' "
        "Das Bild zeigt Frank Morris, den Loeffel, das Loch, die Wand.\n"
        "Zwei Handlungen in einem Satz sind verboten. Die zweite wird die naechste Szene, "
        "hier wird sie gestrichen.\n"
        "Erfinde keine neue Geschichte und keine Vermutung. Normales Deutsch, ganze Woerter. "
        "Jeder Satz ist fertig und endet mit einem Punkt.\n"
        "Antworte NUR mit JSON {\"szenen\": [{\"text\": \"...\", \"bild\": \"...\"}]} "
        "mit genau %d Eintraegen, gleiche Reihenfolge.\n\n%s"
        % (len(szenen), "\n\n".join(bloecke)))
    try:
        roh = _claude_anfrage(auftrag, max_tokens=4000, kanal=kanal)
    except Exception as e:
        print("[Text] Bild und Satz nicht angeglichen:", e)
        return paket
    m = _clip_re.search(r"\{.*\}", roh or "", _clip_re.S)
    neu = []
    if m:
        try:
            neu = json.loads(m.group(0)).get("szenen") or []
        except Exception:
            neu = []
    if len(neu) != len(szenen):
        print("[Text] Angleich unbrauchbar, Szenen bleiben")
        return paket
    for i, s in enumerate(szenen):
        ein = neu[i] if isinstance(neu[i], dict) else {}
        t = " ".join(str(ein.get("text") or "").split())
        b = " ".join(str(ein.get("bild") or "").split())
        if not t or len(t.split()) < 4 or _satz_kaputt(t):
            print("[Text] Szene %d Satz nicht uebernommen" % (i + 1))
            continue
        s["text"] = t
        if b and len(b) > 40:
            s["bild"] = b
        print("[Text] Szene %d Bild an den Satz angeglichen" % (i + 1))
    _bilder_aus_saetzen(paket)
    return paket


def _bild_aus_satz(text):
    """Eine normale Bildzeile: genau der Satz, ohne Anweisung an die KI."""
    import re
    t = " ".join(str(text or "").split())
    t = re.sub(r"^[^:]{1,24}:\s+", "", t).strip()
    return t


def _ist_anleitung(paket):
    """Mehrere Szenen nur am Werkzeug, und kaum ein Konflikt: das ist keine Geschichte."""
    import re
    hand = re.compile(
        r"\b(schneid\w*|knet\w*|stopf\w*|bind\w*|lös\w*|loes\w*|bereit\w*|"
        r"misch\w*|form\w*|wickel\w*)\b", re.I)
    konflikt = re.compile(
        r"\b(will|wollte|hört|hoert|sing\w*|bitt\w*|droh\w*|lock\w*|"
        r"versprich\w*|wehr\w*|weig\w*|stirb\w*|stürz\w*|stuerz\w*|"
        r"siegt|verliert|schrei\w*|ruft|fällt|faellt)\b", re.I)
    texte = [s.get("text") or "" for s in (paket or {}).get("szenen") or []
             if isinstance(s, dict)]
    texte = [t for t in texte if t.strip()]
    if len(texte) < 4:
        return False
    return (sum(1 for t in texte if hand.search(t)) >= max(3, len(texte) // 2)
            and sum(1 for t in texte if konflikt.search(t)) < 2)


def _nur_rede(paket):
    """Zwei Szenen, in denen nur jemand warnt oder erzaehlt, sind keine Geschichte."""
    import re
    rede = re.compile(
        r"\b(warnt|erzählt|erzaehlt|erklärt|erklaert|berichtet|spricht|"
        r"sagte|sagt|meldete|meldet|bemerkte|bemerkt|rief|ruft)\b", re.I)
    tut = re.compile(
        r"\b(schlag|läuf|laeuf|fäll|faell|ruder|zieh|werf|bind|stopf|sing|"
        r"stemm|tauch|schneid|pack|greif|reit|spring|stürz|stuerz|"
        r"kämpf|kaempf|drück|drueck|hält|haelt|steck|schieb|knot|spann|"
        r"knet|tritt|stößt|stoesst|hebt|wirft)\w*", re.I)
    texte = [s.get("text") or "" for s in (paket or {}).get("szenen") or []
             if isinstance(s, dict)]
    texte = [t for t in texte if t.strip()]
    if len(texte) < 3:
        return False
    schlecht = sum(1 for t in texte if rede.search(t) and not tut.search(t))
    return schlecht >= 2


def _bilder_aus_saetzen(paket):
    if not isinstance(paket, dict):
        return paket
    for s in paket.get("szenen") or []:
        if not isinstance(s, dict):
            continue
        b = " ".join(str(s.get("bild") or "").split())
        try:
            import geschichte
            rein = geschichte._bild_nur_kamera(b)
            if rein and rein != b:
                s["bild"] = rein
                b = rein
                print("[Text] Anweisung aus dem Bild gestrichen")
        except Exception:
            pass
        duenn = len(b) < 80
        if (not b or duenn or "nichts davor" in b or "Personen aus diesem Satz" in b
                or "eine Augenblick" in b or "dieser eine Augenblick" in b):
            # Nur der Notnagel. Eine richtige Beschreibung bleibt stehen.
            if not b or "nichts davor" in b or "Personen aus diesem Satz" in b:
                s["bild"] = _bild_aus_satz(s.get("text"))
    return paket


def _zu_viele_bildunterschriften(paket):
    """Mehr als die Haelfte sagt nur, dass ein Gegenstand irgendwo liegt."""
    import re
    liegt = re.compile(r"\b(liegt|liegen|hängt|haengt)\b", re.I)
    tut = re.compile(
        r"\b(schab|gräb|graeb|grub|kletter|steig|bau|kriech|paddel|zieh|"
        r"bind|höhl|hoehl|schneid|nimmt|nehm|hält|haelt|drück|drueck|"
        r"stemm|öffn|oeffn|werf|schwimm|renn|kniet|arbeit|steck|schieb|"
        r"heb|form|kleb|wickel|knot)\w*", re.I)
    texte = [s.get("text") or "" for s in (paket or {}).get("szenen") or []
             if isinstance(s, dict)]
    texte = [t for t in texte if t.strip()]
    if len(texte) < 3:
        return False
    schlecht = sum(1 for t in texte if liegt.search(t) and not tut.search(t))
    return schlecht >= max(3, len(texte) // 2)


_GRUSEL_STOP = set("""
ich und der die das ein eine in im am auf mit von zu den dem des nicht sich aus ist war wurde
sie er es man nur dann aber wie nach vor mein meine mir mich dass wenn weil noch schon wieder
dort hier zum zur bis oder auch hat hatte seine seiner ihren einer einem eines dieser dieses
diese beim vom fuer durch ohne ueber unter zwischen alle alles keine kein keinen keiner nacht
abend morgen zimmer haende eigenen eigene meinen meiner nichts etwas immer draussen erste ersten
sein seine seinen seinem wird worden kann konnte muss musste soll sollte sehr ganz ganz
""".split())
_GRUSEL_TAT = __import__("re").compile(
    r"(nagel|oeffn|öffn|schloss|schlie|riss|warf|lief|fiel|schnitt|dreh|fand|klingel|"
    r"nahm|liess|ließ|brach|zog|hielt|trat|schlug|drueck|drück|steck|fehl|ging|rief|"
    r"schrieb|loesch|lösch|brann|kipp|sprang|kroch|schob|wickel|band|kratz|klopf|"
    r"verlor|vergass|vergaß|hob|griff|loest|löst|fuhr|schwamm|klemm|sass|saß|deckte|"
    r"stiess|stieß|rollte|malte|haemmer|hämmer|schraub)")
_GRUSEL_STIMMUNG = __import__("re").compile(
    r"(fluester|flüster|lockte|lockt|furcht|geruch|unsichtbar|draeng|dräng|versprach|"
    r"schien|starrt|lehnte|wehte|klang|naeher|näher)")


def _grusel_langweilig(paket):
    """True, wenn die Szenen nur Stimmung sind oder immer dasselbe Ding zeigen."""
    texte = []
    for s in (paket or {}).get("szenen") or []:
        t = s.get("text") if isinstance(s, dict) else s
        t = " ".join(str(t or "").split()).lower()
        if t and t != "###":
            texte.append(t)
    if len(texte) < 4:
        return False
    taten = sum(1 for t in texte if _GRUSEL_TAT.search(t))
    if taten * 2 < len(texte):
        return True
    letzter = texte[-1]
    if _GRUSEL_STIMMUNG.search(letzter) and not _GRUSEL_TAT.search(letzter):
        return True
    zaehler = {}
    for t in texte:
        gesehen = set()
        for w in t.replace(",", " ").replace(".", " ").split():
            w = w.strip(".,;:!?\"'«»“”()[]")
            if len(w) < 5 or w in _GRUSEL_STOP:
                continue
            gesehen.add(w)
        for w in gesehen:
            zaehler[w] = zaehler.get(w, 0) + 1
    if zaehler and max(zaehler.values()) * 2 > len(texte):
        return True
    return False


def erzeuge_paket(kanal, eigenes_thema=None):
    try:
        k = dict(kanal or {})
        gesamt, szenen, je, sek, worte = _plan_laenge(k)
        avatar = _hat_avatar(k)
        k["szenen_soll"] = szenen
        k["bilder_pro_minute"] = (szenen + 0.49) / max(0.01, gesamt / 60.0)
        fuellen = (
            "Der Satz fuellt die Szene. Nicht auf 15 Sekunden auffuellen "
            "und nicht kuerzer schreiben, sonst steht der Avatar stumm, "
            "und die leere Zeit ist trotzdem bezahlt. "
            if avatar else
            "Genau ein Satz, etwa %.0f Sekunden. "
            "Der Satz ist ein Stueck der Geschichte, nicht eine Pose. "
            "Nicht auf 10 oder 15 Sekunden auffuellen. "
            % je)
        k["prompt"] = (k.get("prompt") or "") + (
            "\n\nLAENGE, DIE GILT:\n"
            "Die gesprochene Geschichte ist ungefaehr %.0f Sekunden. Nicht kuerzer. "
            "Der Abspann haengt danach dran und zaehlt nicht zu diesen Sekunden. "
            "Genau %d Szenen, nicht eine mehr und nicht eine weniger. "
            "Alle Szenen zusammen hoechstens %d Woerter. "
            "Jede Szene etwa %.0f Sekunden, nie laenger als %d. "
            "%s"
            "Jeder Satz ist fertig und endet mit einem Punkt. "
            "Hoere nie mitten im Satz auf, auch nicht um die Wortzahl zu treffen. "
            "Lieber einen ganzen Satz weniger als 'vor der.' oder 'weil die.'. "
            "Jahreszahlen als ein Wort: fuenfzehnhunderteinundsiebzig, nicht 1571 "
            "und nicht drei eins zwei. Daten ebenso: siebten Oktober.\n"
            "TON: Erzaehl das Ereignis. Der Anfang, was dann passiert, wie es ausgeht. "
            "So, wie man es jemandem erzaehlt. Nicht die Arbeitsschritte an einem Gegenstand. "
            "Eine Vorbereitung hoechstens eine Szene. "
            "Weit hoechstens einmal. Kein stehender Mann, der zeigt. "
            "Das Jahr nur einmal, als Wort. Nicht als eigene Szene. "
            "Keine Floskel: Schicksal, fuer immer, unangefochten. Nichts erfinden. "
            "Kennt die Quelle das Aussehen einer Gestalt nicht, erfinde kein Kleid und keinen Ort dafuer. "
            "Zeig die Person, die der Satz nennt, bei genau diesem Verb. "
            "Der letzte Satz ist die sichtbare Folge, keine Lehre und kein 'er gewinnt Wissen'. "
            "Der Satz sagt, was sich aendert. Nicht, wie jemand aussieht, und nicht aus welchem Holz ein Werkzeug ist. "
            "Aussehen und Material nur ins Bild. "
            "Dieselbe Vorbereitung nicht in mehrere Szenen zerlegen. Drei Handgriffe an demselben Ding sind eine Szene. "
            "Zwei Szenen hintereinander nicht dieselbe Einstellung und nicht derselbe Mann in derselben Pose. "
            "Personen, Schauplatz, Gebaeude, Fahrzeuge und Gegenstaende nur so, wie die Suche sie fuer dieses Jahr belegt. "
            "Dramatisch ist diese Handlung, nah und konkret, nicht eine Floskel und nicht Blut. "
            "Ist es eine Sage oder ein Gott, sagt der erste Satz, dass es die Ueberlieferung ist.\n"
            "Keine Frau und kein Mann in der Ecke, keine Steinplatte. "
            "Dieselbe Person nur einmal im Bild.\n"
            "BILD: 400 bis 700 Zeichen, nur was die Kamera in dieser Sekunde sieht. "
            "Kein Satz ueber die Quelle, kein 'genau der Moment', kein 'historisch belegt', "
            "kein 'ohne spaetere Erfindung'. "
            "Das Bild ist dieser Moment, nicht der naechste und nicht der vorige. "
            "Ein Zitat ist keine eigene Szene. Es gehoert zu der Handlung, bei der es gesagt wird. "
            "Erfinde keinen Ort, keine Landschaft und keinen Gegenstand. Nur, was die Suche fuer diesen Moment hergibt. "
            "Der letzte Satz zeigt das Ergebnis, das man sieht. "
            "Stopft er etwas in ein Ohr, sieht man das Ohr. Nicht das Kneten vorher. "
            "Gibt er das Signal, geht die Flagge hoch, nicht Maenner an Tauen. "
            "Ertrinkt er, ist er im Wasser. Stirbt er, stuerzt er, er liegt nicht als Leiche. "
            "Kein abgetrennter Kopf, auch nicht im Text. Kein Blut als Motiv. "
            "Nichts ins Bild, was der Satz nicht sagt. "
            "Kein Fernrohr, keine Kanone mit Raedern, keine spaetere Flagge, "
            "wenn du das nicht sicher weisst. Kein Avatar im Standbild.\n"
            % (gesamt, szenen, worte, je, sek, fuellen))
        print("[Text] %d Szenen, zusammen %.0f Sekunden, etwa %d Woerter"
              % (szenen, gesamt, worte))
        paket = _clip10(_t7_erzeuge_alt(k, eigenes_thema), max(12, int(je * _p37_wps(k))))
        ist = _paket_worte(paket)
        if (isinstance(paket, dict) and paket.get("szenen")
                and (len(paket["szenen"]) != szenen or ist > int(worte * 1.15))):
            print("[Text] %d Szenen, %d Woerter, erlaubt %d Szenen und %d Woerter. Nochmal."
                  % (len(paket["szenen"]), ist, szenen, worte))
            k["prompt"] += (
                "\n\nVORIGER VERSUCH WAR ZU LANG: %d Szenen und %d Woerter. "
                "Diesmal genau %d Szenen. Streiche ganze Saetze, bis zusammen "
                "hoechstens %d Woerter bleiben. Schneide nie mitten im Satz ab.\n"
                % (len(paket["szenen"]), ist, szenen, worte))
            paket = _clip10(_t7_erzeuge_alt(k, eigenes_thema), max(12, int(je * _p37_wps(k))))
            ist = _paket_worte(paket)
        if isinstance(paket, dict) and paket.get("szenen") and ist < int(worte * 0.85):
            print("[Text] %d Woerter, fuer %.0f Sekunden brauchen es %d. Nochmal."
                  % (ist, gesamt, worte))
            k["prompt"] += (
                "\n\nVORIGER VERSUCH WAR ZU KURZ: %d Woerter. "
                "Die Geschichte muss ungefaehr %d Woerter haben, sonst ist das Video "
                "kuerzer als eingestellt. Ergaenze fehlende Schritte des Ereignisses. "
                "Schneide nichts ab. Der Abspann zaehlt nicht mit.\n"
                % (ist, worte))
            paket = _clip10(_t7_erzeuge_alt(k, eigenes_thema), max(12, int(je * _p37_wps(k) * 1.1)))
        if _zu_viele_bildunterschriften(paket):
            print("[Text] Szenen sind nur Posen, nochmal als Geschichte")
            k["prompt"] += (
                "\n\nVORIGER VERSUCH BESCHREIBT NUR POSEN. "
                "Jede Geschichte gleich: erst der Start, dann der Ablauf in der "
                "Reihenfolge, zuletzt das Ziel. Ein Punkt. Keine Frage.\n")
            paket = _clip10(_t7_erzeuge_alt(k, eigenes_thema), max(12, int(je * _p37_wps(k))))
        if _nur_rede(paket):
            print("[Text] Szenen sind nur Reden, nochmal als Handlung")
            k["prompt"] += (
                "\n\nVORIGER VERSUCH IST NUR REDE. "
                "Keine Szene, in der jemand nur warnt, erzaehlt, erklaert oder berichtet. "
                "Jede Szene ist eine Handlung, die man sieht. "
                "Das Bild zeigt genau dieses Verb, nicht den Schritt davor. "
                "Im Bild kein Satz ueber die Quelle und nichts darueber, was historisch belegt ist. "
                "Kennt die Quelle das Aussehen nicht, erfinde es nicht. "
                "Der letzte Satz ist die sichtbare Folge, keine Lehre.\n")
            paket = _clip10(_t7_erzeuge_alt(k, eigenes_thema), max(12, int(je * _p37_wps(k))))
        if _ist_anleitung(paket):
            print("[Text] Das ist eine Anleitung, nochmal als Geschichte")
            k["prompt"] += (
                "\n\nVORIGER VERSUCH IST EINE ANLEITUNG. "
                "VORIGER VERSUCH ERZAEHLT DIE ARBEITSSCHRITTE. "
                "Erzaehl das Ereignis: der Anfang, was dann passiert, wie es ausgeht. "
                "Die Vorbereitung ist eine Szene, nicht die halbe Geschichte.\n")
            paket = _clip10(_t7_erzeuge_alt(k, eigenes_thema), max(12, int(je * _p37_wps(k))))
        if k.get("frei_erfunden") and _grusel_langweilig(paket):
            print("[Text] Geschichte ist nur Stimmung, nochmal mit einem Preis")
            k["prompt"] += (
                "\n\nVORIGER VERSUCH IST LANGWEILIG. Das gilt fuer jede Geschichte, nicht nur fuer diese. "
                "Nicht noch einmal dieselbe Nacht und dasselbe Loch. "
                "Der erste Satz zeigt, was falsch ist. "
                "Die Person tut eine Sache. Danach ein anderer Ort oder ein anderer Gegenstand. "
                "Der letzte Satz ist der Preis, und man sieht ihn. "
                "Kein Satz, in dem nur gefluestert, gestarrt, gerochen oder gelockt wird.\n")
            paket = _clip10(_t7_erzeuge_alt(k, eigenes_thema), max(12, int(je * _p37_wps(k))))
        return _bilder_aus_saetzen(_sprechtext_heilen(
            k, _eine_stimme(k, _auf_soll(paket, szenen, max(12, int(je * _p37_wps(k)))))))
    except Exception as e:
        print("[Text] Szenenlaenge nicht anpassbar:", e)
        try:
            _sek, worte, _grok = _clip_deckel(kanal)
        except Exception:
            worte = 35
        return _bilder_aus_saetzen(_sprechtext_heilen(
            kanal, _eine_stimme(kanal, _clip10(_t7_erzeuge_alt(kanal, eigenes_thema), worte))))


_lage_prompt_alt = lade_prompt


def _lage_satz(kanal):
    """Standbild ist nur das Ereignis. Die Figur wird nicht reingemalt."""
    return (
        "BILD, DAS GILT: Male keine Frau und keinen Mann in eine Ecke. "
        "Keine Steinplatte, kein Podest, kein Fels. "
        "Die Einstellung steht am Anfang der Bildbeschreibung: Weit, Person oder Nah. "
        "Weit heisst, die Sache selbst fuellt das Bild und ist erkennbar. "
        "Person heisst, der genannte Name ist gross genug, mitten in der Sache, bei der Handlung, kein Portraet. "
        "Nah heisst, man sieht die Handlung, nicht noch einmal die ganze Uebersicht. "
        "Beschreibe Handlung, Gegenstand, Sache und Leute detailgetreu: wer was womit tut, "
        "Material und Form des Gegenstands, das Merkmal an dem man die Sache erkennt, "
        "Kleidung der Zeit und der Seite. Keine moderne Uniform, keine Flagge aus einer spaeteren Zeit. "
        "Ein Detail, das du nicht sicher weisst, laesst du weg. "
        "Das Bild zeigt genau das Verb des Satzes. Signal heisst die Flagge geht hoch. "
        "Ertrinken heisst, er ist im Wasser und geht unter. "
        "Sterben heisst, er stuerzt. Kein Blut als Motiv, kein abgetrennter Kopf, "
        "keine Leiche als das Bild, auch nicht im gesprochenen Text. "
        "Zwei Szenen hintereinander nie dieselbe Einstellung. "
        "Dieselbe Person nur einmal. Keine Grossaufnahme, die nur ein Gesicht zeigt. "
        "Ignoriere jede aeltere Anweisung, die jede Szene weit zeigt oder unten links eine Person verlangt."
    )


def lade_prompt(kanal):
    text = _lage_prompt_alt(kanal)
    extra = _lage_satz(kanal)
    if extra and extra not in (text or ""):
        return (text or "").rstrip() + "\n\n" + extra
    return text

