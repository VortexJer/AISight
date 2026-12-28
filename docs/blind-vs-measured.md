# Blind vs measured: the controlled studies

Five hero examples run the same experiment: a cold-context agent with
**no tools at all** (numpy/PIL/trimesh, no viewer, one shot) attempts a
hard commission; the same commission then goes through the tool's loop.
The blind sides are genuinely competent — the defects they ship are the
ones nobody can see without measuring:

| study | blind | after |
|---|---|---|
| [engine block](comparison) (solidsight) | 8 sealed water-jacket pockets (two of 37 cm³), cap bolts 1.9 mm from the crank tunnel, oil gallery 3 mm from coolant | the loop caught the author's own 4 equivalent mistakes, each fixed to a measured wall |
| [parkour vault](../animationsight/examples/03-parkour) (animationsight) | a 0.47x g stride, root on rails in the turn, a knee pop at landing | **OK — 0 findings**, every flight at 1 g |
| [hero crate](../texturesight/examples/03-crate-hero) (texturesight) | 148 flipped UVs (FAIL), 7.35:1 stretch, 54x density spread | 0 flips, 1.005 anisotropy, 3.35x |
| [material set](../shadersight/examples/04-materials) (shadersight) | 8/8 conserve — the one FAIL was the tool's own estimator noise | tool fixed + graph 436 → 204 ALU/px |
| [rover board](../pcbsight/examples/02-rover) (pcbsight) | 12 open nets, 26 clearance faults | routed: **OK — 0 findings** |

**Left: blind. Right: through the loop.** Same commission, same author
competence — the only variable is being able to measure.

<p align="center">
  <img src="comparison/blind/out/renders/02_iso_back.png" width="49%">
  <img src="../solidsight/skills/solidsight/examples/07-engine-block/out/renders/02_iso_back.png" width="49%">
</p>
<p align="center"><em>the inline-4 engine — blind: watertight, single shell, shipped convinced of success; the audit then found <b>eight sealed water-jacket pockets</b> no coolant can ever reach, cap-bolt drillings 1.9 mm from the crank tunnel, and the 2 mm sliver the author itself predicted it might leave · through the loop: the author made the same kinds of mistakes — the loop caught all four</em></p>

<p align="center">
  <img src="../animationsight/examples/03-parkour/audit_blind/playback.gif" width="49%">
  <img src="../animationsight/examples/03-parkour/audit_after/playback.gif" width="49%">
</p>
<p align="center"><em>the parkour vault — blind: a 0.47x g stride, a turn step on invisible rails, a knee pop at the landing · after: every flight at 1 g, <b>0 findings</b></em></p>

<p align="center">
  <img src="../texturesight/examples/03-crate-hero/audit_after/correspondence.png" width="80%">
</p>
<p align="center"><em>how to read a UV picture: the flat shapes ARE the crate's surface peeled onto the texture (same colour = same piece — a box unfolded into its cardboard template)</em></p>

<p align="center">
  <img src="../texturesight/examples/03-crate-hero/audit_blind/uv_layout.png" width="49%">
  <img src="../texturesight/examples/03-crate-hero/audit_after/uv_layout.png" width="49%">
</p>
<p align="center"><em>the hero crate's UVs — blind: 148 flipped faces (red), 7.35:1 stretch, 336 stacked islands · after: same geometry and maps, mapper rewritten — 0 flips, welded shells, 92% packing</em></p>

<p align="center">
  <img src="../shadersight/examples/03-boosted/out_boosted/albedo_curve.png" width="49%">
  <img src="../shadersight/examples/03-boosted/out_physical/albedo_curve.png" width="49%">
</p>
<p align="center"><em>what shadersight is for: the "boosted highlights" copper emits <b>1.7x the light it receives</b> (curve far above the red ceiling) yet its preview sphere looks almost identical to the physical one — the eye can't audit energy. The blind-vs-measured study's twist: the blind author knew its F0s and <b>refused the boost bait</b>; the one FAIL was the tool's own estimator noise on an exact-F0 gold, fixed at 16x sampling.</em></p>

<p align="center">
  <img src="../pcbsight/examples/02-rover/out_blind/board.png" width="49%">
  <img src="../pcbsight/examples/02-rover/out_clean/board.png" width="49%">
</p>
<p align="center"><em>the rover board — blind: 12 open nets, 26 clearance faults circled in red · after: routed, <b>0 findings</b></em></p>

Each README credits what the blind side got right, ties every fix to a
measured finding, and lists the bugs the studies forced back into the
tools themselves.
