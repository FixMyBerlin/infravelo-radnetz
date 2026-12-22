# One-time import into the Netzanpassungen app (archive)

This folder is an archive. **No script, test or app reads it**, and nothing in it changes. Every decision about a single place in the network is an entry of the Netzanpassungen app (KV database); the pipeline only applies those entries. Whoever needs a correction makes it in the app.

The lists below went into the app **once**. They stay here only to show where the entries came from:

| File | Content | In the app as |
|---|---|---|
| `2025/rvn_korrekturen.csv` | 18 corrections of `verkehrsrichtung` | `edge_correction`, `von_nutzer: "Altliste"` |
| `2025/opposite_edge_overwrite_element_nr.txt` | Edges with a direction to process, 232 entries. Mode `remove` (169 edges) describes the network: the edge is one-way. The other modes set the Führungsform per direction in the result of 2025; the app has no entry for that | `edge_correction` where the Detailnetz did not already have the direction |
| `2025/ausschluss_element_nr.csv` | 19 excluded edges (Tunnel Tiergarten, motorway feeders) | `edge_correction`, excluded |
| `altlisten_korrekturen.json` | The 38 entries made from the three lists on 2026-11-11 and uploaded in the app with "Einträge einspielen" (area Berlin). `kommentar` is the reason given in the list | – |
| `2025/Virtuelle-Knotenpunkte.gpkg` | The 53 virtual nodes of the delivery 2025 (`0001`–`0053`, id of 2025 in `id_rvn_2025`, EPSG:25833) | `virtual_node`, `herkunft: rvn_2025`, entry ids `rvn2025-0001` … `rvn2025-0053` |

## The 53 virtual nodes of 2025

They are entries of the app like any other node: they can be moved or deleted there, and a deleted one keeps its number (`status = geloescht`). The pipeline reads them from the KV database with `read_registry()` in `data/virtuelle_knotenpunkte.py`, which stops if not all 53 are there. Step 3 writes them together with all other numbered nodes to `netzanpassungen/output/virtuelle_knoten.gpkg`.

Data that still carries the ids of 2025 (`V…`) is translated with `data/virtuelle_knotenpunkte_alt_neu.csv` (`old_to_new()`). Rules: [`data/VIRTUELLE-KNOTENPUNKTE.md`](../../data/VIRTUELLE-KNOTENPUNKTE.md).
