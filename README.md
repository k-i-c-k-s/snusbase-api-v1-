# Snusbase CLI

A lightweight Python terminal client for Snusbase. Use it to view database statistics or check an email address you own or administer for breach exposure. The email check reports dataset names and counts for the matches returned by the API.

## Setup

1. Clone or download this repository and open a terminal in the folder containing `snusbase_cli.py`.
2. Make sure Python 3.8 or later is installed. The script uses only the Python standard library.
3. Have a valid Snusbase API key and an internet connection available.

The script prompts for your API key without displaying it. For non-interactive use, set `SNUSBASE_API_KEY` in the environment before running the script. Keep your key out of source files and commits.

## Usage

### Windows PowerShell

```powershell
py snusbase_cli.py stats
py snusbase_cli.py check-email you@example.com
```

### macOS or Linux

```bash
python3 snusbase_cli.py stats
python3 snusbase_cli.py check-email you@example.com
```

Replace `you@example.com` with an address you own or administer. The script sends the address to Snusbase to perform the lookup.

Both commands print JSON. The `stats` command prints the API's statistics response. The `check-email` command reports `matches_returned` for the total number of rows returned and `datasets` for the count per dataset.

Run `py snusbase_cli.py --help` on Windows or `python3 snusbase_cli.py --help` on macOS or Linux to see the available commands.

## API compatibility

The script expects search results to be grouped by dataset. The API endpoints and response format have yet to be verified against the live service.
