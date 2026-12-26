from uuid import UUID

from pydantic import BaseModel


class CategoryItem(BaseModel):
    id: UUID
    name: str
    slug: str
    seek_classification_id: str
    country: str
    country_name: str
    currency: str  # symbol of the country's salaries
    immigration_body: str
    employer_check: bool  # only accredited employers' jobs are listed
    active_job_count: int
