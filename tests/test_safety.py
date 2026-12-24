"""Spending, saved work and rights details: each of these went wrong before 2026-12-20. Fake client only."""
import json

import docx
import pytest

from pitchkit import cli
from pitchkit import creditcore as cc
from tests.conftest import FakeClient, message
from tests.test_pitchkit import SUMMARY, profile


@pytest.fixture
def kit(tmp_path, home, monkeypatch):
    class Kit:
        folder, out, csv = tmp_path / "lyrics", tmp_path / "kit", tmp_path / "catalog.csv"
        client = FakeClient([message(profile()) for _ in range(6)])

        def song(self, *names):
            for n in names:
                (self.folder / n).write_text("Death comes knocking\n", encoding="utf-8")

        def run(self, *args, summary=False):
            extra = [] if summary else ["--no-summary"]
            return cli.main(["build", "--folder", str(self.folder), "--out", str(self.out), *extra, *map(str, args)])

        def render(self, *args):
            return cli.main(["render", "--out", str(self.out), *map(str, args)])

        @property
        def paid(self):
            return len(self.client.calls)

        def saved(self, title):
            return json.loads((self.out / "profiles" / f"{title}.json").read_text(encoding="utf-8"))

    k = Kit()
    k.folder.mkdir()
    monkeypatch.setattr(cc, "make_client", lambda: k.client)
    return k


def statuses(capsys):
    report = json.loads(capsys.readouterr().out)
    return report, [(s["title"], s["status"]) for s in report["songs"]]


def words(path):
    return "\n".join(p.text for p in docx.Document(str(path)).paragraphs)


# ---- spending

@pytest.mark.parametrize("args", [("--max-usd", "nan"), ("--monthly-cap", "nan"), ("--max-usd", "-1"), ("--max-songs", "-1")])
def test_a_cap_that_is_not_an_amount_is_refused(kit, args):
    kit.song("A.txt")
    with pytest.raises(SystemExit):
        kit.run(*args)
    assert kit.paid == 0


def test_budget_itself_blocks_on_nan(home):
    for caps in ((float("nan"), 150), (5, float("nan"))):
        with pytest.raises(cc.BudgetExceeded):
            cc.Budget(*caps, cc.UsageLog(home / "u.jsonl")).check(0.1, "x")


def test_damaged_usage_lines_are_reported_and_the_rest_still_count(home, caplog):
    home.mkdir()
    log = cc.UsageLog(home / "usage.jsonl")
    log.append({"program": "a", "cost_usd": 2.5})
    with open(log.path, "a") as fh:
        fh.write('[1]\n{"time": "x", "cost_usd": NaN}\n{"cost_usd": "lots"}\n{"cut sho\n')
    with caplog.at_level("WARNING"):
        assert [r["cost_usd"] for r in log.records()] == [2.5]
    assert "4 line(s)" in caplog.text
    with pytest.raises(cc.LedgerUnreadable, match="Line 2 and 3 more"):  # a report may go on; spending may not
        log.month_spend()


def test_only_with_an_unknown_title_is_refused(kit):
    kit.song("A.txt", "B.txt")
    with pytest.raises(SystemExit, match="Bee"):
        kit.run("--only", "A", "Bee", summary=True)
    assert kit.paid == 0


def test_notes_files_are_never_songs(kit):
    kit.song("A.txt", "A.notes.md")
    assert kit.run() == 0 and kit.paid == 1


# ---- saved work

def test_force_keeps_the_older_profile_and_summary(kit):
    kit.song("Song 1.txt")
    new = profile()
    new["logline"] = "A different idea."
    kit.client.answers[:] = [message(profile()), message(SUMMARY), message(new), message({**SUMMARY, "overview": "New."})]
    assert kit.run(summary=True) == 0 and kit.run("--force", summary=True) == 0
    assert kit.saved("Song 1")["profile"]["logline"] == "A different idea."
    older = [json.loads(p.read_text()) for p in (kit.out / "older").iterdir()]
    assert len(older) == 2
    assert any(o.get("profile", {}).get("logline") == profile()["logline"] for o in older)
    assert any(o.get("overview") == SUMMARY["overview"] for o in older)


def test_two_titles_that_share_a_file_name_do_not_replace_each_other(kit, capsys):
    kit.csv.write_text('title,lyrics\nWho Are You?,first song\nWho Are You,second song\n')
    assert kit.run("--csv", kit.csv, "--json") == 1
    assert kit.saved("Who Are You")["song"]["title"] == "Who Are You?"
    assert statuses(capsys)[1] == [("Who Are You", "failed"), ("Who Are You?", "written")]
    assert kit.paid == 1


def test_a_damaged_profile_is_made_again_and_kept(kit):
    kit.song("A.txt")
    (kit.out / "profiles").mkdir(parents=True)
    for text in ("{cut sho", "[]", '{"song": {}}'):
        (kit.out / "profiles" / "A.json").write_text(text)
        assert kit.run() == 0
        assert kit.saved("A")["song"]["title"] == "A"
    assert len(list((kit.out / "older").iterdir())) == 3


def test_an_odd_file_in_profiles_does_not_stop_the_summary(kit):
    kit.song("A.txt")
    kit.run()
    (kit.out / "profiles" / "zz.json").write_text("[]")
    assert kit.render() == 0


def test_control_characters_do_not_lose_the_one_sheet(kit):
    kit.song("A.txt")
    odd = profile()
    odd["pitch_blurb"] = "Slow\x00 build\x0b."
    kit.client.answers[0] = message(odd)
    assert kit.run() == 0
    assert "Slow build." in words(kit.out / "One-Sheets" / "A - One-Sheet.docx")


def test_one_sheet_trouble_keeps_the_paid_profile_and_carries_on(kit, monkeypatch, capsys):
    kit.song("A.txt", "B.txt")
    real = cli.write_one_sheet
    monkeypatch.setattr(cli, "write_one_sheet", lambda r, c, o: (_ for _ in ()).throw(OSError("open in Word"))
                        if r["song"]["title"] == "A" else real(r, c, o))
    assert kit.run("--json") == 1
    assert statuses(capsys)[1] == [("A", "partly_written"), ("B", "written")]
    assert kit.saved("A")["profile"]["logline"]


# ---- the catalog file

def test_lyrics_in_the_csv_keep_their_line_breaks(kit):
    kit.csv.write_text('title,lyrics\nA,"Death comes knocking\nat my door"\n')
    kit.run("--csv", kit.csv)
    assert kit.saved("A")["song"]["lyrics"] == "Death comes knocking\nat my door"


def test_a_right_that_was_cleared_is_cleared(kit):
    kit.song("A.txt")
    kit.csv.write_text("title,writers,one_stop\nA,Jason Moon,yes\n")
    kit.run("--csv", kit.csv)
    kit.csv.write_text("title,one_stop\nA,\n")
    assert kit.render("--csv", kit.csv) == 0
    text = words(kit.out / "One-Sheets" / "A - One-Sheet v2.docx")
    assert "One-stop (master and publishing): [fill in]" in text
    assert "Writers: Jason Moon" in text  # not in this csv at all, so left alone


def test_the_same_title_twice_in_the_csv_is_refused(kit):
    kit.csv.write_text("title,writers,lyrics\nA,Jason Moon,x\na,Someone Else,x\n")
    with pytest.raises(SystemExit, match="more than once"):
        kit.run("--csv", kit.csv)
    assert kit.paid == 0


def test_render_with_a_missing_csv(kit):
    kit.song("A.txt")
    kit.run()
    with pytest.raises(SystemExit, match="CSV not found"):
        kit.render("--csv", "nope.csv")
    assert [p.name for p in (kit.out / "One-Sheets").iterdir()] == ["A - One-Sheet.docx"]


def test_a_csv_without_titles_is_refused(kit):
    kit.song("A.txt")
    kit.csv.write_text("name;writers\nA;Jason Moon\n")
    with pytest.raises(SystemExit, match="title"):
        kit.run("--csv", kit.csv)


def test_notepad_unicode_lyrics(tmp_path):
    p = tmp_path / "s.txt"
    p.write_text("Don’t stop", "utf-16")
    assert cc.read_text_any(p) == "Don’t stop"


# ---- truthful reports

def test_songs_a_cap_stopped_are_all_listed(kit, capsys):
    kit.song("A.txt", "B.txt", "C.txt")
    kit.run("--json", "--max-usd", "0.9")
    assert [s for _, s in statuses(capsys)[1]] == ["written", "held", "not_started"]


@pytest.mark.parametrize("args", [["build", "--folder", "nope", "--json"], ["render", "--csv", "nope", "--json"]])
def test_json_mode_answers_in_json_when_refused(home, capsys, args, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert cli.main(args) == 1
    assert "not found" in json.loads(capsys.readouterr().out)["error"]


def test_a_paid_summary_is_kept_when_its_word_file_fails(kit, monkeypatch):
    kit.song("Song 1.txt")
    kit.client.answers[:] = [message(profile()), message(SUMMARY)]
    monkeypatch.setattr(cli, "catalog_docx", lambda *a: (_ for _ in ()).throw(OSError("open in Word")))
    assert kit.run(summary=True) == 1
    assert json.loads((kit.out / "catalog-summary.json").read_text())["overview"] == SUMMARY["overview"]
    monkeypatch.undo()
    assert kit.render() == 0
    assert list(kit.out.glob("*Summary.docx"))


def test_render_with_a_damaged_summary_says_so(kit, capsys):
    kit.song("A.txt")
    kit.run()
    (kit.out / "catalog-summary.json").write_text("{cut")
    assert kit.render("--json") == 1
    assert "damaged" in json.loads(capsys.readouterr().out)["error"]


@pytest.mark.parametrize("args", [("--model", "claude-next-9"), ("--max-tokens", "0"), ("--max-tokens", "-5")])
def test_a_call_that_cannot_be_priced_is_refused_even_as_a_dry_run(kit, args):
    kit.song("A.txt")
    for extra in ((), ("--dry-run",)):
        with pytest.raises(SystemExit):
            kit.run(*args, *extra)
    assert kit.paid == 0


# ---- an answer is paid for once (2026-12-24)

def test_a_profile_that_could_not_be_saved_is_not_paid_for_again(kit, monkeypatch):
    kit.song("A.txt")
    real = cli.save_json
    monkeypatch.setattr(cli, "save_json", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    assert kit.run() == 1 and kit.paid == 1
    monkeypatch.setattr(cli, "save_json", real)
    assert kit.run() == 0 and kit.paid == 1 and kit.saved("A")
    assert kit.run("--force") == 0 and kit.paid == 2  # asked for a new one, so a new one is bought


def test_a_summary_that_could_not_be_saved_is_not_paid_for_again(kit, monkeypatch):
    kit.song("A.txt")
    kit.client = FakeClient([message(profile()), message(SUMMARY), message(SUMMARY)])
    real = cli.write_catalog_files
    monkeypatch.setattr(cli, "write_catalog_files", lambda *a, **k: (_ for _ in ()).throw(OSError("disk full")))
    assert kit.run(summary=True) == 1 and kit.paid == 2
    monkeypatch.setattr(cli, "write_catalog_files", real)
    assert kit.run(summary=True) == 0 and kit.paid == 2
    assert kit.run("--summary", summary=True) == 0 and kit.paid == 3


@pytest.mark.parametrize("bad", [message(profile(), stop_reason="max_tokens"), message(stop_reason="refusal"),
                                 message("not json"), RuntimeError("the line dropped")])
def test_a_song_that_keeps_failing_is_paid_for_three_times_at_most(kit, bad, capsys):
    kit.song("A.txt")
    kit.client = FakeClient([bad] * 6)
    for _ in range(5):
        assert kit.run() == 1
    assert kit.paid == 3
    capsys.readouterr()
    assert kit.run("--json") == 1
    assert "--force" in statuses(capsys)[0]["songs"][0]["error"]
    (kit.folder / "A.txt").write_text("New words\n", encoding="utf-8")  # a changed song gets a fresh start
    assert kit.run() == 1 and kit.paid == 4
    assert kit.run("--force") == 1 and kit.paid == 5


def test_long_prompts_to_haiku_are_priced_five_times_higher():
    from types import SimpleNamespace as NS
    use = lambda n: NS(input_tokens=n, output_tokens=1_000_000, cache_creation_input_tokens=0, cache_read_input_tokens=0)  # noqa: E731
    assert cc.cost_from_usage("claude-haiku-5-5", use(100_000)) == pytest.approx(0.01 + 0.50)
    assert cc.cost_from_usage("claude-haiku-5-5-20261001", use(200_000)) == pytest.approx(0.10 + 2.50)
    assert cc.cost_from_usage("claude-opus-5-5", use(200_000)) == pytest.approx(0.80 + 20.0)
    assert cc.worst_case_cost("claude-haiku-5-5", "x" * 200_000, 1000) > 5 * 200_000 * 0.125 / 1_000_000
