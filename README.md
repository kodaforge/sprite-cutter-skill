# sprite-cutter-skill

An AI agent skill and deterministic Python extractor for slicing solid-background multi-element sprite sheets with soft chroma-key matte removal, neighbor-component isolation, and exact pixel crop coordinates (`manifest.json` + transparent PNGs + contact sheet).

## Quick Start

```bash
python3 scripts/extract.py sheet.png --out out/cut --key auto
python3 scripts/test_extract.py
```

### Install as an AI Agent Skill

```bash
git clone https://github.com/kodaforge/sprite-cutter-skill.git ~/.claude/skills/sprite-cutter
```

## What's Inside

- `SKILL.md` — agent workflow, decision boundaries, and quality checks.
- `scripts/extract.py` — soft chroma-key + connected-component isolator with deterministic `source_asset_bounds` and `alpha_edge_contact` diagnostics.
- `scripts/test_extract.py` — automated unit tests.
- `references/algorithm.md` — full algorithm notes and edge-case tradeoffs.

## Related Resources

- [Nine-Slice UI Margins](https://github.com/kodaforge/nine-slice-ui-margins) — measured 9-slice margin validator & Godot 4 / CSS starter ([interactive frame preview](https://freeui.net/guides/sliced-frame/)).

## License

MIT License — see [LICENSE](LICENSE).
