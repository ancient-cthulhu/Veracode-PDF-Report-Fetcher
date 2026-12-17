# GitHub Actions setup

Two ways to run the tool in GitHub Actions:

| Workflow | Runs in | Trigger | Result |
|---|---|---|---|
| [Monthly report pack](#monthly-report-pack) | Your copy of this repo | 1st of every month, 06:00 UTC, plus **Run workflow** | PDFs as a run artifact, table in the job summary |
| [Report on every release](#report-on-every-release) | An application repo | GitHub release published | Policy scan, then the PDF attached to the release |

Both need an API service account with the **Results API** role and team access to the apps. The release workflow also uploads and scans, so its account needs the **Upload and Scan API** role too.

## Monthly report pack

### 1. Copy the repo

Import or fork this repo into your organization (**Use this template**, or `git clone` and push to a new repo). Private is fine.

### 2. Add the secrets

**Settings > Secrets and variables > Actions > Secrets > New repository secret**

| Secret | Value |
|---|---|
| `VERACODE_API_ID` | API ID of the service account |
| `VERACODE_API_KEY` | API key of the service account |

### 3. Choose what the schedule reports on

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

### 4. Test it

**Actions > Veracode PDF reports > Run workflow.** Fill in an application name, tick **Only show what would be generated** for a first check, then run it again without it.

Manual runs use only the form fields; scheduled runs use only the variables and `apps.txt`.

### 5. Get the PDFs

Open the run. The job summary lists every app with its status; the PDFs and `summary.csv` are under **Artifacts** (`veracode-pdf-reports-<run number>`), kept for 30 days.

## Report on every release

For an application repo that publishes GitHub releases. The PDF describes the policy scan the release just ran.

### 1. Host the script

Use your copy of this repo (see [step 1 above](#1-copy-the-repo)) and copy the **raw** URL of `pdf_report.py`:

| Host | Raw URL example |
|---|---|
| GitHub | `https://raw.githubusercontent.com/<org>/Veracode-PDF-Report-Fetcher/main/pdf_report.py` |
| GitHub Enterprise Server | `https://<host>/raw/<org>/Veracode-PDF-Report-Fetcher/main/pdf_report.py` |

> [!IMPORTANT]
> Use the raw URL, not the page URL (`.../blob/main/pdf_report.py`). The workflow stops with `did not return pdf_report.py` otherwise.

### 2. Configure the application repo

**Settings > Secrets and variables > Actions**

| Name | Kind | Value |
|---|---|---|
| `VERACODE_API_ID` | Secret | API ID |
| `VERACODE_API_KEY` | Secret | API key |
| `PDF_REPORT_FETCHER_URL` | Variable | Raw URL from step 1 |
| `PDF_REPORT_FETCHER_TOKEN` | Secret, optional | Token with read access, only if your copy is private |

### 3. Add the workflow

Copy [`examples/release-with-report.yml`](../examples/release-with-report.yml) to `.github/workflows/` in the application repo. Change only what differs for your app:

| Line | Default | Change when |
|---|---|---|
| `APP_NAME` | Repository name | Your Veracode application profile has another name |
| `Package source` step | Zips the source | Compiled languages: replace with your build and point `filepath` at its output. See Veracode's packaging guidance for your language |
| `scantimeout` | `60` minutes | Scans take longer |
| `--preset full` | Every section | Another preset suits the release audience |

### 4. What a release does

| Step | Runs when | Result |
|---|---|---|
| Veracode policy scan | Always | Scan named after the release tag. Waits up to `scantimeout` for results |
| Generate the PDF report | The scan step finished, even if it failed the policy | `--scanned-within 3h` makes sure the PDF describes this scan, not an older one |
| Attach the report | A PDF was generated | `veracode-report-<tag>.pdf` appears under the release assets |

If the scan didn't finish (upload error, timeout), the latest policy scan is older than 3 hours, the app counts as skipped, and the report step fails instead of attaching an older report.

## Troubleshooting

| What you see | Why | Fix |
|---|---|---|
| Scheduled run fails with `No applications selected` | No selection variable and no `apps.txt` | Set a variable from [step 3](#3-choose-what-the-schedule-reports-on) |
| Scheduled runs never start in the copy | Schedules are off in forks until enabled, and GitHub pauses them in public repos after 60 days without activity | **Actions** tab: enable the workflow |
| `Authentication failed (HTTP 401)` | Secret missing or wrong | Re-enter both secrets |
| `did not return pdf_report.py` | Page URL or a private copy without a token | Use the raw URL; set `PDF_REPORT_FETCHER_TOKEN` |
| Report step: `latest scan ... is older than the --scanned-within window` | The scan in this run didn't finish | Read the scan step log; raise `scantimeout` if it timed out |
| No artifact on a dry run | Dry runs generate nothing | Run again without the dry-run box |
