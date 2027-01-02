# Use of AI tools

The competition allows AI tools and asks entrants to describe how they used them. This page records that
use.

## Recorded in this repository

Commits made with Claude Code (Anthropic) carry a `Co-Authored-By: Claude` trailer, a `Claude-Session:` link to the
session, or both (a few carry only the session link). To list them:

```bash
git log --grep="Co-Authored-By: Claude" --grep="Claude-Session:" --format="%h %ad %s" --date=short
```

Work done this way (each change goes to the author for review before it is merged):

| Date | Work | How the result was checked |
|---|---|---|
| 2026-11-13 | README rewrite for the PFST design; `.gitignore` for model build output | RTL tests (5/5) and model tests (0 failures) run before writing; README facts checked against the source |
| 2026-11-13 | Signoff results in the README, read from the CI results branch of gds run 28 | Numbers copied from the published timing, precheck and LVS reports |
| 2026-11-13 | Comparison of the cap/slew/fanout experiment branches, and a post-global-routing design-repair experiment (`RUN_POST_GRT_DESIGN_REPAIR`) | LibreLane variable names and step order checked against LibreLane's source; result judged by the GDS run |
| 2026-11-13 | `CLAUDE.md` (competition rules applied to this repo) and the documentation in `docs/` (`architecture.md`, `toolchain.md`, `verification.md`, this page) | Every statement checked against the RTL, the compiler, the tests and the competition page |
| 2026-11-13 | `test/test_programs.py`: every compiled program run on the chip RTL, with test-side decoders and an I2C target | Run on Icarus Verilog; each test also checked to fail on a deliberately broken table |
| 2026-11-13 | `ps2_rx_dsl`, a PS/2 receiver in the DSL (parity carried in the state number), with model and RTL tests | Passes on the golden model and the RTL; a table that skips the parity check fails the test |
| 2026-11-13 | "At a glance" overview in the README | Each claim linked to the test or document that supports it |
| 2026-11-13 | `docs/design-evolution.md`, comparing the author's original pitch with the built design | Each difference checked against the RTL, compiler and tests; reasons not stated in the source are marked as our reading |
| 2026-11-13 | `docs/applications.md`: realistic uses of the chip and where its ideas apply in trading hardware | Claims about the chip linked to the tests and documents behind them; limits stated explicitly |
| 2026-11-14 | `formal/`: SymbiYosys proofs of the core and of pin safety, the run script and the CI job; corrected the LOAD-from-empty-FIFO documentation they exposed | Core and chip properties proved by induction, the core's cover points all reached; five bugs planted in copies of the RTL, each caught with a counterexample |
| 2026-11-14 | Final audit against the competition rules, then updates to the datasheet (`docs/info.md`), `test/README.md`, the README test and signoff sections, and the `info.yaml` comment | Each statement checked against the tests, the formal proofs and the latest signoff run on `main` |
| 2026-11-14 | `formal/`: proofs of the comparator and UOMAP pass-through (C1 to C4), with five bugs planted against them (written in a separate session and merged in PR #14; the documentation that listed them as not proved was corrected on 2026-11-15) | Properties compute their expected values independently of the RTL; each planted bug is caught by the property written for it; the `formal` CI job passes |
| 2026-11-15 | `spi_tgt_dsl`: an SPI target (slave) program in the DSL with golden-model, RTL and host tests; the measured SCK limit is recorded | Model test with an independent master; RTL test at several SCK rates; a table with its pre-shift removed fails the RTL test; the 8-cycle limit is a must-fail control |
| 2026-11-15 | `host/`: demo-board host software (SPI byte layer, driver, loader, six examples), its simulation tests against the chip RTL, planted-bug script and CI job | Run on the chip RTL under cocotb with read-back through the independent reference host; planted bugs must be caught; board adapter NOT run on hardware (stated in `host/README.md`) |
| 2026-11-16 | Signoff: both SRAM macros flipped to MX (clears all max-capacitance violations), and the SRAM timing libraries mapped to their corners (every corner had been loading the typical one) | One change per GDS run; numbers read from the published signoff reports of each run |
| 2026-11-16 | 10BASE-T study: five DSL programs (link pulses, Manchester transmit, frame-start detector), `test/test_ethernet.py` and `test/eth_model.py`, the version-2 sketch in `study/`, and `docs/ethernet.md` | Run on the chip RTL at 40 MHz with checkers written from the standard; a Python model of the core compared with the RTL frame by frame, then used for a 20 000-frame jitter sweep; eleven planted bugs must be caught; the sketch simulated against `zlib.crc32` and synthesized with Yosys. IEEE 802.3 itself could not be opened, so protocol numbers were checked against secondary sources and are marked as such |
| 2026-11-17 | Ethernet MAC transmitter over MII: a survey of ways to reach a real Ethernet connection, then `mii_tx_dsl` (a frame compiled into the table, with paging on `TX_FULL` and `CNT_ZERO`), `test/test_mii.py` and the documentation | Run on the chip RTL at 50 MHz against a PHY-side model that samples on `TX_CLK`; frames, FCS and fields compared with ones built independently with `struct` and `zlib`; the golden model run on the same tables; four planted bugs must be caught. No PHY hardware |
| 2026-11-17 | `docs/gate0.md` and `tools/sdf_paths.py`, taken from an unmerged branch recording the Gate 0 smoke test; the collector run for its commit to archive the reports before they expire | Content compared with the branch it came from; claims about the later design checked against the current README and `src/config.json` |
| 2026-11-17 | Review of every unmerged branch on its merits; the second repair and routing pass adopted with a corrected explanation of why it helps | Each branch's diff checked line by line against `main`; flow results read from the published signoff reports of each run, including the repair step's own log |
| 2026-12-10 | Merged PRs #18 and #19 at the author's request, resolving the one conflict (two `ai-use.md` rows, both kept) | Every CI job on the merged commit passed (gds run #94: gds, precheck, gl_test); signoff numbers read from the collector branch |
| 2026-12-11 | Final documentation audit: datasheet rows for the 10BASE-T programs' external parts, the README signoff section pointed at the current `main` run, the CI list completed, the Ethernet tests added to the verification overview; the OCaml model's RESTART now zeroes the TX data register as the RTL does, with a test | Each statement checked against the repo and the CI results; the new model test fails on the old model and passes on the new one; `model/run_tests.sh` 0 failures |
| 2026-12-12 | Compared the entry against the competition page and FAQ: datasheet `Clock` section (50 MHz signoff, demo-board clock facts, a dedicated oscillator for direct 10BASE-T); `CLAUDE.md` updated with the FAQ's template, clock, SDC and SRAM-power points; found that the gds workflow still used the pre-release `@ihp-cmos5l` action and started a `@ttihp27a` test run | Each statement checked against the FAQ text and the repo; ppm tolerances taken from `docs/ethernet.md` results |
| 2026-12-12 | Wrote the JTAG IDCODE reader (`jtag_idcode_dsl`, 39 states) and its test against a TAP model written from IEEE 1149.1 | The test reads three IDCODEs from three starting TAP states; three planted bugs (TMS low at bit 31, wrong navigation TMS, a dropped bit) each fail it; a fourth change (sampling TDO at the rising edge) was found to be equivalent and is recorded as such; full cocotb suite and `model/run_tests.sh` rerun |
| 2026-12-12 | Wrote the SWD read program (`swd_read_dsl`, 50 states) and its test against an SW-DP model written from ARM ADIv5 | The test caught a real bug in the first draft (the abort path drove the line while the target was still sending its ACK); Claude's own target model first drove ACK one clock late and was corrected against ARM's CMSIS-DAP host timing; four planted bugs each fail the test and two more are rejected by the compiler; full cocotb suite and `model/run_tests.sh` rerun |
| 2026-12-12 | Covered the FAQ's standard settings: SPI modes 0 to 3 from one generator, standard UART baud rates from one table set by `P`, I2C standard mode (100 kHz) beside fast mode, and a test of two protocols running at once; an I2C timing checker written from the specification's minimums | Limits checked against published device datasheets; each new test made to fail with a planted bug; Claude's first concurrent test did not actually overlap the two protocols and was corrected; the SPI monitor found a real CS-hold fault in the original mode 0 controller, now fixed; full cocotb suite and `model/run_tests.sh` rerun |
| 2026-12-12 | Wrote the I2C target (`i2c_tgt_dsl`, 25 states), its test against an I2C controller written from the specification, and a test of the chip's own controller writing to the target on the other core | Claude's first versions of both tests had bugs of their own (an ACK window that opened too late in the controller model; two coroutines sharing the host SPI port), found and fixed before trusting the results; three planted target bugs fail the test and two further changes were shown to be equivalent, not counted as caught; full cocotb suite and `model/run_tests.sh` rerun |
| 2026-12-12 | Wrote `formal/mutate.sh`, which reruns the ten planted RTL bugs from `formal/README.md`; fixed the remaining stale text from the repository audit (formal README, verification commands, the Ethernet CRC note) | Ran the script: all ten caught. The five chip-level bugs end as induction failures (status UNKNOWN), as the README says; each log was checked to fail on the property it targets (C1, C2 or C3) before counting it as caught |
| 2026-12-12 | Moved the flow to Tiny Tapeout's `ttihp27a` action and found why its IR-drop step failed: the IHP SRAM LEF declares 32 Metal4 obstructions where the macro's GDS has no metal; wrote `tools/trim_sram_lef.py` and the flow LEF without them (PR #25, a freeze exception approved by the author) | One flow change per GDS run (runs #100 to #102); the 32 rectangles measured against the macro's GDS (0 um² of Metal4); DRC, LVS, precheck and gate-level tests all pass; the approach credited to kdp1965/ihp-um-janestreet-prism |
| 2026-12-29 | Full audit of the repository against the competition page, the FAQ and the submission email: every file read, every documentation claim checked against the RTL, tests, model, workflows and published CI reports | Every suite rerun (RTL 29/29, model, formal with its 10 planted bugs, host with its planted bugs); findings re-checked by hand before being reported; the list and the author's decisions kept in the project |
| 2026-12-29 | Fixes from the audit to the tests, model and host (PR #29): a model negative control and two Ethernet planted-bug checks that could never fail, the host Nano-Tick board configuration (P = 256 in an 8-bit register), the board's SPI timing, stronger stress and table tests, six new must-reject compiler controls, stale comments | Each repaired check was made to fail on a planted bug before it was counted (including an RTL that accepts table writes while running); every suite rerun; CI green including gds, precheck and gl_test |
| 2026-12-29 | Modified-from-IHP notice in the flow LEF, as Apache-2.0 section 4(b) asks (PR #30, a freeze exception approved by the author), in its own GDS run | Found that Tiny Tapeout had moved the `ttihp27a` tag to LibreLane 3.1.0 in the meantime; showed the LEF comment changes nothing by comparing every signoff metric with two runs that change no flow input (identical); the author accepted |
| 2026-12-30 | Documentation corrections from the audit: the signoff section rebuilt on the current `main` run, wrong and stale statements fixed, claims narrowed to what the tests check, the verification write-up's planted-bug list made a table, credits completed | Each statement checked against the code, tests and CI reports; outcomes of planted bugs given only where a run recorded them |
| 2027-01-01 | Three diagrams (architecture, Nano-Tick timing, floorplan) and the scripts that draw them (`docs/images`, `docs/diagrams`); the README's utilization line now separates macros and standard cells; the reaction time between the cores documented | Labels and arrows checked against the RTL, documentation, LEF, `src/config.json` and run #132's reports. That review found two errors in Claude's first version (no path from `OBIT` to the pins; evenly spaced power stripes over the SRAMs), both fixed. The timing script measures the reaction on the RTL at `P` = 1, 2 and 4 in every phase and stops if it differs |

## Earlier work

Work before 13 November 2026 (the specification, the RTL, the Python reference model, the OCaml golden
model and compiler, the tests and the flow configuration) was developed with AI tools under the author's
direction. **The author acted as lead architect, with AI agents as the workers:** the author set the
direction, made the design decisions and applied critical judgement to what the agents produced.

- **Claude (Anthropic)**, using the Claude Fable and Claude Opus models, ran in a GitHub Codespace
  connected to this repository, and files were pushed to and pulled from GitHub through it. Claude was
  used in particular for the SRAM smoke test ("Gate 0"), which showed that an IHP SRAM macro of this
  size survives the full Tiny Tapeout flow before any PFST RTL was written, and for stress testing and
  gap analysis.
- **ChatGPT (OpenAI), Gemini (Google), Grok (xAI)** and other agents were used alongside Claude to
  bounce ideas between models: one model's proposal was put to others for critique before the author
  decided.

Those commits carry no `Co-Authored-By` trailer, so the history does not mark them individually as
AI-assisted; this section is the record instead. The concept itself originated with David Cox.

The same rule applied as in the later work: a result was accepted only when independent checks agreed.
The OCaml golden model is checked bit-exact against the Python model, the protocol references were
written from the protocol specifications rather than from either model, the compiler's static checks
are tested with programs that must be rejected, and the RTL is tested through its pins and at gate
level on the Tiny Tapeout flow ([verification.md](verification.md)).

## Principles followed

- The author decides what is merged; AI-made changes go through pull requests.
- AI-written claims about the design are checked against the source, tests or reports before they are
  committed.
- Verification evidence comes from tools (simulators, the OCaml checks, the Tiny Tapeout flow), not from
  an AI's description of the design.
