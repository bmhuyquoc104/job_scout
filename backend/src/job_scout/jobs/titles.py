"""How a job title is matched: one rule for the jobs table, the chat and the comparison."""

import re

from sqlalchemy import ColumnElement

from job_scout.jobs.models import Job

# Words that say the level or join the others, not what the job is.
LEVEL_WORDS = frozenset(
    "senior junior lead principal staff head chief intern graduate and of the for in a an "
    "ii iii sr jr".split()
)
# Ads write these as one word, two words or hyphenated.
# shortcut: a hand list of the common IT ones; add to it when a search misses another.
_COMPOUNDS = (("front", "end"), ("back", "end"), ("full", "stack"), ("dev", "ops"))


def singular(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") else word


def title_words(title: str) -> list[str]:
    """The words of a title, keeping "c#", "c++" and ".net" whole."""
    title = title.lower()
    for first, second in _COMPOUNDS:
        title = re.sub(rf"\b{first}[\s-]?{second}", first + second, title)
    return [w for w in (word.rstrip(".") for word in re.findall(r"[\w+#.]+", title)) if w]


def core_words(title: str) -> list[str]:
    """The words that say what the job is; all of them when there are no others."""
    words = title_words(title)
    return [w for w in words if w not in LEVEL_WORDS] or words


def has_word(word: str) -> ColumnElement[bool]:
    """The title contains `word`, also inside a longer one: "Softwareentwickler", "PostgreSQL".
    One and two letter words ("c", "r", "ai") must be a whole word."""
    compound = next(((a, b) for a, b in _COMPOUNDS if word == a + b), None)
    if compound:
        pattern = "[- ]?".join(compound)
    else:
        stem = singular(word)
        pattern = re.escape(stem)
        if len(stem) <= 2:
            pattern = f"(^|[^[:alnum:]]){pattern}s?($|[^[:alnum:]+#])"
    return Job.position.regexp_match(pattern, flags="i")
