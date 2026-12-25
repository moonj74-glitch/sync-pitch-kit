# Sync Pitch Kit

Builds draft sync-licensing pitch material for the Jason Moon / Full Moon Music catalog, using the
Claude API (your monthly API credits):

- a **one-sheet** per song (Word): logline, pitch blurb, genre, mood, themes, energy, the scene types it
  fits, reference points, key lyric moments and edit points, a clean-lyric check, rights and contact;
- a **catalog summary** (Word): where the catalog is strongest, songs to lead with, gaps, cautions;
- a **catalog metadata sheet** (CSV) ready to copy into agency upload forms.

**Drafts only.** It never sends email, uploads, or submits anything anywhere. Everything is a file for
you to read and send yourself.

It runs from the command line with no windows, so Windows Task Scheduler can run it in the background.

## One-time setup on Windows

1. Install Python 3.11 or newer from python.org (tick "Add python.exe to PATH").
2. Get the code and install it:

   ```
   git clone https://github.com/moonj74-glitch/sync-pitch-kit.git
   cd sync-pitch-kit
   py -m pip install .
   ```

3. Give it your API key once, in your own terminal (don't paste the key into any chat):

   ```
   setx BACKGROUND_ANTHROPIC_API_KEY "sk-ant-...your key..."
   ```

   Use this exact name, `BACKGROUND_ANTHROPIC_API_KEY`. Don't set `ANTHROPIC_API_KEY` system-wide:
   Claude Code on the same PC would then bill your API credits instead of your Claude plan.

4. Copy `config.example.toml` to `C:\Users\jason\.claude-credit-tools\config.toml`. Under `[pitchkit]`,
   fill in `contact_email` and anything else you want on the one-sheets. Blank details print as
   `[fill in]`. The shot list maker reads the same file.

## Your song list

Either or both:

- **A folder of lyric files** (`.txt`, `.docx`, `.md`, `.lrc`), one per song, named by title. Add
  notes in `Song Title.notes.txt` (the story behind it, co-writers, what you want it pitched for).
- **A catalog CSV** with a `title` column and any of: `writers, publisher, one_stop,
  instrumental_available, album, year, duration, bpm, key, genre, explicit, isrc, link, lyrics_file,
  lyrics, notes`. See `catalog.example.csv`. Rights and writer splits come only from this file;
  Claude never makes them up.

When both are given, rows are matched to lyric files by title.

## Running it

Dry run first (shows what would run and the most it could cost; sends nothing):

```
pitchkit build --folder "C:\Users\jason\Lyrics" --csv "C:\Users\jason\catalog.csv" --dry-run
```

Build:

```
pitchkit build --folder "C:\Users\jason\Lyrics" --csv "C:\Users\jason\catalog.csv" --out "C:\Users\jason\Dropbox\Sync Pitch Kit"
```

Songs already profiled are skipped, so you can add lyric files over time and re-run. The catalog
summary is rewritten (as a new version) whenever new songs were added.

- `--only "Death Comes Knocking" "Love & Light"` does just those songs.
- `--force` re-profiles songs (new files get `v2`; the earlier saved profile and summary move to `older\`).
- `build` also checks the songs it did earlier against the CSV. If a writer, split or other detail changed, it makes
  that one-sheet and the metadata sheet again for free, and the new details are kept for every later run.
- `pitchkit render --out "..." --csv "..."` rebuilds the Word files from the saved profiles with updated
  rights or contact details. It uses no API credits. A column that is in the CSV but empty clears that detail
  on the sheet (say, a song that is no longer one-stop); a column that isn't there leaves it alone. You can give it the Catalog Metadata CSV it wrote,
  edited in Excel: values the program escaped with a leading `'` (so Excel won't run them as formulas)
  are read back unchanged.
- `pitchkit usage` shows this month's spend for both programs.
- For scripts and AI agents (Vibe, GPT): add `--json` to `build`, `render` or `usage`. Standard output is
  then one JSON object (songs, files written, warnings, spend); the log stays on standard error.

Output folder layout:

```
Sync Pitch Kit\
  One-Sheets\<Song> - One-Sheet.docx
  Full Moon Music - Sync Catalog Summary.docx
  Full Moon Music - Catalog Metadata.csv
  profiles\<Song>.json          (saved Claude output, used by render and the summary)
  pitchkit-run.log
```

## Before you send a one-sheet

Read it. "Reference points" are comparisons ("in the vein of"), not claims about where your song has
been used; check any named show or film before quoting it. The lyric check is a first pass.

Lines starting "Program check:" under "Before you send" come from the program, not Claude: a quoted
lyric that is not word for word in your lyrics, or a song title the catalog summary invented (it is
removed from the summary and named there).

## Spending limits

Same as the shot list maker, and they share one usage log:

- `--max-usd` (default $5.00) per run, `--monthly-cap` (default $150.00) for the month across both programs.
- Before each call it works out the most that call could cost and sets that much aside, or skips the call if a cap
  would be passed. Both programs do this through the same file, so running them together can't pass the monthly
  cap. Update both together: an older copy of either one doesn't see what the other has set aside.
- If a call breaks off and its cost never comes back, the most it could have cost stays counted for the month.
- `usage --json` gives `null` for an amount that can't be known and lists the reasons under `problems`. A report made
  while another program is finishing a call can count that call twice for a moment. The check before a call can't.
- If a line in the usage log can't be read, priced or dated, no paid call is made and the message names the line. A
  damaged line could be a call nobody has counted. Check the real spend in the Claude Console, keep a copy of the
  file, then correct that line. The programs never change or clear the log themselves. Reports still work.
- A model with no listed price is refused. To use a newer one, add its published prices to `config.toml`.
- Real tokens and cost are logged to `C:\Users\jason\.claude-credit-tools\usage.jsonl`.
- An answer that was paid for but could not be saved is kept next to that log and used on the next run for free. A song
  that brings no usable answer is paid for three times at most; after that, change the song or `--max-tokens`, or use `--force`.
- Default model Claude Opus 5.5 (`claude-opus-5-5`), effort `high`. If Claude declines a song the API
  retries it on Claude Opus 5 (`--no-fallbacks` turns that off).

## Running it in the background (Task Scheduler)

Find `pythonw.exe` with `where pythonw`, then:

```
schtasks /Create /TN "Sync Pitch Kit" /SC WEEKLY /D SAT /ST 02:00 /TR "\"C:\Path\To\pythonw.exe\" -m pitchkit build --folder \"C:\Users\jason\Lyrics\" --csv \"C:\Users\jason\catalog.csv\" --out \"C:\Users\jason\Dropbox\Sync Pitch Kit\""
```

`pythonw` shows no window. Each run writes `pitchkit-run.log` in the output folder.

## Tests

```
py -m pip install .[test]
py -m pytest
```

The tests use a fake Claude client, so they spend nothing.
