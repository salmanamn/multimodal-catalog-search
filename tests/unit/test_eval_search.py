"""scripts/eval_search.py's guard rails (D28): the holdout never decides, and versions.env follows the profile."""

import argparse

import eval_search
import versions


def test_the_holdout_never_decides(capsys):
    args = argparse.Namespace(decide=True, split="holdout", evidence=None)
    assert eval_search.compare(args) == 1
    assert "only on the tuning split" in capsys.readouterr().out


def test_set_index_model_rewrites_one_line(tmp_path, monkeypatch):
    path = tmp_path / "versions.env"
    path.write_text("A=1\nINDEX_MODEL=old\nINDEX_VERSION=1\n", encoding="utf-8")
    monkeypatch.setattr(versions, "VERSIONS", path)
    assert eval_search.set_index_model("new") is True
    assert path.read_text(encoding="utf-8") == "A=1\nINDEX_MODEL=new\nINDEX_VERSION=1\n"
    assert eval_search.set_index_model("new") is False
