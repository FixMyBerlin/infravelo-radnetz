"""
Netzattribute: Attribute einer Netzkante, die aus dem Zielnetz (REN+ bzw. RVN) kommen und je Kante unverändert
bis in Datensatz B und C durchgereicht werden (Leistungsbeschreibung: Radverkehrsnetz, Hauptverkehrsstraße).

Für alle gilt derselbe Weg, deshalb gibt es ihn nur einmal:
- scripts/enrich_rvn_with_detailnetz.py: vom Zielnetz auf die Detailnetz-Kanten (vom Netzstück der element_nr,
  sonst vom Netzstück mit der größten Überdeckung)
- Rust-Matching (map-matching/src/network/mod.rs NETZATTRIBUTE): je Teilsegment in Datensatz B
- start_aggregation.py (aggregate_netzattribute): Wert mit dem größten Längenanteil und <attr>_anteile in C
- Prüfung beim GeoJSON-Export und in der Validierung (B-/C-<ATTRIBUT>)

Die Werte definiert je Attribut ein eigenes Modul (helpers/radverkehrsnetz.py, helpers/hauptverkehrsstrasse.py);
alle() listet sie. Ein neues Netzattribut braucht ein solches Modul, einen Eintrag in alle() und einen in
NETZATTRIBUTE in map-matching/src/network/mod.rs.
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

    def ungueltig(self, series):
        """Maske der Werte, die leer sind oder keiner der gültigen Werte."""
        return ~series.isin(self.werte)

    def pruefe(self, gdf, name):
        """Bricht ab, wenn die Spalte fehlt oder ein Wert leer bzw. ungültig ist."""
        if self.name not in gdf.columns:
            raise ValueError(f"{name}: Spalte {self.name} fehlt")
        bad = self.ungueltig(gdf[self.name])
        if bad.any():
            beispiele = sorted(gdf.loc[bad, self.name].astype(str).unique())[:5]
            raise ValueError(f"{name}: {bad.sum()} Zeilen mit leerem oder ungültigem {self.name}, z. B. {beispiele}")


def alle():
    """Alle Netzattribute in der Reihenfolge der Leistungsbeschreibung (Import hier, die Module importieren
    Netzattribut aus diesem Modul)."""
    from helpers import hauptverkehrsstrasse, radverkehrsnetz
    return (radverkehrsnetz.NETZATTRIBUT, hauptverkehrsstrasse.NETZATTRIBUT)


def namen():
    """Spaltennamen aller Netzattribute."""
    return [a.name for a in alle()]
