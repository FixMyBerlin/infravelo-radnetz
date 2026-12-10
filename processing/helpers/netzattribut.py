"""
Netzattribute: Attribute einer Netzkante, die aus dem Zielnetz (REN+ bzw. RVN) kommen und je Kante unverändert
bis in Datensatz B und C durchgereicht werden (Leistungsbeschreibung: Radverkehrsnetz, Routen Fernradweg,
Hauptverkehrsstraße; dazu die Herkunft der Kante, kante_quelle, und die Änderung der Kante mit dem Netzstand,
netz_aenderung).

Für alle gilt derselbe Weg, deshalb gibt es ihn nur einmal:
- scripts/prepare_ren_netz.py (REN+): übernimmt die Werte direkt aus dem Zielnetz und füllt leere mit fuelle_leer
  (kante_quelle leitet es aus der Netzspalte quelle ab, netz_aenderung aus netzstaende/kanten.csv)
- Rust-Matching (map-matching/src/network/mod.rs NETZATTRIBUTE): je Teilsegment in Datensatz B
- start_aggregation.py (aggregate_netzattribute): Wert mit dem größten Längenanteil und <attr>_anteile in C
  (ohne <attr>_anteile bei anteile=False)
- Prüfung beim GeoJSON-Export und in der Validierung (B-/C-<ATTRIBUT>)

Die Werte definiert je Attribut ein eigenes Modul (helpers/radverkehrsnetz.py, helpers/routen_fernradweg.py,
helpers/hauptverkehrsstrasse.py, helpers/kante_quelle.py, helpers/netz_aenderung.py); alle() listet sie. Ein neues Netzattribut braucht ein
solches Modul, einen Eintrag in alle(), einen in NETZATTRIBUTE in map-matching/src/network/mod.rs und die Spalte in
graph-interface/sql/01_reference.sql (Matching über Postgres).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Netzattribut:
    # Spaltenname in Netz, B und C
    name: str
    # Alle gültigen Werte
    werte: tuple
    # Wert für ein Zielnetz ohne die Spalte (RVN 2025); None: das Attribut bleibt dort leer und wird nicht geprüft
    ohne_spalte: str = None
    # Wert für leere Felder eines Zielnetzes mit der Spalte (z. B. „Kein Radfernweg vorhanden“); None: leer bleibt
    # leer und ist ungültig. Gesetzt beim Übernehmen aus dem Zielnetz (fuelle_leer), das Netz selbst bleibt leer.
    leer_wert: str = None
    # Trennzeichen, wenn eine Kante mehrere Werte tragen kann (z. B. „Berlin-Dresden; Spreeradweg“); jeder Teil
    # muss ein gültiger Wert sein
    trennzeichen: str = None
    # C bekommt <attr>_anteile (Längenanteile je Wert); False bei Attributen, die je element_nr nur einen Wert haben
    anteile: bool = True

    def ungueltig(self, series):
        """Maske der Werte, die leer sind oder (bei Mehrfachwerten ein Teil) keiner der gültigen Werte."""
        if self.trennzeichen is None:
            return ~series.isin(self.werte)
        werte = set(self.werte)
        return series.apply(lambda v: not isinstance(v, str) or not v
                            or any(teil not in werte for teil in v.split(self.trennzeichen)))

    def fuelle_leer(self, series):
        """Leere Werte (None, NaN, "") durch leer_wert ersetzen; ohne leer_wert unverändert."""
        if self.leer_wert is None:
            return series
        return series.where(series.notna() & (series != ""), self.leer_wert)

    def pruefe(self, gdf, name):
        """Bricht ab, wenn die Spalte fehlt oder ein Wert leer bzw. ungültig ist."""
        if self.name not in gdf.columns:
            raise ValueError(f"{name}: Spalte {self.name} fehlt")
        bad = self.ungueltig(gdf[self.name])
        if bad.any():
            beispiele = sorted(set(gdf.loc[bad, self.name].map(str)))[:5]
            raise ValueError(f"{name}: {bad.sum()} Zeilen mit leerem oder ungültigem {self.name}, z. B. {beispiele}")


def alle():
    """Alle Netzattribute in der Reihenfolge der Leistungsbeschreibung (Import hier, die Module importieren
    Netzattribut aus diesem Modul)."""
    from helpers import hauptverkehrsstrasse, kante_quelle, netz_aenderung, radverkehrsnetz, routen_fernradweg
    return (radverkehrsnetz.NETZATTRIBUT, routen_fernradweg.NETZATTRIBUT, hauptverkehrsstrasse.NETZATTRIBUT,
            kante_quelle.NETZATTRIBUT, netz_aenderung.NETZATTRIBUT)


def namen():
    """Spaltennamen aller Netzattribute."""
    return [a.name for a in alle()]


def spalten_c(suffix):
    """Spalten der Netzattribute in C, in der Reihenfolge von alle(): je Attribut der Wert, dahinter <attr><suffix>
    (die Längenanteile), wenn das Attribut anteile hat."""
    return [c for a in alle() for c in ((a.name, a.name + suffix) if a.anteile else (a.name,))]
