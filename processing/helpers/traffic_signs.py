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


def _normalize_id(sign_id: str) -> str:
    sign_id = sign_id.strip()
    if sign_id.startswith(f"{COUNTRY_PREFIX}:"):
        sign_id = sign_id[len(COUNTRY_PREFIX) + 1 :]
    return REDIRECTS.get(sign_id.lower(), sign_id)


def has_traffic_sign(traffic_sign_value, target_sign: str) -> bool:
    """
    True, wenn das Zeichen `target_sign` (z. B. "240", "1022-10") im `traffic_sign`-Wert vorkommt, als Haupt- oder
    Zusatzzeichen. `target_sign` wird wie der Wert umgeleitet: "242" findet `242.1`, "241" findet `241-30`
    (nicht `241-31`).
    """
    target = _normalize_id(target_sign)
    for sign in parse_traffic_sign(traffic_sign_value):
        if sign.sign_id == target or any(modifier.sign_id == target for modifier in sign.modifiers):
            return True
    return False


def has_traffic_sign_with_modifier(traffic_sign_value, main_sign: str, modifier_sign: str) -> bool:
    """True, wenn das Hauptzeichen `main_sign` das Zusatzzeichen `modifier_sign` trägt (z. B. Z239 mit Z1022-10)."""
    main, modifier = _normalize_id(main_sign), _normalize_id(modifier_sign)
    return any(
        sign.sign_id == main and any(item.sign_id == modifier for item in sign.modifiers)
        for sign in parse_traffic_sign(traffic_sign_value)
    )
