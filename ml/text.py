"""Нормалізація тексту, однакова для навчання і для сервісу."""
import re

IP_RE = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.I)
REPEAT_RE = re.compile(r"(.)\1{3,}")
SPACE_RE = re.compile(r"\s+")


def clean(text: str) -> str:
    """Замінює IP і URL токенами, обрізає повтори символу до трьох, стискає пробіли."""
    text = IP_RE.sub(" ipaddr ", text)
    text = URL_RE.sub(" urltoken ", text)
    text = REPEAT_RE.sub(r"\1\1\1", text)
    return SPACE_RE.sub(" ", text).strip()


def dedup_key(text: str) -> str:
    """Ключ для пошуку дублікатів: нижній регістр, лише літери і цифри."""
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def features(text: str) -> list:
    """Прості ознаки з аналізу даних ЛР1."""
    n = max(len(text), 1)
    letters = sum(c.isalpha() for c in text) or 1
    words = text.split()
    return [
        float(len(text)),
        float(len(words)),
        sum(c.isupper() for c in text) / letters,
        float(text.count("!")),
        float(text.count("?")),
        float(bool(IP_RE.search(text))),
        float(bool(URL_RE.search(text))),
        float(bool(REPEAT_RE.search(text))),
        sum(not c.isalnum() and not c.isspace() for c in text) / n,
    ]


FEATURE_NAMES = ["len_chars", "len_words", "upper_ratio", "n_excl", "n_quest", "has_ip", "has_url", "has_repeat", "punct_ratio"]


LEET = str.maketrans({"i": "1", "o": "0", "e": "3", "a": "@", "s": "$"})


def obfuscate(text, rng, share=0.6):
    """Маскування як у дрейф-експерименті: кожне слово від 4 літер з імовірністю share переписується leetspeak."""
    return re.sub(r"[A-Za-z]{4,}", lambda m: m.group(0).lower().translate(LEET) if rng.random() < share else m.group(0), text)
