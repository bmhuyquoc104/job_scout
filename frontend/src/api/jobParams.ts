import { SOURCE_LABELS, type JobSource, type JobStatus } from "./client";
import type { operations } from "./schema";

// The values come from the backend's schema, so a new one fails the build until it is listed here.
type Query = NonNullable<
  operations["get_category_jobs_api_categories__category_id__jobs_get"]["parameters"]["query"]
>;
export type SortKey = NonNullable<Query["sort"]>;
export type SortOrder = NonNullable<Query["order"]>;
export type SalaryFilter = NonNullable<Query["salary"]>;
export type VisaFilter = NonNullable<Query["visa"]>;

/** The choices of the single-pick filters: the URL accepts these and the form lists them. */
export const OPTIONS: {
  status: Record<JobStatus, string>;
  salary: Record<SalaryFilter, string>;
  visa: Record<VisaFilter, string>;
} = {
  status: { all: "All", open: "Open", closed: "Closed" },
  salary: { any: "Any", listed: "Has a figure", unlisted: "No figure" },
  visa: { any: "Any", offered: "Offered", not_mentioned: "Not mentioned" },
};

/** Everything that shapes the jobs table. It lives in the URL, so views can be shared and bookmarked. */
export interface JobParams {
  status: JobStatus;
  /** "" = every source. */
  source: JobSource | "";
  sort: SortKey;
  order: SortOrder;
  position: string;
  company: string;
  location: string;
  arrangement: string[];
  work_type: string[];
  seniority: string[];
  salary: SalaryFilter;
  min_salary: string;
  visa: VisaFilter;
  listed_from: string;
  listed_to: string;
  offset: number;
}

export const PAGE_SIZE = 50;

export const DEFAULT_PARAMS: JobParams = {
  status: "all",
  source: "",
  sort: "listed",
  order: "desc",
  position: "",
  company: "",
  location: "",
  arrangement: [],
  work_type: [],
  seniority: [],
  salary: "any",
  min_salary: "",
  visa: "any",
  listed_from: "",
  listed_to: "",
  offset: 0,
};

const SORT_KEYS: Record<SortKey, true> = {
  position: true,
  company: true,
  location: true,
  arrangement: true,
  work_type: true,
  status: true,
  salary: true,
  listed: true,
  source: true,
  visa: true,
};
const ORDERS: Record<SortOrder, true> = { asc: true, desc: true };

const keys = <T extends string>(record: Record<T, unknown>) => Object.keys(record) as T[];

function pick<T extends string>(value: string | null, allowed: readonly T[], fallback: T): T {
  return allowed.includes(value as T) ? (value as T) : fallback;
}

export function parseParams(search: URLSearchParams): JobParams {
  return {
    status: pick(search.get("status"), keys(OPTIONS.status), DEFAULT_PARAMS.status),
    source: pick(search.get("source"), ["", ...Object.keys(SOURCE_LABELS)] as (JobSource | "")[], DEFAULT_PARAMS.source),
    sort: pick(search.get("sort"), keys(SORT_KEYS), DEFAULT_PARAMS.sort),
    order: pick(search.get("order"), keys(ORDERS), DEFAULT_PARAMS.order),
    position: search.get("position") ?? "",
    company: search.get("company") ?? "",
    location: search.get("location") ?? "",
    arrangement: search.getAll("arrangement"),
    work_type: search.getAll("work_type"),
    seniority: search.getAll("seniority"),
    salary: pick(search.get("salary"), keys(OPTIONS.salary), DEFAULT_PARAMS.salary),
    // The backend rejects anything but a whole number.
    min_salary: /^\d+$/.test(search.get("min_salary") ?? "") ? search.get("min_salary")! : "",
    visa: pick(search.get("visa"), keys(OPTIONS.visa), DEFAULT_PARAMS.visa),
    listed_from: search.get("listed_from") ?? "",
    listed_to: search.get("listed_to") ?? "",
    offset: Math.max(0, Number(search.get("offset")) || 0),
  };
}

/** Only values that differ from the defaults are written, which keeps URLs short. */
export function toSearchParams(params: JobParams): URLSearchParams {
  const search = new URLSearchParams();
  for (const key of Object.keys(DEFAULT_PARAMS) as (keyof JobParams)[]) {
    const value = params[key];
    if (Array.isArray(value)) value.forEach((item) => search.append(key, item));
    else if (value !== DEFAULT_PARAMS[key]) search.set(key, String(value));
  }
  return search;
}

export function toApiQuery(params: JobParams): string {
  const search = toSearchParams(params);
  search.set("limit", String(PAGE_SIZE));
  return search.toString();
}
