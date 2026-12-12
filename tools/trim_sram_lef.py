#!/usr/bin/env python3
"""Write the flow's copy of the IHP 256x32 SRAM LEF without the Metal4 gap obstructions.

The IHP LEF for RM_IHPSG13_1P_256x32_c2_bm_bist declares, in every supply column, a Metal4
obstruction at y = 39.085..45.205 um between the VDD! segment (ending at 38.825) and the
VDDARRAY! segment (starting at 45.465). The macro's GDS has no Metal4 in any of those 32
rectangles (measured against IHP-Open-PDK e73adb4: 0 um^2 overlap; see README, signoff).

Our power stripes run over each supply column and so cross that band. From LibreLane 3.1.0.dev6
(the ttihp27a release ships 3.1.0rc1) the IR-drop step checks power shapes against macro
obstructions, reports each crossing as a short (PSM-0043) and then fails (PSM-0069). Removing
exactly those 32 rectangles gives the flow a LEF that matches the GDS. Nothing else changes:
pins, size and every other obstruction are kept. Precheck, DRC and LVS still use the real GDS.

Approach credited to kdp1965/ihp-um-janestreet-prism (Apache-2.0), which found the same issue.

Usage: tools/trim_sram_lef.py <ihp.lef> <out.lef>
"""
import sys

Y0, Y1 = "39.085", "45.205"
EXPECTED = 32


def main(src, dst):
    out, layer, in_obs, removed = [], None, False, 0
    for line in open(src):
        w = line.split()
        if w[:1] == ["OBS"]:
            in_obs = True
        elif in_obs and w[:1] == ["END"] and len(w) == 1:
            in_obs = False
        if in_obs and w[:1] == ["LAYER"]:
            layer = w[1]
        if (in_obs and layer == "Metal4" and w[:1] == ["RECT"]
                and w[2] == Y0 and w[4] == Y1):
            removed += 1
            continue
        out.append(line)
    if removed != EXPECTED:
        sys.exit(f"expected {EXPECTED} gap obstructions, found {removed}: is this the right LEF?")
    open(dst, "w").write("".join(out))
    print(f"removed {removed} Metal4 gap obstructions -> {dst}")


if __name__ == "__main__":
    main(*sys.argv[1:3])
