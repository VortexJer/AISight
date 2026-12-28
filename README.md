<p align="center"><img src="docs/logo.svg" width="112" alt=""></p>
<h1 align="center">AISight</h1>
<p align="center">Five tools that let an AI agent <b>measure</b> what a person would <b>look at</b>:<br>3D parts, animation, textures, materials and circuit boards.</p>
<p align="center">
  <a href="#install"><b>Install</b></a> ·
  <a href="#the-five-tools">The five tools</a> ·
  <a href="#one-robot-five-tools">Showcase</a> ·
  <a href="#does-it-help">Blind vs measured</a> ·
  <a href="#documentation">Documentation</a>
</p>
<p align="center"><a href="https://github.com/VortexJer/AISight/actions/workflows/ci.yml"><img alt="ci" src="https://github.com/VortexJer/AISight/actions/workflows/ci.yml/badge.svg"></a> <a href="https://pypi.org/project/aisight/"><img alt="PyPI" src="https://img.shields.io/pypi/v/aisight?color=2f8cff"></a></p>

<p align="center"><img src="docs/cover.webp" alt="The AISight eye surrounded by a caliper, a circuit board, a checkered cube and a copper sphere"></p>

An agent cannot look at a screen. But a foot that slides, a wall that is too thin or a track that touches its neighbour are all facts in the data. AISight finds them with arithmetic and answers with a report: what is wrong, **where**, and what to try.

<p align="center"><img src="docs/before-after.webp" width="620" alt="A rover circuit board: first with its faults circled in red, then routed and clean"></p>
<p align="center"><sub>The same board, before and after the loop: from 38 findings to none.</sub></p>

Each finding says what, where and what to do about it. This is one of those 38:

> **net 'M2_A' is 2 separate islands**: it is not routed. Unconnected pads: U1.5, J3.2. *Route the missing connection.*

```
design  →  inspect  →  report + renders  →  fix  →  diff that proves the fix
```

## The five tools

| | For | Instead of |
|---|---|---|
| [**solidsight**](solidsight/README.md) | 3D design, CAD, 3D printing | turning a model around on screen |
| [**animationsight**](animationsight/README.md) | animation clips and mocap (`.bvh`) | watching the take |
| [**texturesight**](texturesight/README.md) | UVs and texture maps | squinting at a checkerboard |
| [**shadersight**](shadersight/README.md) | materials and shader graphs | rendering a sphere |
| [**pcbsight**](pcbsight/README.md) | circuit boards (`.kicad_pcb`) | eyeballing copper |

## Install

```bash
pip install aisight        # all five
pip install solidsight     # or just the one you need
```

Python 3.10 or later. If you use Claude Code, each tool installs its own skill the first time it runs, so asking for *"a bracket for this motor"* or *"check my board"* is enough. Without Claude Code they are ordinary command-line tools.

`aisight status` lists what is installed and `aisight uninstall` removes all of it. [Plugins, single tools and working from a clone](docs/install.md).

## One robot, five tools

**Vigía** is a desk robot that an AI agent took from nothing to a printable enclosure, a routed board, a textured model and a servo gesture, checking every step by measuring.

<p align="center">
  <img src="showcase/robot/out/renders/01_iso.png" width="41%" alt="The assembled robot">
  <img src="showcase/robot/out/renders/exploded.png" width="41%" alt="Exploded view of the robot">
</p>
<p align="center">
  <img src="showcase/board/out/board.png" width="30%" alt="The routed controller board">
  <img src="showcase/materials/out_accent/compare.png" width="30%" alt="Two versions of a material, side by side">
  <img src="showcase/motion/gesture_eased.gif" width="30%" alt="The robot's servo gesture">
</p>

On the way the tools caught 31 faults on the board, servos placed where their connectors were, and a copper that gave off 53 % more light than it received. [The whole story](showcase/README.md).

## Does it help?

The same commission, twice: once by an agent with no tools, once through the loop.

| | Without measuring | Measuring |
|---|---|---|
| Engine block | 8 sealed water pockets no coolant can reach | every wall measured |
| Parkour vault | runs at 0.47 g, knee pop on landing | 0 findings |
| Textured crate | 148 flipped faces | 0 flipped |
| Rover board | 12 open nets, 26 clearance faults | 0 findings |

The study also covers materials, where the only fault found was in the tool itself. [All five, with pictures](docs/blind-vs-measured.md).

## Questions

<details><summary><b>Can the agent not just look at a screenshot?</b></summary><br>

It can, and a 0.1 mm gap or a foot that slides 2 cm will still not show in the picture. They do show in the numbers. The renders are there too, for you.

</details>

<details><summary><b>Do I need Claude Code?</b></summary><br>

No. They are ordinary command-line tools that write a JSON report. Any agent that can run a command can use them, and so can you.

</details>

<details><summary><b>Can it edit, or only complain?</b></summary><br>

Both. The agent changes the file, inspects it again and gets a diff between the two reports, so a fix that breaks something else shows up.

</details>

## What you can count on

- **Same input, same report**, byte for byte.
- **Checked against known answers.** The examples carry defects of an exact size, and a clean reference that must stay clean.
- **Limits in writing.** Each tool's README says what it does not check.
- **Nothing leaves your machine.** No account, no service, no telemetry.

## Documentation

- [Installing and removing](docs/install.md)
- [Blind vs measured: the five studies](docs/blind-vs-measured.md)
- [How the family came about, and the bugs each tool found in itself](docs/roadmap-sights.md)
- [Contributing](CONTRIBUTING.md) · [Changelog](CHANGELOG.md)

## License

MIT
