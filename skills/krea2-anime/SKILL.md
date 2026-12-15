---
name: krea2-anime
description: >-
  Generate high-contrast Japanese anime illustrations with Krea 2 on Google Colab
  via the `colab` CLI. Activate when asked to generate anime artwork with Krea 2,
  produce painterly chiaroscuro or cel anime scenes, transfer art style from 1-3
  reference images (`--ref`), or clean up orphaned `krea2` Colab GPU sessions.
---

# Krea 2 Anime Generator (Ephemeral Colab Skill)

Run Krea 2 anime text-to-image and style-reference generation on Google Colab GPUs through `<skill_dir>/scripts/krea2.py` (the `scripts/krea2.py` inside this `krea2-anime` skill directory). By default, every `gen` command allocates a fresh GPU VM, downloads only the weights required for your chosen flags, renders all requested images, downloads PNGs locally, and terminates the VM in a guaranteed teardown block.

## Steps

### 1. Check prerequisites

Verify `colab` CLI access and network availability before starting generation (`colab`, `gen`, and `cleanup` require network access and `~/.config/colab-cli` credentials outside restricted sandboxes):

```bash
colab sessions
```

If `colab` returns auth errors or cannot reach Google Colab, stop and ask the user to authenticate `colab`.

### 2. Batch prompts into one invocation

Each ephemeral `gen` invocation spends ~3.5 to 4.5 minutes booting ComfyUI and downloading weights on a fresh Colab VM. Pass multiple prompts (`"Prompt 1" "Prompt 2"`) or `-n <batch>` in a single `gen` call so all images render within one VM lifecycle.

### 3. Craft prompts and run `gen`

For style presets (`masterpiece`, `chiaroscuro`, `mrpopo`, `z3zz4`, `luminous`, `cel`, `opensky`, `retro`, `anime`, `base`), GPU tiers (`L4` vs `A100`), `--ref` tuning, and high-contrast chiaroscuro prompt formulas, read [`references/styles-and-prompts.md`](references/styles-and-prompts.md). Invoke `<skill_dir>/scripts/krea2.py` directly (even from a sandboxed shell for `styles` / `--help`, then run `gen` / `cleanup` with network & `~/.config/colab-cli` access).

- **Painterly chiaroscuro anime (default `L4` FP8 + HDR VAE + `masterpiece`):**
  ```bash
  python3 scripts/krea2.py gen "<english prompt>" --style masterpiece --aspect 16:9 -o /abs/path/to/out.png
  ```
- **Multiple variations or prompts in one GPU lifecycle:**
  ```bash
  python3 scripts/krea2.py gen "<prompt 1>" "<prompt 2>" --style chiaroscuro --aspect 16:9 -o /abs/path/to/outputs
  ```
- **Style Reference transfer from 1 to 3 reference images:**
  ```bash
  python3 scripts/krea2.py gen "<english prompt>" --ref /abs/path/to/ref.jpg --aspect 16:9 -o /abs/path/to/out.png
  ```
- **Maximum unquantized precision (Colab A100 BF16):** add `--gpu A100`.

Execution guardrails:
- Set shell command / notification timeouts to **at least `600` seconds** so cold boot completes without premature interruption.
- Allow interrupted runs time to finish `SIGINT`/`SIGTERM` teardown (`krea2.py` traps signals, stops the session up to 3 times, enforces `--max-runtime` default `900s`, and arms a remote dead-man's switch watchdog).
- Keep automated agent calls in default ephemeral mode (omit `--reuse`) unless the user explicitly manages a persistent Web UI session via `up` / `stop`.

### 4. Verify VM teardown and inspect outputs (Completion Criteria)

A generation task is complete only after every check below succeeds:

1. Confirm stdout reports `KREA2_OUTPUT_JSON=...` with `"vm_terminated": true`.
2. If `gen` failed, timed out, exited non-zero, or `"vm_terminated"` is not `true`, immediately sweep orphaned VMs and confirm none remain:
   ```bash
   python3 scripts/krea2.py cleanup && colab sessions
   ```
3. Visually inspect every generated PNG listed in `KREA2_OUTPUT_JSON` (`files`) to verify composition, color integrity, and freedom from artifacts before replying, and return clickable file links to the user.
