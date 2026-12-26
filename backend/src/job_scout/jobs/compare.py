"""One job title compared across the countries: how many open jobs, what they pay, where from."""

from typing import Any

from sqlalchemy import func, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from job_scout.categories.models import Category
from job_scout.core.countries import COUNTRIES
from job_scout.jobs.models import Job
from job_scout.jobs.schemas import CountryJobStats, CountryVisaStats, JobComparison, JobQuery
from job_scout.jobs.service import job_filters
from job_scout.jobs.titles import core_words, has_word


async def compare_job(
    session: AsyncSession, title: str, filters: dict[str, Any] | None = None
) -> JobComparison:
    """Open jobs whose title has every word of `title` (level words aside), per country."""
    wanted = sorted(set(core_words(title)))
    # shortcut: every word must appear (so a long title finds few jobs); loosen to "most words"
    # if people search with full ad titles.
    matches = [
        Category.enabled.is_(True),
        *(has_word(word) for word in wanted),
        *job_filters(JobQuery(status="all", **(filters or {}))),
    ]
    base = (
        select(
            Category.country,
            Job.source,
            func.count(),
            func.count(Job.annual_salary_min),
            func.count().filter(Job.visa_sponsor.is_(True)),
        )
        .join(Category, Category.id == Job.category_id)
        .where(Job.is_active.is_(True), *matches)
        .group_by(Category.country, Job.source)
    )
    salaries = (
        select(
            Category.country,
            func.percentile_cont(0.5).within_group(Job.annual_salary_min),
            func.percentile_cont(0.5).within_group(Job.annual_salary_max),
        )
        .join(Category, Category.id == Job.category_id)
        .where(Job.is_active.is_(True), Job.annual_salary_min.is_not(None), *matches)
        .group_by(Category.country)
    )
    by_source: dict[str, dict[str, int]] = {}
    totals: dict[str, list[int]] = {}  # per country: open jobs, with salary, sponsored
    for country, source, count, with_salary, sponsored in (await session.execute(base)).all():
        by_source.setdefault(country, {})[source] = count
        total = totals.setdefault(country, [0, 0, 0])
        total[0] += count
        total[1] += with_salary
        total[2] += sponsored
    medians = {
        country: (round(low), round(high))
        for country, low, high in (await session.execute(salaries)).all()
    }
    by_seniority: dict[str, dict[str, int]] = {}
    for country, level, count in (
        await session.execute(
            select(Category.country, Job.seniority, func.count())
            .join(Category, Category.id == Job.category_id)
            .where(Job.is_active.is_(True), *matches)
            .group_by(Category.country, Job.seniority)
        )
    ).all():
        by_seniority.setdefault(country, {})[level] = count
    # A job can list several arrangements, so these count mentions; jobs with none are "Not listed".
    arrangements = (
        func.jsonb_array_elements_text(Job.work_arrangements).table_valued("value").lateral()
    )
    by_arrangement: dict[str, dict[str, int]] = {}
    for country, arrangement, count in (
        await session.execute(
            select(Category.country, arrangements.c.value, func.count())
            .select_from(Job)
            .join(Category, Category.id == Job.category_id)
            .join(arrangements, true())
            .where(Job.is_active.is_(True), *matches)
            .group_by(Category.country, arrangements.c.value)
        )
    ).all():
        by_arrangement.setdefault(country, {})[arrangement] = count
    for country, count in (
        await session.execute(
            select(Category.country, func.count())
            .select_from(Job)
            .join(Category, Category.id == Job.category_id)
            .where(
                Job.is_active.is_(True),
                func.jsonb_array_length(Job.work_arrangements) == 0,
                *matches,
            )
            .group_by(Category.country)
        )
    ).all():
        by_arrangement.setdefault(country, {})["Not listed"] = count
    experience = {
        country: round(years, 1)
        for country, years in (
            await session.execute(
                select(Category.country, func.percentile_cont(0.5).within_group(Job.required_years))
                .select_from(Job)
                .join(Category, Category.id == Job.category_id)
                .where(Job.is_active.is_(True), Job.required_years.is_not(None), *matches)
                .group_by(Category.country)
            )
        ).all()
    }
    return JobComparison(
        title=title,
        countries=[
            CountryJobStats(
                country=code,
                country_name=country.name,
                currency=country.currency,
                open_jobs=totals.get(code, [0, 0, 0])[0],
                with_salary=totals.get(code, [0, 0, 0])[1],
                visa_sponsor=totals.get(code, [0, 0, 0])[2],
                median_salary_min=medians[code][0] if code in medians else None,
                median_salary_max=medians[code][1] if code in medians else None,
                by_source=dict(sorted(by_source.get(code, {}).items())),
                by_seniority=by_seniority.get(code, {}),
                by_arrangement=by_arrangement.get(code, {}),
                median_required_years=experience.get(code),
            )
            for code, country in COUNTRIES.items()
        ],
    )


async def visa_by_country(session: AsyncSession) -> list[CountryVisaStats]:
    """Open jobs and how many of them offer visa sponsorship, in every country."""
    rows = {
        country: (total, sponsored)
        for country, total, sponsored in (
            await session.execute(
                select(
                    Category.country, func.count(), func.count().filter(Job.visa_sponsor.is_(True))
                )
                .join(Category, Category.id == Job.category_id)
                .where(Job.is_active.is_(True), Category.enabled.is_(True))
                .group_by(Category.country)
            )
        ).all()
    }
    return [
        CountryVisaStats(
            country=code,
            country_name=country.name,
            open_jobs=rows.get(code, (0, 0))[0],
            visa_sponsor=rows.get(code, (0, 0))[1],
        )
        for code, country in COUNTRIES.items()
    ]
