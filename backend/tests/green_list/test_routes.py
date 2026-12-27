from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from job_scout.green_list.models import GreenListRole
from job_scout.green_list.routes import matching_roles

Factory = async_sessionmaker[AsyncSession]


def role(title: str, country: str = "NZ", **fields: object) -> GreenListRole:
    return GreenListRole(
        country=country,
        record_id=f"{country}-{title}",
        title=title,
        anzsco_code="1",
        industry="ICT",
        raw={},
        **fields,
    )


def titles(query: str, *roles: GreenListRole) -> list[str]:
    return [r.title for r in matching_roles(query, list(roles))]


def test_a_job_title_matches_roles_that_share_its_distinctive_words() -> None:
    roles = (role("Software Engineer"), role("Mechanical Engineers"), role("Web Developer"))

    # "Senior" is noise, and "engineer" alone is too generic to make Mechanical Engineers match.
    assert titles("Senior Software Engineer", *roles) == ["Software Engineer"]
    assert titles("backend developer", *roles) == ["Web Developer"]
    assert titles("Chef", *roles) == []


def test_roles_apply_to_the_whole_query_in_either_direction() -> None:
    roles = (role("Registered Nurse"), role("Nurse Practitioner"))

    assert sorted(titles("nurse", *roles)) == ["Nurse Practitioner", "Registered Nurse"]


def test_a_title_whose_words_all_appear_in_a_long_role_name_matches_it() -> None:
    # Ireland's list names broad groups, not job titles.
    roles = (
        role("Programmers and software development professionals", "IE"),
        role("Production Managers and Directors", "IE"),
        # A whole sentence that only mentions software in passing.
        role(
            "International marketing experts with required domain knowledge specialising in "
            "product strategy (pharmaceutical, medical devices, Software B2B, SaaS products)",
            "IE",
        ),
    )

    assert titles("Software Engineer", *roles) == [
        "Programmers and software development professionals"
    ]


def test_salary_thresholds_are_pay_rules_not_matches() -> None:
    threshold = role("EU Blue Card: standard salary", "DE", amount="€1")

    assert titles("Chef", threshold) == []


async def test_routes_return_pay_rules_apart_from_matching_roles(
    green_api: AsyncClient, green_db: Factory
) -> None:
    async with green_db() as session, session.begin():
        session.add(role("EU Blue Card: standard salary", "DE", amount="€1"))

    body = (await green_api.get("/api/green-list/routes", params={"title": "Chef"})).json()

    germany = next(c for c in body["countries"] if c["country"] == "DE")
    assert germany["roles"] == [] and germany["salary_only"] is True
    assert [r["title"] for r in germany["pay_rules"]] == ["EU Blue Card: standard salary"]


async def test_the_api_compares_every_country_for_a_job_title(
    green_api: AsyncClient, green_db: Factory
) -> None:
    async with green_db() as session, session.begin():
        session.add_all(
            [
                role("Software Engineer", "NZ", tier=1, pathway="Straight to residence"),
                role("Software Engineer", "AU", lists=["CSOL", "MLTSSL"]),
                role("Software Engineer", "CA"),
            ]
        )

    body = (
        await green_api.get("/api/green-list/routes", params={"title": "Software Engineer"})
    ).json()

    by_country = {c["country"]: c for c in body["countries"]}
    assert sorted(by_country) == ["AU", "CA", "DE", "IE", "NL", "NZ"]
    assert by_country["NZ"]["roles"][0]["tier"] == 1
    assert by_country["AU"]["roles"][0]["lists"] == ["CSOL", "MLTSSL"]
    assert by_country["DE"]["roles"] == []  # no list in Germany
    assert by_country["IE"]["roles"] == []  # none loaded for Ireland here
    assert by_country["NL"]["roles"] == []  # nor for the Netherlands
    assert all(c["general_routes"] for c in body["countries"])
    assert (await green_api.get("/api/green-list/routes")).status_code == 422


async def test_the_titles_endpoint_lists_each_role_once_across_countries(
    green_api: AsyncClient, green_db: Factory
) -> None:
    async with green_db() as session, session.begin():
        session.add_all(
            [
                role("Software Engineer", "NZ"),
                role("software engineer", "AU"),
                role("Chef", "AU"),
                role("EU Blue Card: standard salary", "DE", amount="€1"),
            ]
        )

    body = (await green_api.get("/api/green-list/titles")).json()

    assert body == ["Chef", "Software Engineer"]  # case-insensitive duplicates and rules dropped


def test_compound_spellings_match_like_they_do_in_the_jobs_table() -> None:
    assert titles("Frontend Developer", role("Front End Developer")) == ["Front End Developer"]
    assert titles("Frontend", role("Front End Developer")) == ["Front End Developer"]


def test_a_plural_matches_its_singular() -> None:
    assert titles("nurses", role("Nurse")) == ["Nurse"]
    assert titles("Surveyor", role("Surveyors")) == ["Surveyors"]


async def test_a_pay_rule_says_what_its_amount_means(
    green_api: AsyncClient, green_db: Factory
) -> None:
    async with green_db() as session, session.begin():
        session.add(
            role(
                "Standard salary",
                "DE",
                amount="€1",
                requirements="Minimum gross annual salary",
            )
        )

    body = (await green_api.get("/api/green-list/routes", params={"title": "Chef"})).json()

    germany = next(c for c in body["countries"] if c["country"] == "DE")
    assert germany["pay_rules"][0]["requirements"] == "Minimum gross annual salary"


async def test_having_no_occupation_list_does_not_depend_on_a_sync(
    green_api: AsyncClient,
) -> None:
    body = (await green_api.get("/api/green-list/routes", params={"title": "engineer"})).json()

    salary_only = {c["country"] for c in body["countries"] if c["salary_only"]}
    assert salary_only == {"DE", "NL"}
