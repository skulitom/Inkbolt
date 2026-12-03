Inkbolt 0.88.1 lets an agent select a physical PDF page even when the page numbering restarts, place it beside a clipped EPS drawing, edit either and reopen the result on another platform. In a Windows–Linux handoff, both systems exported identical PDFs after a blend edit and an EPS move. [Place a PDF page or EPS drawing](https://github.com/skulitom/Inkbolt/blob/v0.88.1/docs/PAGE_PLACEMENT.md)

Isolated groups inside alpha masks retain all 15 standard non-normal PDF blend modes. An agent can also edit individual image samples inside a mask or change the blend on a calibrated RGB page. Windows and Linux reopened and exported 225 of 256 synthetic archive pages. The first and third exports of the 18 pages added by the mask-blend change matched the original pixels in all 324 comparisons across three readers. [Editable mask groups and measured limits](https://github.com/skulitom/Inkbolt/blob/v0.88.1/docs/PDF.md#edit-a-blended-group-inside-an-alpha-mask)

To continue in another CLI process, use the import-to-session recipe. It passes the imported artwork directly into a saved session and returns a compact revision reference. [Open a session with imported artwork](https://github.com/skulitom/Inkbolt/blob/v0.88.1/docs/AGENT_WORKSPACE.md#start-a-session-with-imported-artwork)

Concurrent callers making the same session backup can receive the saved receipt when a slow disk flush briefly locks the ledger. The receipt identifies which caller created the backup and which callers replayed it. [Retry a publication](https://github.com/skulitom/Inkbolt/blob/v0.88.1/docs/PUBLICATION_RECEIPTS.md)

## Downloads

Choose the native archive for Windows x64, Linux x64, Apple silicon or Intel Macs. A desktop MCP extension is also available for Windows. Extract the archive and render the included postcard from that folder.

```sh
./inkbolt --workspace "$PWD" examples/first-png.json
```

The downloads include checksums and dependency inventories. [Installation and client setup](https://github.com/skulitom/Inkbolt/blob/v0.88.1/docs/INSTALLATION.md)
