# The `mapparse` binary

`mapparse` reads the geometry out of a Generals map file. `radarvan/missing_maps.py` and
`radarvan/map_upload.py` run it; `MAPPARSE_BIN` overrides its location.

The source is at <https://github.com/bill-rich/mapparse>, not in this repo.

| | |
| --- | --- |
| Upstream revision | `673567269893914c9a8c073f1375127e99a38242` |
| Built | 2026-07-04T19:41:54Z |
| Working tree | **dirty** (`vcs.modified=true`): has local edits not in the upstream commit |
| Toolchain | `go1.26.5`, `GOOS=linux`, `GOARCH=amd64`, `CGO_ENABLED=1` |
| SHA-256 | `f1463691d74e439058cde85b4ad960648e582b771de784e35e08d6a527ad0e8c` |

`go version -m mapparse` prints all of this except the upstream URL and the hash.

## Replacing it

1. Recover the local edits first, because the upstream commit alone does not reproduce
   this binary. Compare a clean build's `--json` output with a stored `jsons/*.json`.
2. Build it: `GOOS=linux GOARCH=amd64 go build -o mapparse .`
3. Update the table above and the hash in `tests/test_mapparse_provenance.py` in the same
   commit. The test fails until they match.
4. Run `POST /api/reparse_maps`, which finds the maps parsed by the older binary
   (`MapData.mapparse_bin_hash`).
