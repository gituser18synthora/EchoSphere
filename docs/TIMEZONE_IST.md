# India time (IST) across the platform

Since 2026-12-24 the business and display time zone of EchoSphere is India time
(`Asia/Kolkata`, UTC+05:30) on LOCAL, DEMO and PRODUCTION, for every tenant, bot,
role and module.

- A date and time shown to a person: `24-12-2026 07:30:45 AM IST`
  (`DD-MM-YYYY`, `hh:mm:ss AM/PM`, the label `IST`). Shorter forms are allowed
  where there is no room (no seconds; no label where a heading says IST); they
  are still India time.
- A calendar day (a filter, a report row, "today", "this month") is an India
  day. 24 Dec 2026 is `2026-12-23T18:30:00Z` up to, **not including**,
  `2026-12-24T18:30:00Z`.
- A time the platform works out itself (the default follow-up time, a
  calling window, a relative day a bot resolves: "today", "tomorrow", "kal",
  "parso") is India time unless a tenant, policy or workflow names another
  zone. A time a person types in a page is India time and travels as an
  instant. A time an API client sends with no zone is UTC, as it always was
  (section 3).
- Nothing depends on the zone of the server, the process, the database or the
  browser.

What did **not** change: instants are stored and exchanged as UTC. No stored
record was converted.

## 1. Architecture

| layer | the one place | what it gives |
|---|---|---|
| backend | `shared/ist.py` | now (`utc_now`, `utc_now_naive`, `ist_now`, `ist_today`), conversion (`as_utc`, `to_naive_utc`, `to_ist`, `ist_day`), parsing (`parse_instant`, `normalize_body_instant`, `epoch_seconds`), days (`ist_day_bounds` = `[start, end)`, `ist_day_bounds_aware`, `named_range`, `last_days`), schedules (`schedule_instant`, `from_ist_wall_clock`, `zone_or_ist`), text (`format_ist`, `format_ist_date`, `format_ist_time`, `iso_utc`, `iso_ist`, `ist_file_stamp`), logs (`pin_log_clock_to_ist`) |
| backend, database | `shared/db/types.py` | `DbClockDateTime` (meaning of `created_at` / `updated_at`), the pinned MySQL session clock, `db_clock_as_utc` for SQL that mixes columns |
| backend, older names | `shared/reporting_day.py`, `backend/core/date_filters.py` | kept; they call `shared/ist.py` |
| frontend | `src/services/istTime.ts` | `formatIstDateTime`, `formatIstDate`, `formatIstTime`, `formatIstDayShort`, `istToday`, `istDayKey`, `istDayRange`, `istPresetRange`, `shiftDayKey`, `istInputToIso`, `isoToIstInput` |

The frontend does not use the browser's zone or `Intl` zone data: India time
has no daylight saving, so the wall clock is the instant plus 330 minutes,
read with UTC getters. The backend uses `ZoneInfo("Asia/Kolkata")`.

Flow of one timestamp: MySQL/Mongo (UTC) → API (ISO-8601 with an explicit
zone, `…Z`) → page (`formatIstDateTime`) or download (`format_ist`).
Flow of one day filter: page (India day `YYYY-MM-DD`) → API (`dateFrom`,
`dateTo`) → `ist_day_bounds` → `column >= start AND column < end` in UTC.

## 2. What is stored, field by field

Rule: a naive date-time in MySQL or Mongo is **UTC**, written by Python.
Exceptions are listed; nothing else is an exception.

### MySQL

| columns | written by | stored as | Python reads | note |
|---|---|---|---|---|
| `created_at`, `updated_at` of every table that uses `TimestampMixin` (about 55 tables) | MySQL `NOW()` on insert and update | **India wall clock** | naive UTC (converted by `DbClockDateTime`) | see 2.1 |
| every other `DATETIME` (`started_at`, `occurred_at`, `published_at`, `approved_at`, `last_login_at`, `deleted_at`, `follow_up_at`, `effective_from`, `scheduled_for`, `callback_requested_at`, monitoring columns, `audit_logs.created_at`, `guardrail_triggers.created_at`, …) | Python | naive UTC | naive UTC | a request body value with an offset is converted before it is stored (it was cut off before, see 4) |
| `usage_records.date` | Python (`ist_day`) | India day | date | already India days before this change |
| `customer_contexts.due_date`, `previous_promise_date`, `compliance_policies.effective_date`, `subscriptions.renews_at`, `invoices.issued_at` | API / import | calendar date, no zone | date | compared with the India day (`ist_today`) |
| `tenant_settings.timezone`, `compliance_policies.timezone`, `users.timezone` | API | IANA name | string | default for new rows: `Asia/Kolkata`; see 6 for existing rows |

There is no `TIMESTAMP` column (193 `DATETIME`, 6 `DATE`), so the session
clock changes no stored value.

### 2.1 `created_at` / `updated_at`: why they are different

`NOW()` is the clock of the database session. Read on 2026-12-24 with `SELECT`
statements only:

| environment | `@@global.time_zone` | `@@system_time_zone` | `created_at − started_at` of the same row (2,000 newest calls) |
|---|---|---|---|
| LOCAL | SYSTEM | IST | 330 minutes |
| DEMO | SYSTEM | IST | 331 minutes |
| PRODUCTION | SYSTEM | IST | 330 minutes |

So these two columns hold India wall-clock time on all three, while the API
labelled them `Z`: every "created" and "updated" time in the product was shown
five and a half hours late. Fix, without touching a stored value:

- the column type `DbClockDateTime` converts what it reads (−05:30) and what it
  binds (+05:30), so Python handles these columns as UTC like all others;
- every MySQL connection runs `SET time_zone = '+05:30'`, so `NOW()` means the
  same on a server whose system zone is something else.

A raw SQL statement (`text("SELECT created_at …")`) bypasses the type and sees
India wall clock. Use the ORM column, or `db_clock_as_utc(column)` inside SQL.

### PostgreSQL (knowledge)

All columns are `timestamptz`: absolute instants. A day filter is sent as aware
UTC bounds (`ist_day_bounds_aware`).

### MongoDB

| field | stored as |
|---|---|
| `conversation_transcripts.started_at`, `created_at`, `updated_at`, `transfer.updated_at`, `voice_events.at` | BSON date, UTC |
| `turns[].ts`, `turns[].audioStartTs`, `events[].audio_end_ts` | epoch seconds (no zone) |
| `events[].at`, `hangup.at`, `recording.startedAt`, WhatsApp `turns[].at` | ISO string with `+00:00` or `Z` |

Analytics group Mongo documents by India day (`$dateToString` with
`timezone: "Asia/Kolkata"`), as before.

### Redis

Epoch floats and ISO strings with an offset. The contact-limit counter key
holds the policy's local day (India day when the policy names no zone).

## 3. API contract

Unchanged: field names, ISO-8601 timestamps, `dateFrom` / `dateTo` parameter
names. Changed meaning, deliberately:

| what | before | now |
|---|---|---|
| `createdAt` / `updatedAt` of MySQL rows | India digits labelled `Z` (wrong instant) | the right instant, `…Z` |
| a bare `YYYY-MM-DD` in `dateFrom` / `dateTo` of `/conversations`, `/exports/conversations`, `/alerts`, `/audit`, knowledge review | that day in UTC | that day in India |
| an instant in `dateFrom` / `dateTo` | used as given, upper bound included | the same |
| `/usage/summary` and `/usage/platform` with `days=N` | the last N×24 hours ending now | the last N India days including today; `period` gains `before` (exclusive) and `timeZone` |
| `tz` on the transcript download | the browser's zone, UTC fallback | accepted and ignored: India time |
| body fields with an offset (`startedAt`, `scheduledFor`, `callbackRequestedAt`, `effectiveFrom`) | the offset was cut off, the digits stored | converted to UTC |
| the same fields without an offset | stored as given, read as UTC | the same: UTC. The pages send the India time a person typed as an instant with `Z` (`istInputToIso`); an API client that means India time sends `+05:30` |
| `test_scenarios.last_run.at`, `channel_configs.last_test.at` | `…+00:00Z` (not valid ISO) | `…Z`; old values are still read by the page |
| pronunciation dictionary `createdAt` / `updatedAt` | no zone | `…Z` |
| `structuredFieldDisplay` date values | `20 Oct 2026` | `20-10-2026` |

Clients that send or read instants with an offset are not affected.

## 4. Downloads

| download | now |
|---|---|
| CSV | date-time cells `24-12-2026 07:30:45 AM`, the heading says `(IST)`; date cells `24-12-2026` |
| XLSX | real date-time cells holding India's wall clock, format `dd-mm-yyyy hh:mm:ss AM/PM`, heading `(IST)`; they sort and filter as dates |
| conversation PDF / TXT | `Started 24-12-2026 07:30:45 AM`, turn times `07:30:45 AM`, the line "Times are shown in IST (UTC+05:30)." |
| audit CSV | column `Time (IST)` |
| file names | the India day, `…-2026-12-24.csv` (ISO order so files sort by name) |

CSV dates are now `DD-MM-YYYY` and no longer sort as text; a consumer that
parses the old ISO text needs the new format.

## 5. Bots

- Current date and time given to the model: the tenant's zone; India time when
  the tenant has none, still holds the old default `UTC` (section 6), or the
  name is unknown (it was UTC).
- Visit and appointment days ("kal", "parso", weekday names): India time by
  default, as before (`visit_datetime.DEFAULT_TIMEZONE`).
- Days overdue: counted from the India day (it was the UTC date: one day
  short between 00:00 and 05:30).
- Post-call analysis: the call is dated on the India day; relative days in the
  summary resolve from it; a commitment is overdue by India days; the default
  follow-up is 10:00 India time (the same instant as before, now written as
  what it means).
- Calling windows and per-day contact limits: the policy's zone, India time
  when the policy names none (it was UTC). An **unknown** zone name still
  blocks a window-restricted policy, as before.
- A policy's effective date is compared with the India day.

## 6. Tenants whose settings still hold the old default `UTC`

`tenant_settings.timezone` was created with the default `UTC`. Read on
2026-12-24 (counts only):

| environment | `tenant_settings.timezone` | `compliance_policies.timezone` |
|---|---|---|
| LOCAL | UTC 38, Asia/Kolkata 9, America/New_York 4 | Asia/Kolkata 2 |
| DEMO | UTC 61, Asia/Kolkata 9, America/New_York 4 | Asia/Kolkata 2 |
| PRODUCTION | UTC 3, Asia/Kolkata 1 | none |

Nobody chose those `UTC` values, and no stored row is changed. The code reads
them instead (`shared.ist.tenant_zone_name`, used where a tenant's zone is
read: the bot configuration, the test console, the settings and profile API):

| stored value | the tenant works in | how it gets there |
|---|---|---|
| empty, or exactly `UTC` | `Asia/Kolkata` | the old column default |
| `Etc/UTC` | UTC | a request that asks for `UTC` is stored as `Etc/UTC` (`chosen_zone_name`): a choice is kept |
| any other IANA name | that zone | chosen |
| an unknown name | refused with 422 on write; India time if one is already stored | |

So a bot of such a tenant with the current-time context switched on now
hears the India clock on LOCAL, DEMO and PRODUCTION with no data change. The
settings page shows `Asia/Kolkata` for these tenants; saving the page stores
it.

Limit, stated plainly: a tenant that had picked `UTC` on purpose before this
change cannot be told from the default and is now read as India time. None is
known (every production tenant is an Indian business); such a tenant picks UTC
again in Settings and is stored as `Etc/UTC`.

Optional tidy-up of the stored values (a data change: **not applied**; only
with the owner's approval for the named environment). It changes nothing a
bot or a page does, because the code already reads these rows as India time:

```sql
-- 1. Dry run: what would change (read-only).
SELECT ts.tenant_id, t.name, ts.timezone
FROM tenant_settings ts JOIN tenants t ON t.id = ts.tenant_id
WHERE ts.timezone = 'UTC';

-- 2. Keep the ids of step 1 for rollback.

-- 3. Apply inside a transaction; check the row count before COMMIT.
START TRANSACTION;
UPDATE tenant_settings SET timezone = 'Asia/Kolkata' WHERE timezone = 'UTC';
COMMIT;      -- or ROLLBACK;

-- 4. Rollback later, with the saved ids:
-- UPDATE tenant_settings SET timezone = 'UTC' WHERE tenant_id IN (<saved ids>);
```

The column defaults in the table definitions (`tenant_settings.timezone`,
`compliance_policies.timezone`) are still `'UTC'`; rows created by the
application get `Asia/Kolkata` from the model, and a row created any other
way is read as India time by the rule above (tenant settings) or holds what
its author wrote (a policy). Changing the table definition is a schema
migration and is not included.

A compliance policy's zone is **not** re-read this way: a calling window is
a legal limit that its author wrote with a zone, and no policy holds `UTC`
in any environment today.

## 7. Exceptions: what stays UTC, epoch or as it is

| what | why |
|---|---|
| every stored instant (UTC), every epoch value, every duration | storage and interchange |
| JWT `iat` / `exp`, token revocation, password-changed checks, API key last use | protocol and security clocks |
| `users.password_changed_at` | UTC, cut to the whole second before it is stored: MySQL rounds a fraction up, which made the stored time later than the token of the same request |
| webhook and telephony event timestamps, WhatsApp message timestamps | the sender's protocol |
| audio timeline positions, recording offsets, latency and timing measurements, TTLs, cache expiries, leases, rate limits | elapsed time, not dates |
| structured fields inside events and traces (`at`, `updated_at`, ISO with offset) | machine-readable; the page formats them |
| the date and time sentence given to the language model (`Thursday, 24 December 2026, 6:55 PM (Asia/Kolkata, UTC+05:30)`, ISO dates in prompts) | written for the model, not shown to a person |
| what a bot says aloud (spoken dates and times) | spoken language, per bot language |
| report and download file names (`2026-12-24`) | ISO order so they sort |
| chart axis labels (`Dec 24`, `24 Dec`) | no room; they are India days |
| a policy's own zone in a calling-hours decision (`2026-12-24 08:15 IST`) | the policy's zone, labelled |
| log lines | India time on every server; the line shape is unchanged (`2026-12-24 07:30:45,123 LEVEL name — message`, no label, so journal tools keep working) |
| `voice_runtime/voiced_cues.py` diagnostic file | server-local time with its numeric offset |
| scripts under `scripts/`, `backend/scripts/`, `tenant/*/setup/`, the demo seed's sample data | operator and analysis tools, not part of the product's screens |

## 8. Environment requirements

- Python `zoneinfo` needs the IANA database: the system `tzdata` package (or
  the `tzdata` wheel). `python -c "from zoneinfo import ZoneInfo; ZoneInfo('Asia/Kolkata')"` must not fail.
- No `TZ` variable is needed and none is read. The server and MySQL may stay in
  any zone.
- A MySQL server that ran in a zone **other than India time** before this
  change would hold `created_at` / `updated_at` in that zone. Check before
  deploying there:

  ```sql
  SELECT @@global.time_zone, @@system_time_zone, NOW(), UTC_TIMESTAMP();
  SELECT ROUND(AVG(TIMESTAMPDIFF(MINUTE, started_at, created_at)))
  FROM (SELECT started_at, created_at FROM conversation_sessions
        WHERE started_at IS NOT NULL ORDER BY created_at DESC LIMIT 2000) t;   -- expect about 330
  ```

- The frontend needs nothing from the device.

## 9. Verification

LOCAL (run by the change itself):

```bash
# backend rules, each under four server zones inside the test
PYTHONPATH="$PWD" env/bin/python -B -m pytest -p no:cacheprovider -c pytest.ini -q \
  tests/unit/test_ist_time.py tests/unit/test_db_clock_type.py tests/unit/test_date_range_filters.py \
  tests/unit/test_no_server_local_dates.py
# the same files with the process itself started in each zone
for z in UTC Asia/Kolkata America/New_York Asia/Dubai; do
  TZ=$z PYTHONPATH="$PWD" env/bin/python -B -m pytest -p no:cacheprovider -c pytest.ini -q \
    tests/unit/test_ist_time.py tests/unit/test_db_clock_type.py tests/unit/test_date_range_filters.py \
    tests/unit/test_report_exporter.py tests/unit/test_conversation_document.py tests/unit/test_time_context.py
done
# real MySQL and API
PYTHONPATH="$PWD" env/bin/python -B -m pytest -p no:cacheprovider -c pytest.ini -q \
  tests/integration/test_ist_platform.py tests/integration/test_conversation_date_filters.py
# frontend, four device zones
pnpm test:zones
```

DEMO and PRODUCTION (after the owner deploys; nothing here was run there):

1. Read-only: the two queries of section 8. Expect `IST` and about 330.
2. Open a conversation made a few minutes ago: "Started" shows the India time
   of the call with `IST`; the same value in the CSV, the XLSX and the PDF.
3. Open any list with a "Created" or "Updated" column (bots, knowledge,
   prompts): a row changed a minute ago shows this minute, not five and a half
   hours ahead.
4. Conversations, filter "Today": the first call after 12:00 AM IST is in, the
   last call before it is out; the count equals Analytics "Today".
5. Change the computer's time zone to New York and reload: every value of
   steps 2 to 4 is the same.
6. A bot with the current-time context on, asked "aaj kya date hai" between
   12:00 AM and 05:30 AM IST: it names the India date, also for a tenant whose
   stored zone is still `UTC` (section 6).
7. Service journal: new lines carry India time.

## 10. Rules for new code

1. Never `datetime.now()` without a zone, `datetime.utcnow()`, `date.today()`,
   `time.localtime()` for a date. Use `shared/ist.py`.
2. Store UTC (`utc_now_naive()`, `to_naive_utc(value)`). New MySQL date-time
   columns are written by Python; do not add `server_default=func.now()`
   outside `TimestampMixin`.
3. Convert an offset, never cut it off (`normalize_body_instant`).
4. A day is `ist_day_bounds(first, last)` and `column >= start AND column < end`.
5. Text for a person goes through `format_ist*` (backend) or `formatIst*`
   (frontend). No `strftime` / `toLocale*String` in a page, a report or a
   download.
6. On the wire: ISO-8601 with an explicit zone (`iso_utc`).
7. Durations, epoch values and protocol timestamps are not dates: leave them.
8. A test that depends on a date sets the clock and runs under more than one
   `TZ` (see `tests/unit/test_ist_time.py`).
9. `tests/unit/test_no_server_local_dates.py` fails when product code asks the
   server for its own day or time; an exception is added there with its reason.

## 11. Where the change is

| group | files |
|---|---|
| central | `shared/ist.py`, `shared/db/types.py`, `src/services/istTime.ts` |
| storage meaning | `shared/models/base.py` (`TimestampMixin`), `shared/models/tenancy_models.py`, `shared/models/compliance_models.py` (defaults for new rows) |
| filters and windows | `backend/core/date_filters.py`, `shared/reporting_day.py`, `backend/routers/conversations.py`, `exports.py`, `audit.py`, `usage.py`, `platform.py`, `knowledge_review.py`, `backend/reports/operational.py` |
| text for people | `backend/reports/exporter.py`, `conversation_document.py`, `invoice_pdf.py`, `shared/post_call/structured.py`, `recall.py`, `nba.py` |
| request bodies | `backend/routers/conversations.py`, `releases.py`, `customer_context.py`, `master_data.py`, `tenants.py` |
| explicit zone on the wire | `backend/routers/channels.py`, `testing.py`, `compliance.py`, `knowledge_documents.py`, `pronunciation.py`, `runtime_context.py`, `shared/knowledge/review.py` |
| bots and policies | `shared/bot_config.py`, `shared/orchestration/time_context.py`, `shared/runtime_context.py`, `shared/post_call/analyzer.py`, `shared/compliance/calling_hours.py`, `contact_limits.py`, `policy.py`, `voice_runtime/brain.py` |
| logs | `shared/logging_utils.py`, `backend/workers/ingestion.py`, `monitoring.py`, `backend/mcp_server/server.py` |
| pages | `src/components/DateRangePicker.tsx`, `KnowledgeDetailDrawer.tsx`, `src/pages/tenant/*` (Conversations, Analytics, Dashboard, Settings, Team, KnowledgeHub, Integrations, ImportBotModal, every Studio tab), `src/pages/admin/*` (Monitoring, PlatformConfig, TenantDetail, KnowledgeChunks, Billing, Subscriptions, audit log, users), `src/pages/Profile.tsx`, `src/services/chatTime.ts`, `exportDownload.ts` |
| tests | `tests/unit/test_ist_time.py`, `test_db_clock_type.py`, `test_no_server_local_dates.py`, `test_date_range_filters.py`, `tests/integration/test_ist_platform.py`, `test_conversation_date_filters.py`, `src/services/istTime.test.ts`, `src/components/DateRangePicker.test.tsx`, `src/pages/tenant/Settings.test.tsx` |

Known and left as they are: the Profile page still offers a personal time
zone (stored, read by nothing); chart axis labels carry no year; a CSV that
another system reads by position now holds `DD-MM-YYYY` text where it held
ISO text (the XLSX holds real date cells).
