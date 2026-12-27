from job_scout.chat.understand import ALIASES
from job_scout.core.countries import COUNTRIES
from job_scout.green_list.sync import FETCHERS
from job_scout.scraper.normalization import parse_salary


def test_every_country_has_an_immigration_fetcher() -> None:
    assert set(FETCHERS) == set(COUNTRIES)  # a missing one leaves a silently empty page


def test_every_country_has_a_chat_alias() -> None:
    assert set(ALIASES.values()) == set(COUNTRIES)


def test_every_country_currency_is_read_from_salary_labels() -> None:
    for country in COUNTRIES.values():
        assert parse_salary(f"{country.currency}90,000 per year") == (90_000, 90_000)
