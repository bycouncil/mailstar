# mailstar

Stars your important new email, on the mail server itself, using Claude (or Gemini).

Every 15 minutes it checks each IMAP inbox for new mail, sends a short
summary of each new email (sender, subject, first part of the body) to Claude
with your rules, and stars the ones Claude picks. Stars are the standard IMAP
`\Flagged` flag, so they show in every mail app: Gmail's star, Apple Mail's
flag, Thunderbird and Betterbird's star.

It runs through Claude Code signed in with your Claude plan, so there's no
API bill. One setting switches it to a Claude or Gemini API key instead.

## What it will and won't do
- **Only adds stars.** The one write it makes is `UID STORE +FLAGS.SILENT (\Flagged)`. It never deletes, moves, archives, marks read, removes stars or sends mail. It reads with `BODY.PEEK`, so mail stays unread.
- **Claude gets no tools.** Email is written by strangers, so Claude runs with `--tools ""`, no MCP servers and `--restricted`, from an empty folder. The email sits in a fenced data block and the only answer used is a list of ids. A message that says "mark me important" can at worst earn itself a star.
- **Email text goes to the AI provider.** Each new email's headers and first 1,500 characters are sent to Anthropic, or to Google if you pick Gemini. With **Learn from my mail** on, so do a few counts about each sender and the senders and subjects of up to 30 emails whose stars you changed (see below). Nothing else about your mail leaves your machine. On Gemini's free tier Google may use that text to improve its products; the paid tier doesn't.
- **Pauses rather than drops.** If Claude can't answer (plan limit, network, sign-in), nothing is marked as done; the next pass picks up from the same place.
- **Passwords stay on your machine**, in files you create, environment variables or the Home Assistant app's settings.

## Setup on Linux (systemd)

1. Install Claude Code and sign in once with your Claude plan:
   ```sh
   curl -fsSL https://claude.ai/install.sh | bash
   claude        # then type /login and pick your Claude account
   ```
2. Install mailstar (Arch/CachyOS: `sudo pacman -S python-pipx` first):
   ```sh
   git clone https://github.com/bycouncil/mailstar && pipx install ./mailstar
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

## Setup on Home Assistant

Needs Home Assistant OS or Supervised.

1. Go to **Settings > Apps > Install app**. In the app store open the menu, choose **Repositories** and add `https://github.com/bycouncil/mailstar`.
2. Install **mailstar** from the store. Home Assistant builds it on your machine, which takes a few minutes.
3. In the app's **Configuration** tab, pick what sorts your mail and fill in the matching field:
   - **Claude subscription** (no API bill): on any computer with Claude Code, run `claude setup-token`, sign in, and paste the token it prints into **Claude subscription token**.
   - **Claude API**: an Anthropic API key.
   - **Gemini API**: a Gemini API key from Google AI Studio.
4. Add each inbox under **Email accounts**: the email address and password are enough for most providers. Gmail needs an app password (see step 3 of the Linux setup).
5. To try it first, turn on **Dry run**: it logs what it would star and changes nothing.
6. Start the app and read its **Log** tab. It runs `mailstar doctor` first, then checks mail every 15 minutes.

Your rules are the **Star** and **Don't star** lists in the same tab. Versions
before 0.3.0 kept them in a `rules.md` file, which is no longer read.
Home Assistant keeps the app's settings, passwords included, and puts them in
its backups, so encrypt those.

If an account or the AI has been failing for an hour, the app sends a
notification, and another when it works again. Put your phone's notify action
in **Send alerts to**, or leave it empty to see alerts inside Home Assistant.
Turn on **Watchdog** on the app's **Info** tab to restart it after a crash.

## Finding the IMAP server

If you leave the server empty, mailstar looks up the domain of the address
(never the full address) in Thunderbird's public provider list, then checks
which provider receives the domain's mail using Google's public DNS. If it
can't find one, the log says so and you can fill it in. Outlook and Microsoft
365 don't work, because they no longer allow password sign-in.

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

On Home Assistant the same rules are two lists in the app's settings; restart
the app after changing them.

## Learning from your mail

Like Gmail's importance markers, mailstar looks at what you do and not only at
the text. For each new email it tells the AI:

- how often you wrote to the sender in the last year, and whether the email answers one you sent
- how many of the sender's emails from the last 90 days you read and answered (up to 50)
- on Gmail, whether Gmail marked it important, as a weak hint

It also shows the AI stars you added by hand and mailstar's stars you took
off, so starring a missed email or removing a wrong star teaches it. Your rules
still come first. The folders are opened read-only for this. To turn it off,
use **Learn from my mail** in the Home Assistant app or `use_history = false`
under `[general]`.

## Using an API key instead of your plan

On Home Assistant, change **Sort mail with** in the app's Configuration tab.
Elsewhere, in `config.toml`:
```toml
[backend]
kind = "anthropic-api"   # or "gemini-api"
```
and set `ANTHROPIC_API_KEY` or `GEMINI_API_KEY` for the service (for systemd,
add `Environment=ANTHROPIC_API_KEY=...` in an override, or `EnvironmentFile=`).
The default models are `claude-haiku-5-5` and `gemini-3.5-flash-lite`.

Google AI Pro and Ultra subscriptions aren't supported: they only work through
Antigravity CLI, whose terms don't allow using it as a model backend for other
tools.

## Usage

New mail is sent in batches of up to 25 emails per request, on Haiku, and
only when there is new mail. With Gemini it uses Flash-Lite. The plan backend counts against your Claude
plan's usage limits, shared with your other Claude use.

## Troubleshooting
- **`test sort FAILED: ... not signed in`**: run `claude` as the same user the service runs as and `/login`, or set `CLAUDE_CODE_OAUTH_TOKEN`.
- **Errors mentioning `--restricted`**: set `restricted = false` under `[backend]` (older Claude Code versions don't have it).
- **Gmail sign-in fails**: use an app password, not your normal password.
- **Too many or too few stars**: edit `rules.md`, or the lists in the Home Assistant app. On Linux, run `mailstar run --once --dry-run -v` to try changes; delete the account's entry in the state file to re-sort the last day.

## Development
```sh
python3 -m unittest discover -s tests
```
No dependencies beyond Python 3.11+ and Claude Code.
