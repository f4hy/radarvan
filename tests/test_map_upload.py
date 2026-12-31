"""Extraction of uploaded maps from a folder zip / a tga+map pair."""

import zipfile
from io import BytesIO

import pytest

from radarvan import map_upload, missing_maps
from radarvan.map_upload import MapUpload, maps_from_pair, maps_from_zip
from radarvan.routes import maps as maps_routes


def _zip(entries: dict[str, bytes]) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_maps_from_zip_one_per_folder_ignoring_extras() -> None:
    data = _zip(
        {
            "Alpha/Alpha.map": b"alpha-map",
            "Alpha/Alpha.tga": b"alpha-tga",
            "Alpha/notes.doc": b"ignored",  # not a file the game reads
            "Alpha/Map.str": b"alpha-str",
            "Beta/beta.map": b"beta-map",
            "Beta/beta.tga": b"beta-tga",
            "Gamma/gamma.map": b"gamma-map",  # no .tga -> skipped
        }
    )
    maps = maps_from_zip(data)
    assert [m.base_name for m in maps] == ["Alpha", "beta"]  # sorted, gamma dropped
    alpha = maps[0]
    assert alpha.tga == b"alpha-tga"
    assert alpha.map_file == b"alpha-map"
    assert alpha.sidecars == {"map.str": b"alpha-str"}
    assert maps[1].sidecars == {}


def test_maps_from_zip_skips_folder_missing_tga() -> None:
    data = _zip({"Solo/solo.map": b"m"})  # only a map, no tga
    assert maps_from_zip(data) == []


def test_maps_from_pair_uses_map_stem() -> None:
    maps = maps_from_pair("preview.tga", b"tga", "My Map.map", b"map")
    assert len(maps) == 1
    assert maps[0].base_name == "My Map"
    assert maps[0].tga == b"tga"
    assert maps[0].map_file == b"map"


def _stub_convert(monkeypatch: pytest.MonkeyPatch, exists: bool) -> list[tuple]:
    """Stub conversion, parsing and S3; returns the captured uploads."""
    uploaded: list[tuple] = []
    monkeypatch.setattr(missing_maps, "tga_to_webp", lambda b: b"webp")
    monkeypatch.setattr(missing_maps, "mapparse_available", lambda: False)
    monkeypatch.setattr(missing_maps, "s3_webp_exists", lambda name: exists)
    monkeypatch.setattr(
        missing_maps, "upload_map_assets", lambda *a, **k: uploaded.append(a)
    )
    return uploaded


def test_overwrite_blocked_for_non_admin(monkeypatch: pytest.MonkeyPatch) -> None:
    uploaded = _stub_convert(monkeypatch, exists=True)
    uploads = [MapUpload(base_name="Existing", tga=b"t", map_file=b"m")]

    items, errors = map_upload.process(uploads, True, object(), is_admin=False)  # type: ignore[arg-type]
    assert uploaded == []  # nothing written
    assert items[0].saved is False
    assert items[0].already_exists is True
    assert any("admin" in e for e in errors)


def test_admin_can_overwrite(monkeypatch: pytest.MonkeyPatch) -> None:
    uploaded = _stub_convert(monkeypatch, exists=True)
    uploads = [MapUpload(base_name="Existing", tga=b"t", map_file=b"m")]

    items, errors = map_upload.process(uploads, True, object(), is_admin=True)  # type: ignore[arg-type]
    assert len(uploaded) == 1
    assert items[0].saved is True
    assert errors == []


def test_non_admin_can_save_new_map(monkeypatch: pytest.MonkeyPatch) -> None:
    uploaded = _stub_convert(monkeypatch, exists=False)
    uploads = [MapUpload(base_name="Brand New", tga=b"t", map_file=b"m")]

    items, errors = map_upload.process(uploads, True, object(), is_admin=False)  # type: ignore[arg-type]
    assert len(uploaded) == 1
    assert items[0].saved is True
    assert errors == []


def test_saved_zip_round_trips_the_sidecars(monkeypatch: pytest.MonkeyPatch) -> None:
    written: dict[str, bytes] = {}

    class _Store:
        def write_bytes(self, uri: str, data: bytes) -> None:
            written[uri] = data

    monkeypatch.setattr(missing_maps.s3_store, "get_store", lambda: _Store())
    missing_maps.upload_map_assets("X", b"tga", b"webp", b"map", {"map.str": b"s"})

    bundle = written[missing_maps.s3_uri_for("X", "zip")]
    with zipfile.ZipFile(BytesIO(bundle)) as zf:
        assert set(zf.namelist()) == {"X/X.map", "X/X.tga", "X/map.str"}
    assert maps_from_zip(bundle) == [
        MapUpload(
            base_name="X", tga=b"tga", map_file=b"map", sidecars={"map.str": b"s"}
        )
    ]


@pytest.mark.parametrize("has_zip", [True, False])
def test_download_prefers_the_zip(
    monkeypatch: pytest.MonkeyPatch, has_zip: bool
) -> None:
    hosted = {missing_maps.s3_uri_for("X", "map")}
    if has_zip:
        hosted.add(missing_maps.s3_uri_for("X", "zip"))

    class _Store:
        def exists(self, uri: str) -> bool:
            return uri in hosted

        def presigned_get_url(
            self, uri: str, expires_in: int, save_as: str | None = None
        ) -> str:
            return uri

    monkeypatch.setattr(missing_maps.s3_store, "get_store", lambda: _Store())
    monkeypatch.setattr(maps_routes, "resolve_map_name_cached", lambda rm, name: name)
    ext = "zip" if has_zip else "map"
    result = maps_routes.get_map_download("X", object())  # type: ignore[arg-type]
    assert result.filename == f"X.{ext}"
    assert result.url == missing_maps.s3_uri_for("X", ext)


def test_backfill_builds_only_missing_zips(monkeypatch: pytest.MonkeyPatch) -> None:
    uri = missing_maps.s3_uri_for
    files = {
        uri("Done", "map"): b"d",
        uri("Done", "zip"): b"keep",
        uri("Bare", "map"): b"b",
        uri("Credited", "map"): b"c",
        uri("Credited", "tga"): b"tga",
        uri("Unlucky", "map"): b"u",
    }

    class _Store:
        def list_uris(self, prefix: str) -> list[str]:
            return [u for u in files if u.startswith(prefix)]

        def read_bytes(self, u: str) -> bytes:
            return files[u]

        def exists(self, u: str) -> bool:
            return u in files

        def write_bytes(self, u: str, data: bytes) -> None:
            files[u] = data

    class _Cncstats:
        def find_map_zip(self, crc: int) -> bytes | None:
            if crc == missing_maps.compute_map_crc(b"u"):
                raise RuntimeError("cncstats is down")
            if crc == missing_maps.compute_map_crc(b"c"):
                return _zip({"Credited.map": b"c", "map.str": b"credit"})
            return None

    monkeypatch.setattr(missing_maps.s3_store, "get_store", lambda: _Store())
    monkeypatch.setattr(
        missing_maps.cncstats_client, "cncstats_client", lambda: _Cncstats()
    )

    first = missing_maps.backfill_map_zips(1)
    assert (first.updated, first.remaining) == (1, 2)
    rest = missing_maps.backfill_map_zips(10)
    assert (rest.updated, rest.remaining, rest.with_sidecars) == (1, 1, 1)
    assert rest.errors == ["Unlucky: cncstats is down"]

    assert files[uri("Done", "zip")] == b"keep"
    assert uri("Unlucky", "zip") not in files  # left for a rerun
    with zipfile.ZipFile(BytesIO(files[uri("Bare", "zip")])) as zf:
        assert zf.namelist() == ["Bare/Bare.map"]
    assert maps_from_zip(files[uri("Credited", "zip")])[0].sidecars == {
        "map.str": b"credit"
    }
