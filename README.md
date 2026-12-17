# Veracode PDF Report Fetcher

**English** | [Español](README.es.md)

> **Community tool.** Not an official Veracode product and not covered by Veracode Technical Support. Use it at your own discretion.

Downloads Veracode Custom PDF reports for one or many application profiles, from interactive menus or one command in CI. How it works: [docs/how-it-works.md](docs/how-it-works.md). GitHub Actions setup: [docs/github-actions.md](docs/github-actions.md).

## Why use it

- **Built on the Veracode Custom PDF REST API**: the same report sections you can pick under **Download > Customizable Report** on the Results page, with SCA findings included alongside static, dynamic and manual results.
- **Many reports in one run**: pick apps by name, apps file, collection, name pattern, team, business unit or tag. Up to 10 reports generate at the same time.
- **Presets instead of 14 section switches**: `full`, `executive`, `developer`, `mitigations`, then `--include` / `--exclude` single sections.
- **Menus show you the command**: interactive mode ends by printing the same run as flags, ready to paste into a script or pipeline.
- **CI-ready**: no prompts when flags are given, a `summary.csv` per run, a job summary on GitHub Actions, and exit codes that fail the job only when a report you asked for is missing.

## Install

```bash
pip install -r requirements.txt    # requests, veracode-api-signing. Python 3.9+
```

## Credentials

```bash
export VERACODE_API_ID=<your API ID>
export VERACODE_API_KEY=<your API key>
```

Or use `~/.veracode/credentials` (`[default]` profile; `VERACODE_API_PROFILE` picks another one). `VERACODE_API_KEY_ID` / `VERACODE_API_KEY_SECRET` are also accepted.

| Account | Needs |
|---|---|
| API service account (recommended for CI) | **Results API** role |
| User account | **Executive**, **Reviewer** or **Security Lead** role |
| Both | Team access to each application (API users not assigned to a team see every application), and at least one published policy scan |

The tool signs requests with HMAC API credentials (OAuth client credentials aren't supported). The region (US or EU) comes from your API credentials. The Custom PDF API isn't available in the US Federal region.

## Examples

```bash
# Interactive: pick apps, pick a preset, switch sections on/off
python pdf_report.py

# One app, every section
python pdf_report.py --app "Payments API"

# Leadership pack for a collection, high and very high findings only
python pdf_report.py --collection "PCI Apps" --preset executive --severity high

# Every app of a team that was scanned in the last 90 days, preview first
python pdf_report.py --team Payments --scanned-within 90d --dry-run
python pdf_report.py --team Payments --scanned-within 90d

# Apps listed in a file (one name per line, # for comments) into a fixed folder
python pdf_report.py --apps-file apps.txt --output reports

# Name pattern plus a tag filter: only "payments-*" apps tagged pci
python pdf_report.py --match "payments-*" --tag pci

# Developer report with every finding, not only the ones that affect policy
python pdf_report.py --app "Payments API" --preset developer --all-findings

# Executive preset plus the mitigation tables, without the findings list
python pdf_report.py --app "Payments API" --preset executive --include approved-mitigations,proposed-mitigations --exclude findings-summary

# Static and SCA results only, report dates in New York time
python pdf_report.py --app "Payments API" --scan-types static,sca --timezone America/New_York

# Show every section and preset
python pdf_report.py --list-sections
```

Sample run against the local test server (`--collection "PCI Apps" --preset executive --output reports`; real reports are larger than these test files):

```text
Collection 'PCI Apps': 3 application(s)
Generating 2 report(s), 4 at a time...
[1/2] payments-api: submitted (static,sca)
[2/2] payments-web: submitted (static,dynamic,sca)
[1/2] payments-api: saved payments-api.pdf (2 KB)
[2/2] payments-web: saved payments-web.pdf (2 KB)

Summary: 2 generated, 1 skipped
  SKIPPED  payments-batch  no published policy scan

Reports: reports
Summary: reports/summary.csv
```

The end of an interactive session:

```text
2 report(s) to generate
  + payments-api
  + payments-web
Output folder [pdf_reports/2026-12-16_224455]: reports

Same run without menus (for scripts and CI):
  python pdf_report.py --app payments-api --app payments-web --preset executive --include changes --output reports

Generate 2 report(s) now? (Y/n):
```

## Picking applications

| Kind | Flags | Rule |
|---|---|---|
| Sources | `--app`, `--apps-file`, `--collection`, `--match` | Each adds apps. Combine freely. |
| Filters | `--team`, `--business-unit`, `--tag` | Narrow the sources. A filter matches any of its values. Different filters must all match. Used alone, they pick from every app you can see. |
| Freshness | `--scanned-within` | Skips apps whose latest published policy scan is older than the window. |

Names match case-insensitively. `--match` uses `*` and `?` wildcards. Apps with no published policy scan are skipped (except with `--sca-only`). In the interactive menus every choice adds apps: picking two apps and then a team gives those two apps plus the team's apps.

## Report content

| Preset | Sections |
|---|---|
| `full` (default) | Every section below |
| `executive` | summary, policy, findings-summary |
| `developer` | findings-summary, findings-details, flaw-categories, sca-details, changes |
| `mitigations` | summary, policy, proposed-mitigations, approved-mitigations, rejected-mitigations |

| Section | In the PDF |
|---|---|
| `summary` | Executive summary |
| `policy` | Policy evaluation |
| `findings-summary` | Summary list of findings |
| `findings-details` | Details for each finding |
| `flaw-categories` | Veracode flaw category descriptions |
| `sca-details` | SCA vulnerability details (only with SCA results) |
| `changes` | Scan configuration changes since the last scan |
| `static-details` | Static scan configuration (only with static results) |
| `dynamic-details` | Dynamic scan configuration (only with dynamic results) |
| `pentest` | Manual penetration test summary (only with manual results) |
| `proposed-mitigations` | Findings with proposed mitigations |
| `approved-mitigations` | Findings with approved mitigations |
| `rejected-mitigations` | Findings with rejected mitigations |
| `methodology` | Veracode methodology |

**Scan types:** by default each report covers every scan type the app has published (static, dynamic, manual) plus SCA when the profile has SCA results. Sections for a scan type the report doesn't cover are switched off for that app.

## Flags

| Flag | Effect |
|---|---|
| `--app`, `-a NAME` | Application profile name. Repeatable. |
| `--apps-file FILE` | One application name per line. Blank lines and `#` lines are ignored. UTF-8, UTF-16 or Windows-1252. |
| `--collection`, `-c NAME` | Every application in the collection. Repeatable. |
| `--match`, `-m PATTERN` | Application names matching the pattern. Repeatable. |
| `--team NAME` | Only apps assigned to the team. Repeatable or comma-separated. |
| `--business-unit NAME` | Only apps in the business unit. Repeatable. |
| `--tag TAG` | Only apps with the tag. Repeatable or comma-separated. |
| `--scanned-within AGE` | Only apps whose latest published scan is newer than `AGE`: `30m`, `12h`, `90d`. |
| `--preset`, `-p NAME` | Starting set of sections. Default `full`. |
| `--include SECTIONS` | Add sections to the preset. Comma-separated. |
| `--exclude SECTIONS` | Remove sections from the preset. Comma-separated. |
| `--severity`, `-s LEVEL` | Lowest severity to include: `all` (default), `very-high`, `high`, `medium`, `low`, `very-low`. |
| `--scan-types TYPES` | `auto` (default) or a list of `static`, `dynamic`, `manual`, `sca`. |
| `--all-findings` | List every finding instead of only findings that affect policy. |
| `--sca-only` | SCA-only report (Veracode's standalone SCA mode). |
| `--timezone ZONE` | Time zone for dates in the report, e.g. `Europe/Berlin`. Default: `TZ` env var, else UTC. |
| `--list-sections` | Print sections and presets, then exit. |
| `--output`, `-o DIR` | Folder for the PDFs and `summary.csv`. Default `pdf_reports/<date_time>/`. |
| `--region`, `-r` | `auto` (default, from the credentials), `us` or `eu`. |
| `--parallel N` | Reports generated at the same time, 1-10. Default 4. |
| `--timeout MIN` | Minutes to wait for each report, 1-240. Default 30. |
| `--dry-run` | Resolve apps and print scan types and sections per app. Generates nothing, writes nothing. |
| `--interactive`, `-i` | Open the menus even when flags are given. The menus replace selection and content flags; `--output`, `--timezone`, `--parallel` and `--timeout` still apply. |
| `--quiet`, `-q` | Print only saved files, failures and the summary. |
| `--version` | Print the version. |

With no selection flags, the tool opens the menus when run in a terminal and exits with code 2 otherwise, so a pipeline never waits for input.

## Output

```text
reports/
├── payments-api.pdf
├── payments-web.pdf
└── summary.csv
```

- **PDFs** are named after the application (characters other than letters, digits, `.`, `_`, `-` become `_`; Windows device names such as `CON` get a leading `_`). Two apps that clean up to the same name get `_<app id>` added. Existing files with the same name are replaced.
- **`summary.csv`**: `app, status, file, scan_types, request_id, seconds, detail`, failures first. Status is `GENERATED`, `SKIPPED` or `FAILED`. Values starting with `=`, `+`, `-` or `@` get a leading `'` so spreadsheets don't run them as formulas.
- **GitHub Actions**: the same table goes to the job summary.
- A report is written only after it downloads completely and starts with `%PDF-`. Partial downloads are deleted.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Every report was generated. Apps skipped from a collection, pattern or filter don't count. |
| `1` | At least one report failed, or an app named with `--app` / `--apps-file` got no report (not found, no published scan, outside `--scanned-within`). |
| `2` | Nothing could run: missing or rejected credentials (HTTP 401), Federal region, bad flags, collection not found, no apps matched. |
| `130` | Interrupted. `summary.csv` is still written. |

## CI

[`.github/workflows/pdf-reports.yml`](.github/workflows/pdf-reports.yml) runs in your copy of this repo: a monthly report pack on a schedule, plus a **Run workflow** form for one-off runs. PDFs are uploaded as a run artifact and listed in the job summary. Setup: [docs/github-actions.md](docs/github-actions.md).

Any other pipeline runs the same command; the exit codes above decide whether the job fails.

## Limitations

- **Policy scans only.** The Custom PDF API reports on the application's latest published policy scan. Sandbox scans and older builds can't be selected.
- **One PDF per application.** Collections produce one file per app, not a merged document.
- **US and EU regions only.**
- **Veracode builds each report asynchronously.** The wait depends on the application; raise `--timeout` if reports time out.
- **The download link expires**, so each report downloads as soon as it's ready. A failed download gets one retry with a fresh link.

## Troubleshooting

| Message | Fix |
|---|---|
| `Veracode API credentials are missing or malformed` | Set `VERACODE_API_ID` and `VERACODE_API_KEY`, or check `~/.veracode/credentials`. |
| `Authentication failed (HTTP 401)` | Wrong or expired ID/key, OAuth client credentials instead of HMAC, or `--region` set to the other region. Use HMAC API credentials and leave `--region` on `auto`. |
| `HTTP 403 ... needs the Results API role` | Add the role listed under [Credentials](#credentials), and team access to the app. |
| `application not found or no access` | Check the spelling, or give the account team access to the app. |
| `no published policy scan` | Run and publish a policy scan for the app. |
| `latest scan ... is older than the --scanned-within window` | The app wasn't scanned recently enough. Widen the window or rescan. |
| `report not ready after 30 min` | Raise `--timeout`. The request ID is in `summary.csv`. |
| `Veracode reported report status ERROR` | Retry later. If it repeats, send the request ID from `summary.csv` to Veracode Support. |
| `No applications selected` (in CI) | Add `--app`, `--collection`, `--match`, `--team`, `--business-unit` or `--tag`. |
| `Collection not found or not visible to this account` | Check the collection name and that the account can see it. |
