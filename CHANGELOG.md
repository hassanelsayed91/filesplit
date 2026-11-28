# Changelog

## 1.0.0 (2026-11-28)

- Initial release.
- Split by size, by number of parts or by line count.
- SHA-256 manifest written with every split.
- Merge parts back with hash verification.
- `verify` command to check parts against the manifest.
- Never overwrites an existing file.
- Undo removes the files a run created.
- Tkinter desktop app and CLI. No runtime dependencies.