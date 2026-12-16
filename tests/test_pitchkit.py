import csv
import json

import docx
import pytest

from pitchkit import cli
from pitchkit import creditcore as cc
from pitchkit.prompts import CATALOG_SCHEMA, SONG_SCHEMA
from tests.conftest import FakeClient, message


def profile(title="Song 1"):
    return {
        "title": title, "logline": "A quiet reckoning on a back porch.", "pitch_blurb": "Acoustic folk with a slow build.",
        "genre_tags": ["folk", "americana"], "moods": ["reflective", "hopeful"], "themes": ["mortality", "friendship"],
        "energy": "medium-low", "tempo_feel": "slow 6/8", "vocal": "male baritone", "instrumentation": "guitar, fiddle",
        "placement_categories": ["tv drama", "documentary"],
        "best_scene_types": [{"scene": "Funeral montage", "why": "Gentle and resigned."}],
        "comparable_placements": [{"reference": "In the vein of a slow folk closer on a family drama", "how_it_compares": "Similar arc."}],
        "key_lyric_moments": [{"lines": "Death comes knocking", "use": "Title hit at 0:45 for a reveal."}],
        "edit_points": ["Clean cold ending at 3:58."],
        "clean_lyric_review": {"status": "clean", "summary": "Broadcast-safe as written.", "issues": []},
        "search_keywords": ["porch", "grief"], "cautions": ["Confirm co-writer split."],
    }


SUMMARY = {"overview": "Strong on reflective drama.", "strongest_fits": [{"category": "tv drama", "songs": ["Song 1"], "why": "Warm."}],
           "lead_songs": [{"title": "Song 1", "why": "Clear hook."}], "gaps": ["No upbeat songs."], "cautions": []}


def setup_inputs(tmp_path, n=2):
    folder = tmp_path / "lyrics"
    folder.mkdir()
    for i in range(n):
        (folder / f"Song {i + 1}.txt").write_text("Death comes knocking\nat my door\n", encoding="utf-8")
    (folder / "Song 1.notes.txt").write_text("Co-written with a friend.", encoding="utf-8")
    csv_path = tmp_path / "catalog.csv"
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Title", "Writers", "One Stop", "Year"])
        w.writerow(["Song 1", "Writer A (50%), Writer B (50%)", "yes", "2020"])
    return folder, csv_path


def test_build_writes_one_sheets_summary_and_sheet(tmp_path, home, monkeypatch):
    fake = FakeClient([message(profile("Song 1")), message(profile("Song 2")), message(SUMMARY)])
    monkeypatch.setattr(cc, "make_client", lambda: fake)
    folder, csv_path = setup_inputs(tmp_path)
    out = tmp_path / "kit"
    assert cli.main(["build", "--folder", str(folder), "--csv", str(csv_path), "--out", str(out)]) == 0
    assert len(fake.calls) == 3
    sheet = out / "One-Sheets" / "Song 1 - One-Sheet.docx"
    assert sheet.exists() and (out / "One-Sheets" / "Song 2 - One-Sheet.docx").exists()
    text = "\n".join(p.text for p in docx.Document(str(sheet)).paragraphs)
    assert "Not sent anywhere" in text
    assert "Writer A (50%), Writer B (50%)" in text
    assert "Full Moon Music" in text and "[fill in]" in text  # email left for Jason to fill in
    assert (out / "Full Moon Music - Sync Catalog Summary.docx").exists()
    rows = list(csv.DictReader(open(out / "Full Moon Music - Catalog Metadata.csv", encoding="utf-8-sig")))
    assert [r["title"] for r in rows] == ["Song 1", "Song 2"] and rows[0]["one_stop"] == "yes"

    first = fake.calls[0]
    assert first["model"] == "claude-opus-5-5" and first["fallbacks"] == "default"
    assert first["output_config"]["format"]["schema"] is SONG_SCHEMA
    assert "Co-written with a friend." in first["messages"][0]["content"]
    assert "Writer A" in first["messages"][0]["content"]
    assert fake.calls[2]["output_config"]["format"]["schema"] is CATALOG_SCHEMA
    assert len(cc.UsageLog(home / "usage.jsonl").records()) == 3


def test_rerun_skips_done_songs_and_summary(tmp_path, home, monkeypatch):
    fake = FakeClient([message(profile("Song 1")), message(SUMMARY)])
    monkeypatch.setattr(cc, "make_client", lambda: fake)
    folder, _ = setup_inputs(tmp_path, n=1)
    out = tmp_path / "kit"
    assert cli.main(["build", "--folder", str(folder), "--out", str(out)]) == 0
    assert cli.main(["build", "--folder", str(folder), "--out", str(out)]) == 0
    assert len(fake.calls) == 2


def test_new_song_adds_profile_and_new_summary_version(tmp_path, home, monkeypatch):
    fake = FakeClient([message(profile("Song 1")), message(SUMMARY)])
    monkeypatch.setattr(cc, "make_client", lambda: fake)
    folder, _ = setup_inputs(tmp_path, n=1)
    out = tmp_path / "kit"
    cli.main(["build", "--folder", str(folder), "--out", str(out)])
    (folder / "Song 2.txt").write_text("New words", encoding="utf-8")
    fake.answers += [message(profile("Song 2")), message(SUMMARY)]
    assert cli.main(["build", "--folder", str(folder), "--out", str(out)]) == 0
    assert (out / "Full Moon Music - Sync Catalog Summary v2.docx").exists()
    assert "Song 1" in fake.calls[-1]["messages"][0]["content"] and "Song 2" in fake.calls[-1]["messages"][0]["content"]


def test_caps_stop_calls(tmp_path, home, monkeypatch):
    fake = FakeClient([])
    monkeypatch.setattr(cc, "make_client", lambda: fake)
    folder, _ = setup_inputs(tmp_path)
    assert cli.main(["build", "--folder", str(folder), "--out", str(tmp_path / "k"), "--max-usd", "0.01"]) == 0
    assert fake.calls == []


def test_dry_run_sends_nothing(tmp_path, home, monkeypatch):
    monkeypatch.setattr(cc, "make_client", lambda: (_ for _ in ()).throw(AssertionError("no API in dry run")))
    folder, csv_path = setup_inputs(tmp_path)
    assert cli.main(["build", "--folder", str(folder), "--csv", str(csv_path), "--out", str(tmp_path / "k"), "--dry-run"]) == 0


def test_bad_json_counts_as_failure_and_keeps_going(tmp_path, home, monkeypatch):
    fake = FakeClient([message("not json"), message(profile("Song 2")), message(SUMMARY)])
    monkeypatch.setattr(cc, "make_client", lambda: fake)
    folder, _ = setup_inputs(tmp_path)
    out = tmp_path / "kit"
    assert cli.main(["build", "--folder", str(folder), "--out", str(out)]) == 1
    assert not (out / "profiles" / "Song 1.json").exists()
    assert (out / "profiles" / "Song 2.json").exists()


def test_render_uses_updated_csv_without_api(tmp_path, home, monkeypatch):
    fake = FakeClient([message(profile("Song 1")), message(SUMMARY)])
    monkeypatch.setattr(cc, "make_client", lambda: fake)
    folder, _ = setup_inputs(tmp_path, n=1)
    out = tmp_path / "kit"
    cli.main(["build", "--folder", str(folder), "--out", str(out)])
    new_csv = tmp_path / "new.csv"
    new_csv.write_text("title,publisher\nSong 1,Full Moon Music (BMI)\n", encoding="utf-8")
    monkeypatch.setattr(cc, "make_client", lambda: (_ for _ in ()).throw(AssertionError("render must not call the API")))
    assert cli.main(["render", "--out", str(out), "--csv", str(new_csv)]) == 0
    text = "\n".join(p.text for p in docx.Document(str(out / "One-Sheets" / "Song 1 - One-Sheet v2.docx")).paragraphs)
    assert "Full Moon Music (BMI)" in text


def test_config_contact_and_model(tmp_path, home, monkeypatch):
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(
        '[common]\nmonthly_cap_usd = 120\n[pitchkit]\neffort = "xhigh"\ncontact_email = "me@example.com"\n', encoding="utf-8")
    fake = FakeClient([message(profile("Song 1")), message(SUMMARY)])
    monkeypatch.setattr(cc, "make_client", lambda: fake)
    folder, _ = setup_inputs(tmp_path, n=1)
    out = tmp_path / "kit"
    assert cli.main(["build", "--folder", str(folder), "--out", str(out)]) == 0
    assert fake.calls[0]["output_config"]["effort"] == "xhigh"
    text = "\n".join(p.text for p in docx.Document(str(out / "One-Sheets" / "Song 1 - One-Sheet.docx")).paragraphs)
    assert "me@example.com" in text


@pytest.mark.parametrize("schema", [SONG_SCHEMA, CATALOG_SCHEMA])
def test_schemas_strict(schema):
    def walk(node):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
            for v in node["properties"].values():
                walk(v)
        if node.get("type") == "array":
            walk(node["items"])

    walk(schema)


def test_key_comes_only_from_background_variable(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-be-used")
    monkeypatch.delenv("BACKGROUND_ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(cc.MissingKeyError):
        cc.make_client()
    monkeypatch.setenv("BACKGROUND_ANTHROPIC_API_KEY", "sk-background")
    assert cc.make_client().api_key == "sk-background"


def test_missing_key_stops_cleanly(tmp_path, home, monkeypatch):
    monkeypatch.delenv("BACKGROUND_ANTHROPIC_API_KEY", raising=False)
    folder, csv_path = setup_inputs(tmp_path)
    assert cli.main(["build", "--folder", str(folder), "--csv", str(csv_path), "--out", str(tmp_path / "kit")]) == 2


def test_csv_safe_leaves_normal_text_alone():
    from pitchkit.render import csv_safe
    assert csv_safe("Jason Moon (100%)") == "Jason Moon (100%)"
    assert csv_safe("3:58") == "3:58"
    assert csv_safe("") == ""
    assert csv_safe(None) == ""
    assert csv_safe(2020) == "2020"


def test_metadata_csv_neutralizes_formula_injection_but_preserves_values(tmp_path):
    from pitchkit.render import metadata_csv
    song = {
        "title": "=HYPERLINK(\"http://evil.example\", \"Click\")",
        "artist": "Jason Moon",
        "writers": "+cmd|'/c calc'!A1",
        "publisher": "@Full Moon Music",
        "one_stop": "-yes",
        "duration": "3:58",
    }
    prof = profile("Evil Song")
    prof["logline"] = "=1+1"
    prof["genre_tags"] = ["\t=SUM(A1)"]
    metadata_csv([(prof, song)], tmp_path / "meta.csv")
    with open(tmp_path / "meta.csv", newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    r = rows[0]
    assert r["title"] == "'=HYPERLINK(\"http://evil.example\", \"Click\")"
    assert r["writers"] == "'+cmd|'/c calc'!A1"
    assert r["publisher"] == "'@Full Moon Music"
    assert r["one_stop"] == "'-yes"
    assert r["logline"] == "'=1+1"
    assert r["genre_tags"] == "'\t=SUM(A1)"
    assert r["artist"] == "Jason Moon"
    assert r["duration"] == "3:58"


def test_usage_json_is_machine_readable(home, capsys):
    log = cc.UsageLog(home / "usage.jsonl")
    log.append({"program": "pitchkit", "item": "Song 1", "cost_usd": 0.5, "input_tokens": 100, "output_tokens": 200})
    log.append({"program": "shotlist-maker", "item": "x", "cost_usd": 0.25, "input_tokens": 10, "output_tokens": 20})
    assert cli.main(["usage", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["calls"] == 2 and payload["total_usd"] == 0.75
    assert payload["by_program"]["pitchkit"] == {"calls": 1, "usd": 0.5, "input_tokens": 100, "output_tokens": 200}
    assert payload["by_program"]["shotlist-maker"]["output_tokens"] == 20
