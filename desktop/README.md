# Foreverline app (Windows)

Uploads **your own** data of the WoW: Forever addons Craftline, Gatherline, NameScore and Paceline to
[app.foreverline.de](https://app.foreverline.de) and writes the `ForeverlineData` addon that brings data
from the site back into the game (addons cannot go online themselves).

- Lives next to the clock, settings open in the browser (`127.0.0.1`, random port and token).
- Filters on the PC: other players' data that an addon learned in a group never leaves the PC.
  What each addon uploads: `internal/addons/`.
- Upload key from the website, stored encrypted for the Windows user (DPAPI) in
  `%APPDATA%\Foreverline\config.json`; log in the same folder.
- WoW account folder names are only sent as a short hash.
- `ForeverlineData` is only written while WoW is closed.
- Not code-signed: on first start Windows shows "Windows protected your PC" → *More info* → *Run anyway*.

Build and test (Go 1.23+):

```sh
go test ./...
GOOS=windows GOARCH=amd64 go build -trimpath -ldflags "-H windowsgui -s -w -X main.version=0.1.0" -o Foreverline.exe ./cmd/foreverline
```

Releases: push a tag `app-vX.Y.Z` → GitHub Action builds `Foreverline.exe` and attaches it to the release.
