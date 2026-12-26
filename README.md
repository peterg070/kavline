# Kavline

A Windows desktop diff and 3-way merge tool for files and folders, with RTL layout support, encoding detection (`UTF-8` / BOM, `Windows-1255`, `CRLF` / `LF`), and a localized UI across 9 languages (`ar`, `de`, `en`, `es`, `fr`, `he`, `it`, `pt`, `ru`).

## Download (Windows x64)

1. Go to [Releases](https://github.com/peterg070/kavline/releases) and download `Kavline-1.0.0-win64.zip` and `SHA256SUMS.txt`.
2. Extract the archive and run `Kavline.exe`.

Verify the SHA-256 checksum in PowerShell:

```powershell
(Get-FileHash -Algorithm SHA256 .\Kavline-1.0.0-win64.zip).Hash.ToLower()
