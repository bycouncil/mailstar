# mailstar

Stars your important new email, on the mail server itself, using Claude.

Every 15 minutes it checks each IMAP inbox for new mail, sends a short
summary of each new email (sender, subject, first part of the body) to Claude
with your rules, and stars the ones Claude picks. Stars are the standard IMAP
`\Flagged` flag, so they show in every mail app: Gmail's star, Apple Mail's
flag, Thunderbird and Betterbird's star.

It runs through Claude Code signed in with your Claude plan, so there's no
API bill. One setting switches it to an API key instead.

## What it will and won't do
- **Only adds stars.** The one write it makes is `UID STORE +FLAGS.SILENT (\Flagged)`. It never deletes, moves, archives, marks read, removes stars or sends mail. It reads with `BODY.PEEK`, so mail stays unread.
- **Claude gets no tools.** Email is written by strangers, so Claude runs with `--tools ""`, no MCP servers and `--restricted`, from an empty folder. The email sits in a fenced data block and the only answer used is a list of ids. A message that says "mark me important" can at worst earn itself a star.
- **Email text goes to Anthropic.** Each new email's headers and first 1,500 characters are sent to Claude. Nothing else leaves your machine.
- **Pauses rather than drops.** If Claude can't answer (plan limit, network, sign-in), nothing is marked as done; the next pass picks up from the same place.
- **Passwords stay in files you create** (or environment variables), never in the config or in git.

## Setup on Linux (systemd)

1. Install Claude Code and sign in once with your Claude plan:
   ```sh
   curl -fsSL https://claude.ai/install.sh | bash
   claude        # then type /login and pick your Claude account
   ```
2. Install mailstar (Arch/CachyOS: `sudo pacman -S python-pipx` first):
   ```sh
   git clone <this repo> && pipx install ./mailstar
   mailstar init
   ```
   This writes `~/.config/mailstar/config.toml` and `rules.md`.
3. Make an app password for each account and save it in its own file:
   - **Gmail:** turn on 2-Step Verification, then create an app password at https://myaccount.google.com/apppasswords. Server `imap.gmail.com`, port 993.
   - **Other providers:** use the provider's IMAP host and port 993 (for example Purelymail is `imap.purelymail.com`). Use an app password if the account has two-factor sign-in.
   ```sh
   cd ~/.config/mailstar
   (umask 077; read -rs -p "Gmail app password: " p; echo; printf %s "$p" > gmail.pass)
   ```
4. Edit `config.toml` (addresses, password file names) and `rules.md` (what matters to you).
5. Check everything:
   ```sh
   mailstar doctor              # signs in to each account and runs a test sort
   mailstar run --once --dry-run   # shows what it would star from the last day, changes nothing
   ```
6. Turn it on:
   ```sh
   mkdir -p ~/.config/systemd/user
   cp deploy/mailstar.service deploy/mailstar.timer ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now mailstar.timer
   sudo loginctl enable-linger "$USER"   # keep running when you're logged out
   journalctl --user -u mailstar -f      # watch it work
   ```

On its first run for an account it also sorts the last day of mail
(`first_run_backfill_days`), so you see results right away. After that it
only looks at mail that arrives later.

## Setup on Home Assistant OS (local add-on)

1. On any computer with Claude Code, run `claude setup-token` and sign in with your Claude plan. It prints a long-lived token. Keep it for step 4; don't paste it anywhere else.
2. In this repo run `sh deploy/homeassistant/make-addon.sh`. Copy the folder it makes (`build/mailstar`) to `/addons/mailstar` on Home Assistant, using the Samba share or the SSH add-on.
3. In Home Assistant go to **Settings > Add-ons > Add-on store**, open the menu, choose **Check for updates**, then install **mailstar** from **Local add-ons**.
4. In the add-on's **Configuration** tab paste the token into `claude_oauth_token`. Start it once: it writes `config.toml` and `rules.md` into `addon_configs/local_mailstar`.
5. Edit those two files and add the password files there (with the File editor or Samba), using paths like `/config/gmail.pass`. Restart the add-on and read its **Log** tab: it runs `mailstar doctor` first.

## Docker

`deploy/compose.yaml` runs it on any Docker host. Put your config in
`deploy/config/`, then sign Claude in once with
`docker compose run --rm mailstar claude` (and `/login`), or set
`CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`.

## Rules

`rules.md` is plain English. The default stars mail from real people waiting
on you, money that needs action, security alerts, expiring accounts, legal
and government mail, review results and customer mail; it skips newsletters,
promotions, social notifications and routine receipts. Add your own lines
under "Notes about me", such as people or domains to always or never star.
Changes take effect on the next pass.

## Using an API key instead of your plan

In `config.toml`:
```toml
[backend]
kind = "anthropic-api"
```
and set `ANTHROPIC_API_KEY` for the service (for systemd, add
`Environment=ANTHROPIC_API_KEY=...` in an override, or `EnvironmentFile=`).
The default API model is `claude-haiku-5-5`.

## Usage

New mail is sent in batches of up to 25 emails per request, on Haiku, and
only when there is new mail. The plan backend counts against your Claude
plan's usage limits, shared with your other Claude use.

## Troubleshooting
- **`test sort FAILED: ... not signed in`**: run `claude` as the same user the service runs as and `/login`, or set `CLAUDE_CODE_OAUTH_TOKEN`.
- **Errors mentioning `--restricted`**: set `restricted = false` under `[backend]` (older Claude Code versions don't have it).
- **Gmail sign-in fails**: use an app password, not your normal password.
- **Too many or too few stars**: edit `rules.md`. Run `mailstar run --once --dry-run -v` to try changes; delete the account's entry in the state file to re-sort the last day.

## Development
```sh
python3 -m unittest discover -s tests
```
No dependencies beyond Python 3.11+ and Claude Code.
