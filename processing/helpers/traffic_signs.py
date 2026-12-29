#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
traffic_signs.py
----------------
Liest OSM-`traffic_sign`-Werte nach den Regeln des Pakets `@osm-traffic-signs/converter`
(`trafficSignTagToSigns`, Version 0.6.0 wie in tilda-geo, Land immer `DE`).

Regeln des Pakets, die hier gelten:

- Ein Schlüssel vor `=` wird entfernt, wenn er `traffic_sign` enthält (`traffic_sign=DE:241-30` → `241-30`).
- Das Länderpräfix `DE:` (auch `de:`) wird überall im Wert entfernt; Zeichen ohne Präfix gelten als deutsche
  Zeichen (`DE:239,DE:1022-10` und `DE:239,1022-10` sind gleich).
- Der Wert wird an `,` und `;` geteilt, aber nicht innerhalb von `[...]` (Werte wie `274[30]`,
  `1040-30[Mo-Fr 06:00-20:00]`) und nicht innerhalb von `"..."` (Freitext-Zeichen wie `"Gehwegschäden"`).
  Runde Klammern `(...)` schützen nicht.
- Ein Teil ist `Zeichennummer[Wert]`; Punkt und Bindestrich gehören zur Nummer (`242.1`, `1022-10`).
- Umleitungen aus dem Katalog: `241` → `241-30`, `242` → `242.1`, `244` → `244.1`, `325` → `325.1`,
  `394` → `394-50`, `no` → `none`.
- Unbekannte Teile (`none`, `never`, `Grünanlage`, Freitext) bleiben als eigenes Zeichen erhalten. Ein unbekannter
  Teil, der für sich zwischen `;` steht, ist ein Hauptzeichen, sonst ein Zusatzzeichen.

Zuordnung der Zusatzzeichen (OSM-Wiki „Key:traffic_sign“; im Paket über die Art des Zeichens im Katalog):
`;` trennt voneinander unabhängige Zeichen, `,` hängt Zusatzzeichen an das Hauptzeichen davor. Zusatzzeichen sind
die Nummern ab 1000 (`1000-31`, `1022-10`) und unbekannter Text nach `,`. Steht ein Zusatzzeichen am Anfang einer
`;`-Gruppe (`DE:1022-10;239`), gehört es zu keinem Hauptzeichen. In `DE:239;238,1022-10` gilt `1022-10` für Z238,
nicht für Z239.

Zeichenfamilien (SIGN_FAMILIES): Varianten, die fachlich dasselbe Zeichen sind, gelten beim Vergleich als gleich. Z241,
Z241-30 und Z241-31 sagen nur, auf welcher Seite der Radweg liegt. Ende-Zeichen (Z242.2, Z244.2, Z244.4, Z325.2) gehören
nicht zur Familie.

Jede Stelle, die prüft, ob ein Weg ein Zeichen hat, nutzt die Funktionen aus diesem Modul:
- processing/scripts/prepare_tilda_routing.py: Führung und Benutzungspflicht
- befahrungsbedarf/build.py und ren-kartierung-tracks/build_kartierung_tracks.py: Busspur vor unbeschildertem Radweg
Das Map-Matching (map-matching/src/assemble/rules.rs) hat dieselbe Regel in Rust. Beide Fassungen prüfen ihre Tests gegen
traffic_sign_cases.tsv; test_traffic_signs.py prüft auch, dass die Stellen oben dieses Modul importieren.
"""

import re
from dataclasses import dataclass, field

import pandas as pd

COUNTRY_PREFIX = "DE"

# Umleitungen aus dem Katalog des Pakets (`redirects` an den Zeichen, `generalRedirects`), soweit sie eine
# Zeichennummer ohne Wert betreffen.
REDIRECTS = {
    "241": "241-30",
    "242": "242.1",
    "244": "244.1",
    "325": "325.1",
    "394": "394-50",
    "no": "none",
}

# Variante -> Zeichen, zu dem sie gehört
SIGN_FAMILIES = {
    "241-30": "241",
    "241-31": "241",
    "242.1": "242",
    "244.1": "244",
    "244.3": "244",
    "325.1": "325",
    "394-50": "394",
}

# Zeichen, die eine Benutzungspflicht anordnen: Radweg, gemeinsamer und getrennter Geh- und Radweg
PFLICHT_SIGNS = ("237", "240", "241")

_NUMBER = re.compile(r"^(\d+)")


@dataclass(frozen=True)
class TrafficSign:
    """Ein Zeichen aus einem `traffic_sign`-Wert, mit seinen Zusatzzeichen."""

    sign_id: str
    value: str | None = None
    modifiers: tuple["TrafficSign", ...] = field(default=())

    @property
    def is_modifier_id(self) -> bool:
        """True für Zusatzzeichen-Nummern (ab 1000)."""
        match = _NUMBER.match(self.sign_id)
        return bool(match) and int(match.group(1)) >= 1000

    @property
    def is_main_id(self) -> bool:
        """True für Nummern von Hauptzeichen (unter 1000)."""
        match = _NUMBER.match(self.sign_id)
        return bool(match) and int(match.group(1)) < 1000


def _remove_key(value: str) -> str:
    key, sep, rest = value.partition("=")
    return rest if sep and "traffic_sign" in key else value


def _remove_country_prefix(value: str) -> str:
    return value.replace(f"{COUNTRY_PREFIX}:", "").replace(f"{COUNTRY_PREFIX.lower()}:", "")


def _split_parts(value: str) -> list[tuple[str, str]]:
    """Teilt an `,` und `;` außerhalb von `[...]` und `"..."`; liefert (Trenner davor, Teil)."""
    parts: list[tuple[str, str]] = []
    separator, current, depth, in_quotes = ";", [], 0, False
    for char in value:
        if char == '"':
            in_quotes = not in_quotes
        elif not in_quotes and char == "[":
            depth += 1
        elif not in_quotes and char == "]":
            depth = max(depth - 1, 0)
        elif not in_quotes and depth == 0 and char in ",;":
            parts.append((separator, "".join(current).strip()))
            separator, current = char, []
            continue
        current.append(char)
    parts.append((separator, "".join(current).strip()))
    return [(sep, part) for sep, part in parts if part]


def _to_sign(part: str) -> TrafficSign:
    part = REDIRECTS.get(part.lower(), part)
    if part.startswith('"') and part.endswith('"'):
        return TrafficSign(part)
    sign_id, bracket, rest = part.partition("[")
    return TrafficSign(sign_id.strip(), rest.rsplit("]", 1)[0] if bracket else None)


def parse_traffic_sign(traffic_sign_value) -> list[TrafficSign]:
    """
    Zerlegt einen `traffic_sign`-Wert in Hauptzeichen mit ihren Zusatzzeichen.

    Beispiel: `DE:250,1022-10;240` → [250 (Zusatzzeichen 1022-10), 240].
    Leere Werte und NaN ergeben eine leere Liste.
    """
    if traffic_sign_value is None or (not isinstance(traffic_sign_value, str) and pd.isna(traffic_sign_value)):
        return []
    value = str(traffic_sign_value).strip()
    if value in ("", "nan"):
        return []

    value = _remove_country_prefix(_remove_key(value))
    signs: list[TrafficSign] = []
    for separator, part in _split_parts(value):
        sign = _to_sign(part)
        attaches = separator == "," and signs and not sign.is_main_id
        if attaches:
            main = signs[-1]
            signs[-1] = TrafficSign(main.sign_id, main.value, main.modifiers + (sign,))
        else:
            signs.append(sign)
    return signs


def sign_family(sign_id: str) -> str:
    """Das Zeichen, zu dem eine Nummer gehört: `241-31` → `241`. Nummern ohne Familie bleiben, wie sie sind."""
    sign_id = _remove_country_prefix(sign_id.strip())
    return SIGN_FAMILIES.get(sign_id, sign_id)


def has_traffic_sign(traffic_sign_value, target_sign: str) -> bool:
    """
    True, wenn das Zeichen `target_sign` (z. B. "240", "1022-10") im `traffic_sign`-Wert vorkommt, als Haupt- oder
    Zusatzzeichen. Varianten derselben Familie sind gleich: "241" findet `241-30` und `241-31`, "242" findet
    `242.1`, aber nicht das Ende-Zeichen `242.2`.
    """
    target = sign_family(target_sign)
    return any(
        sign_family(item.sign_id) == target
        for sign in parse_traffic_sign(traffic_sign_value)
        for item in (sign, *sign.modifiers)
    )


def has_pflicht_sign(*traffic_sign_values) -> bool:
    """True, wenn einer der Werte ein Zeichen der Benutzungspflicht enthält. Übergeben werden `traffic_sign`,
    `traffic_sign:forward` und `traffic_sign:backward` eines Wegs, wenn ein Schild in
    einer Richtung reicht (Busspur vor unbeschildertem Radweg), oder `traffic_sign` und das Schild einer Richtung, wenn
    es um diese geht (Benutzungspflicht)."""
    return any(has_traffic_sign(value, sign) for value in traffic_sign_values for sign in PFLICHT_SIGNS)


def has_traffic_sign_with_modifier(traffic_sign_value, main_sign: str, modifier_sign: str) -> bool:
    """True, wenn das Hauptzeichen `main_sign` das Zusatzzeichen `modifier_sign` trägt (z. B. Z239 mit Z1022-10)."""
    main, modifier = sign_family(main_sign), sign_family(modifier_sign)
    return any(
        sign_family(sign.sign_id) == main and any(sign_family(item.sign_id) == modifier for item in sign.modifiers)
        for sign in parse_traffic_sign(traffic_sign_value)
    )
