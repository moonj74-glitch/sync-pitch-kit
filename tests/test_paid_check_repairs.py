"""The nine faults a full code check found on 2026-12-26. Made-up songs and a fake client only."""
import argparse
import csv
import io
import json
import sys

import docx
import pytest

from pitchkit import cli
from pitchkit import creditcore as cc
from pitchkit.prompts import CATALOG_SCHEMA
from tests.conftest import FakeClient, message
from tests.test_pitchkit import SUMMARY, profile


class Client(FakeClient):
    """Answers whatever is asked, song or summary."""

    def __init__(self):
        super().__init__([])
        self.summary_trouble = None

    def _stream(self, **kwargs):
        summary = kwargs["output_config"]["format"]["schema"] is CATALOG_SCHEMA
        trouble = self.summary_trouble if summary else None
        self.answers = [trouble or message(json.loads(json.dumps(SUMMARY)) if summary else profile())]
        return super()._stream(**kwargs)

    @property
    def summaries(self):
        return sum(c["output_config"]["format"]["schema"] is CATALOG_SCHEMA for c in self.calls)


@pytest.fixture
def kit(tmp_path, home, monkeypatch):
    class Kit:
        folder, out, sheet, client = tmp_path / "lyrics", tmp_path / "kit", tmp_path / "catalog.csv", Client()

        def rows(self, *rows):
            with open(self.sheet, "w", newline="", encoding="utf-8") as fh:
                csv.writer(fh).writerows([["Title", "Writers", "Notes"], *rows])

        def gather(self, **kw):
            args = argparse.Namespace(csv=str(self.sheet) if self.sheet.exists() else None, folder=str(self.folder), only=None)
            return cli.gather_songs(args, "Made Up Artist", **kw)

        def run(self, *args):
            extra = ["--csv", str(self.sheet)] if self.sheet.exists() else []
            return cli.main(["build", "--folder", str(self.folder), "--out", str(self.out), *extra, *args])

        def metadata(self):
            newest = max(self.out.glob("*Catalog Metadata*.csv"), key=lambda p: (p.stat().st_mtime_ns, len(p.name)))
            return {r["title"]: r for r in csv.DictReader(open(newest, encoding="utf-8-sig"))}
    k = Kit()
    k.folder.mkdir()
    monkeypatch.setattr(cc, "make_client", lambda: k.client)
    return k


def lyric(kit, name, words="Death comes knocking"):
    (kit.folder / name).write_text(words, "utf-8")


@pytest.mark.parametrize("args", [("--dry-run",), ("--only", "Żal ♪ nie")])
def test_json_goes_through_an_old_windows_pipe(kit, monkeypatch, args):
    lyric(kit, "Żal.txt")
    pipe = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", pipe)
    kit.run("--json", *args)
    pipe.flush()
    json.loads(pipe.buffer.getvalue().decode("utf-8"))


def test_one_unreadable_word_file_does_not_stop_the_build(kit, capsys):
    lyric(kit, "Good.txt")
    (kit.folder / "Bad.docx").write_bytes(b"")
    assert kit.run("--dry-run", "--json") == 1
    songs = json.loads(capsys.readouterr().out)["songs"]
    assert [(s["title"], s["status"]) for s in songs] == [("Bad", "failed"), ("Good", "planned")]
    assert kit.run("--dry-run", "--only", "Good") == 0


def test_unreadable_lyrics_are_not_paid_for_as_an_instrumental(kit):
    (kit.folder / "Bad.docx").write_bytes(b"")
    lyric(kit, "Bad.notes.txt", "A waltz.")
    assert kit.run() == 1 and kit.client.calls == []


def test_a_summary_that_failed_is_made_by_the_next_run(kit):
    lyric(kit, "One.txt")
    assert kit.run() == 0 and kit.client.summaries == 1
    assert kit.run() == 0 and kit.client.summaries == 1
    lyric(kit, "Two.txt")
    kit.client.summary_trouble = message(stop_reason="refusal")
    assert kit.run() == 1 and set(kit.metadata()) == {"One"}
    kit.client.summary_trouble = None
    assert kit.run() == 0 and set(kit.metadata()) == {"One", "Two"}
    tried = kit.client.summaries
    assert kit.run() == 0 and kit.client.summaries == tried


def test_changed_rights_reach_the_metadata_sheet_when_the_summary_fails(kit):
    lyric(kit, "One.txt")
    kit.rows(["One", "A", ""])
    kit.run()
    kit.rows(["One", "B", ""])
    lyric(kit, "Two.txt")
    kit.client.summary_trouble = message(stop_reason="refusal")
    kit.run()
    assert kit.metadata()["One"]["writers"] == "B"


def test_a_question_mark_in_the_title_still_finds_its_lyrics(kit):
    kit.rows(["Who Are You?", "Writer A", "x"])
    lyric(kit, "Who Are You.txt")
    [song] = kit.gather()
    assert (song["title"], song["writers"], song["lyrics"]) == ("Who Are You?", "Writer A", "Death comes knocking")


def test_a_song_saved_under_its_file_name_takes_the_title_from_the_csv(kit):
    lyric(kit, "Who Are You.txt")
    assert kit.run() == 0
    kit.rows(["Who Are You?", "Writer A", ""])
    paid = len(kit.client.calls) - kit.client.summaries
    assert kit.run() == 0 and len(kit.client.calls) - kit.client.summaries == paid
    assert kit.metadata()["Who Are You?"]["writers"] == "Writer A"
    before = len(kit.client.calls)
    assert kit.run() == 0 and len(kit.client.calls) == before


def test_changed_rights_wait_until_the_metadata_sheet_is_written(kit, monkeypatch):
    lyric(kit, "One.txt")
    kit.rows(["One", "A", ""])
    assert kit.run() == 0
    kit.rows(["One", "B", ""])
    real = cli.metadata_csv
    monkeypatch.setattr(cli, "metadata_csv", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    assert kit.run() == 1
    monkeypatch.setattr(cli, "metadata_csv", real)
    before = len(kit.client.calls)
    assert kit.run() == 0 and kit.metadata()["One"]["writers"] == "B" and len(kit.client.calls) == before


def test_a_new_song_reaches_the_metadata_sheet_after_a_full_disk(kit, monkeypatch):
    lyric(kit, "One.txt")
    assert kit.run() == 0
    lyric(kit, "Two.txt")
    real = cli.metadata_csv
    monkeypatch.setattr(cli, "metadata_csv", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    assert kit.run() == 1
    monkeypatch.setattr(cli, "metadata_csv", real)
    before = len(kit.client.calls)
    assert kit.run() == 0 and set(kit.metadata()) == {"One", "Two"} and len(kit.client.calls) == before  # the kept answer


def test_a_summary_from_an_older_kit_catches_up_once(kit):
    lyric(kit, "One.txt")
    assert kit.run() == 0
    saved = kit.out / "catalog-summary.json"
    summary = json.loads(saved.read_text("utf-8"))
    del summary["made_from"]
    saved.write_text(json.dumps(summary), "utf-8")
    lyric(kit, "Two.txt")
    assert kit.run("--no-summary") == 0 and kit.client.summaries == 1
    assert kit.run() == 0 and set(kit.metadata()) == {"One", "Two"} and kit.client.summaries == 2
    assert kit.run() == 0 and kit.client.summaries == 2


def test_an_instrumental_gets_its_notes_file(kit):
    kit.rows(["Dawn", "Writer A", ""])
    lyric(kit, "Dawn.notes.txt", "solo guitar")
    [song] = kit.gather()
    assert song["notes"] == "solo guitar" and song["lyrics"] == ""


def test_a_sheet_that_could_not_be_written_is_made_by_the_next_run(kit, monkeypatch):
    lyric(kit, "One.txt")
    lyric(kit, "Two.txt")
    kit.rows(["One", "A", ""], ["Two", "A", ""])
    assert kit.run() == 0
    kit.rows(["One", "B", ""], ["Two", "B", ""])
    real = cli.write_one_sheet

    def full(record, *rest):
        if record["song"]["title"] == "One":
            raise OSError("disk full")
        return real(record, *rest)
    monkeypatch.setattr(cli, "write_one_sheet", full)
    assert kit.run() == 1
    monkeypatch.undo()
    monkeypatch.setattr(cc, "make_client", lambda: kit.client)
    monkeypatch.setenv("CLAUDE_CREDIT_TOOLS_HOME", str(kit.out.parent / "home"))
    assert kit.run() == 0
    for title in "One", "Two":
        [sheet] = (kit.out / "One-Sheets").glob(f"{title} - One-Sheet v*.docx")
        text = "\n".join(p.text for p in docx.Document(str(sheet)).paragraphs)
        assert "B" in [line.split(": ")[-1] for line in text.splitlines() if "riter" in line], text


def test_the_dry_run_counts_every_saved_song_in_the_summary(kit, capsys):
    lyric(kit, "New.txt")
    kit.run("--dry-run", "--json")
    first = json.loads(capsys.readouterr().out)
    before, song = first["max_usd_total"], first["songs"][0]["max_usd"]
    for n in range(100):
        cli.save_json(cli.profile_path(kit.out, f"Song {n}"), {"song": {"title": f"Song {n}"}, "profile": profile(), "made": "", "model": ""},
                      kit.out)
    kit.run("--dry-run", "--json", "--only", "New")
    assert json.loads(capsys.readouterr().out)["max_usd_total"] > before + 0.1
    cli.save_json(cli.profile_path(kit.out, "New"), {"song": {"title": "New"}, "profile": profile(), "made": "", "model": ""}, kit.out)
    kit.run("--dry-run", "--json", "--only", "New")
    saved = json.loads(capsys.readouterr().out)["max_usd_total"]
    kit.run("--dry-run", "--json", "--only", "New", "--force")
    assert json.loads(capsys.readouterr().out)["max_usd_total"] == pytest.approx(saved + song, abs=0.001)  # the song, not a second summary line


# ---- the part both programs share

def ask(client, tmp_path, **kw):
    log = cc.UsageLog(tmp_path / "usage.jsonl")
    return cc.generate_json(client, settings=cc.CallSettings(), budget=kw.pop("budget", None) or cc.Budget(50, 150, log), usage_log=log,
                            program="p", label="x", system="s", user="u", schema={}, max_tokens=kw.pop("max_tokens", 1000),
                            keep=True, **kw)


def test_a_forced_answer_that_was_never_saved_is_given_back(tmp_path):
    client = FakeClient([message({"n": 1}), message({"n": 2})])
    assert ask(client, tmp_path, fresh=True) == {"n": 1} == ask(client, tmp_path, fresh=True)
    assert len(client.calls) == 1
    cc.answer_saved(cc.UsageLog(tmp_path / "usage.jsonl"), "p", "x")
    assert ask(client, tmp_path, fresh=True) == {"n": 2}


def test_half_an_emoji_does_not_throw_away_a_paid_answer(tmp_path):
    client = FakeClient([message('{"a": ["\\ud83c", "\\ud83c\\udfb5 é"]}')])
    want = {"a": ["?", "\U0001f3b5 é"]}
    assert ask(client, tmp_path) == want == ask(client, tmp_path) and len(client.calls) == 1


def test_a_price_for_a_dated_name_is_found(monkeypatch):
    monkeypatch.setattr(cc, "PRICES", dict(cc.PRICES))
    cc.add_prices({"prices": {"claude-new-4-5-20251001": [1, 5, 1.25, 0.1]}})
    assert cc.price_for("claude-new-4-5-20251001") == (1.0, 5.0, 1.25, 0.1)
    assert cc.price_for("claude-opus-5-5-20260922") == cc.PRICES["claude-opus-5-5"]


def test_api_trouble_that_uses_up_the_cap_is_a_failure_not_a_normal_stop(tmp_path, monkeypatch):
    monkeypatch.setattr(cc.time, "sleep", lambda s: None)
    down = RuntimeError("server error")
    down.status_code = 500
    client = FakeClient([down] * 20)
    log = cc.UsageLog(tmp_path / "usage.jsonl")
    for _ in range(3):
        with pytest.raises(cc.ClaudeCallError, match="server error"):
            ask(client, tmp_path, max_tokens=32000, budget=cc.Budget(5, 150, log))
    paid = len(client.calls)
    with pytest.raises(cc.ClaudeCallError, match="tried 3 times"):
        ask(client, tmp_path, max_tokens=32000, budget=cc.Budget(5, 150, log))
    assert len(client.calls) == paid


def test_a_try_that_may_have_been_charged_counts_when_the_last_error_was_free(tmp_path, monkeypatch):
    monkeypatch.setattr(cc.time, "sleep", lambda s: None)
    down, busy = RuntimeError("server error"), RuntimeError("busy")
    down.status_code, busy.status_code = 500, 529
    client = FakeClient(([down] + [busy] * cc.RETRIES) * 4)
    for _ in range(3):
        with pytest.raises(RuntimeError, match="busy"):
            ask(client, tmp_path)
    with pytest.raises(cc.ClaudeCallError, match="tried 3 times"):
        ask(client, tmp_path)


def test_a_lock_file_left_by_a_closed_window_does_not_block(tmp_path):
    (tmp_path / ".run.lock").write_text("4242")
    with cc.RunLock(tmp_path):
        with pytest.raises(SystemExit):
            cc.RunLock(tmp_path).__enter__()


def test_a_log_that_cannot_be_opened_is_not_a_total_of_nothing(tmp_path, monkeypatch):
    log = cc.UsageLog(tmp_path / "usage.jsonl")
    monkeypatch.setattr(log, "records", lambda: (_ for _ in ()).throw(PermissionError("denied")))
    assert "Total: DO NOT KNOW" in log.summary() and "$0.00" not in log.summary()


def test_text_boxes_in_one_paragraph_are_read_in_order(tmp_path):
    import docx
    from docx.oxml import parse_xml
    ns = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:v="urn:schemas-microsoft-com:vml"'
    d = docx.Document()
    p = d.add_paragraph("Title")._p
    for words in "Verse one", "Verse two":
        p.append(parse_xml(f"<w:r {ns}><w:pict><v:shape><v:textbox><w:txbxContent><w:p><w:r><w:t>{words}</w:t></w:r></w:p>"
                           "</w:txbxContent></v:textbox></v:shape></w:pict></w:r>"))
    d.save(tmp_path / "s.docx")
    assert cc.word_text(tmp_path / "s.docx").split("\n") == ["Title", "Verse one", "Verse two"]


def test_a_charged_try_is_remembered_when_the_spending_log_is_locked_next(tmp_path, monkeypatch):
    monkeypatch.setattr(cc.time, "sleep", lambda s: None)
    down = RuntimeError("server error")
    down.status_code = 500
    real = cc.Budget.reserve
    for _ in range(3):
        asked = []

        def reserve(self, *a, **k):
            asked.append(1)
            if len(asked) > 1:
                raise cc.LedgerUnreadable("in use")
            return real(self, *a, **k)
        monkeypatch.setattr(cc.Budget, "reserve", reserve)
        with pytest.raises(cc.LedgerUnreadable):
            ask(FakeClient([down]), tmp_path)
    monkeypatch.setattr(cc.Budget, "reserve", real)
    with pytest.raises(cc.ClaudeCallError, match="tried 3 times"):
        ask(FakeClient([]), tmp_path)


def test_a_lyrics_file_that_is_not_there_is_not_an_instrumental(kit):
    kit.sheet.write_text("Title,Notes,Lyrics File\nGone,A waltz.,gone.txt\n", "utf-8")
    assert kit.run() == 1 and kit.client.calls == []


def test_a_damaged_summary_does_not_stop_a_build_that_leaves_it_alone(kit):
    lyric(kit, "One.txt")
    assert kit.run() == 0
    (kit.out / "catalog-summary.json").write_text("[1]", "utf-8")
    assert kit.run("--no-summary") == 0


def test_a_profile_that_cannot_be_read_is_not_a_song_taken_out(kit):
    lyric(kit, "One.txt")
    lyric(kit, "Two.txt")
    assert kit.run() == 0
    (kit.out / "profiles" / "Two.json").write_text("{cut", "utf-8")
    before = kit.client.summaries
    kit.run("--only", "One")
    assert kit.client.summaries == before and set(kit.metadata()) == {"One", "Two"}


def test_render_saves_changed_rights_after_the_metadata_sheet(kit, monkeypatch):
    lyric(kit, "One.txt")
    kit.rows(["One", "A", ""])
    assert kit.run() == 0
    kit.rows(["One", "B", ""])
    real = cli.metadata_csv
    monkeypatch.setattr(cli, "metadata_csv", lambda *_: (_ for _ in ()).throw(OSError("disk full")))
    try:
        cli.main(["render", "--out", str(kit.out), "--csv", str(kit.sheet)])
    except OSError:
        pass
    monkeypatch.setattr(cli, "metadata_csv", real)
    assert kit.run() == 0 and kit.metadata()["One"]["writers"] == "B"
