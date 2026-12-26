"""A catalog may name a lyrics file anywhere. One from another folder is named before anything is sent."""
import argparse
import logging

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
