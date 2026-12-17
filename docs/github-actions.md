# GitHub Actions setup

**English** | [Español](es/github-actions.md)

[`.github/workflows/pdf-reports.yml`](../.github/workflows/pdf-reports.yml) runs in your copy of this repo:

| Trigger | Reports on | Result |
|---|---|---|
| 1st of every month, 06:00 UTC | The repository variables and `apps.txt` | PDFs as a run artifact, table in the job summary |
| **Run workflow** | The fields filled in on the form | Same |

It needs an API service account with the **Results API** role and team access to the apps.

## 1. Copy the repo

Import or fork this repo into your organization (**Use this template**, or `git clone` and push to a new repo). Private is fine.

## 2. Add the secrets

**Settings > Secrets and variables > Actions > Secrets > New repository secret**

| Secret | Value |
|---|---|
| `VERACODE_API_ID` | API ID of the service account |
| `VERACODE_API_KEY` | API key of the service account |

## 3. Choose what the schedule reports on

**Settings > Secrets and variables > Actions > Variables > New repository variable.** Set at least one selection variable, or commit an `apps.txt` (one app name per line) at the repo root.

| Variable | Example | Flag |
|---|---|---|
| `PDF_REPORT_COLLECTION` | `PCI Apps` | `--collection` |
| `PDF_REPORT_TEAM` | `Payments` | `--team` |
| `PDF_REPORT_TAG` | `pci` | `--tag` |
| `PDF_REPORT_MATCH` | `payments-*` | `--match` |
| `PDF_REPORT_PRESET` | `executive` | `--preset` |
| `PDF_REPORT_SEVERITY` | `high` | `--severity` |
| `PDF_REPORT_SCANNED_WITHIN` | `45d` | `--scanned-within` |

Example: `PDF_REPORT_COLLECTION=PCI Apps` and `PDF_REPORT_PRESET=executive` runs
`python pdf_report.py --output reports --collection "PCI Apps" --preset executive` every month.

To change the day or time, edit the `cron` line in `.github/workflows/pdf-reports.yml`.

## 4. Run it once

**Actions > Veracode PDF reports > Run workflow.** Fill in an application name, tick **Only show what would be generated** for a first check, then run it again without it.

Manual runs use only the form fields; scheduled runs use only the variables and `apps.txt`.

## 5. Get the PDFs

Open the run. The job summary lists every app with its status; the PDFs and `summary.csv` are under **Artifacts** (`veracode-pdf-reports-<run number>`), kept for 30 days.

## Troubleshooting

| What you see | Why | Fix |
|---|---|---|
| Scheduled run fails with `No applications selected` | No selection variable and no `apps.txt` | Set a variable from [step 3](#3-choose-what-the-schedule-reports-on) |
| Scheduled runs never start in the copy | Schedules are off in forks until enabled, and GitHub pauses them in public repos after 60 days without activity | **Actions** tab: enable the workflow |
| `Authentication failed (HTTP 401)` | Secret missing or wrong | Re-enter both secrets |
| No artifact on a dry run | Dry runs generate nothing | Run again without the dry-run box |
