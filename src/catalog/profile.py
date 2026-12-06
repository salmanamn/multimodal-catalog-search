"""The search profile (D27): the index model and the default scoring of each kind of query, as chosen by M4's eval.

src/catalog/profile.json is written by `scripts/eval_search.py compare --decide` from pre-registered rules, never by
hand; the API takes its defaults from it (an environment variable still overrides each one, D21), and a unit test
keeps versions.env INDEX_MODEL equal to its model.

Scoring names (what a request's `vector` can say):
    image         the query against the items' picture vectors
    title         the query against the items' name vectors
    hybrid        both, merged by reciprocal rank fusion (D26)
    hybrid-bm25   both plus BM25 over the item names (text queries only, D26)
"""

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path

PATH = Path(__file__).with_name("profile.json")
TEXT_VECTORS = ("image", "title", "hybrid", "hybrid-bm25")
IMAGE_VECTORS = ("image", "title", "hybrid")  # a picture has no words for BM25
SOURCES = {
    "image": ("image",),
    "title": ("title",),
    "hybrid": ("image", "title"),
    "hybrid-bm25": ("image", "title", "bm25"),
}
MODEL_ID = re.compile(r"^[a-z0-9][a-z0-9.-]{0,63}$")


@dataclass(frozen=True)
class Profile:
    model: str
    text: str
    image: str
    similar: str
    decided: str

    def __post_init__(self):
        if not MODEL_ID.match(self.model):
            raise ValueError(f"profile: model {self.model!r} is not a model id")
        if self.text not in TEXT_VECTORS:
            raise ValueError(f"profile: text {self.text!r} is not one of {TEXT_VECTORS}")
        for kind in ("image", "similar"):
            if getattr(self, kind) not in IMAGE_VECTORS:
                raise ValueError(f"profile: {kind} {getattr(self, kind)!r} is not one of {IMAGE_VECTORS}")


def load(path: Path | None = None) -> Profile:
    data = json.loads((path or PATH).read_text(encoding="utf-8"))
    expected = {"model", "text", "image", "similar", "decided"}
    if set(data) != expected:
        raise ValueError(f"profile: keys {sorted(data)}, expected {sorted(expected)}")
    return Profile(**data)


def dump(profile: Profile) -> str:
    return json.dumps(asdict(profile), indent=2, sort_keys=True) + "\n"
