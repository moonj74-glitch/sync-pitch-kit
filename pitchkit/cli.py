"""Command line for the sync pitch kit builder.

    pitchkit build --folder "D:\\Lyrics" --csv "D:\\catalog.csv" --out "D:\\Sync Pitch Kit"
    pitchkit render --out "D:\\Sync Pitch Kit"      (rebuild Word files from saved profiles; no API use)
    pitchkit usage

It writes drafts only. It never sends email, uploads or submits anything.
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import io
import json
import logging
import math
import os
from pathlib import Path
from typing import Optional

from . import __version__
from . import creditcore as cc
from .prompts import CATALOG_SCHEMA, CATALOG_SYSTEM, METADATA_FIELDS, SONG_SCHEMA, SONG_SYSTEM, catalog_user_prompt, song_user_prompt
from .render import catalog_docx, check_quotes, check_summary_titles, csv_unsafe, metadata_csv, one_sheet_docx

PROGRAM = "sync-pitch-kit"
log = logging.getLogger(PROGRAM)

DEFAULT_CONTACT = {"artist": "Jason Moon", "label": "Full Moon Music", "website": "jasonmoon.org/music"}


def _norm(key: str) -> str:
    return key.strip().lower().replace(" ", "_").replace("-", "_")


def read_catalog_csv(path: Path) -> list[dict]:
    if not path.is_file():
        raise SystemExit(f"CSV not found: {path}")
    reader = csv.DictReader(io.StringIO(cc.read_text_any(path), newline=""))
    if "title" not in [_norm(k) for k in reader.fieldnames or []]:
        raise SystemExit(f"{path.name} has no \"title\" column, so its rows can't be matched to songs. "
                         "Save it from Excel as CSV (comma separated).")
    rows = []
    for row in reader:
        row = {_norm(k): csv_unsafe((v or "").replace("\r\n", "\n").strip()) for k, v in row.items() if k}
        if row.get("title"):
            rows.append(row)
    seen: set[str] = set()
    for row in rows:
        if row["title"].lower() in seen:
            raise SystemExit(f"{path.name} lists \"{row['title']}\" more than once, so it isn't clear which rights are right. "
                             "Keep one row for it.")
        seen.add(row["title"].lower())
    return rows


def _read_named(p: Path, chosen: Path, title: str) -> str:
    """Read a file, naming it first if it (or what it links to) is outside the chosen folder."""
    if not p.resolve().is_relative_to(chosen.resolve()):
        log.warning("%s: this text comes from another folder: %s", title, p.resolve())
    return cc.read_text_any(p)


def gather_songs(args: argparse.Namespace, default_artist: str, unread: Optional[dict] = None) -> list[dict]:
    """unread, if given, is filled with title: problem for each song left out because one of its files can't be read."""
    songs: dict[str, dict] = {}
    unread = {} if unread is None else unread
    missing: dict[str, Path] = {}

    def read(p: Path, chosen: Path, title: str) -> str:
        try:
            return _read_named(p, chosen, title)
        except Exception as exc:  # one damaged file shouldn't stop the others
            unread[title] = f"{p.name} can't be read: {exc}"
            log.error("%s: %s", title, unread[title])
            return ""

    if args.csv:
        csv_path = Path(args.csv)
        for row in read_catalog_csv(csv_path):
            song = {k: row.get(k, "") for k in METADATA_FIELDS}
            song.update(title=row["title"], notes=row.get("notes", ""), lyrics=row.get("lyrics", ""))
            lf = row.get("lyrics_file")
            if lf:
                p = Path(lf)
                if not p.is_absolute():
                    p = csv_path.parent / p
                if p.exists():
                    song["lyrics"] = read(p, csv_path.parent, row["title"])
                else:
                    missing[row["title"]] = p
                    log.warning("%s: lyrics file not found (%s)", row["title"], p)
            songs[row["title"].lower()] = song
    if args.folder:
        folder = Path(args.folder)
        if not folder.is_dir():
            raise SystemExit(f"Folder not found: {folder}")
        listed = list(songs.values())  # from the CSV, where a title may hold a "?" that a file name can't

        def in_csv(name: str) -> Optional[dict]:
            same = [s for s in listed if cc.safe_name(s["title"]).lower() == cc.safe_name(name).lower()]
            return same[0] if len(same) == 1 else None

        noted = set()
        for p in sorted(folder.iterdir()):
            if p.suffix.lower() not in cc.LYRIC_EXTS or p.stem.lower().endswith(".notes") or p.name.startswith("~$"):
                continue
            title = p.stem.replace("_", " ").strip()
            song = songs.get(title.lower()) or in_csv(title) or songs.setdefault(
                title.lower(), {k: "" for k in METADATA_FIELDS} | {"title": title, "notes": "", "lyrics": ""})
            if not song.get("lyrics"):
                song["lyrics"] = read(p, folder, song["title"])
            side = p.parent / f"{p.stem}.notes.txt"
            if side.exists():
                noted.add(side.name.lower())
                song["notes"] = "\n\n".join(x for x in (song.get("notes"), read(side, folder, song["title"])) if x)
        for side in sorted(folder.iterdir()):  # an instrumental has notes and no lyric file
            if side.name.lower().endswith(".notes.txt") and side.name.lower() not in noted:
                song = in_csv(side.name[:-len(".notes.txt")])
                if song:
                    song["notes"] = "\n\n".join(x for x in (song.get("notes"), read(side, folder, song["title"])) if x)
    if not songs:
        raise SystemExit("Give --folder with lyric files and/or --csv with a title column.")
    out = []
    for song in songs.values():
        if song["title"] in missing and not song.get("lyrics"):  # it has words, so it is not an instrumental
            unread[song["title"]] = f"{missing[song['title']].name} is not there"
        if song["title"] in unread:
            continue
        song["artist"] = song.get("artist") or default_artist
        if not song.get("lyrics") and not song.get("notes"):
            log.warning("%s: no lyrics or notes, skipped.", song["title"])
            continue
        out.append(song)
    if args.only:
        wanted = {t.lower() for t in args.only}
        unknown = [t for t in args.only if t.lower() not in {t.lower() for t in [*unread, *(s["title"] for s in out)]}]
        if unknown:
            raise SystemExit("--only: no song called " + ", ".join(f'"{t}"' for t in unknown))
        out = [s for s in out if s["title"].lower() in wanted]
        for t in [t for t in unread if t.lower() not in wanted]:
            del unread[t]
    return out


def profile_path(out_dir: Path, title: str) -> Path:
    return out_dir / "profiles" / f"{cc.safe_name(title)}.json"


def read_profile(path: Path) -> Optional[dict]:
    """A saved profile, or None if the file is damaged or isn't one."""
    try:
        r = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(r["song"]["title"], str) and isinstance(r["profile"], dict) and "made" in r and "model" in r:
            return r
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def save_json(path: Path, data: dict, out_dir: Path, keep_older: bool = True) -> None:
    """Write all of the new file or none of it, and move an earlier one to 'older' instead of replacing it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    if keep_older and path.exists():
        older = out_dir / "older"
        older.mkdir(parents=True, exist_ok=True)
        os.replace(path, cc.next_version_path(older, f"{path.stem} {_dt.date.today().isoformat()}", path.suffix))
    os.replace(part, path)


def _money(value, name: str) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError):
        n = math.nan
    if not math.isfinite(n) or n < 0:
        raise SystemExit(f"{name} must be an amount in dollars like 5.00, not {value!r}.")
    return n


def load_profiles(out_dir: Path) -> list[dict]:
    folder = out_dir / "profiles"
    if not folder.is_dir():
        return []
    out = []
    for p in sorted(folder.glob("*.json")):
        record = read_profile(p)
        if record:
            out.append(record)
        else:
            log.warning("Unreadable profile %s skipped.", p)
    return out


def update_rights(records: list[dict], csv_path: Path) -> list[dict]:
    """Bring saved songs up to date with the catalog CSV, so an old writer or split can't come back on a later sheet.
    Uses no API. Returns the songs that changed; save each one after its sheets are written, so that a run that stops in
    between finds it changed again."""
    rows = read_catalog_csv(csv_path)
    meta = {r["title"].lower(): r for r in rows}
    saved = {r["song"]["title"].lower() for r in records}
    changed = []
    for r in records:
        title = r["song"]["title"]
        same = [x for x in rows if cc.safe_name(x["title"]).lower() == cc.safe_name(title).lower() and x["title"].lower() not in saved]
        row = meta.get(title.lower()) or (same[0] if len(same) == 1 else None)
        if not row:
            continue
        if row["title"].lower() != title.lower():  # saved under its file's name, which can't hold the "?" the CSV has
            r["song"]["title"] = r["profile"]["title"] = row["title"]
            changed.append(r)
        # A column that is there but empty means the detail was taken away (say, no longer one-stop)
        new = {k: row[k] for k in METADATA_FIELDS if row.get(k) or (k in row and k != "artist")}
        if any(str(r["song"].get(k) or "") != v for k, v in new.items()):
            r["song"].update(new)
            if not any(r is c for c in changed):
                changed.append(r)
    return changed


def saved_summary(out_dir: Path) -> Optional[dict]:
    """The catalog summary from an earlier run, or None if there isn't one. A damaged one is a ValueError."""
    path = out_dir / "catalog-summary.json"
    if not path.exists():
        return None
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(saved, dict):
            raise ValueError("it does not hold a summary")
        return saved
    except (OSError, ValueError) as exc:
        raise ValueError(f"{path.name} is damaged ({exc}), so the catalog summary was not rebuilt.") from exc


def write_one_sheet(record: dict, contact: dict, out_dir: Path) -> Path:
    folder = out_dir / "One-Sheets"
    folder.mkdir(parents=True, exist_ok=True)
    path = cc.next_version_path(folder, f"{cc.safe_name(record['song']['title'])} - One-Sheet", ".docx")
    one_sheet_docx(record["profile"], record["song"], contact, record["made"], record["model"], path)
    return path


def write_catalog_files(summary: dict, records: list[dict], contact: dict, out_dir: Path, made: str, model: str,
                        save_summary: bool = True) -> list[Path]:
    check_summary_titles(summary, [r["song"]["title"] for r in records])
    summary_path = out_dir / "catalog-summary.json"
    if save_summary:  # first, because it was paid for
        save_json(summary_path, summary, out_dir)
    label = cc.safe_name(contact.get("label") or "Full Moon Music")
    doc_path = cc.next_version_path(out_dir, f"{label} - Sync Catalog Summary", ".docx")
    catalog_docx(summary, [r["profile"] for r in records], contact, made, model, doc_path)
    csv_path = cc.next_version_path(out_dir, f"{label} - Catalog Metadata", ".csv")
    metadata_csv([(r["profile"], r["song"]) for r in records], csv_path)
    if save_summary:  # finished: without this line the next run does the job again, from the answer it kept
        save_json(summary_path, {**summary, "made_from": sorted(r["song"]["title"] for r in records)}, out_dir, keep_older=False)
    return [doc_path, csv_path]


def _json_report(args: argparse.Namespace, **fields):
    """With --json, print(report) once at the end; stdout carries only that JSON, the log is on stderr."""
    report = {"program": PROGRAM, **fields}

    def finish(rc: int) -> int:
        if args.json:
            report["exit_code"] = rc
            print(json.dumps(report, indent=2))  # ASCII: a Windows pipe may not be UTF-8
        return rc
    return report, finish


def _settings(args, cfg):
    return dict(
        model=args.model or cfg.get("model", cc.DEFAULT_MODEL),
        effort=args.effort or cfg.get("effort", cc.DEFAULT_EFFORT),
        per_run=_money(args.max_usd if args.max_usd is not None else cfg.get("per_run_cap_usd", 5.0), "The per-run cap"),
        monthly=_money(args.monthly_cap if args.monthly_cap is not None else cfg.get("monthly_cap_usd", 150.0), "The monthly cap"),
    )


def _contact(cfg: dict) -> dict:
    contact = dict(DEFAULT_CONTACT)
    for key in ("artist", "label", "contact_name", "contact_email", "website"):
        if cfg.get(key):
            contact[key] = cfg[key]
    return contact


def cmd_build(args: argparse.Namespace) -> int:
    cfg = cc.load_config(args.config, "pitchkit")
    cc.add_prices(cfg)
    s = _settings(args, cfg)
    if args.max_tokens < 1:
        raise SystemExit(f"--max-tokens must be 1 or more, not {args.max_tokens}.")
    try:
        for m in cc.attempts(s["model"], not args.no_fallbacks):
            cc.price_for(m)
    except cc.PriceUnknown as exc:
        raise SystemExit(str(exc))
    out_dir = Path(args.out or cfg.get("output_folder") or "Sync Pitch Kit")
    usage_log = cc.UsageLog(Path(cfg.get("usage_log") or cc.default_home() / "usage.jsonl"))
    cc.setup_logging(Path(args.log_file) if args.log_file else out_dir / "pitchkit-run.log", args.verbose)
    contact = _contact(cfg)
    made = _dt.date.today().isoformat()

    report, finish = _json_report(args, command="build", dry_run=bool(args.dry_run), model=s["model"], songs=[], files=[])
    unread: dict[str, str] = {}
    songs = gather_songs(args, contact["artist"], unread)
    if args.max_songs is not None and args.max_songs < 1:
        raise SystemExit(f"--max-songs must be 1 or more, not {args.max_songs}.")
    todo, failures = [], len(unread)
    report["songs"] += [{"title": t, "status": "failed", "error": problem} for t, problem in unread.items()]
    using: dict[str, str] = {}
    titles = {x["title"].lower() for x in songs}
    for x in songs:
        path = profile_path(out_dir, x["title"])
        saved = read_profile(path)
        # "Who Are You?" and "Who Are You" would share one file name, and one would replace the other
        other = using.get(path.name.casefold()) or (saved["song"]["title"] if saved else x["title"])
        if args.csv and path.name.casefold() not in using and other.lower() not in titles:
            other = x["title"]  # the same song, saved before its title came from the CSV
        if other.lower() != x["title"].lower():
            problem = f'"{x["title"]}" would be saved under the same file name as "{other}". Change one of the titles.'
            log.error(problem)
            report["songs"].append({"title": x["title"], "status": "failed", "error": problem})
            failures += 1
            continue
        using[path.name.casefold()] = x["title"]
        if args.force or not saved:
            todo.append(x)
    for x in todo[args.max_songs:] if args.max_songs else []:
        report["songs"].append({"title": x["title"], "status": "not_started", "error": "--max-songs reached"})
    if args.max_songs:
        todo = todo[: args.max_songs]
    log.info("sync-pitch-kit %s: %d song(s) to profile, %d already done, model %s, effort %s",
             __version__, len(todo), len(songs) - len(todo), s["model"], s["effort"])

    if args.dry_run:
        budget = cc.Budget(s["per_run"], s["monthly"], usage_log)
        total = 0.0
        for x in todo:
            est = cc.worst_case_cost(s["model"], SONG_SYSTEM + song_user_prompt(x) + json.dumps(SONG_SCHEMA), args.max_tokens,
                                     not args.no_fallbacks)
            total += est
            report["songs"].append({"title": x["title"], "status": "planned", "max_usd": round(est, 4)})
            log.info("[dry run] %s: up to $%.2f", x["title"], est)
        if not args.no_summary:
            total += cc.worst_case_cost(s["model"], CATALOG_SYSTEM + json.dumps(CATALOG_SCHEMA) + "x" * 2000 * max(1, len(
                {r["song"]["title"].lower() for r in load_profiles(out_dir)} | {x["title"].lower() for x in todo})),
                                         args.max_tokens, not args.no_fallbacks)
            log.info("[dry run] catalog summary: included in total")
        month = budget.month_report()
        spent = month["month_usd"]
        log.info("[dry run] Up to $%.2f. Month so far: %s of $%.2f cap. Per-run cap $%.2f. Nothing was sent.",
                 total, "unknown" if spent is None else f"${spent:.2f}", s["monthly"], s["per_run"])
        if spent is None:
            log.warning("[dry run] A real run would be refused. %s", month["month_error"])
            report["may_stop_at_cap"] = True
        elif total > s["per_run"] or spent + total > s["monthly"]:
            log.warning("[dry run] That could pass a cap, so a real run may stop before the last song.")
            report["may_stop_at_cap"] = True
        report.update(max_usd_total=round(total, 4), **month)
        return finish(1 if failures else 0)

    budget = cc.Budget(s["per_run"], s["monthly"], usage_log)
    settings = cc.CallSettings(model=s["model"], effort=s["effort"], fallbacks=not args.no_fallbacks)
    made_new = 0
    client = None
    out_dir.mkdir(parents=True, exist_ok=True)
    with cc.RunLock(out_dir):
        for i, x in enumerate(todo):
            try:
                client = client or cc.make_client()
            except cc.MissingKeyError as e:
                log.error(str(e))
                report["error"] = str(e)
                return finish(2)
            try:
                profile = cc.generate_json(
                    client, settings=settings, budget=budget, usage_log=usage_log, program=PROGRAM, label=x["title"],
                    system=SONG_SYSTEM, user=song_user_prompt(x), schema=SONG_SCHEMA, max_tokens=args.max_tokens,
                    keep=True, fresh=args.force,
                )
            except cc.BudgetExceeded as exc:
                log.warning("%s", exc)
                report["songs"].append({"title": x["title"], "status": "held", "error": str(exc)})
                unknown = isinstance(exc, cc.LedgerUnreadable)
                failures += unknown  # a cap is a normal stop; a spending record nobody can read needs a person
                for later in todo[i + 1:]:
                    report["songs"].append({"title": later["title"], "status": "not_started",
                                            "error": "this month's spend can't be checked" if unknown else "a spending cap was reached"})
                break
            except cc.ClaudeCallError as exc:
                log.error("%s", exc)
                report["songs"].append({"title": x["title"], "status": "failed", "error": str(exc)})
                failures += 1
                continue
            except Exception as exc:
                report["songs"].append({"title": x["title"], "status": "failed", "error": str(exc)})
                if _fatal(exc):
                    log.error("Stopping: %s", exc)
                    return finish(2)
                log.error("%s failed: %s", x["title"], exc)
                failures += 1
                continue
            profile["title"] = x["title"]
            quote_problems = check_quotes(profile, x.get("lyrics", ""))
            profile["cautions"] = list(profile.get("cautions", [])) + quote_problems
            for q in quote_problems:
                log.warning("%s: %s", x["title"], q)
            record = {"song": x, "profile": profile, "made": made, "model": s["model"]}
            pp = profile_path(out_dir, x["title"])
            entry = {"title": x["title"], "status": "written", "files": [str(pp)],
                     "lyric_check": profile.get("clean_lyric_review", {}).get("status"), "warnings": quote_problems}
            report["songs"].append(entry)
            try:
                save_json(pp, record, out_dir)
            except OSError as exc:  # full disk, locked folder: later songs would be paid for and lost too
                log.error("Stopping: the profile for %s could not be saved: %s", x["title"], exc)
                entry.update(status="failed", files=[], error=f"could not be saved: {exc}")
                return finish(1)
            cc.answer_saved(usage_log, PROGRAM, x["title"])
            made_new += 1
            try:
                sheet = write_one_sheet(record, contact, out_dir)
            except Exception as exc:
                problem = f"The one-sheet could not be written ({exc}). The profile is safe; 'pitchkit render' makes the sheet for free."
                log.error("%s: %s", x["title"], problem)
                entry.update(status="partly_written", error=problem)
                failures += 1
                continue
            log.info("Wrote %s", sheet)
            entry["files"].append(str(sheet))

        records = load_profiles(out_dir)
        have_summary = (out_dir / "catalog-summary.json").exists()
        changed = update_rights(records, Path(args.csv)) if args.csv else []
        sheeted = []
        for r in changed:  # a song profiled earlier whose rights or details are different in the CSV now
            title = r["song"]["title"]
            try:
                report["files"].append(str(write_one_sheet(r, contact, out_dir)))
                sheeted.append(r)
            except OSError as exc:
                problem = f"its details changed in the CSV, but its one-sheet could not be made again ({exc}). Run this again."
                log.error("%s: %s", title, problem)
                report["songs"].append({"title": title, "status": "failed", "error": problem})
                failures += 1
            else:
                log.info("%s: its details changed in the CSV, so its one-sheet was made again (no API use).", title)
        report["details_updated"] = [r["song"]["title"] for r in changed]
        try:  # a song added while the summary was held, failed or turned off still belongs in it
            made_from = (saved_summary(out_dir) or {}).get("made_from")
        except ValueError:  # a damaged summary is told below, not paid for again unasked
            made_from = sorted(r["song"]["title"] for r in records)
        whole = len(records) == len(list((out_dir / "profiles").glob("*.json")))  # one that can't be read now is not a song taken out
        behind = whole and made_from != sorted(r["song"]["title"] for r in records)
        new_summary = records and not args.no_summary and (made_new or not have_summary or args.summary or behind)

        def keep_details() -> int:
            """Only when every sheet has the changed details are they saved; until then the next run tries again."""
            try:
                for r in sheeted:
                    save_json(profile_path(out_dir, r["song"]["title"]), r, out_dir)
            except OSError as exc:
                log.error("The changed details could not be saved: %s. Run this again.", exc)
                report["details_error"] = str(exc)
                return 1
            return 0

        def sheet_from_saved_summary() -> int:
            """Without a new summary, the changed details still reach the metadata sheet. Returns how many problems."""
            if not (changed and have_summary):
                return keep_details()
            try:
                report["files"] += [str(p) for p in write_catalog_files(saved_summary(out_dir), records, contact, out_dir,
                                                                        made, s["model"], save_summary=False)]
            except (OSError, ValueError) as exc:
                log.error(str(exc))
                report["summary_error"] = str(exc)
                return 1
            return keep_details()

        if not new_summary:
            failures += sheet_from_saved_summary()
        else:
            try:
                client = client or cc.make_client()
            except cc.MissingKeyError as e:
                sheet_from_saved_summary()
                log.error(str(e))
                report["error"] = str(e)
                return finish(2)
            try:
                summary = cc.generate_json(
                    client, settings=settings, budget=budget, usage_log=usage_log, program=PROGRAM,
                    label="catalog summary", system=CATALOG_SYSTEM,
                    user=catalog_user_prompt([r["profile"] for r in records]), schema=CATALOG_SCHEMA,
                    max_tokens=args.max_tokens, keep=True, fresh=args.force,
                )
                written = write_catalog_files(summary, records, contact, out_dir, made, s["model"])
                cc.answer_saved(usage_log, PROGRAM, "catalog summary")
                for p in written:
                    log.info("Wrote %s", p)
                    report["files"].append(str(p))
                report["summary_warnings"] = [c for c in summary["cautions"] if c.startswith("Program check:")]
            except cc.BudgetExceeded as exc:
                report["summary_error"] = str(exc)
                failures += isinstance(exc, cc.LedgerUnreadable)
                log.warning("%s", exc)
            except cc.ClaudeCallError as exc:
                report["summary_error"] = str(exc)
                log.error("%s", exc)
                failures += 1
            except Exception as exc:
                report["summary_error"] = str(exc)
                log.error("Catalog summary failed: %s", exc)
                failures += 1
            failures += sheet_from_saved_summary() if "summary_error" in report else keep_details()
    month = budget.month_report()
    report.update(spent_usd=round(budget.spent_this_run, 6), **month)
    log.info("Done. This run spent $%.2f; this month %s of the $%.2f cap. Nothing was sent anywhere.",
             budget.spent_this_run, "unknown" if month["month_usd"] is None else f"${month['month_usd']:.2f}", s["monthly"])
    return finish(1 if failures else 0)


def cmd_render(args: argparse.Namespace) -> int:
    """Rebuild the Word files from saved profiles with the current contact details. No API use."""
    cfg = cc.load_config(args.config, "pitchkit")
    out_dir = Path(args.out or cfg.get("output_folder") or "Sync Pitch Kit")
    cc.setup_logging(None, False)
    contact = _contact(cfg)
    report, finish = _json_report(args, command="render", files=[])
    records = load_profiles(out_dir)
    changed = update_rights(records, Path(args.csv)) if args.csv else []
    for r in records:
        report["files"].append(str(write_one_sheet(r, contact, out_dir)))
        log.info("Wrote %s", report["files"][-1])
    try:
        summary = saved_summary(out_dir)
    except ValueError as exc:
        log.error(str(exc))
        report["error"] = str(exc)
        return finish(1)
    if records and summary is not None:
        for p in write_catalog_files(summary, records, contact, out_dir, _dt.date.today().isoformat(), records[0]["model"],
                                     save_summary=False):
            log.info("Wrote %s", p)
            report["files"].append(str(p))
    for r in changed:  # last: a run that stops before this finds the change again
        save_json(profile_path(out_dir, r["song"]["title"]), r, out_dir)
    return finish(0)


def cmd_usage(args: argparse.Namespace) -> int:
    cfg = cc.load_config(args.config, "pitchkit")
    usage_log = cc.UsageLog(Path(cfg.get("usage_log") or cc.default_home() / "usage.jsonl"))
    if not args.json:
        print(usage_log.summary(args.month))
        return 0
    print(json.dumps(usage_log.report(args.month), indent=2, allow_nan=False))
    return 0


def _fatal(exc: Exception) -> bool:
    try:
        import anthropic
    except ImportError:  # pragma: no cover
        return True
    return isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.APIConnectionError))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pitchkit", description="Draft sync one-sheets and a catalog summary with Claude. Never sends anything.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="command", required=True)

    b = sub.add_parser("build", help="Profile new songs, write one-sheets, update the catalog summary.")
    b.add_argument("--folder", help="Folder of lyric files (.txt, .docx, .md, .lrc); 'Song.notes.txt' adds notes.")
    b.add_argument("--csv", help="Catalog CSV (title, writers, publisher, one_stop, lyrics_file, notes, ...).")
    b.add_argument("--out", help="Output folder (default 'Sync Pitch Kit', or output_folder in config).")
    b.add_argument("--only", nargs="+", help="Only these song titles.")
    b.add_argument("--model", help=f"Claude model (default {cc.DEFAULT_MODEL}).")
    b.add_argument("--effort", choices=["low", "medium", "high", "xhigh", "max"], help=f"Default {cc.DEFAULT_EFFORT}.")
    b.add_argument("--max-tokens", type=int, default=16000)
    b.add_argument("--max-usd", type=float, help="Most this run may spend (default 5.00).")
    b.add_argument("--monthly-cap", type=float, help="Stop once this month's logged spend would pass this (default 150.00).")
    b.add_argument("--max-songs", type=int)
    b.add_argument("--force", action="store_true", help="Re-profile songs already done (new files get v2; nothing overwritten).")
    b.add_argument("--summary", action="store_true", help="Rewrite the catalog summary even if no new songs.")
    b.add_argument("--no-summary", action="store_true")
    b.add_argument("--no-fallbacks", action="store_true")
    b.add_argument("--dry-run", action="store_true", help="Show what would run and the most it could cost; send nothing.")
    b.add_argument("--json", action="store_true", help="Print a machine-readable summary (files, warnings, spend) for scripts and AI agents.")
    b.add_argument("--config")
    b.add_argument("--log-file")
    b.add_argument("-v", "--verbose", action="store_true")
    b.set_defaults(func=cmd_build)

    r = sub.add_parser("render", help="Rebuild the Word files from saved profiles (no API use).")
    r.add_argument("--out")
    r.add_argument("--csv", help="Take updated rights/metadata from this CSV.")
    r.add_argument("--json", action="store_true", help="Print the files written as JSON for scripts and AI agents.")
    r.add_argument("--config")
    r.set_defaults(func=cmd_render)

    u = sub.add_parser("usage", help="Show this month's Claude API spend from the shared usage log.")
    u.add_argument("--month")
    u.add_argument("--json", action="store_true", help="Print machine-readable JSON for scripts and AI agents.")
    u.add_argument("--config")
    u.set_defaults(func=cmd_usage)
    return ap


def main(argv: Optional[list[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except SystemExit as exc:
        if getattr(args, "json", False) and isinstance(exc.code, str):  # keep stdout one JSON object
            print(json.dumps({"program": PROGRAM, "error": exc.code, "exit_code": 1}, indent=2))
            log.error(exc.code)
            return 1
        raise
