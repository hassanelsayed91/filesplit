# FileSplit

Split large files into parts and merge them back, with SHA-256 verification.

![screenshot](docs/screenshot.png)

## Problem

A 40 GB video does not fit on a FAT32 stick, cloud uploads have size limits, and
copying one huge file over a slow network keeps failing halfway. FileSplit cuts
a file into numbered parts (`movie.mp4.001`, `movie.mp4.002`, ...), writes a
manifest with hashes, and merges the parts back into the exact original - and
tells you if a single byte changed.

## Features

- Split by size (`100mb`), by number of parts (`--parts 4`) or by line count
  (text files, `--lines 1000`).
- A JSON manifest with the original SHA-256 and the hash of every part.
- Merge restores the original file name and verifies the hash.
- `verify` checks existing parts against the manifest.
- Never overwrites an existing file - a busy name becomes `name (1).ext`.
- The source file is never modified.
- Undo removes the files a run created.
- Desktop app (Tkinter) and CLI. No runtime dependencies.

## Install

Download `FileSplit.exe` from the
[Releases](https://github.com/hassanelsayed91/filesplit/releases) page, or run
from source:

```powershell
git clone https://github.com/hassanelsayed91/filesplit.git
cd filesplit
python -m filesplit gui
```

## Examples

```powershell
# split into 100 MB parts
filesplit split D:\Movies\movie.mp4 --size 100mb

# split into exactly 4 parts
filesplit split D:\Movies\movie.mp4 --parts 4

# split a text file into 1000-line chunks
filesplit split notes.txt --lines 1000

# merge everything in a folder back (name + hash restored)
filesplit merge --folder D:\Movies

# check that the parts are still intact
filesplit verify D:\Movies

# remove the parts again
filesplit undo
```

## Safety

- The source file is opened read-only and never changed.
- Existing files are never overwritten.
- Every split writes a manifest, so a merge can be proven correct.
- `--dry-run` prints the plan and writes nothing.
- `filesplit undo` removes the files a run created.

## Arabic / العربية

**FileSplit** تقسيم الملفات الكبيرة إلى أجزاء ودمجها مرة أخرى مع التحقق من
البصمة (SHA-256). التقسيم بالحجم أو بعدد الأجزاء أو بعدد الأسطر (للملفات
النصية). لا يُعدَّل الملف الأصلي أبدًا، ولا يُستبدل أي ملف موجود. كل عملية
تقسيم تكتب ملف بيان (manifest) يحتوي بصمات الأجزاء، ويقوم `filesplit merge`
بالتأكد من مطابقة الملف الناتج للأصل، مع إمكانية التراجع بـ `filesplit undo`.

## License

MIT
