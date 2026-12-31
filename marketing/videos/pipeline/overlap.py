"""Is the voice where the timeline says it is? Every piece of a scene's voice is laid where the plan put it; no two
may speak at once, and none may speak where no sentence is planned (a piece cut wrong says sentences a second time).
"""

from __future__ import annotations

import numpy as np

HZ = 100          # flags a second
QUIET = 0.01      # a sample (of 1.0) above this is voice; the room tone under a film is far below it
BEFORE, AFTER = 0.6, 0.6  # a sentence's sound may start and stop this far from the times the plan gives it
OVERLAP = 0.15    # two pieces speaking at once this long is a fault
STRAY = 0.5       # voice this long with no sentence planned is a fault


def voiced(samples: np.ndarray, rate: int) -> np.ndarray:
    """One flag a hundredth of a second: the samples (mono, -1 to 1) are voice."""
    step = rate // HZ
    n = len(samples) // step
    return np.abs(samples[:n * step]).reshape(n, step).max(axis=1) > QUIET if n else np.zeros(0, bool)


def runs(flags: np.ndarray, longest: float) -> list[tuple[float, float]]:
    """(from, to) in seconds of every run of flags longer than `longest`."""
    edges = np.flatnonzero(np.diff(np.concatenate(([0], flags.astype(np.int8), [0]))))
    return [(float(a) / HZ, float(b) / HZ) for a, b in zip(edges[::2], edges[1::2]) if (b - a) / HZ > longest]


def faults(pieces: list[tuple[float, np.ndarray]], sentences: list[tuple[float, float]],
           mixed: np.ndarray | None = None) -> list[tuple[str, float, float]]:
    """(what, from, to) of each fault. pieces: (where it is laid, in seconds; its `voiced` flags). sentences: (from,
    to) as planned. mixed: the `voiced` flags of the film's own sound, looked at too when there is one."""
    length = max([int(at * HZ) + len(f) + 1 for at, f in pieces] + [int((b + AFTER) * HZ) + 1 for _, b in sentences]
                 + [len(mixed) if mixed is not None else 0, 1])
    count = np.zeros(length, np.int16)
    for at, flags in pieces:
        start = int(round(at * HZ))
        lost = max(0, -start)
        part = flags[lost:length - start]
        count[start + lost:start + lost + len(part)] += part
    planned = np.zeros(length, bool)
    for a, b in sentences:
        planned[max(0, int((a - BEFORE) * HZ)):int((b + AFTER) * HZ)] = True
    heard = count > 0
    if mixed is not None:
        heard[:len(mixed)] |= mixed
    return ([("two pieces speak at once", a, b) for a, b in runs(count > 1, OVERLAP)]
            + [("voice where no sentence is planned", a, b) for a, b in runs(heard & ~planned, STRAY)])
