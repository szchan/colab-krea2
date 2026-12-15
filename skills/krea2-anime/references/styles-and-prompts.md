# Krea 2 Anime Presets, Options, and Prompt Reference

## Style Presets (`--style`)

| Preset | Default Steps | Trigger Appended | Core LoRA Stack | Best For |
| :--- | :--- | :--- | :--- | :--- |
| `masterpiece` (default) | 10 | *(none)* | `r128@0.75` + `NSSv3_KREA2@0.75` + `Afterlight_v1@0.45` + `Detailer-KREA2@0.55` | Painterly anime with sunset flare, glowing eyes, rich shading |
| `chiaroscuro` | 10 | `@ZMSTYL3` | `r128@0.65` + `ZaeY_UltraQuality_Krea2@0.70` + `z3zz4@0.45` + `Detailer-KREA2@0.55` | Extreme backlight, dappled face shadows, wet surface reflections |
| `mrpopo` | 10 | `masterpiece, very aesthetic` | `r128@0.55` + `mrpopo_anime_v3@0.85` + `krea2-masterpieces-v51@0.50` | Theatrical anime color punch and cinematic lighting |
| `z3zz4` | 10 | `addmicrodetails` | `r128@0.50` + `z3zz4@0.85` + `AddMicroDetails_Krea2_v2@0.45` | Ornate character illustrations with crisp lineart and micro-detail |
| `anime` | 8 | *(none)* | `r128@1.0` + `Detailer-KREA2@0.40` | Clean modern anime; accepts natural language or Danbooru tags |
| `luminous` | 8 | `luminous anime film style` | `r128@0.80` + `luminous-anime-film@0.85` + `Afterlight_v1@0.35` | Atmospheric backlit sky glow (Shinkai film aesthetic) |
| `cel` | 8 | `flat cel anime style` | `r128@0.85` + `flat-cel-anime@0.90` | Clean flat cel-shaded TV anime style |
| `opensky` | 8 | `open sky anime style` | `r128@0.80` + `open-sky-anime@0.95` | Bright daytime clouds and crisp summer sky scenes |
| `retro` | 8 | `purple retro anime style` | `krea2_retroanime@1.0` | Official 1990s purple-tinted retro anime look |
| `base` | 8 | *(none)* | *(none)* | Raw Krea 2 Turbo base model without LoRAs |

## Hardware, VAE, and Style Reference Tuning

- **GPU tiers (`--gpu`)**:
  - `L4` (default): 24 GB VRAM, FP8 (`krea2_turbo_fp8_scaled.safetensors`, ~2.7 CU/hr).
  - `A100`: 40/80 GB VRAM with `--high-mem`, unquantized BF16 (`krea2_turbo_bf16.safetensors`, ~10 to 13 CU/hr).
- **VAE (`--vae`)**:
  - `hdr` (default): `qwen_image_HDR_vae_fp32_comfy.safetensors` for deep shadow contrast, vivid highlights, and crisp textures.
  - `standard`: `qwen_image_vae.safetensors` for softer stock contrast.
- **Style Reference (`--ref`)**:
  - Pass `--ref path/to/image.jpg` up to 3 times to transfer brushwork, color palette, and lighting via `krea2_style_reference.safetensors`.
  - Tune transfer weight with `--ref-strength` (default `1.0`; lower to `0.75` to `0.85` for looser composition).
  - By default `--ref` adds light `Detailer-KREA2@0.35`; combine with `--style anime` or `--detailer 0.5` for stronger anime lineart.

## Painterly Chiaroscuro Prompt Recipe

Write vivid descriptive English clauses rather than bare tag lists:

1. **Medium & brushwork**: `Masterpiece painterly anime illustration`, `rich brushwork`, `crisp dark ink outlines`, `Pixiv digital painting`
2. **Camera & framing**: `dramatic high-angle wide shot`, `dynamic foreshortening`, `shallow depth of field`, `16:9` or `9:16` framing
3. **Extreme lighting contrast**:
   - `high-contrast chiaroscuro lighting`
   - `blinding golden sunset sun flare` or `blinding white-gold backlight`
   - `sharp dappled shadows across her face illuminating her glowing amber eyes`
   - `translucent backlit hair strands fluttering in the wind`
4. **Surface reflections & tactile materials**: `glossy wet wood reflections`, `metallic car paint reflections`, `glistening condensation droplets`, `intricate fabric folds`
