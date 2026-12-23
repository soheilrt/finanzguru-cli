# finanzguru-cli

Unofficial Finanzguru command-line client — log in, export Excel, and manage bookings,
splits, refunds, transfers, budgets, custom statistics, contracts, categories, tags,
planned bookings and predictions from your terminal.

> **Unofficial:** reverse-engineered from the Finanzguru Android app. Use at your own risk
> and keep `~/.config/finanzguru/state.json` (tokens) and `~/.cache/finanzguru/` (financial
> data) private.

## Quick start

### 1. Install

**macOS / Linux** — installs `finanzguru` to `~/.local/bin`:

```bash
curl -fsSL https://raw.githubusercontent.com/soheilrt/finanzguru-cli/main/install.sh | sh
```

**Windows** — PowerShell, installs to `%LOCALAPPDATA%\Programs\finanzguru\finanzguru.exe`
and adds it to your user PATH:

```powershell
powershell -ExecutionPolicy Bypass -c "irm https://raw.githubusercontent.com/soheilrt/finanzguru-cli/main/install.ps1 | iex"
```

**macOS note:** there is currently no prebuilt macOS asset; the installer automatically
falls back to a transparent local build from source as a fast-startup onedir bundle.
You need Python >= 3.10 installed
(`xcode-select --install` or python.org / Homebrew) and internet access. To force a local
build anywhere:

```bash
curl -fsSL https://raw.githubusercontent.com/soheilrt/finanzguru-cli/main/install.sh | sh -s -- --from-source
```

**No installer / Python users** — install the package and console script with pip or pipx:

```bash
python -m pip install "git+https://github.com/soheilrt/finanzguru-cli.git"
# or isolated:
pipx install "git+https://github.com/soheilrt/finanzguru-cli.git"
```

### 2. Verify

```bash
finanzguru --version
finanzguru --help
```

If `finanzguru` is not found after installing to `~/.local/bin`, add it to PATH:

```bash
export PATH="$HOME/.local/bin:$PATH"   # add to ~/.zshrc or ~/.bashrc
```

### Updating the CLI

```bash
finanzguru version             # show installed version and update status
finanzguru version --offline   # show installed version without contacting GitHub
finanzguru update              # update to the latest release
finanzguru update --check      # only show current/latest version
finanzguru update --version v0.8.0   # install a specific release
finanzguru update --force      # reinstall current release
```

The update command replaces the running standalone binary from the matching GitHub
release asset (or transparently rebuilds from source on macOS), and uses `pip --upgrade`
when running from a Python package installation.

## First login (two steps)

Finanzguru requires an email code **and** bank approval.

```bash
# 1) Request the email login code, enter it, and list your bank accesses
finanzguru login --email you@example.com

# 2) Start bank approval (e.g. Revolut XS2A redirect) and wait for completion
finanzguru login --bank-access revolut --poll-consent
```

Open the approval URL printed by step 2 in your browser or banking app. The CLI waits for
approval, exchanges the auth code for app tokens, and saves everything to
`~/.config/finanzguru/state.json` (mode `0600`). Access tokens refresh automatically from
then on.

`--bank-access` accepts a full id, a unique id prefix, or a bank id such as `revolut` or
`PAYPAL`. Use `--list-banks` to see available accesses.

## Try it

```bash
finanzguru whoami                       # profile and subscription
finanzguru analysis                     # summary of bookings/accounts/contracts/MAI
finanzguru bookings --limit 10          # latest transactions
finanzguru show 01f2a02c                # one booking (id or unique prefix)
finanzguru bookings --search uber --from 2026-10-01 --contract yes
finanzguru export --out buchungen.xlsx  # official Excel export (Plus feature)
```

## Common tasks

```bash
# --- Bookings ---
finanzguru edit <ID> --note "Taxi to airport" --tag Urlaub --exclude-mai
finanzguru edit <ID> --clear-note --untag Urlaub --include-mai
finanzguru edit <ID> --tags "Urlaub,Work" --exclude-contract
finanzguru edit <ID> --set FIELD=VALUE --unset FIELD

# --- Categories ---
finanzguru categorize <ID> --sub RESTAURANT
finanzguru categorize <ID> --sub <custom-id-or-label> --scope group
finanzguru categories list
finanzguru categories add-sub "Babysitter" --main SONSTIGE_AUSGABEN
finanzguru categories migrate --from OLD_SUB --to NEW_SUB

# --- Splits (amounts positive; sign follows the original booking) ---
finanzguru split <ID> --part 20.50:RESTAURANT --part 4.50:LIEFERSERVICE
finanzguru split <ID> --equal 3
finanzguru splits <ID>
finanzguru unsplit <ID>

# --- Refunds (mark a positive transaction as a refund of an expense) ---
finanzguru refunds list
finanzguru refunds list --unlinked
finanzguru refunds link <REFUND_ID> <ORIGINAL_ID>
finanzguru refunds link <REFUND_ID> <ORIGINAL_ID> --force  # split original / reassign
finanzguru refunds unlink <REFUND_ID_OR_ORIGINAL_ID>

# --- Transfers between accounts (mark balance-ext / attach counter booking) ---
finanzguru transfers list
finanzguru transfers list --booking <ID>
finanzguru transfers link <OUTGOING_ID> <INCOMING_ID>
finanzguru transfers link <ID_A> <ID_B> --force  # reassign / allow amount mismatch
finanzguru transfers unlink <ID>
finanzguru transfers mark <ID>    # standalone balance-ext (breaks any pair)
finanzguru transfers unmark <ID>  # clear transfer mark and any pair

# --- Custom statistics / analysis configurations ---
finanzguru stats list
finanzguru stats show "Urlaub"
finanzguru stats create "Groceries" --chart PIE --duration MONTHS \
  --group-by MAIN_CATEGORY --main ESSEN_TRINKEN
finanzguru stats update "Groceries" --duration QUARTERS --sub RESTAURANT
finanzguru stats delete "Groceries"

# --- Budgets ---
finanzguru budgets list
finanzguru budgets show "Urlaub"
finanzguru budgets create "Groceries" --amount 400 --type monthly \
  --icon LEBENSMITTEL --main ESSEN_TRINKEN
finanzguru budgets create "Travel" --amount 100 --type savings \
  --no-in-analysis --period-day 1 --sub SONSTIGE_URLAUBSAUSGABEN
finanzguru budgets update "Groceries" --name "Food" --period-day 5
finanzguru budgets recharge "Groceries" --amount 450
finanzguru budgets delete "Travel"

# --- CLI maintenance ---
finanzguru update
finanzguru update --check

# --- Tags ---
finanzguru tags list
finanzguru tags create "Roadtrip" --emoji 🚗 --color ORANGE --auto-add
finanzguru tags update "Roadtrip" --name "Summer trip"
finanzguru tags delete "Summer trip"

# --- Contracts / booking groups ---
finanzguru contracts list --status effective --limit 20
finanzguru contracts show <CONTRACT_OR_GROUP_ID>
finanzguru contracts set <ID> --cycle MONTHLY --effective-feedback EFFECTIVE
finanzguru contracts link <BOOKING_ID> --group <GROUP>
finanzguru contracts unlink <BOOKING_ID>
finanzguru contracts reset <ID>

# --- Planned future bookings ---
finanzguru planned list
finanzguru planned create "Rent" --amount -1200 --due 2027-01-01 \
  --account AktivKonto --sub MIETE
finanzguru planned update <PLANNED_ID> --amount -1250 --due 2027-02-01
finanzguru planned delete <PLANNED_ID>

# --- Predictions ---
finanzguru predict <BOOKING_ID> --amount -45.0 --date 2026-12-23
finanzguru edit <BOOKING_ID> --exclude-prediction
finanzguru edit <BOOKING_ID> --include-prediction

# --- Sync, accounts, raw API ---
finanzguru sync
finanzguru accounts
finanzguru bank-accesses
finanzguru raw GET '/bac/v4/user/{uid}/app-storage'
```

Useful flags on any command:

- `--dry-run` — print the request without changing anything (mutations only)
- `--json` — machine-readable output
- `--refresh` — ignore cache and fetch fresh data
- `--no-cache` — disable local cache
- `--no-analyze` — skip the automatic post-mutation `POST /analysis`; the CLI marks
  server-side analysis as stale and transparently recomputes it on the next read command,
  so subsequent `show`/`bookings`/`analysis` output is never stale
- `-v` / `--verbose` — extra stderr diagnostics (also `FINANZGURU_VERBOSE=1`)

All diagnostics go to **stderr** (stdout stays clean for tables/JSON). By default the CLI
logs cache hits/misses/bypasses, HTTP requests with status/timing/size, token refreshes,
and analysis recomputations; `--verbose` adds cache paths/TTLs and request detail.

**Refunds:** Finanzguru links a positive refund booking to its original expense booking
via `bookings-userdata.refundOriginalBookingId` (pointing at the split parent for split
originals); the backend then exposes `analysisSa.refund` on both sides and detects
unmatched refund suggestions as `potentialOriginalBookingIds`. `refunds link` sends the
same multi-booking `PATCH /bookings-userdata` payload as the app and clears conflicting
`balanceExt`/`counterBookingId` fields. `refunds unlink` on an automatically detected link
sets `shouldNotConnectRefundAutomatically: true` (so the app will not reconnect it), while
manually linked refunds have `refundOriginalBookingId` cleared. Linking a split original
requires `--force` and leaves the split itself untouched; pass a split child as the
original and the CLI targets its parent automatically. `counterBookingId` transfer
linking is a separate concept and is not changed by `refunds` unless it conflicts with a
new refund link.

**Transfers:** `transfers` (`transfer`, `counter-bookings`) manages internal transfers
between your own accounts on existing transactions. Finanzguru stores the link one-sided
as `counterBookingId` in booking userdata and derives `balanceExt` plus the reciprocal
counter booking in analysis. `transfers link A B` clears `balanceExt` and stores
`counterBookingId = B` on A while clearing B's existing link (matching the app); it
requires opposite-sign equal amounts unless `--force`, and refuses to steal an existing
link without `--force`. `transfers unlink <ID>` clears the pair and `balanceExt`;
`transfers mark <ID>` breaks any pair and marks the booking as a standalone
balance-external transaction; `transfers unmark <ID>` clears both. `edit --balance-ext` /
`--no-balance-ext` use the same app-equivalent cleanup for any linked partner, and `show`
displays the transfer partner (also in JSON as `transfer`). This marks/links existing
transactions; it does not initiate an actual bank transfer between accounts.

**Statistics:** `stats` (`statistics`, `pfm`) manages the Finanzguru app's custom analysis
configurations. Chart types are `BAR`, `PIE`, `AVERAGE_PIE` (main category only) and
`CASHFLOW`; durations are `WEEKS`, `MONTHS`, `QUARTERS` and `YEARS`. `--group-by` applies
to `PIE` (`RECEIVER`, `MAIN_CATEGORY`, `SUB_CATEGORY`). Deleting marks a configuration as
`DELETED` just like the app (use `stats list --all` to see inactive entries).

**Budgets:** `budgets` (`budget`) lists budgets from your analysis with current period
amount, spending and balance. Create/update accepts `--type monthly` (expense tracking,
`amountIsMaxBalance`) or `--type savings` (building budget), `--in-analysis` /
`--no-in-analysis`, and `--period-day 1-28` or `--period-bg <contract-group>`. Without a
period flag, budgets outside analysis default to your profile's start day
(`maiStartDay`). `recharge` changes the current recharge amount through the app's
recharge-rule endpoint, and `delete` removes the budget configuration.

Both commands share the same booking filter flags: `--main`, `--sub`, `--account`, `--tag`,
`--receiver`, `--contract any|only|exclude`, and `--balance-ext smart|balance-ext`.
Partial edits preserve untouched existing filter criteria; pass `--clear-filter` to reset
the filter to all bookings before applying new flags. Filter shapes the CLI cannot
represent safely (multiple OR rules or negated categories/accounts/tags/receivers) are
refused on partial edits instead of being silently rewritten.

**Split safety:** `split`, `split --force`, and `unsplit` validate
`analysisSa.split.children` against `bookings-userdata.splits` before mutating. If orphan
split children or a mismatched/opposite-sign remainder are detected, they refuse the
operation with an explanation instead of creating duplicate children or reporting a false
success. `splits <ID>` and `show <ID>` display the inconsistency warning; `splits --json`
includes a `consistency` object (`isInconsistent`, `canUnsplit`, `issues`, ...).

Run `finanzguru <command> --help` for every option.

## Installer options

### macOS / Linux (`install.sh`)

```bash
curl -fsSL .../install.sh | sh -s -- --version v0.8.0
curl -fsSL .../install.sh | sh -s -- --dir "$HOME/bin"
curl -fsSL .../install.sh | sh -s -- --system       # /usr/local/bin, may need sudo
curl -fsSL .../install.sh | sh -s -- --from-source  # force local build
curl -fsSL .../install.sh | sh -s -- --no-fallback  # fail instead of local build
```

Without piped execution:

```bash
curl -fsSL -o install.sh https://raw.githubusercontent.com/soheilrt/finanzguru-cli/main/install.sh
less install.sh
sh install.sh --help
```

By default the installer tries the matching prebuilt GitHub release asset, then automatically
falls back to downloading the source archive and building locally with PyInstaller in a
temporary venv.

### Windows (`install.ps1`)

```powershell
irm https://raw.githubusercontent.com/soheilrt/finanzguru-cli/main/install.ps1 -OutFile install.ps1
notepad install.ps1
.\install.ps1 -Version v0.8.0 -InstallDir "$env:LOCALAPPDATA\Programs\finanzguru"
.\install.ps1 -FromSource
.\install.ps1 -NoFallback
```

Environment overrides for both installers: `FINANZGURU_VERSION`,
`FINANZGURU_INSTALL_DIR`, `FINANZGURU_REPO`.

## Where things live

| What | Location |
| --- | --- |
| Linux / macOS binary | `~/.local/bin/finanzguru` (or `--dir`) |
| Windows binary | `%LOCALAPPDATA%\Programs\finanzguru\finanzguru.exe` |
| Login tokens/state | `~/.config/finanzguru/state.json` (mode `0600`) |
| API cache | `~/.cache/finanzguru/<uid>/` (mode `0700`/`0600`, TTL 30 min) |
| Config env | `FINANZGURU_CACHE_TTL`, `FINANZGURU_EMAIL`, `FINANZGURU_ACCESS_TOKEN`, `FINANZGURU_REFRESH_TOKEN` |

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `finanzguru: command not found` | Add install dir to PATH: `export PATH="$HOME/.local/bin:$PATH"` (Unix) or `$env:Path += ";$env:LOCALAPPDATA\Programs\finanzguru"` (PowerShell) |
| macOS build fails | Install Python >= 3.10 (python.org/Homebrew) and try again; or `python3 -m pip install "git+https://github.com/soheilrt/finanzguru-cli.git"` |
| `Refresh failed` / login expired | Run `finanzguru login --email you@example.com`, then `finanzguru login --bank-access revolut --poll-consent` again |
| Export returns 402/403 | Excel export is a Finanzguru Plus/Genius feature |
| Stale data | Add `--refresh` or run `finanzguru cache refresh`; clear with `finanzguru cache clear` |
| Unsure what a mutation will send | Add `--dry-run` and inspect the JSON |

## Build from source (maintainers)

Requirements: Python >= 3.10, no runtime dependencies; PyInstaller for binaries.

```bash
python -m venv .venv && source .venv/bin/activate
python -m pip install -e .
finanzguru --help
```

Single-file binary:

```bash
python -m pip install -r requirements-build.txt
python scripts/build.py
# Linux/macOS: dist/finanzguru
# Windows:     dist\finanzguru.exe
```

Build options: `--onedir`, `--strip`, `--name`, `--output-dir`, and on macOS
`--target-arch x86_64|arm64|universal2` (default `universal2`; requires a universal2
Python — pass `arm64`/`x86_64` with architecture-specific Python such as Homebrew).

Local build + install helper:

```bash
python scripts/install_source.py --install-dir "$HOME/.local/bin"
```

On macOS/Linux this installs a fast-startup onedir bundle at
`~/.local/bin/finanzguru.bundle` with a `~/.local/bin/finanzguru` symlink (startup
is much faster than a PyInstaller onefile binary). Pass `--onefile` to the helper if
you specifically need the legacy single-file layout.

### Release binaries

GitHub Actions (`.github/workflows/build.yml`) runs tests and builds:

| Platform | Architecture | Release asset |
| --- | --- | --- |
| Linux | x86_64 | `finanzguru-linux-x86_64` |
| Linux | arm64 | `finanzguru-linux-arm64` |
| Windows | x86_64 | `finanzguru-windows-x86_64.exe` |
| macOS | Apple Silicon / Intel | built locally by `install.sh` from source |

Push a tag to build and publish a GitHub release:

```bash
git tag v0.8.0 && git push origin v0.8.0
```

## Architecture

```
src/finanzguru_cli/
├── config.py, errors.py, formatting.py   # constants, errors, output helpers
├── state.py, transport.py, cache.py      # state file, HTTP, local cache
├── auth.py, client.py                    # OAuth/login and authenticated API client
├── domain/                               # pure resolvers and views
├── services/                             # one class per API area (endpoint I/O)
└── commands/                             # Command classes + registry + Runtime factory
```

- **Isolation:** commands never call raw HTTP; services own endpoints; domain logic is pure.
- **Open/closed:** add a command by creating a `Command` subclass and registering it in
  `commands/__init__.py:default_commands()` — parser/dispatch stay unchanged.
- **Entry points:** `finanzguru` console script, `python -m finanzguru_cli`,
  `scripts/entry.py` (PyInstaller), and legacy `finanzguru_export.py` wrapper.

## Tests

```bash
python -m unittest discover -s tests -v
```

## License

MIT — see [LICENSE](LICENSE).
