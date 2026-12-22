# finanzguru-cli

Unofficial, standard-library-only Python client for the Finanzguru mobile app API
(reverse-engineered from Finanzguru Android 2.170.16). It authenticates with Finanzguru's
OAuth flow, downloads the official Excel export, and reads/modifies account data:
bookings, splits, categories, tags, contracts, planned bookings, and predictions.

> **Warning:** this is not an official Finanzguru tool. Using it may violate Finanzguru's
> terms of service. OAuth client credentials and header logic were extracted from the app.
> Login state (`~/.config/finanzguru/state.json`) contains bearer/refresh tokens (mode
> `0600`); caches under `~/.cache/finanzguru/` contain your financial data (mode `0700`/
> `0600`). Keep them private. All mutations talk to the real API — use `--dry-run` first.

## Architecture

The code is a small layered package (`src/finanzguru_cli/`) built around isolation and
open/closed extension:

```
src/finanzguru_cli/
├── config.py          # API URLs, OAuth client ids, defaults, enums (no logic)
├── errors.py          # ApiError
├── formatting.py      # table/JSON output + small parsing helpers
├── state.py           # StateStore (state file, device id hash) + JWT helpers
├── transport.py       # HttpTransport (stdlib HTTP, error translation)
├── auth.py            # OAuthService + LoginService (email code / bank consent)
├── client.py          # FinanzguruClient (auth headers, refresh-on-401, JSON, export)
├── cache.py           # CacheStore + CachePolicy (atomic JSON cache)
├── domain/            # pure domain logic (no I/O)
│   ├── resolvers.py   # resolve bookings/groups/accounts/tags/categories, filters helpers
│   └── views.py       # booking_to_dict etc.
├── services/          # one class per API area (all endpoint I/O lives here)
│   ├── analysis.py    # cached analysis/userdata/contracts/tags/categories + recompute
│   ├── bookings.py    # booking userdata, category, splits, predictions
│   ├── categories.py  # custom categories + migration
│   ├── tags.py        # tags/collections
│   ├── contracts.py   # contracts + booking groups
│   ├── planned.py     # planned bookings
│   ├── sync.py        # sync jobs
│   ├── accounts.py    # accounts + bank accesses
│   └── export.py      # Excel download
└── commands/          # CLI layer: one self-contained Command class per command group
    ├── base.py        # Command ABC + Runtime (lazy service factory)
    ├── common.py      # shared argparse option groups
    ├── registry.py    # CommandRegistry builds the root parser
    ├── auth.py, data.py, bookings.py, categories.py, splits.py,
    ├── tags.py, contracts.py, planned.py
    └── __init__.py    # default_commands() registration list
```

- **Isolation:** commands never perform raw HTTP; services own endpoints; transport owns
  HTTP; state/cache own filesystem concerns; domain helpers are pure functions.
- **Open/closed:** adding a command means creating a `Command` subclass and adding one
  instance to `default_commands()` — `cli.py`, `registry.py` and main dispatch stay
  unchanged. Each command configures its own argparse options and calls only the services
  it needs.
- **Entry points:** `finanzguru` console script (`pyproject.toml`), `python -m finanzguru_cli`,
  `scripts/entry.py` (used by PyInstaller), and legacy `finanzguru_export.py` wrapper.

## Install / run from source

Python >= 3.10; no runtime dependencies.

```bash
python3 -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
python -m pip install -e .
finanzguru --help
```

Without installing:

```bash
PYTHONPATH=src python3 -m finanzguru_cli --help
```

Common options go after the subcommand (`bookings --json --refresh`) or before it
(`--refresh bookings`). Cached datasets (`analysis.json`, `userdata.json`,
`contracts.json`, `tags.json`, `custom-categories.json`, `user.json`) live for 5 minutes
(`FINANZGURU_CACHE_TTL` overrides; `--refresh` forces a refetch; `--no-cache` disables the
cache). Mutations trigger `POST /analysis` to recompute and refresh caches; `--no-analyze`
skips that.

## Single-file binaries (Linux / macOS / Windows)

The build script uses PyInstaller to create a single standalone executable with no Python
installation required on the target machine:

```bash
python -m pip install -r requirements-build.txt
python scripts/build.py
# -> dist/finanzguru        (Linux/macOS)
# -> dist\finanzguru.exe    (Windows)
```

Options: `--onedir` (directory bundle instead of one file), `--strip` (Linux/macOS),
`--name`, `--output-dir`.

PyInstaller cannot cross-compile, so build on each target OS. The GitHub Actions workflow
`.github/workflows/build.yml` runs tests, builds Linux x86_64, macOS arm64, macOS x86_64
and Windows x86_64 binaries, uploads them as artifacts, and attaches them to a GitHub
release when a `v*` tag is pushed:

```bash
git tag v0.3.0 && git push origin v0.3.0
```

## Login

Finanzguru requires two factors: an emailed login code followed by bank consent.

```bash
# 1) Send an email login code, enter it, and list bank accesses
finanzguru login --email you@example.com

# 2) Approve the login via a bank access (e.g. Revolut XS2A redirect)
finanzguru login --bank-access revolut --poll-consent
# Prints the approval URL; approve in the bank app/browser. The CLI waits for the
# authCode, exchanges it for app tokens, and saves them to state.json.
```

`--bank-access` accepts a full id, a unique id prefix, or a bank id such as `revolut`.
Access tokens (~10 min) are refreshed automatically and refresh tokens rotate in
`state.json`. `--refresh-token` forces a refresh; `logout` removes stored tokens. The
legacy wrapper routes old login/export flags:

```bash
python finanzguru_export.py --out buchungen.xlsx
python finanzguru_export.py --login-email you@example.com
```

## Commands

### Bookings

```bash
finanzguru bookings --search "amazon" --type expense --min-amount -100 \
  --main SHOPPING --tag Urlaub --group "o2" --limit 50 --sort amount --asc
finanzguru show 01f2a02c
finanzguru analysis
finanzguru analysis --recompute

# Edit booking userdata (PUT /bookings-userdata/{bookingId}, merges existing fields)
finanzguru edit 01f2a02c --note "Taxi to airport" --tag Urlaub --exclude-mai
finanzguru edit 01f2a02c --clear-note --untag Urlaub --include-mai
finanzguru edit 01f2a02c --tags "Urlaub,Work" --exclude-contract
finanzguru edit 01f2a02c --balance-ext
finanzguru edit 01f2a02c --group "TIER"
finanzguru edit 01f2a02c --remove-group
finanzguru edit 01f2a02c --exclude-prediction
finanzguru edit 01f2a02c --set FIELD=VALUE --unset FIELD
```

`--dry-run` prints the request without sending it. `--set`/`--unset` reach raw
booking-userdata fields (`tagIds`, `splits`, `belongsToBG`, `note`, `excludedInMAI`,
`excludedInContract`, `balanceExt`, ...).

### Categories

```bash
finanzguru categorize 01f2a02c --sub RESTAURANT
finanzguru categorize 01f2a02c --sub <custom-id-or-label>
finanzguru categorize 01f2a02c --sub RESTAURANT --scope group
finanzguru categories list
finanzguru categories add-sub "Babysitter" --main SONSTIGE_AUSGABEN
finanzguru categories rename-sub <SUB_ID> --label "Childcare"
finanzguru categories delete-sub <SUB_ID>
finanzguru categories add-main "Projects" --sub "Alpha" --sub "Beta"
finanzguru categories rename-main <MAIN_ID> --label "Side Projects" --icon 🚀
finanzguru categories delete-main <MAIN_ID>
finanzguru categories migrate --from OLD_SUB --to NEW_SUB
```

### Splits

```bash
finanzguru split 01f2a02c --part 20.50:RESTAURANT --part 4.50:LIEFERSERVICE
finanzguru split 01f2a02c --equal 3
finanzguru splits 01f2a02c
finanzguru unsplit 01f2a02c
```

`--part`/`--equal` amounts are positive; sign is derived from the original booking.
The remainder stays on the original; `unsplit` clears `splits` in userdata, removing the
generated child bookings server-side.

### Tags / collections

```bash
finanzguru tags list
finanzguru tags create "Roadtrip" --emoji 🚗 --color ORANGE \
  --start 2026-07-01 --end 2026-07-31 --auto-add
finanzguru tags update "Roadtrip" --name "Summer trip" --no-auto-add
finanzguru tags delete "Summer trip"
```

Tags are written with `PUT /tags` (full list) and deleted with `DELETE /tags/{tagId}`.
Assign to bookings with `edit --tag/--tags/--untag`.

### Contracts / booking groups

```bash
finanzguru contracts list --status effective --limit 50
finanzguru contracts list --search o2
finanzguru contracts show <CONTRACT_OR_GROUP_ID> --limit 20
finanzguru contracts set <ID> --cycle MONTHLY --effective-feedback EFFECTIVE \
  --subcategory MOBILFUNK --notice-period 2:MONTHS --receiver-label "O2"
finanzguru contracts set <ID> --set 'details.CELLULAR.dataVolumeGB=50' \
  --unset note --details-json '{"CELLULAR":{"phoneCostsPerMonth":0}}'
finanzguru contracts reset <ID>
finanzguru contracts link <BOOKING_ID> --group <GROUP>
finanzguru contracts unlink <BOOKING_ID>
finanzguru contracts decision <BOOKING_ID> --group <GROUP>
finanzguru contracts add-booking <BOOKING_ID> --group <GROUP> \
  --action USER_BOOKING_BELONGS_TO_BG
finanzguru contracts validate <ROOT_GROUP_ID> --booking <BOOKING_ID>
```

Contract ids are booking-group ids (`nHashId` in the API). Group refs accept a unique id
prefix or case-insensitive name substring. `contracts set` merges fields into existing
contract userdata; `--set`/`--unset` reach any JSON path (`details.*`, `contractExtension`,
...).

### Planned bookings

```bash
finanzguru planned list
finanzguru planned create "Rent" --amount -1200 --due 2027-01-01 \
  --account AktivKonto --sub MIETE --assigned <BOOKING_ID>
finanzguru planned update <PLANNED_ID> --amount -1250 --due 2027-02-01 \
  --sub MIETE --clear-category --assigned <ID1> --assigned <ID2>
finanzguru planned delete <PLANNED_ID>
```

`--account` matches a full account number or a unique substring of name/bank/number
(`accounts` lists them). Planned bookings have `source: "PLANNING"` and a `planning`
object (`dueDate`, `assignedBookingIds`, `notApplicableBookingIds`). Categories are
verified and applied through `categorize` when needed.

### Predictions

```bash
finanzguru predict <BOOKING_ID> --amount -45.0 --date 2026-12-23
finanzguru edit <BOOKING_ID> --exclude-prediction
finanzguru edit <BOOKING_ID> --include-prediction
```

### Sync, export, accounts, raw API

```bash
finanzguru sync
finanzguru sync --process-type MANUAL_SYNC --bank-access <ID> --timeout 300 --no-wait
finanzguru export --out buchungen.xlsx
finanzguru accounts
finanzguru bank-accesses
finanzguru cache path | refresh | clear
finanzguru raw GET '/bac/v4/user/{uid}/app-storage'
finanzguru raw PUT '/bac/v4/user/{uid}/some/endpoint' --body '{"key": 1}'
```

`raw` is an escape hatch for any authenticated endpoint; `{uid}` is substituted. Excel
export is a Finanzguru Plus/Genius feature (`GET /bac/v4/user/{uid}/booking-export`).

## API notes

- `GET /bac/v4/user/{uid}/analysis` is the full snapshot: `bookings` (including splits and
  `source: "PREDICTION"`), `accounts`, `bookingGroups`, `mai`, categories in `analysisSa`.
- `GET /bookings-userdata` holds per-booking overrides (`note`, `tagIds`, `splits`,
  `belongsToBG`, `excludedInMAI`, ...); `PUT /bookings-userdata/{id}` replaces the merged
  object (`id` required) — services merge with existing fields first.
- `split` expects `splits: [{id, amount, subCategory, subCategoryIsCustom}]` with
  client-generated UUIDs.
- Category changes use `PUT /update-category/booking/{id}` with
  `{update: "BOOKING"|"BOOKING_GROUP", subCategory, subCategoryIsCustom,
  subCategoryCustom, concernsSubCategories}`.
- Every mutation is followed by `POST /bac/v4/user/{uid}/analysis` to recompute derived
  data; `--no-analyze` skips it.

## Tests

```bash
python -m unittest discover -s tests -v
```
