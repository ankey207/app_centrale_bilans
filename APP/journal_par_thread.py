# -*- coding: utf-8 -*-
"""
Capture des sorties console (print) par thread.

sys.stdout et sys.stderr sont communs a tout le processus Streamlit. Les
rediriger avec contextlib.redirect_stdout depuis le thread d'une production
capte aussi les messages des productions lancees en meme temps par d'autres
utilisateurs, et les restaurations croisees peuvent laisser sys.stdout
detourne apres la fin des productions.

On remplace donc une seule fois sys.stdout et sys.stderr par un aiguilleur :
chaque ecriture part vers le journal declare par le thread courant, ou vers
le flux d'origine si ce thread n'en a pas declare.
"""

from __future__ import annotations

import sys
import threading
from contextlib import contextmanager


class _FluxParThread:
    def __init__(self, flux_d_origine):
        self.flux_d_origine = flux_d_origine
        self._local = threading.local()

    def _cible(self):
        return getattr(self._local, "cible", None) or self.flux_d_origine

    def write(self, text):
        cible = self._cible()
        if cible is None:
            return len(text)
        return cible.write(text)

    def flush(self):
        cible = self._cible()
        if cible is not None and hasattr(cible, "flush"):
            cible.flush()

    def __getattr__(self, name):
        # encoding, isatty, fileno... : ceux du flux d'origine.
        return getattr(self.flux_d_origine, name)


def _installer_aiguilleurs():
    if not isinstance(sys.stdout, _FluxParThread):
        sys.stdout = _FluxParThread(sys.stdout)
    if not isinstance(sys.stderr, _FluxParThread):
        sys.stderr = _FluxParThread(sys.stderr)


@contextmanager
def capturer_sorties(journal):
    """Envoie les print (stdout et stderr) du seul thread courant vers journal."""
    _installer_aiguilleurs()
    flux = (sys.stdout, sys.stderr)
    precedents = [getattr(f._local, "cible", None) for f in flux]
    for f in flux:
        f._local.cible = journal
    try:
        yield journal
    finally:
        for f, precedent in zip(flux, precedents):
            f._local.cible = precedent
