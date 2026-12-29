"""Startet einen Lauf fuer einen beliebigen Kanal: python3 lauf.py <key> [thema]"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config, einstellungen, erstelle_video


def kanal_paket(key):
    basis = getattr(config, "KANAL_A", None) if key == "a" else getattr(config, "KANAL_B", None)
    if not isinstance(basis, dict):
        basis = getattr(config, "KANAL_B", None) or getattr(config, "KANAL_A", None) or {}
    kd = dict(basis)
    kd.update(einstellungen.laden().get(key) or {})
    kd["id"] = key
    kd.setdefault("name", key)
    kd.setdefault("emoji", "\U0001F3AC")
    return kd


if __name__ == "__main__":
    args = sys.argv[1:]
    k = args[0] if args else "b"
    thema = None
    sprache = None
    i = 1
    while i < len(args):
        if args[i] == "--sprache" and i + 1 < len(args):
            sprache = args[i + 1]
            i += 2
        elif args[i] == "--thema" and i + 1 < len(args):
            thema = args[i + 1]
            i += 2
        else:
            if thema is None:
                thema = args[i]
            i += 1
    kd = kanal_paket(k)
    if sprache:
        kd["_nur_sprache"] = sprache.strip()
    erstelle_video.erstelle(kd, thema)
