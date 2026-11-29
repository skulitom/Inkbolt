Inkbolt 0.86.0 lets an agent place a selected PDF page or a supported EPS drawing in an existing layout, then move it with one item ID. The crop travels with the artwork. Paths stay editable and the source file stays intact. [Place a drawing](https://github.com/skulitom/Inkbolt/blob/v0.86.0/docs/PAGE_PLACEMENT.md)

PDF import now reopens supported labels as editable text with an explicitly bound, licensed font. It also recovers opaque process and spot fills, palette images and standard RGB blends. The import receipt identifies the selected page, source objects and conversion losses. [PDF import and its limits](https://github.com/skulitom/Inkbolt/blob/v0.86.0/docs/PDF.md#reopen-a-page-for-editing)

Agents can search for an edit by part of its name and see its required and optional inputs. Five paired foreground-mask trials completed on both builds. Median tokens fell 19.2% and median response bytes fell 21.6% with the new lookup. PNG export also accepts explicit 8-bit RGBA and straight-alpha settings. [Discovery results](https://github.com/skulitom/Inkbolt/blob/v0.86.0/docs/BENCHMARK_RESULTS.md#finding-the-edits-for-a-foreground-mask)

## Downloads

Choose the native archive for Windows x64, Linux x64, Apple silicon or Intel Macs. A desktop MCP extension is also available for Windows. Extract the archive and render the included postcard from that folder.

```sh
./inkbolt --workspace "$PWD" examples/first-png.json
```

The downloads include checksums and dependency inventories. [Installation and client setup](https://github.com/skulitom/Inkbolt/blob/v0.86.0/docs/INSTALLATION.md)
