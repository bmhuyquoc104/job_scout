from collections import Counter

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from job_scout.core.countries import COUNTRIES
from job_scout.green_list.models import GreenListEvent, GreenListEventType, GreenListRole
from job_scout.green_list.routes import matching_roles
from job_scout.green_list.schemas import (
    CountryRoutes,
    GreenListChange,
    GreenListChangesResponse,
    GreenListResponse,
    GreenListRoleItem,
    ListLabels,
    RouteRole,
    RoutesResponse,
)

_MAX_CHANGES = 500


async def get_green_list(session: AsyncSession, country: str) -> GreenListResponse:
    """A country's roles on the list now, with tier or list counts and any recent tier move."""
    roles = (
        await session.scalars(
            select(GreenListRole)
            .where(GreenListRole.is_active.is_(True), GreenListRole.country == country)
            .order_by(GreenListRole.title)
        )
    ).all()
    pay_rules = [role for role in roles if role.is_pay_rule]
    roles = [role for role in roles if not role.is_pay_rule]
    # Oldest first, so the last tier change per role wins.
    moves = await session.execute(
        select(GreenListEvent.role_id, GreenListEvent.occurred_at, GreenListEvent.details)
        .join(GreenListRole, GreenListRole.id == GreenListEvent.role_id)
        .where(
            GreenListEvent.event_type == GreenListEventType.TIER_CHANGED,
            GreenListRole.country == country,
        )
        .order_by(GreenListEvent.occurred_at)
    )
    latest_move = {role_id: (at, details["from_tier"]) for role_id, at, details in moves}
    items = [
        GreenListRoleItem.model_validate(role, from_attributes=True).model_copy(
            update={
                "tier_changed_from": latest_move[role.id][1] if role.id in latest_move else None,
                "tier_changed_at": latest_move[role.id][0] if role.id in latest_move else None,
            }
        )
        for role in roles
    ]
    return GreenListResponse(
        country=country,
        list_name=COUNTRIES[country].occupation_list_name,
        source_name=COUNTRIES[country].immigration_body,
        labels=ListLabels.model_validate(COUNTRIES[country].listing),
        list_counts=dict(Counter(name for role in roles for name in role.lists)),
        synced_at=max((role.last_seen_at for role in [*roles, *pay_rules]), default=None),
        tier_1=sum(role.tier == 1 for role in roles),
        tier_2=sum(role.tier == 2 for role in roles),
        total=len(roles),
        roles=items,
        pay_rules=[
            GreenListRoleItem.model_validate(rule, from_attributes=True) for rule in pay_rules
        ],
    )


async def get_changes(session: AsyncSession, days: int, country: str) -> GreenListChangesResponse:
    rows = (
        await session.execute(
            select(GreenListEvent, GreenListRole)
            .join(GreenListRole, GreenListRole.id == GreenListEvent.role_id)
            .where(
                GreenListEvent.occurred_at >= func.now() - func.make_interval(0, 0, 0, days),
                GreenListRole.country == country,
            )
            .order_by(GreenListEvent.occurred_at.desc(), GreenListRole.title)
            .limit(_MAX_CHANGES)
        )
    ).all()
    return GreenListChangesResponse(
        changes=[
            GreenListChange(
                occurred_at=event.occurred_at,
                event_type=event.event_type,
                role_id=role.id,
                title=role.title,
                anzsco_code=role.anzsco_code,
                industry=role.industry,
                pay_rule=role.is_pay_rule,
                amount=role.amount,
                from_tier=(event.details or {}).get("from_tier"),
                from_amount=(event.details or {}).get("from_amount"),
                to_amount=(event.details or {}).get("to_amount"),
                tier=(event.details or {}).get("to_tier", role.tier),
            )
            for event, role in rows
        ]
    )


def _route_role(role: GreenListRole) -> RouteRole:
    return RouteRole(
        title=role.title,
        code=role.anzsco_code,
        amount=role.amount,
        tier=role.tier,
        lists=role.lists,
        pathway=role.pathway,
        requirements=role.requirements,
    )


async def get_routes(session: AsyncSession, title: str) -> RoutesResponse:
    """For one job title, every country's immigration routes: general ones and matching roles."""
    roles = (
        await session.scalars(select(GreenListRole).where(GreenListRole.is_active.is_(True)))
    ).all()
    countries = []
    for code, country in COUNTRIES.items():
        own = [role for role in roles if role.country == code]
        pay_rules = sorted((r for r in own if r.is_pay_rule), key=lambda r: r.title)
        countries.append(
            CountryRoutes(
                country=code,
                country_name=country.name,
                list_name=country.occupation_list_name,
                general_routes=list(country.general_routes),
                roles=[_route_role(role) for role in matching_roles(title, own)],
                pay_rules=[_route_role(role) for role in pay_rules],
                salary_only=not country.has_occupation_list,
            )
        )
    return RoutesResponse(title=title, countries=countries)


async def get_titles(session: AsyncSession) -> list[str]:
    """Every role title on any country's list, once (ignoring case), for a picker."""
    titles = await session.scalars(
        select(GreenListRole.title).where(
            GreenListRole.is_active.is_(True),
            ~GreenListRole.is_pay_rule,
        )
    )
    unique: dict[str, str] = {}
    for title in titles:  # of two spellings differing in case, keep the capitalised one
        unique[title.lower()] = min(title, unique.get(title.lower(), title))
    return sorted(unique.values(), key=str.lower)
