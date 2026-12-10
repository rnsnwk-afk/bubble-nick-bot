"""Username rules, parsing and candidate generation (pure functions, no network)."""
from __future__ import annotations

import random
import re

# Telegram: 5–32 characters, latin letters, digits and underscores, starts with a letter,
# doesn't end with an underscore. Everything else is decided by the authoritative check.
VALID = re.compile(r"^[a-z][a-z0-9_]{3,30}[a-z0-9]$")
_TOKEN = re.compile(r"(?:https?://)?(?:t\.me/|telegram\.me/)?@?([A-Za-z0-9_]{1,40})")
VOWELS, CONSONANTS = "aeiou", "bdfgklmnprstvz"
PREFIXES = ("get", "the", "my", "go", "hey", "its", "try", "use")
SUFFIXES = ("hq", "app", "pro", "io", "hub", "lab", "now", "one", "x", "ly", "_ru", "_kz", "_official", "team")


def normalize(raw: str) -> str:
    return raw.strip().lstrip("@").lower()


def is_valid(name: str) -> bool:
    return bool(VALID.match(name)) and "__" not in name


def problem(name: str) -> str | None:
    """Human-readable reason a name can't be a username, or None."""
    if not 5 <= len(name) <= 32:
        return "от 5 до 32 символов"
    if not name[0].isalpha():
        return "должно начинаться с буквы"
    if not re.fullmatch(r"[a-z0-9_]+", name):
        return "только латиница, цифры и _"
    if name.endswith("_"):
        return "не может заканчиваться на _"
    if "__" in name:
        return "без двойного подчёркивания"
    return None


def parse_list(text: str, limit: int) -> list[str]:
    """Names from free text: '@a, b\\nt.me/c' → ['a', 'b', 'c'] (deduplicated, order kept)."""
    seen, out = set(), []
    for token in re.split(r"[\s,;]+", text or ""):
        m = _TOKEN.fullmatch(token.strip())
        if not m:
            continue
        name = m.group(1).lower()
        if name not in seen:
            seen.add(name)
            out.append(name)
        if len(out) >= limit:
            break
    return out


def pronounceable(length: int, rnd: random.Random) -> str:
    """Consonant-vowel pattern that reads like a word: 'bakimo'."""
    vowel_first = rnd.random() < 0.2
    return "".join(rnd.choice(VOWELS if (i % 2 == 0) == vowel_first else CONSONANTS) for i in range(length))


# ---- "beautiful" names: easy to read and say ------------------------------------------------------------
NICE_CONSONANTS = "bdklmnrstvz"          # soft, common letters read best
PATTERNS = {5: ("CVCVC", "CVCVC", "VCVCV"), 6: ("CVCVCV", "CVCVCV", "VCVCVC")}


def _fill(pattern: str, rnd: random.Random) -> str:
    out = []
    for ch in pattern:
        out.append(rnd.choice(NICE_CONSONANTS if ch == "C" else VOWELS))
    return "".join(out)


def beautiful(length: int, count: int, seed: int | None = None) -> list[str]:
    """Readable names of exactly `length`: syllables, a repeated syllable (lalami) or a mirror (navvan)."""
    rnd = random.Random(seed)
    out, seen, tries = [], set(), 0
    patterns = PATTERNS.get(length) or ("CV" * (length // 2) + "C" * (length % 2),)
    while len(out) < count and tries < count * 60:
        tries += 1
        style = rnd.random()
        if style < 0.6:
            name = _fill(rnd.choice(patterns), rnd)
        elif style < 0.8:                                    # repeated first syllable: lala + mi
            syl = _fill("CV", rnd)
            name = (syl + syl + _fill("CV" * length, rnd))[:length]
        else:                                                # mirror: nav + van
            half = _fill(("CVC" if length % 2 == 0 else "CVC")[: (length + 1) // 2], rnd)
            name = (half + half[::-1][length % 2:])[:length]
        if name not in seen and is_valid(name) and len(name) == length:
            seen.add(name)
            out.append(name)
    return out


# ---- masks: * any letter, C consonant, V vowel, # digit; everything else is literal ---------------------------
MASK_CHARS = re.compile(r"^[a-z0-9_*#CV]+$")


def mask_problem(mask: str) -> str | None:
    if not MASK_CHARS.match(mask):
        return "можно латиницу, цифры, _ и знаки * C V #"
    if not 5 <= len(mask) <= 32:
        return "длина маски от 5 до 32 символов"
    if mask[0] in "#_0123456789":
        return "имя должно начинаться с буквы"
    if mask[-1] == "_":
        return "имя не может заканчиваться на _"
    if not any(ch in "*#CV" for ch in mask):
        return "в маске нет ни одного * C V #: это просто имя, пришли его текстом"
    return None


def from_mask(mask: str, count: int, seed: int | None = None) -> list[str]:
    rnd = random.Random(seed)
    letters = "abcdefghijklmnopqrstuvwxyz"
    out, seen, tries = [], set(), 0
    while len(out) < count and tries < count * 60:
        tries += 1
        name = "".join(rnd.choice(letters) if ch == "*" else rnd.choice(CONSONANTS) if ch == "C"
                       else rnd.choice(VOWELS) if ch == "V" else rnd.choice("0123456789") if ch == "#" else ch
                       for ch in mask)
        if name not in seen and is_valid(name):
            seen.add(name)
            out.append(name)
    return out


def generate(kind: str, count: int, length: int = 6, word: str = "", seed: int | None = None) -> list[str]:
    """Candidates to check. kind: word | pretty | random."""
    rnd = random.Random(seed)
    out: list[str] = []
    seen: set[str] = set()

    def add(name: str) -> None:
        if name not in seen and is_valid(name):
            seen.add(name)
            out.append(name)

    if kind == "word":
        w = re.sub(r"[^a-z0-9]", "", word.lower())[:24]
        if not w:
            return []
        add(w)
        variants = [w + s for s in SUFFIXES] + [p + w for p in PREFIXES] + [f"{p}_{w}" for p in PREFIXES[:3]]
        variants += [w + str(rnd.randint(10, 99)) for _ in range(6)] + [w[:-1] + w[-1] * 2, w + w[-1]]
        rnd.shuffle(variants)
        for v in variants:
            add(v)
            if len(out) >= count:
                break
        return out[:count]
    tries = 0
    while len(out) < count and tries < count * 50:
        tries += 1
        if kind == "pretty":
            add(pronounceable(length, rnd))
        else:
            add(rnd.choice("abcdefghijklmnopqrstuvwxyz") +
                "".join(rnd.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(length - 1)))
    return out
