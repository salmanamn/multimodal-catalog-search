"""The ingest job's hand-off (D35): the embeddings file travels with its sha256, the indexer refuses anything else;
seeding fake vectors never replaces a real index; two files compare row by row."""

import abo
import compare_embeddings
import embed_catalog
import index_catalog
import numpy as np
import pytest
import seed_fake
from qdrant_client import QdrantClient

from catalog import encoders, index, manifest, vectors


def embeddings(n=6, dim=8, meta=None) -> vectors.Embeddings:
    fake = encoders.FakeEncoder(dim=dim)
    ids = [f"B{k:04d}" for k in range(n)]
    return vectors.Embeddings(ids, fake.embed_images([i.encode() for i in ids]), fake.embed_texts(ids), meta or {})


def test_save_writes_the_digest_beside_the_file(tmp_path):
    path = tmp_path / "m.npz"
    vectors.save(embeddings(), path)
    digest = vectors.sha256_of(path)
    assert (tmp_path / "m.npz.sha256").read_text() == f"{digest}  m.npz\n"
    loaded, found = vectors.load_checked(path)
    assert found == digest and loaded.item_ids[0] == "B0000"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["m.npz", "m.npz.sha256"]  # no .part left behind


def test_a_file_without_its_digest_is_refused(tmp_path):
    path = tmp_path / "m.npz"
    vectors.save(embeddings(), path)
    vectors.digest_path(path).unlink()
    with pytest.raises(ValueError, match=r"m\.npz\.sha256 is missing"):
        vectors.load_checked(path)


def test_a_file_changed_after_sealing_is_refused(tmp_path):
    path = tmp_path / "m.npz"
    vectors.save(embeddings(), path)
    vectors.save(embeddings(n=7), tmp_path / "other.npz")
    path.write_bytes((tmp_path / "other.npz").read_bytes())  # replaced under its digest
    with pytest.raises(ValueError, match=r"differs from m\.npz\.sha256"):
        vectors.load_checked(path)


def test_a_digest_for_another_file_is_refused(tmp_path):
    path = tmp_path / "m.npz"
    vectors.save(embeddings(), path)
    vectors.digest_path(path).write_text(f"{vectors.sha256_of(path)}  n.npz\n")
    with pytest.raises(ValueError, match=r"expected .<sha256>  m\.npz."):
        vectors.load_checked(path)


def test_embed_reuses_a_file_from_before_m5_by_sealing_it(tmp_path):
    path = tmp_path / "m.npz"
    vectors.save(embeddings(), path)
    vectors.digest_path(path).unlink()
    assert embed_catalog.reusable(path) is True
    assert vectors.sealed_digest(path) == vectors.sha256_of(path)


def test_embed_does_not_reuse_a_file_that_changed(tmp_path):
    path = tmp_path / "m.npz"
    vectors.save(embeddings(), path)
    vectors.digest_path(path).write_text("0" * 64 + "  m.npz\n")
    assert embed_catalog.reusable(path) is False


def test_embed_does_not_reuse_a_file_with_a_malformed_digest(tmp_path):
    path = tmp_path / "m.npz"
    vectors.save(embeddings(), path)
    vectors.digest_path(path).write_text("not a digest\n")
    assert embed_catalog.reusable(path) is False


def test_the_indexer_stops_before_qdrant_on_a_bad_digest(tmp_path, monkeypatch, capsys):
    pinned = manifest.load("siglip2-b16-256")
    monkeypatch.setattr(vectors, "FOLDER", tmp_path)
    path = vectors.path_for(pinned.id)
    vectors.save(embeddings(meta={"model": pinned.id}), path)
    vectors.digest_path(path).write_text("f" * 64 + f"  {path.name}\n")
    monkeypatch.setenv("QDRANT_API_KEY", "")  # never reached
    monkeypatch.setattr("sys.argv", ["index_catalog.py"])
    assert index_catalog.main() == 1
    assert capsys.readouterr().out.startswith(f"FAIL {path.name}: sha256 ")


def test_the_index_summary_names_the_file_it_read():
    run = {"collection": "exists", "before": 6, "upserted": 6, "after": 6, "alias": "unchanged"}
    meta = {"model": "m", "revision": "r", "slice_sha256": "s"}
    text = index_catalog.summary("c-v1", "catalog", run, [(True, "ok")], "green", meta, "m.npz sha256 abc")
    assert "\nfile: m.npz sha256 abc (matches its .sha256)\n" in text


# --- seed_fake (CI's containers job) ---------------------------------------------------------------------------------


def items(n=12) -> list[abo.Item]:
    return [
        abo.Item(f"C{k:04d}", f"img{k}", f"{k:02x}/{k:08x}.jpg", 10, 10, ("SOFA", "RUG")[k % 2], "", "", f"thing {k}")
        for k in range(n)
    ]


def test_fake_embeddings_follow_the_slice():
    found = seed_fake.fake_embeddings(items(), dim=16)
    assert found.item_ids == [i.item_id for i in items()]
    assert found.dim == 16 and found.meta == {"model": "fake"}


def test_seeding_refuses_a_real_index():
    client = QdrantClient(":memory:")
    real = embeddings(n=12, dim=16, meta={})
    real.item_ids[:] = [i.item_id for i in items()]
    index.index(client, "catalog-siglip2-b16-256-v1", "catalog", items(), real, report=lambda _: None)
    assert "a real index" in seed_fake.refusal(client, "catalog")


def test_seeding_may_replace_its_own_fake_index_or_start_empty():
    client = QdrantClient(":memory:")
    assert seed_fake.refusal(client, "catalog") is None
    found = seed_fake.fake_embeddings(items(), dim=16)
    index.index(client, "catalog-fake-v1", "catalog", items(), found, report=lambda _: None)
    assert seed_fake.refusal(client, "catalog") is None


# --- compare_embeddings ----------------------------------------------------------------------------------------------


META = {"model": "m", "revision": "r", "slice_sha256": "s"}


def test_identical_files_match():
    checks = compare_embeddings.compare(embeddings(meta=META), embeddings(meta=META), 0.9999)
    assert all(ok for ok, _ in checks) and len(checks) == 6


def test_a_nudged_vector_still_matches_and_a_different_one_does_not():
    reference, candidate = embeddings(meta=META), embeddings(meta=META)
    nudged = candidate.image.copy()
    nudged[2] = nudged[2] + 1e-4
    nudged[2] /= np.linalg.norm(nudged[2])
    candidate.image = nudged
    assert all(ok for ok, _ in compare_embeddings.compare(reference, candidate, 0.9999))
    candidate.title = candidate.title[::-1].copy()
    [problem] = [text for ok, text in compare_embeddings.compare(reference, candidate, 0.9999) if not ok]
    assert problem.startswith("title: smallest row cosine")


def test_other_ids_or_model_differ():
    other = embeddings(meta={**META, "revision": "x"})
    other.item_ids[0] = "Z9999"
    checks = compare_embeddings.compare(embeddings(meta=META), other, 0.9999)
    assert [text for ok, text in checks if not ok] == ["item ids: 6 rows, same order", "revision: x (reference: r)"]
