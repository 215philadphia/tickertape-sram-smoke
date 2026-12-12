#!/usr/bin/env bash
# Check that the formal proofs can fail: plant each bug listed in formal/README.md
# ("Checking that the proofs can fail") in a scratch copy of the RTL, one at a time, and require the
# proof to FAIL. src/ is never modified. Needs the same tools as formal/run.sh (yosys, sby, cvc5).
#   formal/mutate.sh        all ten mutants; exits non-zero if any one is NOT caught
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
src="$here/../src"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT

# each entry: name | file | sby file | task | old ||| new  (old must occur exactly once)
mutants=(
  "prescaler off by one|pfst_core_sram.v|core.sby|bmc|wire [8:0] p_m1  = p_eff - 9'd1;|||wire [8:0] p_m1  = p_eff;"
  "wait off by one|pfst_core_sram.v|core.sby|bmc|wire [7:0] rem_w = first ? r_wait : wcnt_q;|||wire [7:0] rem_w = first ? r_wait + 8'd1 : wcnt_q;"
  "table written while running|pfst_core_sram.v|core.sby|bmc|assign mem_wen  = !run && ld_en;|||assign mem_wen  = ld_en;"
  "FIFO overflow flag removed|pfst_core_sram.v|core.sby|bmc|if (push_overflow) tx_ovr <= 1'b1;|||"
  "RESTART clears SCR|pfst_core_sram.v|core.sby|bmc|if (!rst_n) begin
      rx_valid_o <= 1'b0;|||if (!rst_n || restart) begin
      rx_valid_o <= 1'b0;"
  "comparator uses <=|pfst_chip.v|chip.sby|prove|valid[0] && (scr[0] < thresh)|||valid[0] && (scr[0] <= thresh)"
  "comparator ignores VALID|pfst_chip.v|chip.sby|prove|valid[0] && (scr[0] < thresh)|||(scr[0] < thresh)"
  "pass-through: one synchronizer flop|pfst_chip.v|chip.sby|prove|: pt_sync[j][1];|||: pt_sync[j][0];"
  "pass-through: direct mode ignored|pfst_chip.v|chip.sby|prove|uo[j] = uomap[j][6] ? pick_in(uomap[j][3:0], ui_in, uio_in) : pt_sync[j][1];|||uo[j] = pt_sync[j][1];"
  "pin banks swapped|pfst_chip.v|chip.sby|prove|pick_in = idx[3] ? uio[idx[2:0]] : ui[idx[2:0]];|||pick_in = idx[3] ? ui[idx[2:0]] : uio[idx[2:0]];"
)

missed=0
for m in "${mutants[@]}"; do
  IFS='|' read -r name file sbyfile task _ <<<"$m"
  spec="${m#*|*|*|*|}"
  d="$work/run" && rm -rf "$d" && mkdir -p "$d/build" && cp "$here"/*.sby "$here"/*.vh "$d/"
  # build the same inputs formal/run.sh builds, from the mutated copy of one RTL file
  if ! python3 - "$src" "$d" "$file" "$spec" <<'PY'
import sys, os
src, d, mfile, spec = sys.argv[1:5]
old, new = spec.split("|||")
def rtl(name):
    s = open(os.path.join(src, name)).read()
    if name == mfile:
        if s.count(old) != 1:
            sys.exit(f"pattern for {mfile} found {s.count(old)} times")
        s = s.replace(old, new)
    return s
def inject(s, props):
    i = s.rindex("endmodule")
    return s[:i] + open(os.path.join(d, props)).read() + "\n" + s[i:]
b = os.path.join(d, "build")
open(os.path.join(b, "pfst_core_sram_formal.v"), "w").write(inject(rtl("pfst_core_sram.v"), "pfst_core_props.vh"))
open(os.path.join(b, "pfst_core_sram.v"), "w").write(rtl("pfst_core_sram.v"))
open(os.path.join(b, "pfst_chip_formal.v"), "w").write(inject(rtl("pfst_chip.v"), "pfst_chip_props.vh"))
PY
  then echo "SETUP ERROR: $name"; missed=1; continue; fi
  (cd "$d" && sby -f "$sbyfile" "$task" > log.txt 2>&1)
  # bounded checks fail outright; the chip proofs fail in their induction step (status UNKNOWN), as
  # formal/README.md explains: reaching a configured comparator or pass-through from reset is deeper
  # than the bounded check, and the unmutated chip proof passes induction
  log="$d/log.txt"
  if grep -q "DONE (FAIL" "$log" || { grep -q "Temporal induction failed" "$log" && grep -q "basecase: pass" "$log"; }; then
    echo "caught  : $name (${sbyfile%.sby} $task): $(grep -m1 -o 'Assert failed in [a-z_]*: [a-z_]*\.v:[0-9.-]*' "$log")"
  else
    echo "MISSED  : $name (${sbyfile%.sby} $task): $(grep -m1 'DONE (' "$log")"
    missed=1
  fi
done
if [ "$missed" = 0 ]; then echo "ALL MUTANTS CAUGHT"; else echo "SOME MUTANTS NOT CAUGHT"; fi
exit $missed
