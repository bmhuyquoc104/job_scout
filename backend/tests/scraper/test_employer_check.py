from job_scout.core.countries import COUNTRIES
from job_scout.scraper.employer_check import CHECKS


def test_every_country_that_gates_on_the_employer_has_a_check() -> None:
    gating = {code for code, country in COUNTRIES.items() if country.employer_check}

    # Switching `employer_check` on must not silently use another country's register.
    assert gating <= set(CHECKS)
