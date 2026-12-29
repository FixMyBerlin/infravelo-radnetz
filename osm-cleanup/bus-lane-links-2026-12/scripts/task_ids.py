"""
Keeps the `task_id` of a place across runs.

MAID stores "done" and "ignored" per `list_id` and `task_id`, so an id always means the same place. The node and the side
of a bus-lane end are no safe key: a mapper who splits the road elsewhere moves the end to another node, and a reversed way
swaps left and right. So a place takes its id from `spots.csv`: the known place of the same street and the same kind of end
(start or end), in the same riding direction, at most SAME_PLACE_M away. Only a place without such a row gets a new id.
Rows of places that left the list stay in `spots.csv`, so their ids are never given to another place.

A place is a dict with `x`, `y` (metres), `bearing` (riding direction, degrees), `ende` and `strasse`; a known place has its
`task_id` too, a found one `node` and `side`.
"""

import math

SAME_NODE_M = 1  # the end did not move
SAME_PLACE_M = 20
NEARBY_M = 100  # a new place this close to a known one is reported
MAX_TURN = 45  # degrees


class AmbiguousIds(Exception):
    """Several assignments are possible; a human has to decide."""


def metres(a, b):
    return math.hypot(a["x"] - b["x"], a["y"] - b["y"])


def same_kind(a, b):
    turn = abs((a["bearing"] - b["bearing"] + 180) % 360 - 180)
    return a["ende"] == b["ende"] and a["strasse"] == b["strasse"] and turn <= MAX_TURN


def assign(found, known):
    """One id per found place, in order, and notes on new places near a known one."""
    ids = [None] * len(found)
    free = {k["task_id"]: k for k in known}
    if len(free) != len(known):
        raise AmbiguousIds("a task_id occurs twice in spots.csv")
    for limit in (SAME_NODE_M, SAME_PLACE_M):
        pairs = [
            (i, task_id)
            for i, place in enumerate(found) if ids[i] is None
            for task_id, k in free.items() if same_kind(place, k) and metres(place, k) <= limit
        ]
        for i, task_id in pairs:
            rivals = [p for p in pairs if (p[0] == i) != (p[1] == task_id)]
            if rivals:
                raise AmbiguousIds(f"node {found[i]['node']} ({found[i]['strasse']}, {found[i]['ende']}): {task_id} is not "
                                   f"the only match, also {rivals}")
        for i, task_id in pairs:
            ids[i] = task_id
            del free[task_id]

    taken = {k["task_id"] for k in known}
    notes = []
    for i, place in enumerate(found):
        if ids[i] is not None:
            continue
        base = f"node-{place['node']}-{place['side']}"
        task_id, n = base, 2
        while task_id in taken:
            task_id, n = f"{base}-{n}", n + 1
        taken.add(task_id)
        ids[i] = task_id
        near = [k["task_id"] for k in known if same_kind(place, k) and metres(place, k) <= NEARBY_M]
        if near:
            notes.append(f"new {task_id} is near {', '.join(near)}: the same place moved?")
    return ids, notes
