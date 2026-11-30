Inkbolt 0.87.0 lets agents reopen more print PDFs, edit their artwork and export them with the original printing plates. Windows and Linux reopened all 35 files in the project's print-proof collection and produced identical editable documents and PDFs. Across three independent readers and three resolutions, all 1,299 RGB and plate comparisons matched the original pages. [PDF editing and tested scope](https://github.com/skulitom/Inkbolt/blob/v0.87.0/docs/PDF.md#edit-a-sampled-grayscale-mask)

An agent can adjust a single 16-bit gray value inside a soft mask, move a clipped CMYK frame, or edit a registration mark that prints on every plate. Nested vector masks, supported process overprint and named spot inks stay editable. [Working with registration marks](https://github.com/skulitom/Inkbolt/blob/v0.87.0/docs/PDF.md#editing-registration-marks) · [Moving print artwork between layouts](https://github.com/skulitom/Inkbolt/blob/v0.87.0/docs/PAGE_PLACEMENT.md#moving-a-cmyk-frame-on-a-spot-ink-sheet)

CLI errors for missing or unknown JSON commands now include a runnable discovery request. Importing a PNG with an existing alpha channel also takes less time. On the measured 72 MiB sample, Windows import fell from 10.1 to 5.9 seconds and Linux import from 8.3 to 5.1 seconds.

## Downloads

Choose the native archive for Windows x64, Linux x64, Apple silicon or Intel Macs. A desktop MCP extension is also available for Windows. Extract the archive and render the included postcard from that folder.

```sh
./inkbolt --workspace "$PWD" examples/first-png.json
```

The downloads include checksums and dependency inventories. [Installation and client setup](https://github.com/skulitom/Inkbolt/blob/v0.87.0/docs/INSTALLATION.md)
