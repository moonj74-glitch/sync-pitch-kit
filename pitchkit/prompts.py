"""What Claude is asked for each song and for the catalog summary, and the JSON shapes it returns."""
import json

SONG_SYSTEM = """\
You are an experienced music supervisor and sync licensing pitch writer. You prepare draft one-sheets that an
independent folk/Americana songwriter sends to music supervisors, sync agencies and music libraries.

Write from the lyrics, the metadata and the artist's notes you are given. Be concrete and useful to a busy
music supervisor: what the song feels like, what scenes it fits, and where an editor can cut it.

Hard rules:
- Never claim this song has been placed, licensed, charted or broadcast anywhere unless the notes say so.
- "comparable_placements" are reference points, not facts about this song: well-known songs or artists with a
  similar sound or use, and the kind of scene they were used for. Describe them as "in the vein of". If you are
  not sure a placement really happened, describe the type of placement instead of naming a show or film.
- Never invent rights, writers, splits, publishers or contact details. Those come from the metadata only.
- Quote lyric lines exactly as given, word for word; join two lines with " / ". Do not quote more than two
  lines at a time. The program checks every quote against the lyrics and flags any that drift.
- edit_points: each one names where in the song (a section, a lyric cue, or a time if the metadata gives the
  length) and what an editor can do there (clean start, swell, button ending, loopable bed, sting). Don't
  invent exact timestamps when no length was given.
- best_scene_types: concrete scenes a supervisor could picture ("a widow clearing out the garage"), not
  genres ("an emotional drama scene").
- pitch_blurb: three sentences at most, written for a busy music supervisor.
- clean_lyric_review: flag profanity, slurs, brand or product names, real people, drugs, violence, sexual
  content, religious references and anything dated, and say whether an edit or instrumental would solve it.
  "clean" means broadcast-safe as written.
- Write plainly. No hype words such as "anthem", "soaring" or "masterpiece" unless they are truly earned.
"""

SONG_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "logline": {"type": "string"},
        "pitch_blurb": {"type": "string"},
        "genre_tags": {"type": "array", "items": {"type": "string"}},
        "moods": {"type": "array", "items": {"type": "string"}},
        "themes": {"type": "array", "items": {"type": "string"}},
        "energy": {"type": "string", "enum": ["low", "medium-low", "medium", "medium-high", "high"]},
        "tempo_feel": {"type": "string"},
        "vocal": {"type": "string"},
        "instrumentation": {"type": "string"},
        "placement_categories": {
            "type": "array",
            "items": {"type": "string", "enum": [
                "film", "tv drama", "tv comedy", "documentary", "advertising", "trailer",
                "video game", "podcast or web", "sports", "faith or inspirational", "holiday",
            ]},
        },
        "best_scene_types": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"scene": {"type": "string"}, "why": {"type": "string"}},
                "required": ["scene", "why"],
                "additionalProperties": False,
            },
        },
        "comparable_placements": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"reference": {"type": "string"}, "how_it_compares": {"type": "string"}},
                "required": ["reference", "how_it_compares"],
                "additionalProperties": False,
            },
        },
        "key_lyric_moments": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"lines": {"type": "string"}, "use": {"type": "string"}},
                "required": ["lines", "use"],
                "additionalProperties": False,
            },
        },
        "edit_points": {"type": "array", "items": {"type": "string"}},
        "clean_lyric_review": {
            "type": "object",
            "properties": {
                "status": {"type": "string", "enum": ["clean", "needs review", "explicit"]},
                "summary": {"type": "string"},
                "issues": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "lines": {"type": "string"},
                            "concern": {"type": "string"},
                            "suggestion": {"type": "string"},
                        },
                        "required": ["lines", "concern", "suggestion"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["status", "summary", "issues"],
            "additionalProperties": False,
        },
        "search_keywords": {"type": "array", "items": {"type": "string"}},
        "cautions": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "title", "logline", "pitch_blurb", "genre_tags", "moods", "themes", "energy", "tempo_feel", "vocal",
        "instrumentation", "placement_categories", "best_scene_types", "comparable_placements",
        "key_lyric_moments", "edit_points", "clean_lyric_review", "search_keywords", "cautions",
    ],
    "additionalProperties": False,
}

CATALOG_SYSTEM = """\
You are a sync licensing consultant reviewing an independent songwriter's catalog. You get a short profile of
every song (already written from the lyrics). Give the songwriter a plain, honest overview: where the catalog is
strongest for sync, which songs to lead with for which kind of brief, what is missing, and any cautions.
Never claim any placement has happened. Only use song titles from the list you are given.
"""

CATALOG_SCHEMA = {
    "type": "object",
    "properties": {
        "overview": {"type": "string"},
        "strongest_fits": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "category": {"type": "string"},
                    "songs": {"type": "array", "items": {"type": "string"}},
                    "why": {"type": "string"},
                },
                "required": ["category", "songs", "why"],
                "additionalProperties": False,
            },
        },
        "lead_songs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "why": {"type": "string"}},
                "required": ["title", "why"],
                "additionalProperties": False,
            },
        },
        "gaps": {"type": "array", "items": {"type": "string"}},
        "cautions": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["overview", "strongest_fits", "lead_songs", "gaps", "cautions"],
    "additionalProperties": False,
}

METADATA_FIELDS = [
    "artist", "writers", "publisher", "album", "year", "duration", "bpm", "key", "genre",
    "one_stop", "instrumental_available", "explicit", "isrc", "link",
]


def song_user_prompt(song: dict) -> str:
    meta = {k: song[k] for k in METADATA_FIELDS if song.get(k)}
    parts = [f"Song title: {song['title']}"]
    if meta:
        parts.append("Metadata (use as given; don't add to it):\n" + json.dumps(meta, indent=2, ensure_ascii=False))
    if song.get("notes"):
        parts.append("Artist's notes:\n" + song["notes"])
    parts.append("Lyrics:\n" + (song.get("lyrics") or "[Instrumental - no lyrics]"))
    return "\n\n".join(parts)


def catalog_user_prompt(profiles: list[dict]) -> str:
    rows = []
    for p in profiles:
        rows.append({
            "title": p.get("title"),
            "logline": p.get("logline"),
            "moods": p.get("moods"),
            "themes": p.get("themes"),
            "energy": p.get("energy"),
            "placement_categories": p.get("placement_categories"),
            "best_scenes": [s.get("scene") for s in p.get("best_scene_types", [])],
            "clean_status": (p.get("clean_lyric_review") or {}).get("status"),
        })
    return f"The catalog has {len(rows)} songs:\n" + json.dumps(rows, indent=2, ensure_ascii=False)
