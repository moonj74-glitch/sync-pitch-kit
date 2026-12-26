"""A catalog may name a lyrics file anywhere, and a folder may hold a link. A file from another folder is named before anything is sent."""
import argparse
import logging
from pathlib import Path

import pytest

from pitchkit import cli


@pytest.mark.parametrize("where, named", [("../elsewhere/song.txt", True), ("{full}", True), ("inside.txt", False)])
def test_lyrics_from_another_folder_are_named(tmp_path, caplog, where, named):
    (tmp_path / "chosen").mkdir()
    (tmp_path / "elsewhere").mkdir()
    outside = tmp_path / "elsewhere" / "song.txt"
    outside.write_text("made up words", encoding="utf-8")
    (tmp_path / "chosen" / "inside.txt").write_text("made up words", encoding="utf-8")
    catalog = tmp_path / "chosen" / "catalog.csv"
    catalog.write_text(f"title,lyrics_file\nMade Up,{where.format(full=outside)}\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        songs = cli.gather_songs(argparse.Namespace(csv=str(catalog), folder=None, only=None), "Made Up Artist")
    assert songs[0]["lyrics"] == "made up words"
    assert ("another folder: " + str(outside) in caplog.text) is named


@pytest.mark.parametrize("linked", ["Made Up.txt", "Made Up.notes.txt", None])
def test_a_link_in_the_chosen_folder_is_named(tmp_path, caplog, monkeypatch, linked):
    # Windows makes file links only for an administrator, so where the link leads is pretended here.
    folder = tmp_path / "chosen"
    folder.mkdir()
    for name in ("Made Up.txt", "Made Up.notes.txt"):
        (folder / name).write_text("made up words", encoding="utf-8")
    target, real = tmp_path / "elsewhere" / "private.txt", Path.resolve
    monkeypatch.setattr(Path, "resolve", lambda self, strict=False: target if self.name == linked else real(self, strict))
    with caplog.at_level(logging.WARNING):
        songs = cli.gather_songs(argparse.Namespace(csv=None, folder=str(folder), only=None), "Made Up Artist")
    assert songs[0]["lyrics"] == songs[0]["notes"] == "made up words"
    assert caplog.text.count("another folder: " + str(target)) == (1 if linked else 0)
