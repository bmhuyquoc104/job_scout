"""The one list of countries the app covers.

Adding a country = add it here (with how its list reads), add a fetcher in green_list/sync.py,
its boards' coverage in scraper/sources.py, a migration that inserts its categories, and give it an
employer check in scraper/employer_check.py if its immigration rules have one.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ListText:
    """How the UI reads a country's list, so it never guesses from the data's shape."""

    intro: str
    code_label: str  # what the list's code column holds
    pathway_label: str
    requirements_label: str
    tiered: bool = False  # roles are ranked into tiers rather than put on named lists
    default_filter: str = "all"  # the tier or list the page opens on


@dataclass(frozen=True)
class Country:
    name: str
    seek_host: str
    seek_site_key: str
    seek_locale: str
    indeed_host: str
    glassdoor_host: str
    search_place: str  # what the job boards' location search is given for the whole country
    immigration_body: str  # who publishes the priority-occupation list
    occupation_list_name: str  # what that list is called
    # NZ only so far: Immigration NZ's accredited employer list. Other countries promote every
    # listing until their own check exists (e.g. Australia's approved sponsor register).
    employer_check: bool
    listing: ListText
    has_occupation_list: bool = True  # False: only salary thresholds (pay rules)
    currency: str = "$"  # symbol used in the salary labels the job boards build
    # shortcut: hand-written one-liners on the main routes that apply to any job, not scraped;
    # recheck them against the official sites when rules change.
    general_routes: tuple[str, ...] = ()


COUNTRIES: dict[str, Country] = {
    "NZ": Country(
        "New Zealand",
        "www.seek.co.nz",
        "NZ-Main",
        "en-NZ",
        "nz.indeed.com",
        "www.glassdoor.co.nz",
        "New Zealand",
        "Immigration New Zealand",
        "Green List",
        employer_check=True,
        listing=ListText(
            intro=(
                "Roles New Zealand needs people for. Tier 1 roles can lead to residence straight "
                "away (Straight to Residence); Tier 2 roles after 2 years of work (Work to "
                "Residence)."
            ),
            code_label="ANZSCO",
            pathway_label="Pathway to residence",
            requirements_label="Green List requirements",
            tiered=True,
        ),
        general_routes=(
            "Accredited Employer Work Visa: a job offer from an accredited employer.",
            "Skilled Migrant Category residence: points-based, with or without a Green List role.",
        ),
    ),
    "AU": Country(
        "Australia",
        "www.seek.com.au",
        "AU-Main",
        "en-AU",
        "au.indeed.com",
        "www.glassdoor.com.au",
        "Australia",
        "Department of Home Affairs",
        "Skilled occupation lists",
        employer_check=False,
        listing=ListText(
            intro=(
                "Occupations Australia lists for skilled migration. CSOL roles can be sponsored "
                "by an employer; the other lists relate to skilled and regional visas. Select a "
                "role to see its visas."
            ),
            code_label="ANZSCO",
            pathway_label="Visas this occupation can be used for",
            requirements_label="Skills assessment",
            default_filter="CSOL",
        ),
        general_routes=(
            "Skills in Demand visa (482): employer-sponsored work visa.",
            "Skilled Independent (189) and Nominated (190) visas: points-tested, for roles on the "
            "long-term lists.",
        ),
    ),
    # No SEEK in Canada (empty seek fields): the job boards are Indeed, Glassdoor and Job Bank.
    "CA": Country(
        "Canada",
        "",
        "",
        "en-CA",
        "ca.indeed.com",
        "www.glassdoor.ca",
        "Canada",
        "Immigration, Refugees and Citizenship Canada",
        "Express Entry categories",
        employer_check=False,
        listing=ListText(
            intro=(
                "Occupations Canada selects through Express Entry category-based draws, by NOC "
                "code and TEER level."
            ),
            code_label="NOC",
            pathway_label="How you are invited",
            requirements_label="Requirements",
        ),
        general_routes=(
            "Express Entry general draws: ranked by points; an LMIA-backed job offer adds points.",
            "Employer-specific work permit: needs an LMIA for the job.",
        ),
    ),
    # No SEEK here either. The rule is a salary threshold (EU Blue Card), not an occupation list.
    "DE": Country(
        "Germany",
        "",
        "",
        "de-DE",
        "de.indeed.com",
        "www.glassdoor.de",
        "Germany",
        "Federal Employment Agency",
        "EU Blue Card salary thresholds",
        employer_check=False,
        listing=ListText(
            intro=(
                "Germany has no priority-occupation list for IT: the EU Blue Card needs a job "
                "offer at a minimum gross annual salary. These are the current thresholds."
            ),
            code_label="Amount",
            pathway_label="Conditions",
            requirements_label="Salary basis",
        ),
        general_routes=(
            "EU Blue Card: a job offer at the minimum salary (see the thresholds below).",
            "Opportunity Card (Chancenkarte): points-based visa to look for work.",
            "Skilled worker visa: a recognised qualification and a job offer.",
        ),
        has_occupation_list=False,
        currency="€",
    ),
    # No SEEK: the boards are Indeed and Glassdoor. The rule is the Critical Skills Occupations
    # List plus salary thresholds, and the employer applies (there is no sponsor register).
    "IE": Country(
        "Ireland",
        "",
        "",
        "en-IE",
        "ie.indeed.com",
        "www.glassdoor.ie",
        "Ireland",
        "Department of Enterprise, Trade and Employment",
        "Critical Skills Occupations List",
        employer_check=False,
        listing=ListText(
            intro=(
                "Ireland's Critical Skills Occupations List and the salary thresholds for the "
                "Critical Skills Employment Permit."
            ),
            code_label="SOC code",
            pathway_label="Permit",
            requirements_label="Requirements",
        ),
        general_routes=(
            "Critical Skills Employment Permit: a 2-year job offer meeting its salary threshold, "
            "in a role on the Critical Skills Occupations List (relevant degree needed) or, at "
            "the higher threshold, in any eligible occupation. The employer applies for it.",
        ),
        currency="€",
    ),
    # No SEEK. Indeed and Glassdoor (English and Dutch ads), Arbeitnow and IamExpat (English).
    # The rule is the highly skilled migrant salary amounts; the employer must be an IND-recognised
    # sponsor, and its public register is checked as a note on each job (not a filter).
    "NL": Country(
        "Netherlands",
        "",
        "",
        "en-NL",
        "nl.indeed.com",
        "www.glassdoor.nl",
        "Netherlands",
        "Immigration and Naturalisation Service (IND)",
        "Highly skilled migrant salary amounts",
        employer_check=False,
        listing=ListText(
            intro=(
                "The Netherlands has no priority-occupation list for IT: a highly skilled migrant "
                "or EU Blue Card needs a minimum gross monthly salary. These are the current "
                "amounts."
            ),
            code_label="Amount",
            pathway_label="Conditions",
            requirements_label="Salary basis",
        ),
        general_routes=(
            "Highly skilled migrant permit: a job offer from an IND-recognised sponsor at the "
            "minimum monthly salary (see the amounts below).",
            "EU Blue Card: a job offer at the Blue Card salary; the employer need not be a "
            "recognised sponsor.",
        ),
        has_occupation_list=False,
        currency="€",
    ),
}
