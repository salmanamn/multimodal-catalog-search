"""Model manifests (D11): parsing, hashes, the local check, the comparison with the Hub's listing, and the pinned
index model itself."""

import hashlib

import pytest
import versions

from catalog import manifest

GOOD = """# comment
id m1
repo owner/name
revision 0123456789abcdef0123456789abcdef01234567
licence apache-2.0
dim 4
file config.json 6 git-sha1 ce013625030ba8dba906f756967f9e9ca394464a
file weights.safetensors 3 sha256 ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad
"""


def test_parse_reads_every_field():
    pinned = manifest.parse(GOOD)
    assert (pinned.id, pinned.repo, pinned.licence, pinned.dim) == ("m1", "owner/name", "apache-2.0", 4)
    assert [f.name for f in pinned.files] == ["config.json", "weights.safetensors"]
    assert pinned.folder.parts[-2:] == ("owner--name", "0123456789abcdef0123456789abcdef01234567")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (("revision 0123456789abcdef0123456789abcdef01234567", "revision main"), "40-hex commit"),
        (("file config.json", "file ../config.json"), "not a plain file name"),
        (("file config.json", "file .hidden"), "not a plain file name"),
        (("git-sha1 ce01", "md5 ce01"), "is not sha256"),
        (("sha256 ba78", "sha256 BA78"), "is not sha256"),
        (("dim 4", "dim 4\ndim 5"), "given twice"),
        (("licence apache-2.0", "licence apache-2.0\nurl x"), "unknown key"),
        (("repo owner/name", "repo name"), "<owner>/<name>"),
        (("file config.json 6", "file config.json six"), "expected 'file"),
    ],
)
def test_parse_refuses(change, message):
    with pytest.raises(ValueError, match=message):
        manifest.parse(GOOD.replace(*change))


def test_parse_needs_every_key_and_a_file():
    with pytest.raises(ValueError, match="missing"):
        manifest.parse(GOOD.replace("dim 4\n", ""))
    with pytest.raises(ValueError, match="no files"):
        manifest.parse("\n".join(line for line in GOOD.splitlines() if not line.startswith("file")))
    with pytest.raises(ValueError, match="listed twice"):
        manifest.parse(GOOD + "file config.json 6 git-sha1 ce013625030ba8dba906f756967f9e9ca394464a\n")


def test_git_blob_id_and_sha256(tmp_path):
    path = tmp_path / "f"
    path.write_bytes(b"hello\n")
    assert manifest.digest_of(path, "git-sha1") == "ce013625030ba8dba906f756967f9e9ca394464a"  # git hash-object
    assert manifest.digest_of(path, "sha256") == hashlib.sha256(b"hello\n").hexdigest()


def test_verify_local(tmp_path):
    pinned = manifest.parse(GOOD)
    assert manifest.verify_local(pinned, tmp_path) == ["config.json: missing", "weights.safetensors: missing"]
    (tmp_path / "config.json").write_bytes(b"hello\n")
    (tmp_path / "weights.safetensors").write_bytes(b"abc")
    assert manifest.verify_local(pinned, tmp_path) == []
    (tmp_path / "weights.safetensors").write_bytes(b"abd")
    assert manifest.verify_local(pinned, tmp_path) == ["weights.safetensors: sha256 differs from the manifest"]
    (tmp_path / "config.json").write_bytes(b"hello")
    assert manifest.verify_local(pinned, tmp_path)[0] == "config.json: size 5, manifest says 6"


def hub_listing() -> list[dict]:
    return [
        {"type": "file", "path": "config.json", "size": 6, "oid": "ce013625030ba8dba906f756967f9e9ca394464a"},
        {
            "type": "file",
            "path": "weights.safetensors",
            "size": 3,
            "oid": "1" * 40,
            "lfs": {"oid": "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad", "size": 3},
        },
        {"type": "directory", "path": "extra", "size": 0, "oid": "2" * 40},
    ]


def test_compare_with_hub():
    pinned = manifest.parse(GOOD)
    assert manifest.compare_with_hub(pinned, hub_listing()) == []
    listing = hub_listing()
    listing[1]["lfs"]["oid"] = "f" * 64
    listing[0]["size"] = 7
    assert manifest.compare_with_hub(pinned, listing) == [
        "config.json: the Hub says 7 bytes, the manifest 6",
        f"weights.safetensors: the Hub's sha256 is {'f' * 64}, the manifest's "
        "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad",
    ]
    assert manifest.compare_with_hub(pinned, hub_listing()[1:])[0].startswith("config.json: not in the repo")


def test_urls_are_built_from_the_pinned_commit():
    pinned = manifest.parse(GOOD)
    assert manifest.file_url("https://hub.example/", pinned, "config.json") == (
        "https://hub.example/owner/name/resolve/0123456789abcdef0123456789abcdef01234567/config.json"
    )
    assert manifest.tree_url("https://hub.example", pinned) == (
        "https://hub.example/api/models/owner/name/tree/0123456789abcdef0123456789abcdef01234567"
    )
    with pytest.raises(ValueError, match="http"):
        manifest.tree_url("file:///etc", pinned)


@pytest.mark.parametrize("key", ["INDEX_MODEL", "AB_INCUMBENT", "AB_CHALLENGER"])
def test_the_models_are_pinned(key):
    pinned = manifest.load(versions.load()[key])
    assert manifest.REVISION.match(pinned.revision)
    assert pinned.licence in ("apache-2.0", "mit")
    names = {f.name for f in pinned.files}
    # what open_clip's local-dir loader reads: its config, the weights and, for SigLIP2, the tokenizer files
    assert "open_clip_config.json" in names
    if pinned.id.startswith("siglip2"):
        assert {"tokenizer.json", "tokenizer_config.json", "special_tokens_map.json"} <= names
    weights = [n for n in names if n.endswith((".safetensors", ".bin", ".pt", ".pth", ".ckpt"))]
    assert weights == ["open_clip_model.safetensors"]  # safetensors only: no pickle is ever downloaded or loaded
    large = [f for f in pinned.files if f.size > 10 * 1024 * 1024]
    assert all(f.kind == "sha256" for f in large)
