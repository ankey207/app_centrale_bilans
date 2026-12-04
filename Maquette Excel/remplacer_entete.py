#!/usr/bin/env python3
"""
Remplace le texte de l'en-tête de page (impression) de chaque feuille d'un
classeur Excel (.xlsx) par un nouveau titre, sans rien modifier d'autre.

- Seul le contenu des balises <oddHeader>, <evenHeader> et <firstHeader>
  de chaque feuille est modifié.
- Les codes de mise en forme de l'en-tête (position &C, police, taille...)
  sont conservés ; seul le texte est remplacé.
- Toutes les autres parties du fichier (données, formules, styles, pieds de
  page, mise en page...) sont recopiées octet pour octet.

Utilisation :
    python3 remplacer_entete.py entree.xlsx sortie.xlsx
    python3 remplacer_entete.py entree.xlsx sortie.xlsx --titre "CENTRALE DE BILANS 2024"

Aucune bibliothèque externe n'est nécessaire (Python 3 standard).
"""

import argparse
import re
import sys
import zipfile
from xml.sax.saxutils import escape

TITRE_PAR_DEFAUT = "CENTRALE DE BILANS 2024"

# Chemins des feuilles de calcul à l'intérieur du fichier .xlsx
RE_FEUILLE = re.compile(r"^xl/worksheets/sheet\d+\.xml$")

# Balises d'en-tête non vides : <oddHeader>...</oddHeader>, etc.
RE_ENTETE = re.compile(
    rb"<(oddHeader|evenHeader|firstHeader)>(.*?)</\1>", re.DOTALL
)

# Codes de mise en forme Excel en début d'en-tête (forme échappée XML) :
#   &L &C &R            -> position (gauche / centre / droite)
#   &"Police,Style"     -> police
#   &52                 -> taille
#   &B &I &U &E &S ...  -> gras, italique, souligné, etc.
#   &KRRGGBB            -> couleur
RE_CODES = re.compile(
    rb'^((?:&amp;(?:[LCR]|&quot;[^&]*?&quot;|"[^"]*"|\d+|K[0-9A-Fa-f]{6}|[BIUESXYO]))*)'
)


def remplacer_texte_entete(contenu: bytes, titre_xml: bytes) -> bytes:
    """Garde les codes de mise en forme de tête, remplace le texte."""
    m = RE_CODES.match(contenu)
    prefixe = m.group(1) if m else b""
    reste = contenu[len(prefixe):]
    # Conserve l'espace éventuel entre le code de taille et le texte
    espace = b" " if reste.startswith(b" ") else b""
    return prefixe + espace + titre_xml


def traiter_feuille(xml: bytes, titre_xml: bytes):
    nb = 0

    def remplace(m):
        nonlocal nb
        balise, contenu = m.group(1), m.group(2)
        if not contenu.strip():
            return m.group(0)
        nb += 1
        nouveau = remplacer_texte_entete(contenu, titre_xml)
        return b"<" + balise + b">" + nouveau + b"</" + balise + b">"

    return RE_ENTETE.sub(remplace, xml), nb


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("entree", help="fichier .xlsx d'origine")
    p.add_argument("sortie", help="fichier .xlsx à créer")
    p.add_argument("--titre", default=TITRE_PAR_DEFAUT,
                   help=f'nouveau texte d\'en-tête (défaut : "{TITRE_PAR_DEFAUT}")')
    args = p.parse_args()

    if args.entree == args.sortie:
        sys.exit("Erreur : le fichier de sortie doit être différent du fichier d'entrée.")

    # Dans un en-tête Excel, "&" introduit un code : on le double s'il est dans le titre
    titre = args.titre.replace("&", "&&")
    titre_xml = escape(titre, {'"': "&quot;"}).encode("utf-8")

    feuilles_modifiees = 0
    entetes_modifies = 0

    with zipfile.ZipFile(args.entree, "r") as zin, \
         zipfile.ZipFile(args.sortie, "w") as zout:
        for info in zin.infolist():
            donnees = zin.read(info.filename)
            if RE_FEUILLE.match(info.filename):
                donnees, nb = traiter_feuille(donnees, titre_xml)
                if nb:
                    feuilles_modifiees += 1
                    entetes_modifies += nb
            # Même nom, même date, même compression que l'original
            zout.writestr(info, donnees, compress_type=info.compress_type)

    print(f"{feuilles_modifiees} feuille(s) modifiée(s), "
          f"{entetes_modifies} en-tête(s) remplacé(s) par « {args.titre} ».")
    print(f"Fichier créé : {args.sortie}")


if __name__ == "__main__":
    main()
