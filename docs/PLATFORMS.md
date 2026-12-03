# Platform support and WSL verification

The Linux tier covers the Rust library, JSON CLI, MCP over stdio, vector/raster
editing, sessions and durable publication/history receipts. Its acceptance suite
runs on Ubuntu 22.04 under WSL2, x86-64, with Rust 1.98.1 and Python 3.11.
Windows retains its durable background-job implementation. Linux job commands
return `UNSUPPORTED_PLATFORM` before writing a queue or output;
`capabilities.jobs.supported_here` and `job_process.supported_here` are false.

A Windows mixed-composition session was backed up at revision 1, recovered on
native Linux under WSL2, and returned to Windows. Explicit resource rebinding
created revisions 2 and 3. Each recovery retained the backup's logical history
hash, and both hosts rendered the same 32 × 24 image after reimporting the
original PNG. Windows also recovered a child history created on Linux and
retained its parent link. [Cross-platform recovery](SESSION_BACKUPS.md#resources-and-portability)

The release workflow on `main` builds separate native macOS archives for
Apple silicon and Intel. Each runner verifies its Rust host target and tests
the extracted executable. Maintainers can select `macos_intel_only` in the
Verify workflow to run the full source suite on Intel without repeating the
three regular CI jobs. Set `source_revision` to the full release commit SHA
when `main` has advanced. The verification artifact includes the checked-out
commit. The Intel source job allows two hours for the full suite.

## v0.88.1 platform checks

All four platforms passed 301 source stages at `509b356`. Each extracted archive passed eight installation checks and all 296 Python test modules. The counts below distinguish executed tests from platform-specific skips. [Release workflow](https://github.com/skulitom/Inkbolt/actions/runs/47139390071)

| Platform | Source Rust tests | Source Python executed / skipped | Installed Python executed / skipped |
| --- | ---: | ---: | ---: |
| Windows x64 | [335](https://github.com/skulitom/Inkbolt/actions/runs/47125630782/job/144321106127) | 3,182 / 69 | [3,182 / 69](https://github.com/skulitom/Inkbolt/actions/runs/47139390071/job/144370376228) |
| Linux x64 | [301](https://github.com/skulitom/Inkbolt/actions/runs/47125630782/job/144321106444) | 3,154 / 97 | [3,154 / 97](https://github.com/skulitom/Inkbolt/actions/runs/47139390071/job/144370375653) |
| macOS, Apple silicon | [301](https://github.com/skulitom/Inkbolt/actions/runs/47125630782/job/144321105883) | 3,139 / 112 | [3,139 / 112](https://github.com/skulitom/Inkbolt/actions/runs/47139390071/job/144370376535) |
| macOS, Intel | [301](https://github.com/skulitom/Inkbolt/actions/runs/47125684606/job/144321317080) | 3,139 / 112 | [3,139 / 112](https://github.com/skulitom/Inkbolt/actions/runs/47139390071/job/144370376561) |

On Windows and Ubuntu under WSL2, locked source installations and public downloads each reopened 225 of 256 archived PDF pages. Every new export matched the previously verified delivery byte for byte. The other 31 returned their recorded errors. Both downloads also ran the README’s SVG edit. The revised SVG and PNG matched the expected 48 × 32 image in every pixel. [Editable PDF import](PDF.md#reopening-inkbolts-own-vector-output) · [SVG walkthrough](SVG_EDIT_EXAMPLE.md)

A document created on Windows placed the second of two PDF pages labeled “1” alongside an EPS drawing. Linux changed a blend inside the PDF frame and moved the EPS frame. Windows reopened the edited document and reproduced its PDF byte for byte. Three independent PDF readers agreed in all 18 crop comparisons and all 126 clip probes. [Page placement](PAGE_PLACEMENT.md)

Four callers shared each of 60 history requests per host (240 callers). Another 144 callers ran during WSL backup and export with durable writes delayed by 100, 300 and 600 ms. 108 obtained their receipt on the first request and 36 recovered it by replaying the same request ID. [History receipts](PUBLICATION_RECEIPTS.md)

All eleven downloads matched their published SHA-256 digests. The four native archives, four dependency inventories and Windows extension also passed verification against the signed build provenance for the tag. [Download v0.88.1](https://github.com/skulitom/Inkbolt/releases/tag/v0.88.1)

## v0.87.0 platform checks

All four release platforms passed 301 source stages at `1557f96`. Each extracted archive passed eight installation checks and all 296 Python test modules. The locked source installation also passed on Windows and Ubuntu under WSL2. [Release workflow](https://github.com/skulitom/Inkbolt/actions/runs/46543853855)

| Platform | Source Rust tests | Source Python executed / skipped | Installed Python executed / skipped |
| --- | ---: | ---: | ---: |
| Windows x64 | [332](https://github.com/skulitom/Inkbolt/actions/runs/46501253278/job/142139578934) | 3,133 / 68 | [3,133 / 68](https://github.com/skulitom/Inkbolt/actions/runs/46543853855/job/142289263005) |
| Linux x64 | [298](https://github.com/skulitom/Inkbolt/actions/runs/46501253278/job/142139578393) | 3,105 / 96 | [3,105 / 96](https://github.com/skulitom/Inkbolt/actions/runs/46543853855/job/142289262927) |
| macOS, Apple silicon | [298](https://github.com/skulitom/Inkbolt/actions/runs/46501253278/job/142139578893) | 3,090 / 111 | [3,090 / 111](https://github.com/skulitom/Inkbolt/actions/runs/46543853855/job/142289262962) |
| macOS, Intel | [298](https://github.com/skulitom/Inkbolt/actions/runs/46501253266/job/142213290479) | 3,090 / 111 | [3,090 / 111](https://github.com/skulitom/Inkbolt/actions/runs/46543853855/job/142365586105) |

The Windows and Linux downloads each reopened 35 print proofs and five sampled-mask controls. Their editable documents and exported PDFs matched the independently checked files byte for byte. Both hosts also placed a selected PDF page and a bounded EPS drawing. Linux recovered the resulting Windows session from backup and moved the EPS frame. Windows undid that move and reproduced the original render. [Editable print proofs](PDF.md#edit-a-sampled-grayscale-mask) · [Page placement](PAGE_PLACEMENT.md)

The SVG walkthrough produced the expected 48 × 32 preview on both hosts and preserved the position of the sibling path. All eleven downloads matched their GitHub asset digests. The four native archives, four dependency inventories and Windows extension also passed provenance verification against the release tag. [Download v0.87.0](https://github.com/skulitom/Inkbolt/releases/tag/v0.87.0)

## v0.86.0 platform checks

Windows, Linux and both Mac architectures passed all 299 source stages at
`1c9f92f`. Each extracted archive passed eight installation checks and all
294 Python test modules. Windows and Ubuntu under WSL2 also passed fresh
local suites at the same revision. The counts below distinguish executed
tests from platform-specific skips. [Release workflow](https://github.com/skulitom/Inkbolt/actions/runs/46223904041)

| Platform | Source Rust tests | Source Python executed / skipped | Installed Python executed / skipped |
| --- | ---: | ---: | ---: |
| Windows x64 | [332](https://github.com/skulitom/Inkbolt/actions/runs/46210858035/job/141184015699) | 3,081 / 66 | [3,081 / 66](https://github.com/skulitom/Inkbolt/actions/runs/46223904041/job/141224522979) |
| Linux x64 | [298](https://github.com/skulitom/Inkbolt/actions/runs/46210858035/job/141184015746) | 3,052 / 95 | [3,052 / 95](https://github.com/skulitom/Inkbolt/actions/runs/46223904041/job/141224522638) |
| macOS, Apple silicon | [298](https://github.com/skulitom/Inkbolt/actions/runs/46210858035/job/141184015423) | 3,037 / 110 | [3,037 / 110](https://github.com/skulitom/Inkbolt/actions/runs/46223904041/job/141224522934) |
| macOS, Intel | [298](https://github.com/skulitom/Inkbolt/actions/runs/46217953183/job/141206192656) | 3,037 / 110 | [3,037 / 110](https://github.com/skulitom/Inkbolt/actions/runs/46223904041/job/141224522983) |

The first Intel source job reached its 90-minute runner limit after 276
passing stages. The linked Intel rerun checked out the same full commit SHA
with a two-hour runner limit. Both runs used the same individual test
deadlines. [First Intel source job](https://github.com/skulitom/Inkbolt/actions/runs/46210866174/job/141184042045)

The Windows and Linux downloads each placed a selected PDF page and a bounded
EPS drawing. At three render scales, all 215,040 native pixels on each host
matched the expected colors and coverage. Locked installations from the
tagged Git revision produced the same images. A session containing both
frames travelled from Windows to Linux and back. Linux moved the EPS frame
without either input file. Windows undid that edit and recovered the original
render. [Page placement](PAGE_PLACEMENT.md)

The documented SVG edit also passed on both hosts with the release downloads
and the Git installations. All 1,536 pixels in each delivered SVG and PNG
matched the expected edit. The published Windows extension created a vector
document through MCP. All eleven downloads matched their published hashes,
and the four archives, four dependency inventories and extension passed
tag-bound provenance checks. [Release downloads](https://github.com/skulitom/Inkbolt/releases/tag/v0.86.0)

## v0.85.1 platform checks

All four platforms passed 297 source verification stages at the tagged commit
`a546eef`, including the regression for simultaneous publication requests.
Each extracted archive passed eight installation checks and all 292 Python
test modules. Windows and Linux under WSL2 also passed the full source suite
locally. The counts below separate executed tests from platform skips.
[Release workflow](https://github.com/skulitom/Inkbolt/actions/runs/45138196715)

| Platform | Source Rust tests | Source Python executed / skipped | Installed Python executed / skipped |
| --- | ---: | ---: | ---: |
| Windows x64 | [331](https://github.com/skulitom/Inkbolt/actions/runs/45119138551/job/137508648778) | 3,028 / 66 | [3,028 / 66](https://github.com/skulitom/Inkbolt/actions/runs/45138196715/job/137569439688) |
| Linux x64 | [297](https://github.com/skulitom/Inkbolt/actions/runs/45119138551/job/137508648851) | 2,999 / 95 | [2,999 / 95](https://github.com/skulitom/Inkbolt/actions/runs/45138196715/job/137569439832) |
| macOS, Apple silicon | [297](https://github.com/skulitom/Inkbolt/actions/runs/45119138551/job/137508648422) | 2,984 / 110 | [2,984 / 110](https://github.com/skulitom/Inkbolt/actions/runs/45138196715/job/137569439463) |
| macOS, Intel | [297](https://github.com/skulitom/Inkbolt/actions/runs/45119146217/job/137538677613) | 2,984 / 110 | [2,984 / 110](https://github.com/skulitom/Inkbolt/actions/runs/45138196715/job/137569439892) |

The first Intel source run passed the receipt regression but exceeded the
20-second deadline for refusing a dense Boolean operation. The table links
the full rerun on identical source with the original deadline.
[First Intel run](https://github.com/skulitom/Inkbolt/actions/runs/45119146217/attempts/1)

On each of Windows and Linux, 320 concurrent CLI callers exercised session
exports, backups, restores and migrations in groups of four. Exactly one
caller per request received the original success. Each retry identified
the saved result. Both v0.85.0 and v0.85.1 read the other version's completed
receipts after the source session was removed. The ledger, PNG and backup
retained their original bytes. [Publication receipts](PUBLICATION_RECEIPTS.md)

The released Windows and Linux binaries produced the same postcard as their
locked Cargo installations. Both also ran the README’s SVG editing example.
An independent SVG renderer matched all 1,536 expected pixels in each export,
including the red shape that stayed in place. [SVG example](SVG_IMPORT.md#move-one-object-and-export-the-result)

A mixed-artwork session travelled from Windows to
Linux and back. Explicit resource rebinding preserved the rendered pixels and
Windows recovered the child history created on Linux. All eleven downloads
matched their published digests. The four archives, four dependency inventories
and Windows extension passed tag-bound provenance checks.
[Release downloads and checksums](https://github.com/skulitom/Inkbolt/releases/tag/v0.85.1)

## v0.85.0 platform checks

Each extracted release archive passed eight installation checks and all 292
Python modules. Windows and Ubuntu under WSL2 also passed all 297 verification
stages locally with the private repository guard. [Release workflow](https://github.com/skulitom/Inkbolt/actions/runs/45112670917)

The four archives, their four CycloneDX inventories and the Windows extension
passed provenance verification bound to the release tag, commit and workflow.
All eleven downloads matched their GitHub digests. [Downloads and checksums](https://github.com/skulitom/Inkbolt/releases/tag/v0.85.0)

At the tagged commit, hosted Windows, Linux and Apple silicon also passed the
source suite. A separate Intel Mac source run exposed a receipt race. Four
concurrent callers successfully issued the same history request, but all four
received `replayed: true`. The stored output survived. A regression test in
the shared publication path forces a retry to finish while the original caller
is waiting for the receipt lock. [Three-platform CI](https://github.com/skulitom/Inkbolt/actions/runs/45110403146) · [Intel source run](https://github.com/skulitom/Inkbolt/actions/runs/45111403579)

The released Windows and Linux binaries each rendered the 240 × 144 postcard,
replayed an edit saved with v0.84 on the other platform, and completed undo
and redo. Both also reopened PDF image samples at the original physical scale.
The Windows extension opened an MCP session and created a vector document.

## v0.84.0 platform checks

All four native downloads passed eight installation checks and the full suite
of 273 Python modules against their extracted executables. Each source run
below also passed all 278 verification stages and the minimum-compiler check.
The Intel source run used the linked precursor with the same Rust engine
sources. Every installed-suite result used the tagged release commit
`63a78d2`. Counts after the slash are explicit platform or environment skips.
[Release workflow](https://github.com/skulitom/Inkbolt/actions/runs/44856581222)

| Native runner | Source commit and log | Rust tests | Source Python run / skipped | Installed Python run / skipped |
| --- | --- | ---: | ---: | ---: |
| Windows x64 | [63a78d2](https://github.com/skulitom/Inkbolt/actions/runs/44848081671/job/136672628375) | 321 | 2,864 / 20 | [2,864 / 20](https://github.com/skulitom/Inkbolt/actions/runs/44856581222/job/136700104299) |
| Linux x64 | [63a78d2](https://github.com/skulitom/Inkbolt/actions/runs/44848081671/job/136672627953) | 287 | 2,833 / 51 | [2,833 / 51](https://github.com/skulitom/Inkbolt/actions/runs/44856581222/job/136700103954) |
| macOS, Apple silicon | [63a78d2](https://github.com/skulitom/Inkbolt/actions/runs/44848081671/job/136672628412) | 287 | 2,822 / 62 | [2,822 / 62](https://github.com/skulitom/Inkbolt/actions/runs/44856581222/job/136700104225) |
| macOS, Intel | [7b844c9](https://github.com/skulitom/Inkbolt/actions/runs/44847372116/job/136670304149) | 287 | 2,822 / 62 | [2,822 / 62](https://github.com/skulitom/Inkbolt/actions/runs/44856581222/job/136700104235) |

The four archives include the postcard example and an executable-bound
CycloneDX inventory. All eleven public downloads matched their GitHub digests.
The four archives, four standalone inventories and Windows extension also
passed attestation checks bound to the tag, commit and release workflow.
[Downloads and checksums](https://github.com/skulitom/Inkbolt/releases/tag/v0.84.0)

The public Windows and Linux binaries each produced the same 240 × 144 postcard
from an empty workspace, replayed a v0.83 edit, and completed undo and redo.
Both also reopened eight previously saved Boolean request or proposal databases.
The Windows extension opened an MCP session and created an editable vector
document. Locked Cargo installations from the exact commit passed eight
installation checks on Windows and Ubuntu 22.04 under WSL2.

From an extracted archive, the one-command README example wrote the postcard
in 0.83 seconds in Windows PowerShell, 0.84 seconds in PowerShell 7 and 0.02 seconds in Bash under WSL2.
These local timings include shell startup and exclude download and extraction.
Repeating the command preserved the original PNG in each shell.

Local Windows and WSL2 source verification at `7b844c9` passed 278 stages
per platform with the private repository guard. The public hosted runs used
the public structural guard. Background job support remains Windows-only.
The retained release and downloaded-artifact audit has SHA-256
`6147e8110d721971a340a1331db7a48994e1521cfc4930293710f948ff4f168b`.

## v0.83.0 platform checks

The [hosted Windows, Linux and macOS run](https://github.com/skulitom/Inkbolt/actions/runs/44780380192)
tested the exact v0.83.0 commit, `01adf72`, on 20 November 2026. All 277 stages
ran fresh on each platform. Each runner also built the locked project with the
minimum supported Rust compiler.

| Hosted runner | Stages | Rust tests | Python executed | Explicit skips | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| Windows 2025 | 277 | 318 | 2,852 | 20 | 3594.692 |
| Ubuntu 24.04 | 277 | 284 | 2,821 | 51 | 1135.096 |
| macOS 15 ARM64 | 277 | 284 | 2,810 | 62 | 2504.862 |

The retained reports and 831 logs match the 1,006-file source archive. Its
fingerprint is `b467ba310eb8fdd870c6ceb66a7728eda8f70a3f350daeb1c03d6f53d7c311b4`.
The audit in `release-0.83.0/hosted-01adf72` has SHA-256
`d111864b20aa8c79b0c100178a2c80b7b57a726336b8aef69979d88667df4919`.
Hosted runs use the public structural guard. Local runs use the private policy.

The [release workflow](https://github.com/skulitom/Inkbolt/actions/runs/44794508519)
built and started the CLI on each native host. All six [v0.83.0 downloads](https://github.com/skulitom/Inkbolt/releases/tag/v0.83.0)
matched their published SHA-256 digests. The three native archives and the Windows
extension passed build-attestation checks bound to the release tag and commit.
The Windows archive and extension contain the same executable. The downloaded
extension opened an MCP session and created a vector document.

The downloaded Windows and Linux binaries each passed 83 tests across 11 CLI
and MCP modules, including JPEG import, layered input and editable curves. Both
replayed an edit saved by v0.82.0 with its original receipt and completed undo
and redo. Both rendered identical pixels from the [postcard example](../examples/first-png.json).
The Linux regression run used Python 3.11 under WSL2. A first attempt with
Python 3.10 encountered three fixture errors because its standard library lacks
`hashlib.file_digest`. macOS coverage consists of the hosted suite, native
release startup and archive verification. The retained download acceptance
record has SHA-256 `ad15fe5791c45a96cbcf5b1004c977659941f1a980d5ff7d41c03fc93abe549f`.

The [editable-curve acceptance](DEVELOPMENT_STATUS.md#opt-in-curve-output-acceptance)
also passed 277 fresh stages on Windows and Ubuntu 22.04 under WSL2. Independent
geometry checks cover curve crossings, areas and filled regions. The preceding
[spatial-evaluation acceptance](DEVELOPMENT_STATUS.md#spatial-evaluation-acceptance)
records repeated capacity and geometry checks on both platforms.

## Earlier platform measurements

The earlier [`d18ac62` hosted matrix](https://github.com/skulitom/Inkbolt/actions/runs/40381375286)
is retained under `boolean-edit-01/ci-parent-d18ac62`. The `81e8830` matrix is under
`cli-examples-evaluation-01/ci-essentials-81e8830`, and `f06d546` under
`essentials-evaluation-01/ci-parent-f06d546`. The local milestones below retain
their original target-size and memory scopes; a hosted suite pass does not extend
those claims.

The [larger native edit windows](LARGE_EDIT_WINDOWS.md) passed all
268 full stages fresh on Windows and Linux, with matching unchanged source
inputs and independent 50 MP brush/clone/history/TIFF checks. This does not add
macOS target-image or Unix process-memory acceptance.

The subsequent [Linux synchronous-memory increment](WORKLOAD_MEASUREMENT.md#linux-rss-acceptance)
passed all 269 full stages fresh on Windows and Linux. A separate 50 MP
brush/clone/history/TIFF workflow recorded 52.168 MiB peak Linux resident memory,
with every sample checked and the prior TIFF output hash preserved. Linux RSS
and Windows commit remain separate metrics.

[Persistent reference MCP memory](WORKLOAD_MEASUREMENT.md#linux-persistent-mcp-acceptance)
also passed all 269 full stages fresh on matching Windows/Linux inputs. Retained
Linux reference runs have complete server-lifetime RSS for graphics creation,
large layout, photo editing and retry recovery. The photo task still fails its
unchanged commit-budget requirement; RSS does not satisfy that check. Actual
model memory, Linux performance gates and macOS memory remain open. Historical
measurements below retain their original scope and unavailable-memory status.

The fixed [scale-v2 suite](SCALE_WORKLOADS.md#target-size-acceptance) subsequently
passed all 270 stages fresh on matching Windows/Linux inputs, plus all four
target-size workflows. Windows process commit and Linux RSS remain separate;
five-repeat gates and Unix commit-budget acceptance are still open. This adds no
macOS target-size or memory claim.

The [larger-image admission](SCALE_ADMISSION.md) also has fresh full local
Windows/Linux acceptance and complete target-image checks. Its Unix process
memory metric remains unavailable. The separate target-image measurements ran
on Windows and Linux; the hosted macOS suite does not establish those memory or
target-size measurements on macOS.

The subsequent [native repair contract](NATIVE_REPAIR.md) passed all 262 fresh
stages on both Windows and Linux, with matching unchanged inputs and independent
50 MP operation/export/history evidence. Windows ran 286 Rust and 2,745 Python
tests (13 explicit skips); Linux ran 252 Rust and 2,707 Python tests (51 skips).
The contract records timings, source identity and retained evidence. These local
target-image checks are separate from the hosted macOS suite above; Unix jobs
and memory verification remain open.

The subsequent [scalar storage prerequisite](NATIVE_SCALAR_STORAGE.md) passed
all 262 fresh stages on both Windows and Linux. Windows ran 293 Rust
and 2,745 Python tests (13 explicit skips);
Linux ran 259 Rust and 2,707 Python tests
(51 skips), including the 50 MP scalar-plane oracle. This is
library storage acceptance; the hosted macOS evidence above retains its original scope.

The subsequent [item/filter mask integration](NATIVE_MASKS.md) passed all 263
fresh stages on matching unchanged inputs: Windows ran 297 Rust and 2,753 Python
tests (13 skips) in 781.750 seconds; Linux ran 263 Rust and 2,715 Python tests
(51 skips) in 501.898 seconds. Independent bounded previews from a 50 MP scalar
source matched on both platforms. The subsequent [whole-image application
contract](PRIVATE_NATIVE_EDITS.md) passed 264 fresh stages per platform:
Windows ran 302 Rust and 2,759 Python tests (13 skips) in
793.453 seconds; Linux ran 268 Rust and 2,721 Python tests
(51 skips) in 478.587 seconds. Complete 50 MP mask/edit/history/TIFF
sample checks matched on both platforms. Windows peak process commit was
35.219 MiB. These local milestones make no new hosted macOS claim.

The subsequent [native selection increment](NATIVE_SELECTIONS.md) passed all
265 fresh stages on matching unchanged inputs. Windows ran 304 Rust
and 2,766 Python tests (13 skips) in 850.500 seconds;
Linux ran 270 Rust and 2,728 Python tests (51 skips)
in 561.903 seconds. Complete 50 MP selection/mask/selected-brush/retouch/
history/TIFF checks matched; selected patch repair retained its explicit work
refusal. Windows peak process commit was 36.094 MiB. The later hosted matrix above
includes selections; independent target-image measurements still cover Windows/Linux.

The subsequent [shared patch preparation](NATIVE_REPAIR.md#selected-patch-acceptance)
passed all 265 stages fresh on matching unchanged inputs. Windows ran
306 Rust and 2,768 Python tests (13 skips);
Linux ran 272 Rust and 2,730 Python tests (51 skips).
Complete 50 MP selected self-source/separate-donor patch, mask, brush, history
and TIFF checks matched. Windows peak process commit was 36.719 MiB; the
contract records timings, exact source identities and retained first attempts.
The later hosted matrix above includes this engine increment. Unix memory and
macOS target-image measurements remain open.

The subsequent [native region selection](NATIVE_SEGMENTATION.md) passed all
266 fresh stages on Windows and Linux with matching unchanged inputs. Independent
50 MP maximum-region selection, mask application, history and TIFF sample checks
matched across both platforms. Windows peak process commit was 60.730 MiB;
Unix memory remains unavailable. This local increment makes no new hosted macOS
claim; its contract records the complete counts, failures and evidence.

The subsequent [proxy/refine selection](PROXY_SEGMENTATION.md) passes all
267 stages fresh on Windows and Linux, with matching unchanged inputs. Independent
50 MP and 8192 x 8192 workflows check native masks, source/edited/TIFF samples,
MCP/CLI parity and session history. Windows peaks were 89.371/108.473 MiB;
Unix memory remains unavailable. This local milestone makes no additional hosted
macOS or repeated scale-v2 claim.

The earlier [hosted run at `3cc2232`](https://github.com/skulitom/Inkbolt/actions/runs/39086192118)
passed on Ubuntu and macOS but failed the Windows idle-exit enqueue test with
`JOB_BUSY`. Its report and logs are retained with the shared-patch audit. The
test assumes admission succeeds after a short lock release; the launcher has a
documented bounded wait and retryable contention response. The later successful
matrix at `5b51681` alone did not establish a fixture correction; `2793896`
subsequently changes and verifies the fixture described below.

The corrected fixture holds the shutdown lease until a real submission returns
`JOB_BUSY`, checks that nothing was admitted, then submits the identical request
while releasing shutdown. It retries only documented contention within a bounded
deadline and requires one completed attempt, exactly two retained jobs, unchanged
output bytes and an idempotent replay. Production limits and behavior are unchanged.
The final focused Windows check passed in 54.7 seconds; Linux support checks passed
in 7.3 seconds with the Windows-only job skips explicit. An earlier 50.1-second
Windows run also covered the job CLI and verifier dependency tests. Both production
executables match the prior full acceptance exactly. A formatting failure and its
correction are retained. The fresh full hosted matrix at `2793896` above
includes and passes the corrected fixture on Windows; Unix skips remain explicit.

Retained `ci-idle-exit-retry-01/audit.json` SHA-256:
`f4400234beae746273ca370607f89be816d5aa783017a16b26585b44cb87a73d`.
This is focused harness evidence, not a new full-suite pass. The accepted engine
and hosted matrix above retain their exact revision identities.

The v0.82.0 release remains bound to the earlier `133ebee`; downloaded
Windows/Linux packages passed their separate checks. See
[release acceptance](DEVELOPMENT_STATUS.md#w7w8-v0820-published-and-downloaded-packages-verified).
The earlier separate [native JPEG acceptance](DEVELOPMENT_STATUS.md#w43-native-jpeg-import-scale-admission-open)
passed all 258 stages fresh on matching unchanged inputs. Windows ran
252 Rust and 2,716 Python tests, with 13 explicit skips,
in 843.781 seconds; Linux ran 218 Rust and 2,678 Python
tests, with 51 skips, in 611.774 seconds. The successful runs had
no failures, pending checks or reuse. Source identity is
`17742cd32f8d1eebe8988fa28e3f92cb7483bcbb1aea57635a9bfd637bae23ee`;
retained audit is `d44d257e64bf714176805b2121b1b0c23914a43d683eb2d42260f00ff1cc8d74`.
The earlier Windows recovery timing failure and focused follow-up are retained;
this does not prove the intermittent issue fixed; macOS evidence comes from
the hosted matrix above.

The later [bounded PNG output acceptance](DEVELOPMENT_STATUS.md#w45-bounded-png-output-other-formats-and-scale-open)
passed all 259 stages fresh on both platforms: Windows executed
258 Rust and 2,723 Python tests (13 explicit skips) in
959.047 seconds; Linux executed 224 Rust and
2,685 Python tests (51 skips) in 591.040 seconds.
The owned-child private-payload process-death check passed on both systems.
Inputs remained unchanged, with no failed, pending or reused checks in these
full runs. Source fingerprint is `2df00b88dab8796c134466463580bd169bdde60a6609863d54dfe8e16cd975e3`;
audit is `0fbefa78af9480c8d8dbebc3a181f19d064b49ee5aa8138b5db1d9184092b4b4`. Hosted macOS PNG/TIFF publication evidence is recorded above; Unix background jobs remain unsupported.

The subsequent [private TIFF publication acceptance](DEVELOPMENT_STATUS.md#w45-private-tiff-publication-jpeg-and-scale-open)
passed 260 fresh stages per platform on matching unchanged inputs:
Windows ran 263 Rust and 2,729 Python tests
(13 explicit skips) in 870.390 seconds; Linux ran
229 Rust and 2,691 Python tests
(51 skips) in 584.872 seconds. No stages failed,
remained pending or reused results. Fingerprint is `c32922061ede418fe97d2925125e00464310c4e4d114280b03eeb8ead8fab2f6`;
retained audit is `951ae7dd8641a1e3fc158b928a2533ac45d0123a44baff3ac715cb8a6ae7c58d`. This is separate from
hosted macOS evidence and does not change Unix job support.

The subsequent [bounded JPEG output acceptance](DEVELOPMENT_STATUS.md#w45-bounded-image-output-coordinated-scale-admission-open)
passed all 261 stages fresh on matching unchanged inputs. Windows ran
269 Rust and 2,734 Python tests (13 explicit skips) in 1003.969 seconds;
Linux ran 235 Rust and 2,696 Python tests (51 skips) in 566.980 seconds.
No stage failed, remained pending or reused a result. Source fingerprint:
`1ae1cefc5de6fde022ad419b402cebd016afa9dab5f312c8bd640abbf4d0cbbe`; audit: `848f8ec54f74a55831577d07f20137b1cc06d80bbc7744fc2735938e32a2ba11`.
The later hosted matrix above includes JPEG output; Unix background jobs remain
unsupported.

The subsequent [file-free TIFF preflight](STREAMING_IMAGE_OUTPUT.md#file-free-tiff-preflight)
passed all 261 stages fresh on matching unchanged inputs. Windows ran
280 Rust and 2,734 Python tests (13 explicit skips) in 904.625 seconds;
Linux ran 246 Rust and 2,696 Python tests (51 skips) in 582.776 seconds.
No stage failed, remained pending or reused results. Source fingerprint:
`304bee31a1d03782444c3ee910d77298c689a8219d4b4a7e1e8864d2d03f5dcb`; audit: `108d77a5aeb56de7e924cf8d8fa135d12dd952c814e41a94808969053e826bda`.
The later hosted matrix above includes this preflight phase on macOS.

The earlier [native import admission acceptance](DEVELOPMENT_STATUS.md#w42-private-source-and-pixel-staging-scale-admission-open)
passed all 257 stages fresh on matching unchanged inputs. Windows ran
251 Rust and 2,701 Python tests, with 13 explicit skips,
in 974.579 seconds; Linux ran 217 Rust and 2,663 Python
tests, with 51 skips, in 639.447 seconds. No check failed,
remained pending or reused results. Its source identity is
`12301b29830071c0de69a2874a64f84222e681e40a8fee13c43cda1f996f9207`;
the retained audit is `71cd458bc11e39ea1d2d9367121265a84beed77744aa5187c3feca6596ca28d1`.
This does not extend hosted macOS evidence beyond the run recorded below.

Earlier failures and their focused follow-up remain recorded.
This does not establish full W1, distribution, Unix jobs or scale acceptance.

The [v0.82.0 candidate matrix](https://github.com/skulitom/Inkbolt/actions/runs/38822552988)
passed 256 fresh stages per platform with matching unchanged source inputs,
no failures, pending checks or reused results, and passing minimum-compiler checks.

| Hosted platform | Rust tests | Python executed | Explicit skips | Seconds |
| --- | ---: | ---: | ---: | ---: |
| Windows 2025 | 251 | 2,702 | 9 | 3615.277 |
| Ubuntu 24.04 | 217 | 2,660 | 51 | 1202.372 |
| macOS 15 ARM64 | 217 | 2,660 | 51 | 2877.831 |

The 912-file source archive matches every report's fingerprint
`7d770482beb6ace55e1535c326d41a690cba5c0cfc8c9076268797789805542a`.
Reports, all 768 stage logs and run metadata are retained under
`release-v0.82.0-ci-133ebee`; its 773-file evidence audit has SHA-256
`bee3e687b2bfb62bc93fd389b6399bba19f1d60a34f7699e4b1f7549bd61665f`.
Explicit skips and the separate local private guard remain part of the record.

The [earlier SVG/request-guidance run](https://github.com/skulitom/Inkbolt/actions/runs/38791299542)
passed 255 fresh stages on each platform with matching unchanged inputs, no
failed, pending or reused checks, and successful minimum-compiler checks.

| Hosted platform | Rust tests | Python executed | Explicit skips | Seconds |
| --- | ---: | ---: | ---: | ---: |
| Windows 2025 | 217 | 2,691 | 9 | 4312.810 |
| Ubuntu 24.04 | 183 | 2,649 | 51 | 1441.953 |
| macOS 15 ARM64 | 183 | 2,649 | 51 | 2808.881 |

Reports, all 765 stage logs, run metadata and the 898-entry source archive are
retained under `w1-public-ci-d4692ea`. The archive matches every report's source
fingerprint `70bc66827b5ca35a8b6a79aff9f4287ced7f148033af53297bd608d32f641e45`.
The 770-file audit has SHA-256
`d6f70d11bb38970a204a06da83100f57ed1ce52a3480588a936ec2808977d1e2`.
Explicit platform/configuration skips remain recorded. This extends the hosted
core/receipt tier through request guidance; it does not verify the later native
block storage work on macOS or eliminate intermittent timing failures. Hosted
public structural checks leave the private policy unevaluated; mandatory local
candidate/staged checks and the commit hook remain separate.

The [earlier nested-SVG run](https://github.com/skulitom/Inkbolt/actions/runs/38738326742)
passed 249 fresh stages on every platform, with matching unchanged inputs and
no failed, pending or reused checks. The minimum-compiler checks also passed.

| Hosted platform | Rust tests | Python executed | Explicit skips | Seconds |
| --- | ---: | ---: | ---: | ---: |
| Windows 2025 | 216 | 2,609 | 9 | 4209.1 |
| Ubuntu 24.04 | 182 | 2,567 | 51 | 1437.8 |
| macOS 15 ARM64 | 182 | 2,567 | 51 | 2781.8 |

Reports, all 747 stage logs and run metadata are retained under
`w1-public-ci-c9a5532`, source fingerprint
`9c483a0e27deafb324ae14c68401dd8ea4e67f506774292e706a470d16d600db`.
The 751-file audit is
`d7ca02bbcc239e07bf954a467e2ee2d3b1dadb676dc15f9a029c9d6a78bee3f0`.
Hosted checks use the public structural guard and report private policy as
unevaluated; mandatory local candidate/staged guards remain separate. This
run extends macOS evidence through nested SVG and predates image admission.

The [earlier `10c3505` run](https://github.com/skulitom/Inkbolt/actions/runs/38704401571)
passed 243 fresh stages on every platform, with unchanged inputs and no failed,
pending or reused checks. Windows ran 215 Rust and 2526 Python tests, with eight
explicit skips, in 3702.5 seconds. Linux/macOS each ran 181 Rust and 2484 Python
tests, with 50 skips, in 1418.1/2633.1 seconds. Reports and logs are retained under
`w1-public-ci-10c3505`, candidate
`fa44b6a32da94c89844854edbc5f4d1a94b77c1cb8cde913567256abb6f04362`;
the 732-file audit is
`7c9c3a4e7f5d005e0511a1fd3c3dc1366b0fcaf0e3a3c400a04937bdc4506579`.
This is a successful run after the Windows changes, not proof that intermittent
timing failures cannot recur. Subsequent benchmark-judge edits have separate
focused Windows/WSL evidence. The preceding `1d5b960` full matrix remains retained
under `w1-public-ci-1d5b960`; these hosted runs predate the embedded SVG CSS work.

The later embedded-style milestone passed fresh local Windows/WSL acceptance:
244 stages per platform, with no failures, pending checks or reuse. Windows ran
216 Rust and 2,543 Python tests with four explicit skips; Linux ran 182 Rust and
2,496 Python tests with 51 explicit skips. Both runs verified unchanged, matching
inputs. See [the CSS acceptance record](DEVELOPMENT_STATUS.md#w3a3-complete-within-the-embedded-style-contract)
for the candidate identity, skip boundaries, timings and retained evidence. This
does not extend Linux background-job support. The later hosted run above
establishes macOS evidence through nested SVG.

The subsequent [reusable-SVG milestone](DEVELOPMENT_STATUS.md#w3a4-complete-within-the-reusable-svg-contract)
passed all 248 fresh local stages on each platform at `3eaf500`, with matching
unchanged source inputs. Windows executed 216 Rust and 2,590 Python tests with
12 explicit skips; Linux executed 182 Rust and 2,551 Python tests with 51 skips.
No reusable-SVG test was skipped. The linked acceptance record retains exact
inputs, logs and skip boundaries; Unix jobs and the separate configured
handoff/model gates remain open. Later hosted macOS evidence is recorded above.

The [nested-SVG milestone](DEVELOPMENT_STATUS.md#w3a5-complete-within-the-nested-viewport-contract)
subsequently passed all 249 fresh stages per platform at `c9a5532`, again on
matching unchanged inputs. Windows executed 216 Rust and 2,606 Python tests with
12 explicit skips; Linux executed 182 Rust and 2,567 Python tests with 51 skips.
No nested-SVG test was skipped. The linked record retains the source archive,
all 498 logs and requirement review. The hosted matrix above subsequently
passed this revision on all three platforms; Unix jobs and separately configured
handoff/model gates remain open.

The [SVG image milestone](DEVELOPMENT_STATUS.md#w3a6-complete-within-the-image-contract)
passed all 250 fresh local stages per platform on matching unchanged inputs.
Windows executed 216 Rust and 2,621 Python tests with 13 explicit skips in 730.4
seconds; Linux executed 182 Rust and 2,583 Python tests with 51 skips in 467.2
seconds. All sixteen image tests ran on Linux; Windows skipped the image
symlink fixture because host privilege was unavailable. The linked record
retains the source archive, full logs, requirement review and skip boundaries.
This does not establish macOS image verification or Unix background-job support.

The [SVG span-range milestone](DEVELOPMENT_STATUS.md#w3a7-complete-within-the-span-range-contract)
subsequently passed all 252 fresh local stages per platform on matching unchanged
inputs. Windows executed 216 Rust and 2,649 Python tests with 13 explicit skips
in 760.5 seconds; Linux executed 182 Rust and 2,611 Python tests with 51 skips in
446.8 seconds. All sixteen span tests and twelve native positioning tests ran on
both platforms. The linked record retains all 504 logs, the source archive and
requirement review. This establishes the documented text-range contract on
Windows/Linux, with no new macOS or Unix background-job claim.

The [explicit SVG omission milestone](DEVELOPMENT_STATUS.md#w3a8-complete-within-the-explicit-omission-contract)
passed all 254 fresh local stages per platform on matching unchanged inputs at
`dace8dd`. Windows executed 217 Rust and 2,680 Python tests with 13 explicit skips
in 943.9 seconds; Linux executed 183 Rust and 2,642 Python tests with 51 skips in
591.7 seconds. All 26 omission and five historical SVG request-identity tests ran
on both platforms. The linked record retains source, full logs, requirements and
skip boundaries. No additional macOS or Unix background-job support is claimed.

The [missing-field guidance implementation](DEVELOPMENT_STATUS.md#w57-missing-field-guidance-implementation-verified-efficiency-unproven)
at `447bbc2` passed all 255 fresh local stages per platform on matching unchanged
inputs. Windows executed 217 Rust and 2,687 Python tests with 13 explicit skips;
Linux executed 183 Rust and 2,649 Python tests with 51 skips. All five new
request-guidance tests ran on both. The linked record retains all 510 logs,
source and skip boundaries. Model-efficiency acceptance and Unix jobs remain open.

`rust-toolchain.toml` pins the verified development compiler, rustfmt and Clippy
to Rust 1.98.1. `Cargo.toml` declares Rust 1.89 as the minimum: the locked
`moxcms` dependency requires it, as does the standard file-locking API. Separate
`cargo +1.89.0 check --locked --offline --all-targets` runs passed on Windows and
Linux against the unchanged engine sources and lockfile. These are compiler
compatibility checks, not additional runtime or macOS acceptance.

Fresh W0 acceptance on 11 October 2026 tested engine commit `53518fd`
on both platforms. Every verification stage ran afresh, including formatting,
the locked build, all-target Clippy with warnings denied, Rust tests and all
208 Python modules. There were no failures, pending checks or reused passes.

| Platform | Stages passed | Rust tests | Python tests executed | Explicit skips | Duration |
| --- | ---: | ---: | ---: | ---: | ---: |
| Ubuntu 22.04 / WSL2 x86-64 | 213 | 176 | 2,244 | 34 | 494.5 s |
| Windows | 213 | 208 | 2,278 | 0 | 1006.1 s |

The 34 Linux skips comprise 28 job-dependent tests and six Windows memory/host
measurement tests. Linux uses Rust/Cargo 1.98.1, Python 3.11.13 and a native ELF
executable. WSL evidence does not establish macOS, other Linux distributions,
Unix background jobs or the full scale/distribution goals.

The final focused W0 change passed in 87.3 seconds on Linux and 108.5 seconds
on Windows, with no skips. Thorough acceptance is a separate milestone gate;
routine changes retain the three-minute budget and identical-pass reuse.
An earlier Linux full run caught the benchmark manifests' missing shared-limit
helper; all workload suites now pin `tests/advertised_limits.py` through their
common manifest, while historical budgets remain unchanged.

The initial simultaneous full runs retained one Linux print-render timeout at
the existing 20-second fixture deadline. The isolated module rerun passed
unchanged in 64.8 seconds, followed by the fresh full Linux pass
above. Run full Windows and Linux acceptance consecutively on a shared host to
avoid competing with these bounded render fixtures; quick focused runs retain
their ordinary selectors and budget. No timeout or acceptance criterion changed.

Use native Linux storage for sources, builds and generated fixtures. The WSL
runner snapshots current candidate bytes, including uncommitted changes, into
an owned checkout under `~/.cache/inkbolt/wsl/`. It keeps Cargo and test caches
separate from Windows and refuses to overwrite local edits in that mirror.
Generated tests use the Linux temporary filesystem. This tests the Linux binary,
filesystem, SQLite, path handling and process groups, not a Windows executable
launched through WSL interoperability. WSL does not prove all Linux distributions
or mounted/network filesystem behavior.
The check process removes WSL's per-launch Windows interoperability socket from
its actual environment. This keeps native-only checks reproducibly cacheable
without weakening the verifier's environment fingerprint.

From the Windows checkout, with an existing WSL Ubuntu distribution, Rust/Cargo,
a C compiler, Git and Python 3.11 installed:

```powershell
python tools/verify_wsl.py --only test_platform_support,test_publication_receipts
python tools/verify_wsl.py --last-failed
python tools/verify_wsl.py
python tools/verify_wsl.py --thorough
```

`--distribution NAME` and `--python NAME` select another installed distribution
or Python executable. All remaining options pass to `tools/verify.py`;
`--report C:\external\linux-report.json` translates the Windows report path.
Quick checks retain the 180-second verification budget, exact-input pass reuse,
explicit pending status and focused selectors. First-time setup/downloads are
separate from normal feedback. Synchronization and source checks add overhead.
The runner verifies that the Windows source and private policy stayed unchanged
through the Linux run. Do not edit the candidate during acceptance checks.

The normal private repository guard runs on Windows before snapshotting and
again inside Linux. Its Git-private policy is copied only into the owned mirror's
Git metadata, along with a local guard hook. No research directory, Windows build
output or arbitrary ignored files are copied. The mirror makes no commits or
pushes. Logs and cache state stay under its `.git/inkbolt-verify/` directory.
The development mirror always requires that private guard and rejects `--public`.
It does not enable CI.

For a direct public Linux clone, run:

```bash
cargo build --locked
./target/debug/inkbolt examples/create-vector.json
./target/debug/inkbolt mcp --tools core
python3.11 tools/verify.py --public --only test_cli,test_mcp
```

The explicit public mode performs structural checks and reports
`private_policy:"not_evaluated"`; it does not satisfy the private commit hook.
Development checkouts retain the normal policy described in
[research boundaries](RESEARCH.md) and use verification without `--public`.
Public mode never activates automatically. Fresh public-clone Windows/Linux
acceptance is recorded in [development status](DEVELOPMENT_STATUS.md). CI is
enabled on main for Windows, Linux and macOS. After the directory-alias fixes,
[hosted Linux and macOS](https://github.com/skulitom/Inkbolt/actions/runs/38186420025)
each passed all 216 fresh stages. Windows still reported an expected `JOB_BUSY`
response mishandled by a polling test and a concurrent print-render timeout.
That poll now uses the existing bounded busy-retry helper; Windows and macOS
verification run serially without relaxing any deadline or image oracle. A
complete hosted matrix subsequently passed at
[`5dfb699`](https://github.com/skulitom/Inkbolt/actions/runs/38207200768), including
the production publication-lock retry. All three platforms ran 227 fresh stages
with no failures, pending checks or reused passes. Windows ran 212 Rust tests
and 2,376 Python tests with one explicit skip in 3672.1 seconds. Linux and macOS
each ran 178 Rust tests and 2,341 Python tests with 36 explicit skips, in 1039.2
and 2241.3 seconds respectively. The shared candidate fingerprint was
`4e52a6f0ff99f44c8ac28876ba466d6c444fb08a8a7b177f834e4cb4aec6dfcf`.
These full milestone runs do not replace the 180-second routine feedback budget.

The later `3ac68d6` macOS run exposed a collision between timestamp-named test
directories. Fixture allocation now uses an atomic sequence and exclusive
creation. Concurrent repeated-clock and complete session-retry checks pass on
Windows/Linux. The [complete `20ac313` hosted run](https://github.com/skulitom/Inkbolt/actions/runs/38377988007)
now passes all 230 fresh stages on Windows, Linux and macOS, confirming the fixture
fix. Windows ran 213 Rust and 2396 Python tests with one explicit skip; Linux and
macOS each ran 179 Rust and 2362 Python tests with 35 explicit skips. Production
session behavior and existing assertions are unchanged. See the exact candidate,
timings and retained evidence in [development status](DEVELOPMENT_STATUS.md).

The [earlier matrix at `171a1c5`](https://github.com/skulitom/Inkbolt/actions/runs/38421962898)
passed all 241 fresh stages on every platform, with unchanged inputs and no
failures, pending checks or reused passes. Windows ran 213 Rust and 2473 Python
tests with seven skips in 4488.8 seconds. Linux and macOS each ran 179 Rust and
2432 Python tests with 48 skips, in 1274.1 and 2698.0 seconds respectively.
Reports and logs are retained externally under `w1-public-ci-171a1c5`; the shared
candidate fingerprint is
`19205e33567634035ef3531377ad668baf9eb3947c4a405510777024507f714c`.
This revision predates the Codex adapter and first-page discovery change; their
focused checks do not establish full-suite acceptance at the latest revision.

The subsequent [run at `9909329`](https://github.com/skulitom/Inkbolt/actions/runs/38431558895)
passed all 242 fresh Linux stages (179 Rust and 2446 Python tests, 48 skips,
1257.3 seconds). macOS failed an evaluation-test fixture that compared aliased
temporary paths with resolved paths. The fixture now matches the real harness's
resolved-path contract; a Linux alias reproduction failed before the correction
and all 13 checks passed afterward. Focused Windows/WSL checks also passed.
Windows exposed the same short-path fixture mismatch, plus two separate job-test
timing/contention failures. The fixtures now allow cold startup before testing
actual deadline stops and retry only documented busy responses while preserving
the snapshot assertions. Focused Windows checks passed in 140.6 seconds; WSL
passed the platform boundary with explicit job skips in 7.0 seconds. The complete
`8bc8982` matrix below subsequently confirmed those job-fixture changes. See
[retained evidence](DEVELOPMENT_STATUS.md).

The [matrix at `a1a0339`](https://github.com/skulitom/Inkbolt/actions/runs/38440855374)
subsequently passed all 242 fresh stages on Windows, Linux and macOS, including
the evaluation path-alias correction. Windows ran 213 Rust and 2490 Python tests
with seven skips in 2651.7 seconds; Linux and macOS each ran 179 Rust and 2449
Python tests with 48 skips, in 1443.1 and 3034.6 seconds respectively. All inputs
were unchanged, with no failed, pending or reused stages. Reports/logs are
retained under `w1-public-ci-a1a0339`, candidate
`f985ad1ec589c62a2a342d58356d64d24095e61314e2a66a42d11afb4811d2db`.
This earlier complete matrix predates the later B01/B03 store-judge
and Windows job-fixture changes, whose focused checks remain separately scoped.

The [complete `8bc8982` matrix](https://github.com/skulitom/Inkbolt/actions/runs/38446529203)
passed all 242 fresh stages on every platform. Windows ran 213 Rust and 2492
Python tests with seven explicit skips in 4448.6 seconds. Linux and macOS each
ran 179 Rust and 2451 Python tests with 48 skips, in 1421.4 and 2161.0 seconds
respectively. All inputs stayed unchanged; no checks failed, remained pending
or reused older passes. Reports/logs are retained under `w1-public-ci-8bc8982`
in the corresponding platform directories, with shared candidate
`72ed74353fa11496d6b06b678dbf5708d87f54ee4778da875a7d23eae566b63f`.
This confirms the B01/B03 store judges and Windows job-fixture timing/busy-retry
corrections. It predates the later B05-B07 judge corrections, whose focused
Windows/WSL checks do not establish a newer complete matrix.

The [retained complete matrix at `7a07f07`](https://github.com/skulitom/Inkbolt/actions/runs/38468108741)
passed all 242 fresh stages on every platform. Windows ran 213 Rust and 2495
Python tests, with seven explicit skips, in 2950.1 seconds. Linux and macOS each
ran 179 Rust and 2454 Python tests, with 48 skips, in 1426.3 and 3026.1 seconds
respectively. Inputs were unchanged, with no failed, pending or reused stages. Reports/logs are
retained under `w1-public-ci-7a07f07`, with report and log hashes in
`complete-matrix-audit-01.json`, candidate
`6e3153244579fd3e0dcdebd7c42185b3787d71854664171b9f71b239364ae3a3`.
These passes predate the later B10/B13 delivery-judge, B11/B12 store/hierarchy
and B14/B15 store corrections. Those changes have focused Windows/WSL checks,
not a newer complete matrix. The hierarchy correction executed 56 Windows Python tests in
80.3 seconds and 53 Linux tests in 53.1 seconds, with three explicit Linux
platform skips and unchanged Cargo checks reused. No selected check failed or
remained pending; this is focused feedback, not complete milestone acceptance.
The subsequent B14/B15 store correction executed 45 Windows tests with one
symlink skip in 39.5 seconds and 43 WSL tests with three platform skips in
31.2 seconds. Cargo checks were reused and no selected check failed or remained
pending. Both reports under `w2-print-resources-store-` bind candidate
`a144f4c829b0b3c4dbf801fc9974551a3e7f73e5468e1912c8b4e85d59edb9e5`.

The B14/B15 delivery-label/folder and review-envelope correction executed 57
Windows tests with one symlink skip in 56.5 seconds and 55 WSL tests with three
platform skips in 47.6 seconds. Cargo checks were reused; no selected check
failed or remained pending. Both `w2-print-label-folder-` reports bind candidate
`3e8a23d1dadbe3b1e77f128afd83516fda6e7a0055bd89a48efb259d6daacb6d`.
These remain focused checks, not a new full platform milestone.

The subsequent B14 PDF-grammar correction executed 42 Windows tests with one
symlink skip in 59.3 seconds and 40 WSL tests with three platform skips in 42.5
seconds. Five unchanged test-reader consumer modules and Cargo checks reused
identical passes; no selected check failed or remained pending. Final reports
under `w2-print-pdf-grammar-` bind candidate
`94a18f910c738e3f2ff1f3949ecf081046a459506ec137a432eb6a3bb4a95024`.

The B16 repair-judge contract correction executed 46 Windows tests with one
symlink skip in 41.4 seconds and 44 WSL tests with three platform skips in 19.1
seconds. Unchanged Cargo checks were reused; no selected check failed or remained
pending. Both `w2-repair-contract-` reports bind tested fingerprint
`7a6e5b7f40cfdb7e130f3cb9db2c457c3891545401e739a28ce191baf07e5564`.
This is focused benchmark coverage, not a new full platform milestone.

B16's normalized-default correction executed 37 Windows tests in 33.5 seconds
and 34 WSL tests with three platform skips in 17.8 seconds; tested fingerprint
`b145613796e741388e7ca9599db61ae8d67957247010e5d5bb8400e2ec2aa2a5`.
After clarifying prompt version 2, all 11 repair tests passed on each platform
in 36.0/16.6 seconds, fingerprint
`42c67a9be4f9ceaf7654843253c9fd8f96e1811d9ca7b9ead35cf13990989910`.
Unchanged Cargo passes were reused, with no failed/pending checks or input
changes. Evidence is under `w2-repair-defaults-` and `w2-repair-prompt-v2-`;
neither focused run establishes full-suite acceptance.

B17/B18's reopened-default and review-envelope judge corrections executed 42
Windows tests in 32.7 seconds and 39 WSL tests with three platform skips in
19.2 seconds. Cargo passes were reused, inputs stayed unchanged and no selected
check failed or remained pending. The `w2-retry-conflict-contract-` reports bind
tested fingerprint
`f17fe2bed1e4e25d82dd2f7314a3962f2a736fa245e1c432ed0a8e29135a31f1`.
This is focused benchmark coverage, not a new platform milestone.

The [latest retained full matrix at `30c4ebd`](https://github.com/skulitom/Inkbolt/actions/runs/38476034163)
passed all 243 fresh stages per platform. Windows ran 213 Rust and 2502 Python
tests, with seven skips, in 4584.9 seconds. Linux/macOS each ran 179 Rust and
2461 Python tests, with 48 skips, in 1490.2/2715.8 seconds. Inputs stayed
unchanged, with no failed, pending or reused checks. Reports/logs and their hashes
are retained under `w1-public-ci-30c4ebd`, candidate
`811f2460a6ddb536965a2b822971fe8f6fbf0d3c9094c14e7bf4625ae337e81d`.
This covers the B10/B13 delivery and B11/B12 store corrections; it predates
the later hierarchy and B14/B15 judge changes and is not current-HEAD acceptance.

The [later `30ecf5b` run](https://github.com/skulitom/Inkbolt/actions/runs/38497212073)
passed Linux/macOS and failed two Windows stages: a test polling race and a
job-submission timeout. The polling fix and optimized development hashing have
focused Windows/Linux verification, with exact byte/hash assertions and existing
deadlines retained. Linux/macOS subsequently each passed all 243 fresh stages at
[`d34851e`](https://github.com/skulitom/Inkbolt/actions/runs/38504495500): 181 Rust,
2,482 Python tests and 50 explicit skips in 1317.3/2910.0 seconds. This predates the hash
profile change and does not prove current full-matrix acceptance or resolution of
the hosted Windows timeout. See [the diagnosis and focused evidence](DEVELOPMENT_STATUS.md#windows-polling-and-development-hash-cost).

The [Unix MCP configuration](../examples/mcp-config.unix.json) assumes `inkbolt`
is on the client's PATH; otherwise replace it with the absolute Linux executable
path. The [Windows configuration](../examples/mcp-config.windows.json) uses an
absolute installation path.

Receipt tests run on both platforms, including writer termination, cancellation,
history preservation and rejection of unrelated identical files. Job fixtures
consult engine capabilities at runtime and retain explicit skip reasons.
Windows-specific process-memory benchmarks are also explicitly skipped on Linux;
missing peak-commit measurements never become passing scale evidence. The verifier
reports Python tests executed and skipped separately. Full discovery and all
portable modules remain mandatory; skip counts do not imply feature passes.

See [publication receipts](PUBLICATION_RECEIPTS.md),
[recovery scope](RECOVERY_CONTRACTS.md) and the
[development loop](DEVELOPMENT_LOOP.md).
