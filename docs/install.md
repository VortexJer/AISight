# Installing and removing AISight

## Install

Each tool is its own pip package: install **one**, **some**, or **all**.
They share a philosophy, not a dependency — none requires another.

**One tool**, from PyPI:

```bash
pip install solidsight
pip install animationsight
pip install texturesight
pip install shadersight
pip install pcbsight
```

**All five** in one line — `aisight` depends on every tool, so it pulls
the family in, and is also the command that takes it back off:

```bash
pip install aisight
```

**The unreleased `main`**, or a checkout you are editing:

```bash
pip install "git+https://github.com/VortexJer/AISight#subdirectory=solidsight"
# or
git clone https://github.com/VortexJer/AISight && pip install ./AISight/solidsight
```

Requirements: Python >= 3.10, pip, git. solidsight carries the heavy
dependencies (manifold3d, trimesh, scipy, matplotlib — all wheels); the
other four need only numpy and pillow.

### As a Claude Code plugin

The same five tools are also a plugin marketplace. In Claude Code:

```
/plugin marketplace add VortexJer/AISight
/plugin install solidsight@aisight
```

The plugin carries the skill; the skill still needs the CLI it drives,
so `pip install solidsight` as well. Installing the pip package alone is
enough — it self-installs its skill ; the plugin route exists
for people who manage their agent's capabilities through `/plugin`.

## Uninstalling

```bash
aisight status          # what is installed on this machine
aisight uninstall       # every skill, every package, the marketplace
```

It removes the five skills from `~/.claude/skills/`, pip-uninstalls the
packages, drops the `aisight` marketplace from
`~/.claude/plugins/marketplaces/` and its registry entry — and then
itself, last. `--only <tool>` limits it to one tool, `--dry-run` prints
the list without touching anything, `--keep-packages` keeps pip.

A git checkout is yours, not ours, so it is never guessed:
`--repo PATH` deletes one, and only after checking the directory really
is an AISight working copy. Each tool also keeps its own
`<tool> uninstall` (that tool's skill + package). Details:
[aisight/README.md](../aisight/README.md).

## What installing gives an AI agent

Every tool ships its **Claude Code skill inside the pip package**. The
first time its CLI runs on a machine that has Claude Code (`~/.claude`
exists), the skill installs itself into `~/.claude/skills/<tool>/` and
keeps itself updated on version changes — from then on, any new agent
session routes matching requests to the tool ("design a bracket" ->
solidsight, "review this .bvh" -> animationsight, "check my board" ->
pcbsight). No Claude Code? The CLIs work standalone for humans and
scripts; nothing else is touched.

`<tool> uninstall` removes that tool's skill and package; `aisight
uninstall` removes all of it at once (above). No telemetry, no services,
no accounts.
