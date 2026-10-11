# -*- coding: utf-8 -*-
"""
Petite couche de compatibilite xlwings -> openpyxl.

Elle couvre les usages reels du projet:
- ouvrir un classeur;
- acceder a une feuille par nom;
- ecrire une valeur, une liste ou un DataFrame depuis une cellule;
- supprimer une ligne via feuille.range("9:9").api.Delete(...);
- sauvegarder le classeur.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import load_workbook
from openpyxl.utils.cell import column_index_from_string, coordinate_from_string
from openpyxl.cell.cell import MergedCell


class DeleteShiftDirection:
    xlShiftUp = "xlShiftUp"


class OpenPyXLBook:
    def __init__(self, path: str):
        self.path = str(path)
        self.workbook = load_workbook(self.path)
        self.sheets = SheetCollection(self)

    def save(self, path: str | None = None):
        self.workbook.save(path or self.path)

    def close(self):
        self.workbook.close()


class SheetCollection:
    def __init__(self, book: OpenPyXLBook):
        self.book = book

    def __getitem__(self, name: str):
        workbook = self.book.workbook
        if name not in workbook.sheetnames:
            # Comme Excel/xlwings, on ignore la casse du nom de feuille ("classement" -> "Classement").
            for sheetname in workbook.sheetnames:
                if sheetname.lower() == name.lower():
                    name = sheetname
                    break
        return OpenPyXLSheet(workbook[name])


class OpenPyXLSheet:
    def __init__(self, worksheet):
        self.worksheet = worksheet

    def range(self, address: str):
        return OpenPyXLRange(self.worksheet, address)


class OpenPyXLRange:
    def __init__(self, worksheet, address: str):
        self.worksheet = worksheet
        self.address = address
        self.api = RangeApi(self)

    def options(self, **kwargs):
        return self

    @property
    def value(self):
        raise NotImplementedError("La lecture de range().value n'est pas utilisee par ce projet.")

    @value.setter
    def value(self, data):
        write_value(self.worksheet, self.address, data)


class RangeApi:
    def __init__(self, range_obj: OpenPyXLRange):
        self.range_obj = range_obj

    def Delete(self, shift=None):
        address = self.range_obj.address
        if ":" in address and all(part.isdigit() for part in address.split(":")):
            start, end = [int(part) for part in address.split(":")]
            self.range_obj.worksheet.delete_rows(start, end - start + 1)
            return
        raise NotImplementedError(f"Suppression non supportee pour la plage {address}")


def writable_cell(worksheet, row: int, column: int):
    cell = worksheet.cell(row=row, column=column)
    if not isinstance(cell, MergedCell):
        return cell

    for merged_range in worksheet.merged_cells.ranges:
        if cell.coordinate in merged_range:
            return worksheet.cell(row=merged_range.min_row, column=merged_range.min_col)

    return cell


def set_cell_value(worksheet, row: int, column: int, value: Any):
    writable_cell(worksheet, row, column).value = value


def write_value(worksheet, start_cell: str, data: Any):
    col_letters, row = coordinate_from_string(start_cell)
    start_col = column_index_from_string(col_letters)

    # Comme xlwings avec options(index=False), un DataFrame ou une Series est
    # ecrit avec son en-tete sur la premiere ligne. Le moteur de production en
    # depend : il supprime ensuite cette ligne ou l'aligne sur l'en-tete du modele.
    if isinstance(data, pd.DataFrame):
        for col_offset, name in enumerate(data.columns):
            set_cell_value(worksheet, row, start_col + col_offset, name)
        for row_offset, values in enumerate(data.itertuples(index=False, name=None), start=1):
            for col_offset, value in enumerate(values):
                set_cell_value(worksheet, row + row_offset, start_col + col_offset, value)
        return

    if isinstance(data, pd.Series):
        data = [data.name] + data.tolist()

    if isinstance(data, list):
        if not data:
            return
        if all(not isinstance(item, (list, tuple)) for item in data):
            for row_offset, value in enumerate(data):
                set_cell_value(worksheet, row + row_offset, start_col, value)
            return
        for row_offset, values in enumerate(data):
            for col_offset, value in enumerate(values):
                set_cell_value(worksheet, row + row_offset, start_col + col_offset, value)
        return

    set_cell_value(worksheet, row, start_col, data)


def ouvrir_fichier_excel(chemin_fichier_excel: str):
    return OpenPyXLBook(chemin_fichier_excel)


def save_fichier(fichier: OpenPyXLBook, chemin_fichier: str):
    fichier.save(chemin_fichier)


def insert_in_excel(fichier: OpenPyXLBook, data, nom_feuille: str, start_row: int, start_col: str = "A"):
    feuille = fichier.sheets[nom_feuille]
    feuille.range(start_col + f"{start_row}").options(index=False).value = data
