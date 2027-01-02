# Diagrams

The scripts that draw the images in [`docs/images`](../images). Documentation only: nothing here is part of the chip, its
tests or the flow.

| Script | Image | Where its facts come from |
|---|---|---|
| `architecture.py` | `architecture.svg` | Drawn by hand from [architecture.md](../architecture.md) and the RTL |
| `nano_tick_timing.py` | `nano-tick-timing.svg` | A simulation of the chip RTL (`nanotick_tb.v`) running `uart_rx_dsl` and `nt_trader_dsl`. Before drawing, the script requires the order to start exactly 3 cycles after the save at `P` = 1, 3 to `P` + 2 cycles at `P` = 1, 2 and 4, and the 3 order bytes to decode correctly |
| `floorplan.py` | `floorplan.svg` | `src/config.json`, the macro LEF, Tiny Tapeout's 8x4 pin template, and the reports of gds run #132. It stops if the macro placement or power-stripe settings in `src/config.json` change |

Two limits of the floorplan: the standard cells are not drawn, and the power stripes are drawn where
`odb_sram_stripes.py` is written to put them, not read from the finished GDS.

## Redraw them

Needs Python 3, Icarus Verilog (for the timing diagram) and the Inter font:

```bash
cd docs/diagrams
pip install fonttools brotli uharfbuzz
npm install --no-save @fontsource-variable/inter
python3 architecture.py && python3 floorplan.py && python3 nano_tick_timing.py
```

Text is saved as outlines, so the images look the same everywhere and need no font. The outlines come from
[Inter](https://github.com/rsms/inter) (SIL Open Font License 1.1); the font file itself is not in this repository.
