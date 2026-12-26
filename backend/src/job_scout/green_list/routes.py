"""Which of a country's priority roles a job title falls under.

A job title ("Senior Software Engineer") rarely equals an official role name ("Software Engineer"),
so roles are matched on their distinctive words: seniority and very common words are ignored.
"""

import re

from job_scout.green_list.models import GreenListRole
from job_scout.green_list.parsing import SALARY_THRESHOLD
from job_scout.jobs.titles import LEVEL_WORDS, singular

MAX_PER_COUNTRY = 8
MAX_SUBSET_WORDS = 5  # a longer role name is a sentence, not a name a title can sit inside
# Words too common to show that two titles are the same job.
_GENERIC = LEVEL_WORDS | set(
    "associate assistant trainee nec engineer manager specialist analyst officer "
    "technician consultant worker professional m w d f".split()
)


def distinctive_words(text: str) -> set[str]:
    words = {singular(w) for w in re.findall(r"[a-z0-9]+", text.lower())}
    return (words - _GENERIC) or words


def matching_roles(title: str, roles: list[GreenListRole]) -> list[GreenListRole]:
    """Roles sharing at least half their distinctive words with the title, or containing all of
    the title's, best first.

    Salary-threshold roles (Germany) are rules for every job, so they always match.
    """
    wanted = distinctive_words(title)
    scored: list[tuple[float, GreenListRole]] = []
    for role in roles:
        if role.industry.startswith(SALARY_THRESHOLD):
            scored.append((2.0, role))
            continue
        own = distinctive_words(role.title)
        score = len(own & wanted) / len(own) if own else 0
        if wanted <= own and len(own) <= MAX_SUBSET_WORDS:  # the title's words are all in the name
            score = max(score, 0.5)
        if score >= 0.5:
            scored.append((score, role))
    scored.sort(key=lambda pair: (-pair[0], pair[1].title))
    return [role for _, role in scored[:MAX_PER_COUNTRY]]
