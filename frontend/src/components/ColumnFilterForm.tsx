import { useState } from "react";
import {
  Box,
  Button,
  Checkbox,
  FormControlLabel,
  FormGroup,
  Radio,
  RadioGroup,
  TextField,
  Typography,
} from "@mui/material";
import { sourceLabel } from "../api/client";
import {
  FIELD_LABELS,
  clearFilter,
  isFilterActive,
  type FilterField,
} from "../api/jobFilterFields";
import { OPTIONS } from "../api/jobParams";
import { SENIORITY_LABELS, SENIORITY_ORDER } from "../api/labels";
import { useCountry } from "../country/CountryContext";
import DebouncedField from "./DebouncedField";
import { useJobTable } from "./JobTableContext";

/** The filter controls for one column, shown inside that column's menu. */
export default function ColumnFilterForm({ field }: { field: FilterField }) {
  const { params, facets, update } = useJobTable();
  const { currency } = useCountry();
  const [resetCount, setResetCount] = useState(0); // remounts the text boxes after "Clear filter"
  const active = isFilterActive(params, field);

  function toggle(key: "arrangement" | "work_type" | "seniority", option: string) {
    const current = params[key];
    update({
      [key]: current.includes(option)
        ? current.filter((value) => value !== option)
        : [...current, option],
    });
  }

  function checklist(
    key: "arrangement" | "work_type" | "seniority",
    options: string[],
    labels: Partial<Record<string, string>> = {},
  ) {
    return (
      <FormGroup>
        {options.map((option) => (
          <FormControlLabel
            key={option}
            label={labels[option] ?? option}
            control={
              <Checkbox
                size="small"
                checked={params[key].includes(option)}
                onChange={() => toggle(key, option)}
              />
            }
          />
        ))}
      </FormGroup>
    );
  }

  // The category's values, plus any already chosen that it no longer has.
  function known(key: "arrangement" | "work_type", values: string[] = []) {
    return [...new Set([...values, ...params[key]])].sort();
  }

  function radios(
    key: "status" | "source" | "visa" | "salary",
    options: Record<string, string>,
  ) {
    return (
      <RadioGroup
        value={params[key]}
        onChange={(event) => update({ [key]: event.target.value })}
      >
        {Object.entries(options).map(([value, label]) => (
          <FormControlLabel
            key={value}
            value={value}
            label={label}
            control={<Radio size="small" />}
          />
        ))}
      </RadioGroup>
    );
  }

  let control;
  switch (field) {
    case "position":
    case "company":
    case "location":
      control = (
        <DebouncedField
          key={resetCount}
          autoFocus
          label={`${FIELD_LABELS[field]} ${field === "position" ? "has words" : "contains"}`}
          value={params[field]}
          onCommit={(value) => update({ [field]: value })}
        />
      );
      break;
    case "status":
      control = radios("status", OPTIONS.status);
      break;
    case "source":
      // The category's sources, plus one already chosen that it no longer has.
      control = radios("source", {
        "": "All sources",
        ...Object.fromEntries(
          [...new Set([...(facets?.sources ?? []), params.source])]
            .filter(Boolean)
            .map((source) => [source, sourceLabel(source)]),
        ),
      });
      break;
    case "visa":
      control = radios("visa", OPTIONS.visa);
      break;
    case "arrangement":
      control = checklist("arrangement", known("arrangement", facets?.arrangements));
      break;
    case "work_type":
      control = checklist("work_type", known("work_type", facets?.work_types));
      break;
    case "seniority":
      control = checklist("seniority", [...SENIORITY_ORDER], SENIORITY_LABELS);
      break;
    case "salary":
      control = (
        <>
          {radios("salary", OPTIONS.salary)}
          <Box sx={{ mt: 1 }}>
            <DebouncedField
              key={resetCount}
              type="number"
              label={`Min salary (${currency}/yr)`}
              value={params.min_salary}
              onCommit={(value) => update({ min_salary: value })}
            />
          </Box>
        </>
      );
      break;
    case "listed":
      control = (
        <Box sx={{ display: "grid", gap: 1.25 }}>
          <TextField
            size="small"
            type="date"
            label="Listed from"
            value={params.listed_from}
            onChange={(event) => update({ listed_from: event.target.value })}
            slotProps={{ inputLabel: { shrink: true } }}
          />
          <TextField
            size="small"
            type="date"
            label="Listed to"
            value={params.listed_to}
            onChange={(event) => update({ listed_to: event.target.value })}
            slotProps={{ inputLabel: { shrink: true } }}
          />
        </Box>
      );
      break;
    default:
      control = field satisfies never; // a new field needs a control
  }

  return (
    <Box
      // The menu list treats typed letters and Tab as navigation; keep them for the inputs (Escape still closes).
      onKeyDown={(event) => {
        if (event.key !== "Escape") event.stopPropagation();
      }}
      sx={{ px: 2, py: 1.25, width: 270 }}
    >
      <Typography
        variant="overline"
        color="text.secondary"
        sx={{ fontWeight: 700 }}
      >
        Filter
      </Typography>
      <Box sx={{ mt: 0.5 }}>{control}</Box>
      {active && (
        <Button
          size="small"
          sx={{ mt: 1 }}
          onClick={() => {
            update(clearFilter(field));
            setResetCount((count) => count + 1);
          }}
        >
          Clear filter
        </Button>
      )}
    </Box>
  );
}
