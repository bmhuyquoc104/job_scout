from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class GreenListRoleItem(BaseModel):
    id: UUID
    title: str
    anzsco_code: str
    industry: str
    amount: str | None  # only for a pay rule
    tier: int | None
    # Australia: the official lists the role is on; empty for NZ.
    lists: list[str]
    pathway: str
    requirements: str
    engineering_degrees: str
    note: str
    # Set when this role moved between tiers; shows the tier it came from and when.
    tier_changed_from: int | None = None
    tier_changed_at: datetime | None = None


class ListLabels(BaseModel):
    """How to read a country's list."""

    model_config = ConfigDict(from_attributes=True)

    intro: str
    code_label: str
    pathway_label: str
    requirements_label: str
    tiered: bool
    default_filter: str


class GreenListResponse(BaseModel):
    country: str
    list_name: str
    source_name: str
    labels: ListLabels
    # Roles per official list (Australia); empty for NZ, which has tiers.
    list_counts: dict[str, int]
    synced_at: datetime | None
    tier_1: int
    tier_2: int
    total: int
    roles: list[GreenListRoleItem]
    # Salary thresholds: not occupations, so not in `roles` or the counts.
    pay_rules: list[GreenListRoleItem]


class GreenListChange(BaseModel):
    occurred_at: datetime
    event_type: str
    role_id: UUID
    title: str
    anzsco_code: str
    industry: str
    pay_rule: bool
    amount: str | None  # only for a pay rule
    # Only for tier changes: the tier the role came from.
    from_tier: int | None = None
    # Only for amount changes: the salary threshold before and after.
    from_amount: str | None = None
    to_amount: str | None = None
    # The tier the role has (for a tier change: the tier it moved to); None without tiers.
    tier: int | None


class GreenListChangesResponse(BaseModel):
    changes: list[GreenListChange]


class RouteRole(BaseModel):
    title: str
    code: str  # the country's occupation code (ANZSCO, NOC); empty for a pay rule
    amount: str | None  # only for a pay rule
    tier: int | None
    lists: list[str]
    pathway: str
    requirements: str  # for a pay rule, what its amount means (period, conditions)


class CountryRoutes(BaseModel):
    country: str
    country_name: str
    list_name: str
    # Routes that apply to any job, then the roles on the country's list that match the title.
    general_routes: list[str]
    roles: list[RouteRole]
    # Salary thresholds, which apply to any job.
    pay_rules: list[RouteRole]
    # The country has salary thresholds and no occupation list to match against.
    salary_only: bool


class RoutesResponse(BaseModel):
    title: str
    countries: list[CountryRoutes]
