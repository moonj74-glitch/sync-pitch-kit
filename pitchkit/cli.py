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
import json
import logging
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
    raw = cc.read_text_any(path)
    rows = []
    for row in csv.DictReader(raw.splitlines()):
        row = {_norm(k): csv_unsafe((v or "").strip()) for k, v in row.items() if k}
        if row.get("title"):
            rows.append(row)
    return rows


def gather_songs(args: argparse.Namespace, default_artist: str) -> list[dict]:
    songs: dict[str, dict] = {}
    if args.csv:
        csv_path = Path(args.csv)
        if not csv_path.exists():
            raise SystemExit(f"CSV not found: {csv_path}")
        for row in read_catalog_csv(csv_path):
            song = {k: row.get(k, "") for k in METADATA_FIELDS}
            song.update(title=row["title"], notes=row.get("notes", ""), lyrics=row.get("lyrics", ""))
            lf = row.get("lyrics_file")
            if lf:
                p = Path(lf)
                if not p.is_absolute():
                    p = csv_path.parent / p
                if p.exists():
                    song["lyrics"] = cc.read_text_any(p)
                else:
                    log.warning("%s: lyrics file not found (%s)", row["title"], p)
            songs[row["title"].lower()] = song
    if args.folder:
        folder = Path(args.folder)
        if not folder.is_dir():
            raise SystemExit(f"Folder not found: {folder}")
        for p in sorted(folder.iterdir()):
            if p.suffix.lower() not in cc.LYRIC_EXTS or p.name.lower().endswith(".notes.txt") or p.name.startswith("~$"):
                continue
            title = p.stem.replace("_", " ").strip()
            song = songs.setdefault(title.lower(), {k: "" for k in METADATA_FIELDS} | {"title": title, "notes": "", "lyrics": ""})
            if not song.get("lyrics"):
                song["lyrics"] = cc.read_text_any(p)
            side = p.parent / f"{p.stem}.notes.txt"
            if side.exists():
                song["notes"] = "\n\n".join(x for x in (song.get("notes"), cc.read_text_any(side)) if x)
    if not songs:
        raise SystemExit("Give --folder with lyric files and/or --csv with a title column.")
    out = []
    for song in songs.values():
        song["artist"] = song.get("artist") or default_artist
        if not song.get("lyrics") and not song.get("notes"):
            log.warning("%s: no lyrics or notes, skipped.", song["title"])
            continue
        out.append(song)
    if args.only:
        wanted = {t.lower() for t in args.only}
        out = [s for s in out if s["title"].lower() in wanted]
    return out


def profile_path(out_dir: Path, title: str) -> Path:
    return out_dir / "profiles" / f"{cc.safe_name(title)}.json"


def load_profiles(out_dir: Path) -> list[dict]:
    folder = out_dir / "profiles"
    if not folder.is_dir():
        return []
    out = []
    for p in sorted(folder.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except json.JSONDecodeError:
            log.warning("Unreadable profile %s skipped.", p)
    return out


def write_one_sheet(record: dict, contact: dict, out_dir: Path) -> Path:
    folder = out_dir / "One-Sheets"
    folder.mkdir(parents=True, exist_ok=True)
    path = cc.next_version_path(folder, f"{cc.safe_name(record['song']['title'])} - One-Sheet", ".docx")
    one_sheet_docx(record["profile"], record["song"], contact, record["made"], record["model"], path)
    return path


def write_catalog_files(summary: dict, records: list[dict], contact: dict, out_dir: Path, made: str, model: str) -> list[Path]:
    check_summary_titles(summary, [r["song"]["title"] for r in records])
    label = cc.safe_name(contact.get("label") or "Full Moon Music")
    doc_path = cc.next_version_path(out_dir, f"{label} - Sync Catalog Summary", ".docx")
    catalog_docx(summary, [r["profile"] for r in records], contact, made, model, doc_path)
    (out_dir / "catalog-summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    csv_path = cc.next_version_path(out_dir, f"{label} - Catalog Metadata", ".csv")
    metadata_csv([(r["profile"], r["song"]) for r in records], csv_path)
    return [doc_path, csv_path]


def _json_report(args: argparse.Namespace, **fields):
    """With --json, print(report) once at the end; stdout carries only that JSON, the log is on stderr."""
    report = {"program": PROGRAM, **fields}

    def finish(rc: int) -> int:
        if args.json:
            report["exit_code"] = rc
            print(json.dumps(report, indent=2, ensure_ascii=False))
        return rc
    return report, finish


def _settings(args, cfg):
    return dict(
        model=args.model or cfg.get("model", cc.DEFAULT_MODEL),
        effort=args.effort or cfg.get("effort", cc.DEFAULT_EFFORT),
        per_run=float(args.max_usd if args.max_usd is not None else cfg.get("per_run_cap_usd", 5.0)),
        monthly=float(args.monthly_cap if args.monthly_cap is not None else cfg.get("monthly_cap_usd", 150.0)),
    )


def _contact(cfg: dict) -> dict:
    contact = dict(DEFAULT_CONTACT)
    for key in ("artist", "label", "contact_name", "contact_email", "website"):
        if cfg.get(key):
            contact[key] = cfg[key]
    return contact


def cmd_build(args: argparse.Namespace) -> int:
    cfg = cc.load_config(args.config, "pitchkit")
    s = _settings(args, cfg)
    out_dir = Path(args.out or cfg.get("output_folder") or "Sync Pitch Kit")
    usage_log = cc.UsageLog(Path(cfg.get("usage_log") or cc.default_home() / "usage.jsonl"))
    cc.setup_logging(Path(args.log_file) if args.log_file else out_dir / "pitchkit-run.log", args.verbose)
    contact = _contact(cfg)
    made = _dt.date.today().isoformat()

    report, finish = _json_report(args, command="build", dry_run=bool(args.dry_run), model=s["model"], songs=[], files=[])
    songs = gather_songs(args, contact["artist"])
    todo = [x for x in songs if args.force or not profile_path(out_dir, x["title"]).exists()]
    if args.max_songs:
        todo = todo[: args.max_songs]
    log.info("sync-pitch-kit %s: %d song(s) to profile, %d already done, model %s, effort %s",
             __version__, len(todo), len(songs) - len(todo), s["model"], s["effort"])

    if args.dry_run:
        budget = cc.Budget(s["per_run"], s["monthly"], usage_log)
        total = 0.0
        for x in todo:
            est = cc.worst_case_cost(s["model"], SONG_SYSTEM + song_user_prompt(x) + json.dumps(SONG_SCHEMA), args.max_tokens)
            total += est
            report["songs"].append({"title": x["title"], "status": "planned", "max_usd": round(est, 4)})
            log.info("[dry run] %s: up to $%.2f", x["title"], est)
        if not args.no_summary:
            total += cc.worst_case_cost(s["model"], CATALOG_SYSTEM + "x" * 600 * max(1, len(songs)), args.max_tokens)
            log.info("[dry run] catalog summary: included in total")
        log.info("[dry run] Up to $%.2f. Month so far: $%.2f of $%.2f cap. Per-run cap $%.2f. Nothing was sent.",
                 total, budget.month_spent(), s["monthly"], s["per_run"])
        report.update(max_usd_total=round(total, 4), month_usd=round(budget.month_spent(), 6))
        return finish(0)

    budget = cc.Budget(s["per_run"], s["monthly"], usage_log)
    settings = cc.CallSettings(model=s["model"], effort=s["effort"], fallbacks=not args.no_fallbacks)
    failures, made_new = 0, 0
    client = None
    out_dir.mkdir(parents=True, exist_ok=True)
    with cc.RunLock(out_dir):
        for x in todo:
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
                )
            except cc.BudgetExceeded as exc:
                log.warning("%s", exc)
                report["songs"].append({"title": x["title"], "status": "held", "error": str(exc)})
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
            pp.parent.mkdir(parents=True, exist_ok=True)
            pp.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
            sheet = write_one_sheet(record, contact, out_dir)
            log.info("Wrote %s", sheet)
            report["songs"].append({"title": x["title"], "status": "written", "files": [str(pp), str(sheet)],
                                    "lyric_check": profile.get("clean_lyric_review", {}).get("status"),
                                    "warnings": quote_problems})
            made_new += 1

        records = load_profiles(out_dir)
        have_summary = (out_dir / "catalog-summary.json").exists()
        if records and not args.no_summary and (made_new or not have_summary or args.summary):
            try:
                client = client or cc.make_client()
            except cc.MissingKeyError as e:
                log.error(str(e))
                report["error"] = str(e)
                return finish(2)
            try:
                summary = cc.generate_json(
                    client, settings=settings, budget=budget, usage_log=usage_log, program=PROGRAM,
                    label="catalog summary", system=CATALOG_SYSTEM,
                    user=catalog_user_prompt([r["profile"] for r in records]), schema=CATALOG_SCHEMA,
                    max_tokens=args.max_tokens,
                )
                for p in write_catalog_files(summary, records, contact, out_dir, made, s["model"]):
                    log.info("Wrote %s", p)
                    report["files"].append(str(p))
                report["summary_warnings"] = [c for c in summary["cautions"] if c.startswith("Program check:")]
            except cc.BudgetExceeded as exc:
                report["summary_error"] = str(exc)
                log.warning("%s", exc)
            except cc.ClaudeCallError as exc:
                report["summary_error"] = str(exc)
                log.error("%s", exc)
                failures += 1
            except Exception as exc:
                report["summary_error"] = str(exc)
                log.error("Catalog summary failed: %s", exc)
                failures += 1
    report.update(spent_usd=round(budget.spent_this_run, 6), month_usd=round(budget.month_spent(), 6))
    log.info("Done. This run spent $%.2f; this month $%.2f of the $%.2f cap. Nothing was sent anywhere.",
             budget.spent_this_run, budget.month_spent(), s["monthly"])
    return finish(1 if failures else 0)


def cmd_render(args: argparse.Namespace) -> int:
    """Rebuild the Word files from saved profiles with the current contact details. No API use."""
    cfg = cc.load_config(args.config, "pitchkit")
    out_dir = Path(args.out or cfg.get("output_folder") or "Sync Pitch Kit")
    cc.setup_logging(None, False)
    contact = _contact(cfg)
    report, finish = _json_report(args, command="render", files=[])
    records = load_profiles(out_dir)
    if args.csv:
        meta = {r["title"].lower(): r for r in read_catalog_csv(Path(args.csv))}
        for r in records:
            row = meta.get(r["song"]["title"].lower())
            if row:
                r["song"].update({k: row[k] for k in METADATA_FIELDS if row.get(k)})
    for r in records:
        report["files"].append(str(write_one_sheet(r, contact, out_dir)))
        log.info("Wrote %s", report["files"][-1])
    summary_json = out_dir / "catalog-summary.json"
    if records and summary_json.exists():
        summary = json.loads(summary_json.read_text(encoding="utf-8"))
        for p in write_catalog_files(summary, records, contact, out_dir, _dt.date.today().isoformat(), records[0]["model"]):
            log.info("Wrote %s", p)
            report["files"].append(str(p))
    return finish(0)


def cmd_usage(args: argparse.Namespace) -> int:
    cfg = cc.load_config(args.config, "pitchkit")
    usage_log = cc.UsageLog(Path(cfg.get("usage_log") or cc.default_home() / "usage.jsonl"))
    if not args.json:
        print(usage_log.summary(args.month))
        return 0
    month = args.month or _dt.date.today().strftime("%Y-%m")
    rows = [r for r in usage_log.records() if str(r.get("time", "")).startswith(month)]
    by_prog: dict[str, list[dict]] = {}
    for r in rows:
        by_prog.setdefault(r.get("program", "?"), []).append(r)
    payload = {
        "month": month,
        "calls": len(rows),
        "total_usd": round(sum(r.get("cost_usd", 0.0) for r in rows), 6),
        "by_program": {
            prog: {
                "calls": len(rs),
                "usd": round(sum(x.get("cost_usd", 0.0) for x in rs), 6),
                "input_tokens": sum(int(x.get("input_tokens", 0) or 0) for x in rs),
                "output_tokens": sum(int(x.get("output_tokens", 0) or 0) for x in rs),
            }
            for prog, rs in sorted(by_prog.items())
        },
    }
    print(json.dumps(payload, indent=2))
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
    return args.func(args)
