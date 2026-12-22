"""Sound and animation library: files served to Mothers (and to the browser, to listen to sounds).

`library_dir` holds `sound/` and `animation/`, either flat (`sound/wakeup.wav`) or, as in the original
Sen.se package, with one folder per library version (`sound/00102/wakeup.wav`): the newest version
that has the file wins. Mother station ships no files; see docs/library.md.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import protocol as p

KINDS = {"sound": (".wav", p.SOUNDS), "animation": (".json", p.ANIMATIONS)}


def _version_dirs(folder: Path) -> list[Path]:
    """Version sub-folders (digits only), newest first."""
    if not folder.is_dir():
        return []
    return sorted((d for d in folder.iterdir() if d.is_dir() and re.fullmatch(r"\d+", d.name)),
                  key=lambda d: int(d.name), reverse=True)


def find(root: Path | None, kind: str, item: str) -> Path | None:
    """Path of one library file, or None."""
    if not root or kind not in KINDS:
        return None
    ext, ids = KINDS[kind]
    if item not in ids:
        return None
    folder = Path(root) / kind
    names = [item, p.SOUND_FILES[item]] if kind == "sound" and item in p.SOUND_FILES else [item]
    for base in [folder, *_version_dirs(folder)]:
        for name in names:
            candidate = base / f"{name}{ext}"
            if candidate.is_file():
                return candidate
    return None


def available(root: Path | None, kind: str) -> list[str]:
    """Ids of the library files present, in the firmware's order."""
    return [i for i in KINDS[kind][1] if find(root, kind, i)] if root and kind in KINDS else []


# --- Custom sounds (experimental): WAV files of the user's in <data_dir>/sounds, sent to the Mother -----------

# The firmware keeps an id in 15 bytes, end mark included: 14 characters at most. A 15-character id
# ("bonjour_pauline") stopped a Mother in the middle of her download on 19/12. Ids are kept to 12
# characters, the length of the longest original id ("registration").
CUSTOM_ID = re.compile(r"[a-z0-9_]{1,12}")


def custom_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "sounds"


def custom_sounds(data_dir: Path) -> list[str]:
    """Ids of the custom sounds present (16 kHz mono 16-bit WAV files), sorted."""
    folder = custom_dir(data_dir)
    if not folder.is_dir():
        return []
    return sorted(f.stem for f in folder.glob("*.wav")
                  if CUSTOM_ID.fullmatch(f.stem) and f.stem not in p.SOUNDS and wav_problem(f) is None)


def wav_problem(path: Path) -> str | None:
    """None when the file is a WAV the Mother can play (16 kHz, mono, 16-bit PCM), else what is wrong."""
    import wave
    try:
        with wave.open(str(path)) as w:
            if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
                return f"{w.getframerate()} Hz, {w.getnchannels()} channel(s), {8 * w.getsampwidth()} bits"
    except (wave.Error, EOFError, OSError) as e:
        return str(e)
    return None
