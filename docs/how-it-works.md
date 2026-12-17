# How it works

**English** | [Español](es/how-it-works.md)

## Pipeline

| Step | API call | What happens |
|---|---|---|
| 1. Resolve apps | `GET /appsec/v1/applications` (and `/appsec/v1/collections`, `.../assets` for `--collection`) | Names become numeric app IDs. Filters, freshness and skip rules run on the profile data. |
| 2. Submit | `POST /report/pdf` | One request per app with `app_id`, scan types, severity and the section switches. Veracode returns a `request_id`. |
| 3. Poll | `GET /report/pdf/{request_id}` | Every 5 s, slowing to every 30 s, until `COMPLETE`, `ERROR`, `CANCELLED` or `--timeout`. |
| 4. Download | `downloadUrl` from the poll | Downloaded at once (the link expires), checked for `%PDF-`, then moved into place. |
| 5. Summarize | none | `summary.csv`, console summary, GitHub job summary when `GITHUB_STEP_SUMMARY` is set. |

Steps 2-4 run for up to `--parallel` apps at a time (default 4).

## Skip rules

An app is skipped, with the reason in `summary.csv`, when:

| Reason | Cause |
|---|---|
| `application not found or no access` | No profile with that exact name (case-insensitive) is visible to the account. |
| `no published policy scan` | The profile lists scans, none with a published status (not checked with `--sca-only`). |
| `not in team ...` / `not in business unit ...` / `no tag ...` | Outside the filters. |
| `latest scan ... is older than the --scanned-within window` | Latest published scan date on the profile is outside the window. |
| `no scan date on the app profile` | `--scanned-within` is set and the profile has no scan date. |
| `none of the chosen sections apply to this app's scan types` | Every chosen section is tied to a scan type the report doesn't cover, e.g. only `pentest` for an app without manual results. |
| `application has no numeric id in the API response` | The Applications API returned the profile without the numeric `id` the Custom PDF API needs. |

A skipped app fails the run (exit 1) only when you named it with `--app` or `--apps-file`.

## Scan types

`--scan-types auto` (default) reads the profile's `scans` list:

| Profile shows | Report gets |
|---|---|
| Published static scan | `Static` |
| Published dynamic scan | `Dynamic` |
| Published manual scan | `Manual` |
| Published SCA scan, or a published static scan with SCA enabled on the profile | `SCA` |

Without an explicit list, the API itself defaults to `Static` only, so SCA results would be left out. `--dry-run` shows the scan types chosen for each app and why.

Sections tied to a scan type (`static-details`, `dynamic-details`, `pentest`, `sca-details`) are switched off when the report doesn't cover that type.

## Request payload

`python pdf_report.py --app payments-web --preset executive --include changes` sends:

```json
{
  "app_id": 102,
  "scan_types": ["Static", "Dynamic", "SCA"],
  "findings_severity_level": "all",
  "findings_impacting_policy": true,
  "executive_summary": true,
  "policy_evaluation": true,
  "findings_summary": true,
  "findings_details": false,
  "flaw_category_details": false,
  "sca_vulnerability_details": false,
  "changes_from_last_scan": true,
  "static_scan_details": false,
  "dynamic_scan_details": false,
  "penetration_test_summary": false,
  "proposed_mitigated_findings": false,
  "approved_mitigated_findings": false,
  "rejected_mitigated_findings": false,
  "veracode_methodology": false,
  "sca_standalone": false
}
```

Every switch is sent explicitly, so the report never depends on API defaults. `--all-findings` sets `findings_impacting_policy` to `false`. `--timezone` adds the `X-Timezone-Zoneid` header.

## Reliability

- **Rate limit:** 400 requests per minute shared by all workers, below Veracode's 500 per minute.
- **Retries:** HTTP 429 (honouring `Retry-After`), 500, 502, 503, 504 and network errors, up to 5 times with backoff. Each retry is signed again, because a replayed HMAC header is rejected.
- **HTTP 401** stops the run (exit 2): every other request would fail the same way.
- **Ctrl+C** stops polling, marks unfinished apps `interrupted` and still writes `summary.csv`.
- **Credentials** are never printed. Errors about malformed keys use a fixed message.

## Region

`--region auto` reads the prefix of the API ID: no prefix or a global prefix means US (`api.veracode.com`), an EU prefix means EU (`api.veracode.eu`), a Federal prefix stops with exit 2, since the Custom PDF API isn't available there. `VERACODE_API_BASE_URL` overrides the host, for example to go through a proxy.

## Choosing flags

| Goal | Flags |
|---|---|
| Monthly pack for leadership | `--collection "<name>" --preset executive --severity high` |
| Hand developers their backlog | `--team <team> --preset developer --all-findings` |
| Review mitigation decisions | `--match "*" --preset mitigations --scanned-within 365d` |
| Evidence for an audit | `--collection "<name>" --preset audit` |
| Report only if the policy scan just finished (in a pipeline, after the scan step) | `--app "<name>" --scanned-within 3h` |
| Check a selection before a big run | add `--dry-run` |
