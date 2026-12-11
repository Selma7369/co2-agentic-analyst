"""Télécharge le jeu OWID CO2 dans data/. À lancer une seule fois : python data/download.py"""
import os
import requests

URL = "https://raw.githubusercontent.com/owid/co2-data/master/owid-co2-data.csv"
DEST = os.path.join(os.path.dirname(__file__), "owid-co2-data.csv")

r = requests.get(URL, timeout=60)
r.raise_for_status()
with open(DEST, "wb") as f:
    f.write(r.content)
print(f"Téléchargé : {DEST} ({len(r.content) / 1e6:.1f} Mo)")