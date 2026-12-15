#!/usr/bin/env python3
"""Self-cleaning Colab CLI for generating Japanese anime art with Krea 2."""

from __future__ import annotations

import argparse
import codecs
import datetime as dt
import json
import os
import random
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
REPO_ROOT = SKILL_DIR.parent.parent
WORKFLOWS_DIR = REPO_ROOT / "workflows"
REMOTE_SETUP = SCRIPT_DIR / "setup_comfyui.py"
REMOTE_RUN = SCRIPT_DIR / "run_prompt.py"
STATE_FILE = Path.home() / ".cache" / "krea2-anime" / "state.json"

PRECISION_MODELS = {
    "fp8": {
        "unet": "krea2_turbo_fp8_scaled.safetensors",
        "clip": "qwen3vl_4b_fp8_scaled.safetensors",
        "vae": "qwen_image_vae.safetensors",
    },
    "bf16": {
        "unet": "krea2_turbo_bf16.safetensors",
        "clip": "qwen3vl_4b_bf16.safetensors",
        "vae": "qwen_image_vae.safetensors",
    },
}

VAES = {
    "hdr": "qwen_image_HDR_vae_fp32_comfy.safetensors",
    "standard": "qwen_image_vae.safetensors",
}

GPU_DEFAULT_PRECISION = {
    "L4": "fp8",
    "T4": "fp8",
    "G4": "fp8",
    "A100": "bf16",
    "H100": "bf16",
}

ASPECT_RATIOS = {
    "1:1": (1024, 1024),
    "3:4": (896, 1152),
    "4:3": (1152, 896),
    "2:3": (832, 1216),
    "3:2": (1216, 832),
    "9:16": (768, 1344),
    "16:9": (1344, 768),
}

ANIME_BASE_LORA = "krea2_anime_tuned_turbo_lora_r128.safetensors"
DETAILER_LORA = "Detailer-KREA2.safetensors"
STYLE_REF_LORA = "krea2_style_reference.safetensors"

STYLE_PRESETS = {
    "masterpiece": {
        "loras": [
            (ANIME_BASE_LORA, 0.75),
            ("NSSv3_KREA2.safetensors", 0.75),
            ("Afterlight_v1.safetensors", 0.45),
            (DETAILER_LORA, 0.55),
        ],
        "trigger": "",
        "default_steps": 10,
        "desc": "【默认】社媒爆款精致厚涂光影日漫 (ricecake + Niji Sweet Spot v3 + Afterlight + Detailer + HDR VAE)",
    },
    "chiaroscuro": {
        "loras": [
            (ANIME_BASE_LORA, 0.65),
            ("ZaeY_UltraQuality_Krea2.safetensors", 0.70),
            ("z3zz4-k2-5_c1-st6000.safetensors", 0.45),
            (DETAILER_LORA, 0.55),
        ],
        "trigger": "@ZMSTYL3",
        "default_steps": 10,
        "desc": "极致明暗逆光厚涂 / 斑驳面部光影与湿润反光质感 (Zaey Ultra Quality + Z3ZZ4 + Detailer)",
    },
    "mrpopo": {
        "loras": [
            (ANIME_BASE_LORA, 0.55),
            ("mrpopo_anime_v3.safetensors", 0.85),
            ("krea2-masterpieces-v51.safetensors", 0.50),
        ],
        "trigger": "masterpiece, very aesthetic",
        "default_steps": 10,
        "desc": "Mrpopo 动画电影光影与色彩强化 + Masterpiece 审美增强",
    },
    "z3zz4": {
        "loras": [
            (ANIME_BASE_LORA, 0.50),
            ("z3zz4-k2-5_c1-st6000.safetensors", 0.85),
            ("AddMicroDetails_Krea2_v2.safetensors", 0.45),
        ],
        "trigger": "addmicrodetails",
        "default_steps": 10,
        "desc": "Z3ZZ4 华丽日系角色立绘厚涂 / 锐利线条与微细节增强",
    },
    "anime": {
        "loras": [(ANIME_BASE_LORA, 1.0), (DETAILER_LORA, 0.40)],
        "trigger": "",
        "default_steps": 8,
        "desc": "纯净精调日漫插画 (ricecake r128 + 轻度 Detailer，支持自然语言与 Danbooru 标签)",
    },
    "luminous": {
        "loras": [
            (ANIME_BASE_LORA, 0.80),
            ("luminous-anime-film-comfy.safetensors", 0.85),
            ("Afterlight_v1.safetensors", 0.35),
        ],
        "trigger": "luminous anime film style",
        "default_steps": 8,
        "desc": "电影级发光日漫 / 新海诚光影风格 + Afterlight",
    },
    "cel": {
        "loras": [(ANIME_BASE_LORA, 0.85), ("flat-cel-anime-comfy.safetensors", 0.9)],
        "trigger": "flat cel anime style",
        "default_steps": 8,
        "desc": "经典平涂赛璐璐日漫风格",
    },
    "opensky": {
        "loras": [(ANIME_BASE_LORA, 0.8), ("open-sky-anime-comfy.safetensors", 0.95)],
        "trigger": "open sky anime style",
        "default_steps": 8,
        "desc": "晴空通透日漫 / 治愈夏日天空风格",
    },
    "retro": {
        "loras": [("krea2_retroanime.safetensors", 1.0)],
        "trigger": "purple retro anime style",
        "default_steps": 8,
        "desc": "Krea 官方 90 年代复古紫色调日漫风格",
    },
    "base": {
        "loras": [],
        "trigger": "",
        "default_steps": 8,
        "desc": "纯 Krea 2 Turbo 底模（无 LoRA）",
    },
}

_ACTIVE_PROC: subprocess.Popen | None = None


class _AbortRequested(Exception):
    """Raised when SIGINT/SIGTERM/SIGHUP interrupts an active ephemeral run."""


def resolve_colab_bin() -> str:
    found = shutil.which("colab")
    if found:
        return found
    candidate = Path.home() / ".local/share/mise/installs/pypi-google-colab-cli/latest/bin/colab"
    if candidate.is_file():
        return str(candidate)
    raise SystemExit("Error: 'colab' CLI not found on PATH. Install google-colab-cli first.")


def load_state() -> dict:
    if STATE_FILE.is_file():
        try:
            return json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            return {}
    return {}


def save_state(state: dict) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _kill_proc(proc: subprocess.Popen | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    try:
        proc.terminate()
        proc.wait(timeout=3)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=3)
        except Exception:
            pass


def run_colab(
    args: list[str],
    capture: bool = False,
    stream: bool = False,
    timeout: float | None = None,
    idle_timeout: float | None = None,
) -> subprocess.CompletedProcess:
    """Run colab CLI with live streaming, idle detection, and hang-on-disconnect kill."""
    global _ACTIVE_PROC
    cmd = [resolve_colab_bin(), *args]
    deadline = None if timeout is None else time.monotonic() + timeout

    if stream:
        chunks: list[str] = []
        tail_buf = ""
        connection_lost = False
        last_output_at = time.monotonic()
        decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            bufsize=0,
        )
        _ACTIVE_PROC = proc
        try:
            assert proc.stdout is not None
            fd = proc.stdout.fileno()
            while True:
                now = time.monotonic()
                limits = [1.0]
                if deadline is not None:
                    rem_total = deadline - now
                    if rem_total <= 0:
                        _kill_proc(proc)
                        raise TimeoutError(f"Command timed out after {timeout:.0f}s: {' '.join(cmd)}")
                    limits.append(rem_total)
                if idle_timeout is not None:
                    rem_idle = (last_output_at + idle_timeout) - now
                    if rem_idle <= 0:
                        _kill_proc(proc)
                        raise TimeoutError(f"No output for {idle_timeout:.0f}s: {' '.join(cmd)}")
                    limits.append(rem_idle)
                wait_slice = max(0.05, min(limits))

                ready, _, _ = select.select([fd], [], [], wait_slice)
                if ready:
                    raw = os.read(fd, 4096)
                    if not raw:
                        break
                    last_output_at = time.monotonic()
                    text = decoder.decode(raw)
                    if text:
                        sys.stdout.write(text)
                        sys.stdout.flush()
                        chunks.append(text)
                        tail_buf = (tail_buf + text)[-4096:]
                        if "RuntimeError: Connection was lost." in tail_buf:
                            connection_lost = True
                            drain_end = time.monotonic() + 1.5
                            while time.monotonic() < drain_end:
                                r2, _, _ = select.select([fd], [], [], 0.1)
                                if not r2:
                                    if proc.poll() is not None:
                                        break
                                    continue
                                more = os.read(fd, 4096)
                                if not more:
                                    break
                                t2 = decoder.decode(more)
                                if t2:
                                    sys.stdout.write(t2)
                                    sys.stdout.flush()
                                    chunks.append(t2)
                            _kill_proc(proc)
                            break
                elif proc.poll() is not None:
                    while True:
                        raw = os.read(fd, 4096)
                        if not raw:
                            break
                        text = decoder.decode(raw)
                        if text:
                            sys.stdout.write(text)
                            sys.stdout.flush()
                            chunks.append(text)
                    break

            tail = decoder.decode(b"", final=True)
            if tail:
                sys.stdout.write(tail)
                sys.stdout.flush()
                chunks.append(tail)

            wait_rem = None if deadline is None else max(1.0, deadline - time.monotonic())
            code = proc.wait(timeout=wait_rem)
            output = "".join(chunks)
            if connection_lost or code != 0:
                raise subprocess.CalledProcessError(code or 1, cmd, output=output)
            return subprocess.CompletedProcess(cmd, code, stdout=output, stderr="")
        except subprocess.TimeoutExpired as exc:
            _kill_proc(proc)
            raise TimeoutError(f"Command timed out after {timeout:.0f}s: {' '.join(cmd)}") from exc
        except BaseException:
            _kill_proc(proc)
            raise
        finally:
            _ACTIVE_PROC = None

    proc_text = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.PIPE if capture else None,
        text=True,
    )
    _ACTIVE_PROC = proc_text
    try:
        stdout_txt, stderr_txt = proc_text.communicate(timeout=timeout)
        code = proc_text.returncode
        if code != 0:
            raise subprocess.CalledProcessError(code, cmd, output=stdout_txt, stderr=stderr_txt)
        return subprocess.CompletedProcess(cmd, code, stdout=stdout_txt, stderr=stderr_txt)
    except subprocess.TimeoutExpired as exc:
        _kill_proc(proc_text)
        raise TimeoutError(f"Command timed out after {timeout:.0f}s: {' '.join(cmd)}") from exc
    except BaseException:
        _kill_proc(proc_text)
        raise
    finally:
        _ACTIVE_PROC = None


def list_active_sessions(timeout: float = 20.0, raise_on_error: bool = False) -> set[str]:
    res = subprocess.run(
        [resolve_colab_bin(), "sessions"],
        text=True,
        capture_output=True,
        check=False,
        timeout=timeout,
    )
    combined = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    if raise_on_error and res.returncode != 0:
        raise SystemExit(
            f"Error: 'colab sessions' failed (exit={res.returncode}). Check network/auth:\n{combined}"
        )
    names: set[str] = set()
    for line in combined.splitlines():
        s = line.strip()
        if not s or s.startswith("[colab]") or s.startswith("─") or s.startswith("Session"):
            continue
        first_tok = s.split()[0].strip("[]")
        if first_tok not in ("Name", "NAME", "ID", "No", "colab", "?"):
            names.add(first_tok)
    return names


def _stop_session_guaranteed(session: str) -> bool:
    """Best-effort masked-signal teardown with up to 3 attempts and server verification."""
    tracked_sigs = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGHUP"):
        tracked_sigs.append(signal.SIGHUP)
    old_handlers = {sig: signal.getsignal(sig) for sig in tracked_sigs}
    for sig in tracked_sigs:
        signal.signal(sig, signal.SIG_IGN)

    try:
        for attempt in range(1, 4):
            print(f"[krea2] Stopping Colab session '{session}' (attempt {attempt}/3)...", flush=True)
            try:
                subprocess.run(
                    [resolve_colab_bin(), "stop", "-s", session],
                    check=False,
                    timeout=45,
                )
            except (subprocess.TimeoutExpired, OSError) as exc:
                print(f"[krea2] Warning during stop attempt {attempt}: {exc}", flush=True)

            try:
                active = list_active_sessions(timeout=20)
                if session not in active:
                    print(f"[krea2] Verified: session '{session}' terminated.", flush=True)
                    return True
            except Exception as exc:
                print(f"[krea2] Warning checking active sessions: {exc}", flush=True)

            if attempt < 3:
                time.sleep(2)

        print(
            f"[krea2] ERROR: session '{session}' still appears active! Run 'krea2.py cleanup' immediately.",
            flush=True,
        )
        return False
    finally:
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)


def parse_size(size_str: str) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d+)\s*[xX×,]\s*(\d+)\s*", size_str)
    if not match:
        raise SystemExit(f"Invalid --size format '{size_str}'. Expected WxH (e.g. 896x1152).")
    w, h = int(match.group(1)), int(match.group(2))
    return validate_dimensions(w, h)


def validate_dimensions(w: int, h: int) -> tuple[int, int]:
    if w < 256 or h < 256 or w > 2048 or h > 2048:
        raise SystemExit(f"Dimensions {w}x{h} out of range (supported 256..2048).")
    if w % 16 != 0 or h % 16 != 0:
        raise SystemExit(f"Dimensions {w}x{h} must be multiples of 16.")
    return w, h


def parse_lora_arg(spec: str) -> tuple[str, float]:
    if ":" in spec:
        name, raw_strength = spec.rsplit(":", 1)
        try:
            strength = float(raw_strength)
        except ValueError as exc:
            raise SystemExit(f"Invalid LoRA strength in '{spec}': {exc}") from exc
        return name.strip(), strength
    return spec.strip(), 1.0


def _chain_loras(graph: dict[str, dict], loras: list[tuple[str, float]]) -> list:
    model_source: list = ["1", 0]
    for idx, (lora_name, strength) in enumerate(loras):
        node_id = str(10 + idx)
        graph[node_id] = {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {
                "model": model_source,
                "lora_name": lora_name,
                "strength_model": strength,
            },
        }
        model_source = [node_id, 0]
    return model_source


def build_api_workflow(
    *,
    prompt: str,
    precision: str,
    width: int,
    height: int,
    steps: int,
    cfg: float,
    seed: int,
    loras: list[tuple[str, float]],
    vae_name: str = VAES["hdr"],
    filename_prefix: str = "krea2_cli",
) -> dict:
    """Build a flat ComfyUI API prompt graph for Krea 2 Turbo + optional LoRAs."""
    if precision not in PRECISION_MODELS:
        raise ValueError(f"Unsupported precision '{precision}'")
    models = PRECISION_MODELS[precision]

    graph: dict[str, dict] = {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {
                "unet_name": models["unet"],
                "weight_dtype": "default",
            },
        },
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {
                "clip_name": models["clip"],
                "type": "krea2",
                "device": "default",
            },
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {
                "vae_name": vae_name,
            },
        },
    }

    model_source = _chain_loras(graph, loras)

    graph["4"] = {
        "class_type": "CLIPTextEncode",
        "inputs": {
            "clip": ["2", 0],
            "text": prompt,
        },
    }
    graph["5"] = {
        "class_type": "ConditioningZeroOut",
        "inputs": {
            "conditioning": ["4", 0],
        },
    }
    graph["6"] = {
        "class_type": "EmptyLatentImage",
        "inputs": {
            "width": width,
            "height": height,
            "batch_size": 1,
        },
    }
    graph["7"] = {
        "class_type": "KSampler",
        "inputs": {
            "model": model_source,
            "positive": ["4", 0],
            "negative": ["5", 0],
            "latent_image": ["6", 0],
            "seed": seed,
            "steps": steps,
            "cfg": cfg,
            "sampler_name": "euler",
            "scheduler": "simple",
            "denoise": 1.0,
        },
    }
    graph["8"] = {
        "class_type": "VAEDecode",
        "inputs": {
            "samples": ["7", 0],
            "vae": ["3", 0],
        },
    }
    graph["9"] = {
        "class_type": "SaveImage",
        "inputs": {
            "images": ["8", 0],
            "filename_prefix": filename_prefix,
        },
    }
    return graph


def build_style_ref_workflow(
    *,
    prompt: str,
    precision: str,
    width: int,
    height: int,
    steps: int,
    cfg: float,
    seed: int,
    ref_images: list[str],
    loras: list[tuple[str, float]],
    decode_vae_name: str = VAES["hdr"],
    filename_prefix: str = "krea2_styleref",
) -> dict:
    """Build a ComfyUI API prompt graph for Krea 2 Style Reference (1-3 reference images)."""
    if precision not in PRECISION_MODELS:
        raise ValueError(f"Unsupported precision '{precision}'")
    if not 1 <= len(ref_images) <= 3:
        raise ValueError("Style Reference mode supports 1 to 3 reference images.")
    models = PRECISION_MODELS[precision]

    graph: dict[str, dict] = {
        "1": {
            "class_type": "UNETLoader",
            "inputs": {
                "unet_name": models["unet"],
                "weight_dtype": "default",
            },
        },
        "2": {
            "class_type": "CLIPLoader",
            "inputs": {
                "clip_name": models["clip"],
                "type": "krea2",
                "device": "default",
            },
        },
        "3": {
            "class_type": "VAELoader",
            "inputs": {
                "vae_name": VAES["standard"],
            },
        },
    }

    if decode_vae_name == VAES["standard"]:
        decode_vae_id = "3"
    else:
        decode_vae_id = "31"
        graph["31"] = {
            "class_type": "VAELoader",
            "inputs": {
                "vae_name": decode_vae_name,
            },
        }

    model_source = _chain_loras(graph, loras)

    graph["20"] = {
        "class_type": "ModelSamplingFlux",
        "inputs": {
            "model": model_source,
            "max_shift": 1.15,
            "base_shift": 0.5,
            "width": width,
            "height": height,
        },
    }

    encode_inputs: dict = {
        "clip": ["2", 0],
        "vae": ["3", 0],
        "prompt": prompt,
    }
    for idx, img_name in enumerate(ref_images):
        img_node_id = str(32 + idx)
        graph[img_node_id] = {
            "class_type": "LoadImage",
            "inputs": {
                "image": img_name,
            },
        }
        encode_inputs[f"image{idx + 1}"] = [img_node_id, 0]

    graph["4"] = {
        "class_type": "TextEncodeQwenImageEditPlus",
        "inputs": encode_inputs,
    }
    graph["41"] = {
        "class_type": "FluxKontextMultiReferenceLatentMethod",
        "inputs": {
            "conditioning": ["4", 0],
            "reference_latents_method": "index_timestep_zero",
        },
    }
    graph["5"] = {
        "class_type": "ConditioningZeroOut",
        "inputs": {
            "conditioning": ["41", 0],
        },
    }
    graph["6"] = {
        "class_type": "EmptyLatentImage",
        "inputs": {
            "width": width,
            "height": height,
            "batch_size": 1,
        },
    }
    graph["71"] = {
        "class_type": "RandomNoise",
        "inputs": {
            "noise_seed": seed,
        },
    }
    graph["72"] = {
        "class_type": "CFGGuider",
        "inputs": {
            "model": ["20", 0],
            "positive": ["41", 0],
            "negative": ["5", 0],
            "cfg": cfg,
        },
    }
    graph["73"] = {
        "class_type": "KSamplerSelect",
        "inputs": {
            "sampler_name": "euler",
        },
    }
    graph["74"] = {
        "class_type": "BasicScheduler",
        "inputs": {
            "model": ["20", 0],
            "scheduler": "simple",
            "steps": steps,
            "denoise": 1.0,
        },
    }
    graph["7"] = {
        "class_type": "SamplerCustomAdvanced",
        "inputs": {
            "noise": ["71", 0],
            "guider": ["72", 0],
            "sampler": ["73", 0],
            "sigmas": ["74", 0],
            "latent_image": ["6", 0],
        },
    }
    graph["8"] = {
        "class_type": "VAEDecode",
        "inputs": {
            "samples": ["7", 0],
            "vae": [decode_vae_id, 0],
        },
    }
    graph["9"] = {
        "class_type": "SaveImage",
        "inputs": {
            "images": ["8", 0],
            "filename_prefix": filename_prefix,
        },
    }
    return graph


def extract_marker(output: str, key: str) -> str:
    prefix = f"{key}="
    for line in reversed(output.splitlines()):
        stripped = line.strip()
        if stripped.startswith(prefix):
            return stripped[len(prefix) :]
    return ""


def _exec_with_retry(
    exec_args: list[str],
    session: str,
    deadline: float | None = None,
    idle_timeout: float | None = 180.0,
    max_retries: int = 2,
) -> subprocess.CompletedProcess:
    def step_timeout() -> float | None:
        if deadline is None:
            return None
        rem = deadline - time.monotonic()
        if rem <= 15.0:
            raise TimeoutError("Reached --max-runtime deadline before remote execution completed.")
        return rem

    for attempt in range(max_retries + 1):
        try:
            return run_colab(
                exec_args,
                stream=True,
                timeout=step_timeout(),
                idle_timeout=idle_timeout,
            )
        except (subprocess.CalledProcessError, TimeoutError) as exc:
            is_conn_lost = isinstance(exc, subprocess.CalledProcessError) and "Connection was lost" in (
                exc.output or ""
            )
            is_idle = isinstance(exc, TimeoutError) and "No output for" in str(exc)
            if (is_conn_lost or is_idle) and attempt < max_retries:
                reason = "websocket connection lost" if is_conn_lost else "idle output stall"
                print(
                    f"[krea2] Transient Colab exec failure ({reason}, attempt {attempt + 1}/{max_retries + 1}); retrying...",
                    flush=True,
                )
                if attempt >= 1:
                    try:
                        print(f"[krea2] Restarting Colab kernel for '{session}' before final retry...", flush=True)
                        subprocess.run([resolve_colab_bin(), "restart-kernel", "-s", session], check=False, timeout=30)
                    except Exception:
                        pass
                if deadline is not None:
                    rem = deadline - time.monotonic()
                    if rem <= 20.0:
                        raise TimeoutError("Insufficient remaining --max-runtime for retry.") from exc
                    time.sleep(min(3.0, rem - 15.0))
                else:
                    time.sleep(3.0)
                continue
            raise
    raise RuntimeError("Unreachable")


def cmd_up(args: argparse.Namespace) -> int:
    gpu = args.gpu.upper()
    precision = GPU_DEFAULT_PRECISION[gpu] if args.precision == "auto" else args.precision
    session = args.session

    active = list_active_sessions(raise_on_error=True)
    if session in active:
        if not args.reuse:
            raise SystemExit(
                f"Session '{session}' is already running on Colab. "
                f"Pass --reuse to re-attach, or run 'krea2.py stop -s {session}' first."
            )
        print(f"[krea2] Reusing active Colab session '{session}'...")
    else:
        print(f"[krea2] Provisioning Colab {gpu} session '{session}'...")
        new_args = ["new", "-s", session, "--gpu", gpu]
        if gpu == "A100":
            new_args.append("--high-mem")
        run_colab(new_args, stream=True, timeout=180)
        time.sleep(3)

    exec_args = [
        "exec",
        "-s",
        session,
        "--timeout",
        "180",
        "--env",
        f"KREA2_PRECISION={precision}",
        "--env",
        f"KREA2_TUNNEL={'0' if args.no_tunnel else '1'}",
    ]
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    if hf_token:
        exec_args.extend(["--env", f"HF_TOKEN={hf_token}"])
    exec_args.extend(["-f", str(REMOTE_SETUP)])

    res = _exec_with_retry(exec_args, session=session, idle_timeout=180.0)
    gpu_name = extract_marker(res.stdout, "KREA2_GPU") or gpu
    resolved_precision = extract_marker(res.stdout, "KREA2_PRECISION") or precision
    tunnel_url = extract_marker(res.stdout, "KREA2_TUNNEL_URL")

    for wf_name in (
        "krea2_anime_fp8.json",
        "krea2_anime_bf16.json",
        "krea2_style_ref_fp8.json",
        "krea2_style_ref_bf16.json",
    ):
        wf_path = WORKFLOWS_DIR / wf_name
        if wf_path.is_file():
            run_colab(
                [
                    "upload",
                    "-s",
                    session,
                    str(wf_path),
                    f"/content/ComfyUI/user/default/workflows/{wf_name}",
                ],
                timeout=60,
            )

    state = {
        "session": session,
        "gpu": gpu,
        "gpu_name": gpu_name,
        "precision": resolved_precision,
        "tunnel_url": tunnel_url,
        "updated_at": dt.datetime.now().isoformat(timespec="seconds"),
    }
    save_state(state)

    print("\n" + "=" * 68)
    print("  Krea 2 日漫生图环境已就绪 (HDR VAE + 厚涂光影 LoRA + Style Ref)")
    print("=" * 68)
    print(f"  Colab 会话 : {session} ({gpu_name}, precision={resolved_precision})")
    if tunnel_url:
        print(f"  ComfyUI 网页: {tunnel_url}")
        print(f"  文生图工作流: Workflows -> krea2_anime_{resolved_precision}.json")
        print(f"  仿画风工作流: Workflows -> krea2_style_ref_{resolved_precision}.json")
    print("  常驻生图   : ./krea2.py gen --reuse \"Masterpiece painterly anime illustration...\"")
    print(f"  释放算力   : ./krea2.py stop -s {session}")
    print("=" * 68)
    return 0


def resolve_output_path(
    out_arg: str,
    style: str,
    seed: int,
    total_jobs: int,
    job_idx: int,
    img_idx: int,
) -> Path:
    out_path = Path(out_arg).expanduser()
    if out_path.suffix.lower() == ".png":
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if total_jobs == 1 and img_idx == 0:
            return out_path
        suffix = f"_{job_idx + 1:02d}" + (f"_{img_idx + 1:02d}" if img_idx > 0 else "")
        return out_path.with_stem(f"{out_path.stem}{suffix}")

    out_path.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    extra = f"_{img_idx + 1:02d}" if img_idx > 0 else ""
    return out_path / f"{stamp}_{style}_s{seed}{extra}.png"


def _apply_lora_strength(
    loras: list[tuple[str, float]],
    target_name: str,
    strength: float | None,
    insert_front: bool = False,
) -> None:
    if strength is None:
        return
    if strength <= 0:
        loras[:] = [(n, w) for n, w in loras if n != target_name]
        return
    updated = False
    for idx, (name, _) in enumerate(loras):
        if name == target_name:
            loras[idx] = (name, strength)
            updated = True
    if not updated:
        if insert_front:
            loras.insert(0, (target_name, strength))
        else:
            loras.append((target_name, strength))


def _prepare_ref_files(ref_paths: list[str]) -> list[tuple[Path, str]]:
    if len(ref_paths) > 3:
        raise SystemExit("Style Reference mode supports at most 3 --ref images.")
    prepared: list[tuple[Path, str]] = []
    for idx, raw_path in enumerate(ref_paths, start=1):
        local = Path(raw_path).expanduser()
        if not local.is_file():
            raise SystemExit(f"Reference image not found: {local}")
        ext = local.suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png"
        prepared.append((local, f"krea2_ref_{idx}{ext}"))
    return prepared


def _upload_ref_images(
    session: str,
    ref_paths: list[str],
    timeout_fn=None,
) -> list[str]:
    remote_names: list[str] = []
    for idx, (local, remote_name) in enumerate(_prepare_ref_files(ref_paths), start=1):
        print(f"[krea2] Uploading style reference #{idx}: {local.name} -> input/{remote_name}", flush=True)
        t = timeout_fn(120) if timeout_fn else 120
        run_colab(
            ["upload", "-s", session, str(local), f"/content/ComfyUI/input/{remote_name}"],
            timeout=t,
        )
        remote_names.append(remote_name)
    return remote_names


def _http_json(url: str, payload: dict | None = None, timeout: float = 30.0) -> dict:
    if payload is None:
        req = urllib.request.Request(url, method="GET")
    else:
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _tunnel_healthy(base_url: str) -> bool:
    try:
        data = _http_json(f"{base_url}/system_stats", timeout=5.0)
        return isinstance(data, dict) and "system" in data
    except Exception:
        return False


def _mime_for_suffix(suffix: str) -> str:
    return {
        ".png": "image/png",
        ".jpg": "image/jpeg",
        ".jpeg": "image/jpeg",
        ".webp": "image/webp",
    }.get(suffix.lower(), "application/octet-stream")


def _upload_ref_images_http(base_url: str, ref_paths: list[str]) -> list[str]:
    remote_names: list[str] = []
    for idx, (local, remote_name) in enumerate(_prepare_ref_files(ref_paths), start=1):
        print(f"[krea2] Uploading style reference #{idx} via tunnel: {local.name} -> {remote_name}", flush=True)
        boundary = f"----krea2_{uuid.uuid4().hex}"
        mime = _mime_for_suffix(Path(remote_name).suffix)
        file_bytes = local.read_bytes()
        parts = [
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"overwrite\"\r\n\r\ntrue\r\n".encode("utf-8"),
            (
                f"--{boundary}\r\n"
                f"Content-Disposition: form-data; name=\"image\"; filename=\"{remote_name}\"\r\n"
                f"Content-Type: {mime}\r\n\r\n"
            ).encode("utf-8"),
            file_bytes,
            f"\r\n--{boundary}--\r\n".encode("utf-8"),
        ]
        body = b"".join(parts)
        req = urllib.request.Request(
            f"{base_url}/upload/image",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60.0) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        name = info.get("name") or remote_name
        subfolder = info.get("subfolder", "")
        remote_names.append(f"{subfolder}/{name}" if subfolder else name)
    return remote_names


def _run_workflow_http(
    base_url: str,
    workflow: dict,
    out_arg: str,
    style_tag: str,
    seed_i: int,
    total_jobs: int,
    job_idx: int,
    deadline: float | None = None,
) -> list[Path]:
    try:
        submit_resp = _http_json(
            f"{base_url}/prompt",
            payload={"prompt": workflow, "client_id": "krea2-cli"},
            timeout=30.0,
        )
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"ComfyUI tunnel rejected prompt (HTTP {exc.code}):\n{err_body}") from exc

    prompt_id = submit_resp.get("prompt_id")
    if not prompt_id:
        raise RuntimeError(f"Unexpected /prompt response from tunnel: {submit_resp}")

    t0 = time.monotonic()
    last_log = t0
    poll_deadline = t0 + 600.0
    if deadline is not None:
        poll_deadline = min(poll_deadline, deadline)
    entry = None
    while time.monotonic() < poll_deadline:
        history = _http_json(f"{base_url}/history/{prompt_id}", timeout=15.0)
        entry = history.get(prompt_id)
        if entry is not None:
            break
        now = time.monotonic()
        if now - last_log >= 6.0:
            print(f"[krea2] Generating via tunnel... ({now - t0:.0f}s elapsed)", flush=True)
            last_log = now
        time.sleep(2.0)

    if entry is None:
        raise RuntimeError("Timed out waiting for ComfyUI tunnel generation.")

    status = entry.get("status", {})
    if status.get("status_str") == "error":
        raise RuntimeError(f"ComfyUI execution error:\n{json.dumps(status, indent=2)}")

    elapsed = round(time.monotonic() - t0, 2)
    downloaded: list[Path] = []
    img_idx = 0
    for node_out in entry.get("outputs", {}).values():
        for img in node_out.get("images", []):
            filename = img.get("filename", "")
            subfolder = img.get("subfolder", "")
            img_type = img.get("type", "output")
            if img_type != "output" or not filename:
                continue
            qs = urllib.parse.urlencode({"filename": filename, "subfolder": subfolder, "type": img_type})
            with urllib.request.urlopen(f"{base_url}/view?{qs}", timeout=60.0) as resp:
                img_bytes = resp.read()
            local_dest = resolve_output_path(out_arg, style_tag, seed_i, total_jobs, job_idx, img_idx)
            local_dest.write_bytes(img_bytes)
            downloaded.append(local_dest)
            print(f"[krea2] Saved -> {local_dest} ({elapsed}s)", flush=True)
            img_idx += 1

    if not downloaded:
        raise RuntimeError(f"Prompt finished via tunnel with no output images:\n{json.dumps(entry, indent=2)}")
    return downloaded


def _resolve_gen_config(args: argparse.Namespace) -> dict:
    """Validate all generation options and return resolved workflow parameters before VM allocation."""
    prompts = [p.strip() for p in args.prompts if p.strip()]
    if not prompts:
        raise SystemExit("Error: at least one non-empty prompt is required.")
    if args.batch < 1:
        raise SystemExit("Error: --batch must be >= 1.")
    if args.max_runtime < 180:
        raise SystemExit("Error: --max-runtime must be at least 180 seconds.")

    if args.size:
        width, height = parse_size(args.size)
    else:
        width, height = ASPECT_RATIOS[args.aspect]

    vae_name = VAES[args.vae]
    ref_files = args.ref or []
    _prepare_ref_files(ref_files)

    if ref_files:
        style_name = args.style
        preset = STYLE_PRESETS[style_name] if style_name else None
        loras: list[tuple[str, float]] = [(STYLE_REF_LORA, args.ref_strength)]
        if args.lora:
            loras.extend(parse_lora_arg(spec) for spec in args.lora)
        elif preset is not None:
            preset_loras = list(preset["loras"])
            _apply_lora_strength(preset_loras, ANIME_BASE_LORA, args.anime_strength, insert_front=True)
            _apply_lora_strength(preset_loras, DETAILER_LORA, args.detailer, insert_front=False)
            loras.extend(preset_loras)
        else:
            detailer_val = 0.35 if args.detailer is None else args.detailer
            _apply_lora_strength(loras, DETAILER_LORA, detailer_val, insert_front=False)

        trigger = preset["trigger"] if preset is not None and not args.lora else ""
        steps = args.steps if args.steps is not None else (preset["default_steps"] if preset else 8)
        style_tag = f"{style_name}_ref" if style_name else "styleref"
    else:
        style_name = args.style or "masterpiece"
        preset = STYLE_PRESETS[style_name]
        if args.lora:
            loras = [parse_lora_arg(spec) for spec in args.lora]
            trigger = ""
        else:
            loras = list(preset["loras"])
            _apply_lora_strength(loras, ANIME_BASE_LORA, args.anime_strength, insert_front=True)
            _apply_lora_strength(loras, DETAILER_LORA, args.detailer, insert_front=False)
            trigger = preset["trigger"]

        steps = args.steps if args.steps is not None else preset["default_steps"]
        style_tag = style_name

    resolved_prompts = [
        f"{p}, {trigger}" if trigger and trigger.lower() not in p.lower() else p
        for p in prompts
    ]
    return {
        "prompts": resolved_prompts,
        "width": width,
        "height": height,
        "vae_name": vae_name,
        "ref_files": ref_files,
        "loras": loras,
        "steps": steps,
        "style_tag": style_tag,
    }


def _build_job_workflow(
    *,
    prompt_text: str,
    precision: str,
    cfg_data: dict,
    args: argparse.Namespace,
    seed_i: int,
    remote_refs: list[str],
) -> dict:
    if remote_refs:
        return build_style_ref_workflow(
            prompt=prompt_text,
            precision=precision,
            width=cfg_data["width"],
            height=cfg_data["height"],
            steps=cfg_data["steps"],
            cfg=args.cfg,
            seed=seed_i,
            ref_images=remote_refs,
            loras=cfg_data["loras"],
            decode_vae_name=cfg_data["vae_name"],
            filename_prefix=f"krea2_{cfg_data['style_tag']}",
        )
    return build_api_workflow(
        prompt=prompt_text,
        precision=precision,
        width=cfg_data["width"],
        height=cfg_data["height"],
        steps=cfg_data["steps"],
        cfg=args.cfg,
        seed=seed_i,
        loras=cfg_data["loras"],
        vae_name=cfg_data["vae_name"],
        filename_prefix=f"krea2_{cfg_data['style_tag']}",
    )


def _gen_reuse(args: argparse.Namespace, cfg_data: dict, state: dict) -> int:
    session = args.session or state.get("session") or "krea2"
    precision = (state.get("precision") or "fp8") if args.precision == "auto" else args.precision
    tunnel_url = (state.get("tunnel_url") or "").rstrip("/")
    use_http = bool(tunnel_url) and (args.session is None or state.get("session") == session) and _tunnel_healthy(tunnel_url)

    ref_files = cfg_data["ref_files"]
    if ref_files:
        remote_refs = (
            _upload_ref_images_http(tunnel_url, ref_files)
            if use_http
            else _upload_ref_images(session, ref_files)
        )
    else:
        remote_refs = []

    prompts = cfg_data["prompts"]
    total_jobs = len(prompts) * args.batch
    base_seed = args.seed if args.seed is not None else random.randint(1, 2**62 - 1)
    saved_files: list[Path] = []
    style_tag = cfg_data["style_tag"]

    for p_idx, prompt_text in enumerate(prompts):
        for b_idx in range(args.batch):
            job_idx = p_idx * args.batch + b_idx
            seed_i = base_seed + job_idx
            workflow = _build_job_workflow(
                prompt_text=prompt_text,
                precision=precision,
                cfg_data=cfg_data,
                args=args,
                seed_i=seed_i,
                remote_refs=remote_refs,
            )
            print(
                f"[krea2] [{job_idx + 1}/{total_jobs}] mode={'styleref' if remote_refs else 't2i'} "
                f"via={'tunnel' if use_http else 'colab'} style={style_tag} vae={args.vae} "
                f"precision={precision} size={cfg_data['width']}x{cfg_data['height']} "
                f"steps={cfg_data['steps']} seed={seed_i}",
                flush=True,
            )
            if use_http:
                try:
                    saved_files.extend(
                        _run_workflow_http(tunnel_url, workflow, args.out, style_tag, seed_i, total_jobs, job_idx)
                    )
                except RuntimeError as exc:
                    raise SystemExit(f"Error: {exc}") from exc
                continue

            tmp_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".json", prefix="krea2_job_", encoding="utf-8", delete=False
                ) as tmp:
                    json.dump(workflow, tmp, ensure_ascii=False, indent=2)
                    tmp_path = Path(tmp.name)
                run_colab(["upload", "-s", session, str(tmp_path), "/content/krea2_job.json"], timeout=60)
            finally:
                if tmp_path is not None:
                    tmp_path.unlink(missing_ok=True)

            res = _exec_with_retry(
                [
                    "exec",
                    "-s",
                    session,
                    "--timeout",
                    "120",
                    "--env",
                    "KREA2_WORKFLOW_PATH=/content/krea2_job.json",
                    "-f",
                    str(REMOTE_RUN),
                ],
                session=session,
                deadline=time.monotonic() + args.max_runtime,
                idle_timeout=120.0,
            )
            raw_result = extract_marker(res.stdout, "KREA2_RESULT_JSON")
            if not raw_result:
                raise SystemExit("Error: remote run_prompt.py finished without KREA2_RESULT_JSON output.")
            payload = json.loads(raw_result)
            elapsed = payload.get("elapsed_sec", "?")
            for img_idx, remote_file in enumerate(payload.get("files", [])):
                local_dest = resolve_output_path(args.out, style_tag, seed_i, total_jobs, job_idx, img_idx)
                run_colab(["download", "-s", session, remote_file, str(local_dest)], timeout=120)
                saved_files.append(local_dest)
                print(f"[krea2] Saved -> {local_dest} ({elapsed}s)", flush=True)

    summary = {
        "files": [str(p.resolve()) for p in saved_files],
        "session": session,
        "precision": precision,
        "style": style_tag,
        "vae": args.vae,
        "vm_terminated": False,
    }
    print(f"[krea2] Done. Generated {len(saved_files)} image(s) on reused session '{session}'.", flush=True)
    print(f"KREA2_OUTPUT_JSON={json.dumps(summary, ensure_ascii=False)}", flush=True)
    return 0


def _gen_ephemeral(args: argparse.Namespace, cfg_data: dict, existing_sessions: set[str]) -> int:
    gpu = args.gpu.upper()
    precision = GPU_DEFAULT_PRECISION[gpu] if args.precision == "auto" else args.precision

    orphans = sorted(s for s in existing_sessions if s.startswith("krea2-ep-"))
    if orphans:
        print(
            f"[krea2] Warning: found pre-existing ephemeral session(s): {', '.join(orphans)}. "
            "Run 'krea2.py cleanup' if orphaned.",
            flush=True,
        )

    session = args.session or f"krea2-ep-{dt.datetime.now().strftime('%y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
    if session in existing_sessions:
        raise SystemExit(
            f"Error: session '{session}' already exists on Colab. Omit -s or clean up first."
        )

    required_files = {cfg_data["vae_name"], *(name for name, _ in cfg_data["loras"])}
    if cfg_data["ref_files"]:
        required_files.add(VAES["standard"])

    deadline = time.monotonic() + args.max_runtime

    def remaining(cap: float) -> float:
        rem = deadline - time.monotonic()
        if rem <= 15.0:
            raise TimeoutError(f"Reached --max-runtime={args.max_runtime}s deadline.")
        return min(cap, rem)

    handled_sigs = [signal.SIGINT, signal.SIGTERM]
    if hasattr(signal, "SIGHUP"):
        handled_sigs.append(signal.SIGHUP)
    old_handlers = {sig: signal.getsignal(sig) for sig in handled_sigs}

    def _on_signal(signum, _frame):
        _kill_proc(_ACTIVE_PROC)
        raise _AbortRequested(f"Interrupted by signal {signum}")

    for sig in handled_sigs:
        signal.signal(sig, _on_signal)

    session_allocated = False
    vm_terminated = False
    saved_files: list[Path] = []
    gen_error: BaseException | None = None
    prompts = cfg_data["prompts"]
    total_jobs = len(prompts) * args.batch
    style_tag = cfg_data["style_tag"]

    try:
        session_allocated = True
        print(
            f"[krea2] Provisioning ephemeral {gpu} session '{session}' "
            f"(precision={precision}, max_runtime={args.max_runtime}s, jobs={total_jobs})...",
            flush=True,
        )
        new_args = ["new", "-s", session, "--gpu", gpu]
        if gpu == "A100":
            new_args.append("--high-mem")
        run_colab(new_args, stream=True, timeout=remaining(180))
        time.sleep(min(3.0, remaining(3.0)))

        exec_args = [
            "exec",
            "-s",
            session,
            "--timeout",
            "180",
            "--env",
            f"KREA2_PRECISION={precision}",
            "--env",
            "KREA2_TUNNEL=1",
            "--env",
            "KREA2_TUNNEL_BEST_EFFORT=1",
            "--env",
            f"KREA2_REQUIRED_FILES={','.join(sorted(required_files))}",
            "--env",
            f"KREA2_TTL_SEC={args.max_runtime + 120}",
        ]
        hf_token = os.environ.get("HF_TOKEN", "").strip()
        if hf_token:
            exec_args.extend(["--env", f"HF_TOKEN={hf_token}"])
        exec_args.extend(["-f", str(REMOTE_SETUP)])
        setup_res = _exec_with_retry(exec_args, session=session, deadline=deadline, idle_timeout=180.0)

        tunnel_url = extract_marker(setup_res.stdout, "KREA2_TUNNEL_URL").rstrip("/")
        use_http = False
        if tunnel_url:
            use_http = _tunnel_healthy(tunnel_url)
            if not use_http and (deadline - time.monotonic()) > 20.0:
                time.sleep(2.0)
                use_http = _tunnel_healthy(tunnel_url)

        base_seed = args.seed if args.seed is not None else random.randint(1, 2**62 - 1)

        if use_http:
            remote_refs = (
                _upload_ref_images_http(tunnel_url, cfg_data["ref_files"])
                if cfg_data["ref_files"]
                else []
            )
            for p_idx, prompt_text in enumerate(prompts):
                for b_idx in range(args.batch):
                    job_idx = p_idx * args.batch + b_idx
                    seed_i = base_seed + job_idx
                    wf = _build_job_workflow(
                        prompt_text=prompt_text,
                        precision=precision,
                        cfg_data=cfg_data,
                        args=args,
                        seed_i=seed_i,
                        remote_refs=remote_refs,
                    )
                    print(
                        f"[krea2] [{job_idx + 1}/{total_jobs}] mode={'styleref' if remote_refs else 't2i'} "
                        f"via=tunnel style={style_tag} vae={args.vae} precision={precision} "
                        f"size={cfg_data['width']}x{cfg_data['height']} steps={cfg_data['steps']} seed={seed_i}",
                        flush=True,
                    )
                    saved_files.extend(
                        _run_workflow_http(
                            tunnel_url,
                            wf,
                            args.out,
                            style_tag,
                            seed_i,
                            total_jobs,
                            job_idx,
                            deadline=deadline,
                        )
                    )
        else:
            print("[krea2] Tunnel unavailable; falling back to Colab CLI execution...", flush=True)
            remote_refs = (
                _upload_ref_images(session, cfg_data["ref_files"], timeout_fn=remaining)
                if cfg_data["ref_files"]
                else []
            )

            batch_payload: list[dict] = []
            for p_idx, prompt_text in enumerate(prompts):
                for b_idx in range(args.batch):
                    job_idx = p_idx * args.batch + b_idx
                    seed_i = base_seed + job_idx
                    wf = _build_job_workflow(
                        prompt_text=prompt_text,
                        precision=precision,
                        cfg_data=cfg_data,
                        args=args,
                        seed_i=seed_i,
                        remote_refs=remote_refs,
                    )
                    batch_payload.append(
                        {
                            "workflow": wf,
                            "meta": {
                                "job_idx": job_idx,
                                "seed": seed_i,
                            },
                        }
                    )

            tmp_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w", suffix=".json", prefix="krea2_batch_", encoding="utf-8", delete=False
                ) as tmp:
                    json.dump(batch_payload, tmp, ensure_ascii=False, indent=2)
                    tmp_path = Path(tmp.name)
                run_colab(["upload", "-s", session, str(tmp_path), "/content/krea2_job.json"], timeout=remaining(60))
            finally:
                if tmp_path is not None:
                    tmp_path.unlink(missing_ok=True)

            print(
                f"[krea2] Running {total_jobs} job(s) on '{session}' "
                f"(mode={'styleref' if remote_refs else 't2i'}, style={style_tag}, vae={args.vae}, "
                f"size={cfg_data['width']}x{cfg_data['height']}, steps={cfg_data['steps']})...",
                flush=True,
            )
            res = _exec_with_retry(
                [
                    "exec",
                    "-s",
                    session,
                    "--timeout",
                    "120",
                    "--env",
                    "KREA2_WORKFLOW_PATH=/content/krea2_job.json",
                    "-f",
                    str(REMOTE_RUN),
                ],
                session=session,
                deadline=deadline,
                idle_timeout=120.0,
            )

            raw_batch = extract_marker(res.stdout, "KREA2_BATCH_RESULT_JSON")
            if not raw_batch:
                raise RuntimeError("Remote run_prompt.py finished without KREA2_BATCH_RESULT_JSON output.")
            jobs_out = json.loads(raw_batch).get("jobs", [])
            if not jobs_out:
                raise RuntimeError(f"Remote batch returned no jobs: {raw_batch}")

            for job_res in jobs_out:
                meta = job_res.get("meta", {})
                job_idx = int(meta.get("job_idx", 0))
                seed_i = int(meta.get("seed", base_seed + job_idx))
                elapsed = job_res.get("elapsed_sec", "?")
                for img_idx, remote_file in enumerate(job_res.get("files", [])):
                    local_dest = resolve_output_path(args.out, style_tag, seed_i, total_jobs, job_idx, img_idx)
                    run_colab(["download", "-s", session, remote_file, str(local_dest)], timeout=remaining(120))
                    saved_files.append(local_dest)
                    print(f"[krea2] Saved -> {local_dest} ({elapsed}s)", flush=True)
    except (KeyboardInterrupt, _AbortRequested, TimeoutError, Exception) as exc:
        gen_error = exc
        print(f"[krea2] Generation aborted/failed: {exc}", flush=True)
    finally:
        for sig, handler in old_handlers.items():
            signal.signal(sig, handler)
        if session_allocated:
            vm_terminated = _stop_session_guaranteed(session)
            try:
                subprocess.run([resolve_colab_bin(), "usage"], check=False, timeout=20)
            except Exception as exc:
                print(f"[krea2] Warning checking usage after stop: {exc}", flush=True)

    if gen_error is not None:
        print(f"[krea2] Run failed (vm_terminated={vm_terminated}).", flush=True)
        return 1 if vm_terminated else 2

    summary = {
        "files": [str(p.resolve()) for p in saved_files],
        "session": session,
        "gpu": gpu,
        "precision": precision,
        "style": style_tag,
        "vae": args.vae,
        "vm_terminated": vm_terminated,
    }
    print(f"[krea2] Done. Generated {len(saved_files)} image(s).", flush=True)
    print(f"KREA2_OUTPUT_JSON={json.dumps(summary, ensure_ascii=False)}", flush=True)
    return 0 if vm_terminated else 2


def cmd_gen(args: argparse.Namespace) -> int:
    cfg_data = _resolve_gen_config(args)
    resolve_colab_bin()
    existing_sessions = list_active_sessions(timeout=20, raise_on_error=True)

    if args.reuse:
        state = load_state()
        return _gen_reuse(args, cfg_data, state)
    return _gen_ephemeral(args, cfg_data, existing_sessions)


def cmd_url(args: argparse.Namespace) -> int:
    state = load_state()
    session = args.session or state.get("session") or "krea2"
    exec_args = [
        "exec",
        "-s",
        session,
        "--timeout",
        "180",
        "--env",
        "KREA2_ONLY_TUNNEL=1",
        "--env",
        f"KREA2_RESTART_TUNNEL={'1' if args.restart else '0'}",
        "-f",
        str(REMOTE_SETUP),
    ]
    res = run_colab(exec_args, stream=True, timeout=180)
    tunnel_url = extract_marker(res.stdout, "KREA2_TUNNEL_URL")
    if tunnel_url:
        state["session"] = session
        state["tunnel_url"] = tunnel_url
        state["updated_at"] = dt.datetime.now().isoformat(timespec="seconds")
        save_state(state)
        print(f"\nComfyUI Web UI: {tunnel_url}")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    state = load_state()
    session = args.session or state.get("session") or "krea2"
    if state:
        print("[krea2] Local state:")
        print(json.dumps(state, indent=2, ensure_ascii=False))
    else:
        print("[krea2] No cached persistent session state.")

    print(f"\n[krea2] Colab status (-s {session}):")
    subprocess.run([resolve_colab_bin(), "status", "-s", session], check=False, timeout=20)
    print("\n[krea2] Colab usage:")
    subprocess.run([resolve_colab_bin(), "usage"], check=False, timeout=20)
    return 0


def cmd_stop(args: argparse.Namespace) -> int:
    state = load_state()
    session = args.session or state.get("session") or "krea2"
    if args.all:
        print("[krea2] Stopping all Colab sessions...")
        subprocess.run([resolve_colab_bin(), "stop", "--all"], check=False, timeout=45)
        ok = len(list_active_sessions(timeout=20)) == 0
    else:
        ok = _stop_session_guaranteed(session)

    if STATE_FILE.is_file() and (args.all or state.get("session") == session):
        STATE_FILE.unlink(missing_ok=True)
    print("\n[krea2] Current Colab usage:")
    subprocess.run([resolve_colab_bin(), "usage"], check=False, timeout=20)
    return 0 if ok else 1


def cmd_cleanup(args: argparse.Namespace) -> int:
    active = list_active_sessions(timeout=20, raise_on_error=True)
    targets = (
        sorted(active)
        if args.all
        else sorted(s for s in active if s == "krea2" or s.startswith("krea2-"))
    )

    if not targets:
        print("[krea2] No active krea2 Colab sessions found.")
        subprocess.run([resolve_colab_bin(), "usage"], check=False, timeout=20)
        return 0

    all_stopped = True
    stopped: set[str] = set()
    for name in targets:
        if _stop_session_guaranteed(name):
            stopped.add(name)
        else:
            all_stopped = False

    state = load_state()
    if STATE_FILE.is_file() and (args.all or state.get("session") in stopped):
        STATE_FILE.unlink(missing_ok=True)

    print("\n[krea2] Current Colab usage:")
    subprocess.run([resolve_colab_bin(), "usage"], check=False, timeout=20)
    return 0 if all_stopped else 1


def cmd_styles(_: argparse.Namespace) -> int:
    print("内置日漫风格预设 (--style):\n")
    print(f"{'预设名':<13} {'步数':<5} {'触发词':<28} {'LoRA 组合'}")
    print("-" * 105)
    for name, info in STYLE_PRESETS.items():
        trig = info["trigger"] or "(无需触发词)"
        loras_str = ", ".join(f"{fn}@{w}" for fn, w in info["loras"]) or "(无 LoRA)"
        print(f"{name:<13} {info['default_steps']:<5} {trig:<28} {loras_str}")
        print(f"              说明: {info['desc']}")
    print("\nVAE 选项 (--vae): hdr (默认 qwen_image_HDR_vae_fp32_comfy.safetensors) | standard (qwen_image_vae.safetensors)")
    print("画幅预设 (--aspect): " + ", ".join(f"{k}({w}x{h})" for k, (w, h) in ASPECT_RATIOS.items()))
    print("\n默认一键临时模式 (自动拉起 GPU -> 生图 -> 下载 -> 停机释放):")
    print(
        '  1) 社媒爆款厚涂光影 (默认): krea2.py gen "Masterpiece painterly anime illustration..." --style masterpiece --aspect 16:9'
    )
    print(
        '  2) 单次连出多张省冷启动:   krea2.py gen "Prompt A..." "Prompt B..." --style chiaroscuro --aspect 16:9'
    )
    print(
        '  3) 参考图仿画风 (1-3张):   krea2.py gen "Dramatic wide-angle painterly anime..." --ref ref_art.jpg --aspect 16:9'
    )
    print("  4) 清理异常残留实例:       krea2.py cleanup")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="krea2.py",
        description="Google Colab CLI + ComfyUI Krea 2 日漫生图工具箱（默认即用即毁，自动申请并释放 GPU）",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("gen", help="申请 GPU -> 生图 -> 下载 PNG -> 自动释放 GPU（可一次传多条 prompt 批量出图）")
    p_gen.add_argument(
        "prompts",
        nargs="+",
        help="1 条或多条英文提示词（传入多条将在同一次 GPU 生命周期内顺序生成，避免重复冷启动）",
    )
    p_gen.add_argument("--gpu", default="L4", choices=["L4", "A100", "H100", "T4"], help="临时模式申请的 Colab GPU 型号 (默认 L4)")
    p_gen.add_argument("--max-runtime", type=int, default=900, help="单次生图最大运行秒数，超时自动中止并释放 GPU (默认 900 秒)")
    p_gen.add_argument("--reuse", action="store_true", help="复用已通过 up 启动的常驻会话（不自动停机）；默认关闭，即每次自动拉起并在结束后释放")
    p_gen.add_argument("-S", "--style", default=None, choices=list(STYLE_PRESETS.keys()), help="日漫风格预设 (文生图默认 masterpiece；传 --ref 时默认纯仿画风)")
    p_gen.add_argument("--ref", action="append", default=None, help="参考图路径（支持传入 1~3 次 --ref），启用官方 Style Reference 仿画风模式")
    p_gen.add_argument("--ref-strength", type=float, default=1.0, help="Style Reference LoRA 强度 (默认 1.0)")
    p_gen.add_argument("--vae", default="hdr", choices=list(VAES.keys()), help="解码 VAE (默认 hdr 高对比度色彩强化；可选 standard)")
    p_gen.add_argument("-a", "--aspect", default="3:4", choices=list(ASPECT_RATIOS.keys()), help="画幅比例 (默认 3:4)")
    p_gen.add_argument("--size", default=None, help="自定义分辨率 WxH，如 1024x1024（覆盖 --aspect）")
    p_gen.add_argument("--steps", type=int, default=None, help="推理步数 (默认随预设: masterpiece/chiaroscuro 为 10，其余及 --ref 为 8)")
    p_gen.add_argument("--cfg", type=float, default=1.0, help="CFG 强度 (Turbo 推荐 1.0)")
    p_gen.add_argument("--seed", type=int, default=None, help="固定起始随机种子")
    p_gen.add_argument("-n", "--batch", type=int, default=1, help="每条 prompt 连续生成张数 (默认 1)")
    p_gen.add_argument("--anime-strength", type=float, default=None, help="覆盖日漫基础 LoRA 权重 (如 0.7 或 1.0)")
    p_gen.add_argument("--detailer", type=float, default=None, help="覆盖 Detailer-KREA2 细节增强强度（传 0 关闭）")
    p_gen.add_argument("--lora", action="append", default=None, help="自定义 LoRA，格式 filename[:strength]（可多次指定，覆盖预设）")
    p_gen.add_argument("-o", "--out", default="./outputs", help="输出目录或 .png 文件路径 (默认当前目录 ./outputs)")
    p_gen.add_argument("--precision", default="auto", choices=["auto", "fp8", "bf16"], help="底模精度 (默认按 GPU 自动选择)")
    p_gen.add_argument("-s", "--session", default=None, help="指定 Colab 会话名称")
    p_gen.set_defaults(func=cmd_gen)

    p_cleanup = sub.add_parser("cleanup", help="清理残留的 krea2 Colab GPU 会话，防止空转扣费")
    p_cleanup.add_argument("--all", action="store_true", help="清理账号下所有 Colab 会话（含非 krea2 会话）")
    p_cleanup.set_defaults(func=cmd_cleanup)

    p_up = sub.add_parser("up", help="启动常驻 Colab GPU + ComfyUI 公网 Web UI（交互调优用，用完需手动 stop）")
    p_up.add_argument("--gpu", default="L4", choices=["L4", "A100", "H100", "T4"], help="Colab GPU 型号 (默认 L4)")
    p_up.add_argument("--precision", default="auto", choices=["auto", "fp8", "bf16"], help="模型精度 (默认按 GPU 自动选择)")
    p_up.add_argument("-s", "--session", default="krea2", help="Colab 会话名称 (默认 krea2)")
    p_up.add_argument("--no-tunnel", action="store_true", help="不启动 Cloudflare 公网隧道")
    p_up.add_argument("--reuse", action="store_true", help="若同名会话已在运行则直接复用")
    p_up.set_defaults(func=cmd_up)

    p_url = sub.add_parser("url", help="查看或重启常驻 ComfyUI 公网 Web UI 地址")
    p_url.add_argument("-s", "--session", default=None, help="Colab 会话名称")
    p_url.add_argument("--restart", action="store_true", help="强制重建 Cloudflare 公网隧道")
    p_url.set_defaults(func=cmd_url)

    p_status = sub.add_parser("status", help="查看当前 Colab 会话状态与剩余算力")
    p_status.add_argument("-s", "--session", default=None, help="Colab 会话名称")
    p_status.set_defaults(func=cmd_status)

    p_stop = sub.add_parser("stop", help="释放 Colab GPU 会话，停止计费")
    p_stop.add_argument("-s", "--session", default=None, help="Colab 会话名称")
    p_stop.add_argument("--all", action="store_true", help="关闭账号下所有 Colab 会话")
    p_stop.set_defaults(func=cmd_stop)

    p_styles = sub.add_parser("styles", help="列出内置日漫风格预设、触发词与示例命令")
    p_styles.set_defaults(func=cmd_styles)

    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
