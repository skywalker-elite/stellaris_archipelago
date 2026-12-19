# Bridge DLL for Git checkouts

Setup prefers a local `dll/build/Release/version.dll`. When that file
is absent, the CLI and dashboard verify the SHA-256 of this directory's
`version.dll` against `version.dll.sha256` before installing it. The hash
detects a missing or mismatched file. It cannot tell whether the native
sources have changed since the last refresh.

If verification fails, restore both files from the same trusted checkout
or run `python setup.py build-dll`. Close the game and launcher and back
up any different game-folder DLL before using `python setup.py install-dll`.

## Refreshing the binary

Use a clean Windows x64 Release build of the reviewed source. Record the
source commit and toolchain in the binary commit. For a CI release, check
the build commit and DLL hash against `SHA256SUMS.txt`. Player packages
always use the fresh release build.

1. Follow the [native test instructions](../../CONTRIBUTING.md#testing).
   Check the static CRT and proxy exports. Run the pipe test with the
   exact DLL you intend to commit in `dll/build-test/Release` alongside
   `pipe_host.exe`.
2. Copy the tested binary here and record its SHA-256 from the repository
   root in PowerShell.

   ```powershell
   Copy-Item dll/build-test/Release/version.dll dll/prebuilt/version.dll
   $hash = (Get-FileHash dll/prebuilt/version.dll -Algorithm SHA256).Hash
   Set-Content dll/prebuilt/version.dll.sha256 $hash.ToLowerInvariant() -Encoding ascii
   ```

3. Run `python -m unittest discover -s tests`. Check CLI and dashboard
   installation in a clean checkout with disposable profile and game
   directories. Commit the binary and checksum together.
