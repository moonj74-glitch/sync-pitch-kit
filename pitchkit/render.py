"""Word one-sheets, the catalog summary document, and the metadata sheet."""
from __future__ import annotations

import csv
import re
from pathlib import Path

DRAFT_LINE = "DRAFT one-sheet for Jason to check. Not sent anywhere."
FILL = "[fill in]"


def _doc():
    import docx
    from docx.shared import Inches, Pt

    doc = docx.Document()
    for s in doc.sections:
        s.left_margin = s.right_margin = Inches(0.8)
        s.top_margin = s.bottom_margin = Inches(0.7)
    st = doc.styles["Normal"]
    st.font.name = "Georgia"
    st.font.size = Pt(10.5)
    return doc


def _bullets(doc, items):
    for it in items:
        doc.add_paragraph(it, style="List Bullet")


def _labeled(doc, label, text):
    p = doc.add_paragraph()
    p.add_run(label + ": ").bold = True
    p.add_run(text)


def _printable(value):
    """Word files can't hold control characters; drop them rather than lose the whole document."""
    if isinstance(value, str):
        return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]", "", value)
    if isinstance(value, list):
        return [_printable(v) for v in value]
    if isinstance(value, dict):
        return {k: _printable(v) for k, v in value.items()}
    return value


def one_sheet_docx(profile: dict, song: dict, contact: dict, made: str, model: str, path: Path) -> None:
    profile, song, contact = _printable(profile), _printable(song), _printable(contact)
    doc = _doc()
    note = doc.add_paragraph()
    r = note.add_run(DRAFT_LINE + f" Made {made} with {model}.")
    r.italic = True

    doc.add_heading(song["title"], 0)
    artist = song.get("artist") or contact.get("artist") or "Jason Moon"
    doc.add_paragraph(artist + (f" - {song['album']}" if song.get("album") else "") + (f" ({song['year']})" if song.get("year") else ""))
    doc.add_paragraph().add_run(profile.get("logline", "")).bold = True
    doc.add_paragraph(profile.get("pitch_blurb", ""))

    doc.add_heading("Sound", 1)
    _labeled(doc, "Genre", ", ".join(profile.get("genre_tags", [])))
    _labeled(doc, "Mood", ", ".join(profile.get("moods", [])))
    _labeled(doc, "Themes", ", ".join(profile.get("themes", [])))
    _labeled(doc, "Energy", f"{profile.get('energy', '')}; {profile.get('tempo_feel', '')}")
    _labeled(doc, "Vocal", profile.get("vocal", ""))
    _labeled(doc, "Instrumentation", profile.get("instrumentation", ""))

    doc.add_heading("Where it fits", 1)
    _labeled(doc, "Placement types", ", ".join(profile.get("placement_categories", [])))
    for s in profile.get("best_scene_types", []):
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(s["scene"] + ": ").bold = True
        p.add_run(s["why"])

    if profile.get("comparable_placements"):
        doc.add_heading("Reference points (check before quoting)", 1)
        for c in profile["comparable_placements"]:
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(c["reference"] + ": ").bold = True
            p.add_run(c["how_it_compares"])

    if profile.get("key_lyric_moments") or profile.get("edit_points"):
        doc.add_heading("Key moments and edit points", 1)
        for m in profile.get("key_lyric_moments", []):
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(f"\"{m['lines']}\" ").italic = True
            p.add_run(m["use"])
        _bullets(doc, profile.get("edit_points", []))

    review = profile.get("clean_lyric_review") or {}
    doc.add_heading(f"Lyric check: {review.get('status', 'not checked')}", 1)
    if review.get("summary"):
        doc.add_paragraph(review["summary"])
    for issue in review.get("issues", []):
        p = doc.add_paragraph(style="List Bullet")
        p.add_run(f"\"{issue['lines']}\" ").italic = True
        p.add_run(f"{issue['concern']} Suggestion: {issue['suggestion']}")

    doc.add_heading("Rights and details", 1)
    for label, key in (
        ("Writers", "writers"), ("Publisher", "publisher"), ("One-stop (master and publishing)", "one_stop"),
        ("Instrumental available", "instrumental_available"), ("Length", "duration"), ("BPM", "bpm"),
        ("Key", "key"), ("ISRC", "isrc"), ("Listen", "link"),
    ):
        _labeled(doc, label, str(song.get(key) or FILL))

    doc.add_heading("Contact", 1)
    for label, key in (("Artist", "artist"), ("Label", "label"), ("Contact", "contact_name"),
                       ("Email", "contact_email"), ("Website", "website")):
        _labeled(doc, label, str(contact.get(key) or FILL))

    if profile.get("search_keywords"):
        _labeled(doc, "Search keywords", ", ".join(profile["search_keywords"]))
    if profile.get("cautions"):
        doc.add_heading("Before you send", 1)
        _bullets(doc, profile["cautions"])
    doc.save(str(path))


def catalog_docx(summary: dict, profiles: list[dict], contact: dict, made: str, model: str, path: Path) -> None:
    summary, profiles, contact = _printable(summary), _printable(profiles), _printable(contact)
    doc = _doc()
    note = doc.add_paragraph()
    note.add_run(f"DRAFT catalog summary for Jason to check. Not sent anywhere. Made {made} with {model}.").italic = True
    doc.add_heading(f"{contact.get('label') or 'Full Moon Music'} - Sync Catalog Summary", 0)
    doc.add_paragraph(f"{len(profiles)} songs profiled.")
    doc.add_heading("Overview", 1)
    doc.add_paragraph(summary.get("overview", ""))

    if summary.get("lead_songs"):
        doc.add_heading("Songs to lead with", 1)
        for s in summary["lead_songs"]:
            p = doc.add_paragraph(style="List Number")
            p.add_run(s["title"] + ": ").bold = True
            p.add_run(s["why"])
    if summary.get("strongest_fits"):
        doc.add_heading("Strongest fits by kind of brief", 1)
        for f in summary["strongest_fits"]:
            p = doc.add_paragraph(style="List Bullet")
            p.add_run(f"{f['category']} ({', '.join(f['songs'])}): ").bold = True
            p.add_run(f["why"])

    doc.add_heading("Every song at a glance", 1)
    table = doc.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    for cell, head in zip(table.rows[0].cells, ["Song", "Energy", "Mood", "Fits", "Lyric check"]):
        cell.text = ""
        cell.paragraphs[0].add_run(head).bold = True
    for p in sorted(profiles, key=lambda x: (x.get("title") or "").lower()):
        row = table.add_row().cells
        row[0].text = p.get("title", "")
        row[1].text = p.get("energy", "")
        row[2].text = ", ".join(p.get("moods", [])[:4])
        row[3].text = ", ".join(p.get("placement_categories", [])[:4])
        row[4].text = (p.get("clean_lyric_review") or {}).get("status", "")

    for heading, key in (("Gaps in the catalog", "gaps"), ("Cautions", "cautions")):
        if summary.get(key):
            doc.add_heading(heading, 1)
            _bullets(doc, summary[key])
    doc.save(str(path))


SHEET_COLUMNS = [
    "title", "artist", "album", "year", "writers", "publisher", "one_stop", "duration", "bpm", "key",
    "energy", "genre_tags", "moods", "themes", "placement_categories", "lyric_check", "logline", "search_keywords",
]

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def csv_safe(value) -> str:
    """Neutralize spreadsheet formula injection.

    A cell starting with = + - @ (or a tab/CR) is parsed as a formula by Excel,
    LibreOffice and Google Sheets. Prefixing with an apostrophe keeps the text
    intact but inert; the underlying value (writers, rights, titles) is unchanged.
    """
    text = "" if value is None else str(value)
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def csv_unsafe(text: str) -> str:
    """Undo csv_safe when our own metadata sheet is read back, so '-yes stays -yes on a re-render."""
    if text.startswith("'") and text[1:].startswith(_FORMULA_PREFIXES):
        return text[1:]
    return text


def _words(text: str) -> str:
    return " ".join(re.sub(r"[\W_]+", " ", (text or "").lower()).split())


def check_quotes(profile: dict, lyrics: str) -> list[str]:
    """Quoted lyric lines that are not word for word in the lyrics (a one-sheet must quote exactly).
    A quote may join lines with '/', a line break or an ellipsis; each piece is checked."""
    source = f" {_words(lyrics)} "
    if not source.strip():
        return []
    quotes = [m.get("lines", "") for m in profile.get("key_lyric_moments", [])]
    quotes += [i.get("lines", "") for i in (profile.get("clean_lyric_review") or {}).get("issues", [])]
    bad = []
    for q in quotes:
        pieces = [_words(p) for p in re.split(r"/|\n|\.\.\.|…", q)]
        if any(p and f" {p} " not in source for p in pieces):
            bad.append(f'Program check: "{q}" is not word for word in the lyrics; fix the quote before sending.')
    return bad


def check_summary_titles(summary: dict, titles: list[str]) -> list[str]:
    """Drop song titles the catalog summary made up (the prompt allows only real ones) and say so."""
    known = {t.lower(): t for t in titles}
    unknown: list[str] = []
    for fit in summary.get("strongest_fits", []):
        unknown += [s for s in fit.get("songs", []) if s.lower() not in known]
        fit["songs"] = [known[s.lower()] for s in fit.get("songs", []) if s.lower() in known]
    unknown += [s["title"] for s in summary.get("lead_songs", []) if s.get("title", "").lower() not in known]
    summary["lead_songs"] = [s for s in summary.get("lead_songs", []) if s.get("title", "").lower() in known]
    summary["strongest_fits"] = [f for f in summary.get("strongest_fits", []) if f["songs"]]
    notes = [f'Program check: removed "{t}", which is not a song in the catalog.' for t in {u.lower(): u for u in unknown}.values()]
    summary["cautions"] = list(summary.get("cautions", [])) + notes
    return notes


def metadata_csv(rows: list[tuple[dict, dict]], path: Path) -> None:
    """One row per song, ready to paste into an agency's metadata form (UTF-8 with BOM so Excel reads it)."""
    with open(path, "x", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=SHEET_COLUMNS)
        w.writeheader()
        for profile, song in sorted(rows, key=lambda r: r[1]["title"].lower()):
            row = {
                "title": song["title"],
                "artist": song.get("artist", ""),
                "album": song.get("album", ""),
                "year": song.get("year", ""),
                "writers": song.get("writers", ""),
                "publisher": song.get("publisher", ""),
                "one_stop": song.get("one_stop", ""),
                "duration": song.get("duration", ""),
                "bpm": song.get("bpm", ""),
                "key": song.get("key", ""),
                "energy": profile.get("energy", ""),
                "genre_tags": "; ".join(profile.get("genre_tags", [])),
                "moods": "; ".join(profile.get("moods", [])),
                "themes": "; ".join(profile.get("themes", [])),
                "placement_categories": "; ".join(profile.get("placement_categories", [])),
                "lyric_check": (profile.get("clean_lyric_review") or {}).get("status", ""),
                "logline": profile.get("logline", ""),
                "search_keywords": "; ".join(profile.get("search_keywords", [])),
            }
            w.writerow({k: csv_safe(v) for k, v in row.items()})
