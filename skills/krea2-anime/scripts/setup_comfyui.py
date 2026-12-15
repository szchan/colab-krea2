"""Bootstrap and manage ComfyUI + Krea 2 anime models + Cloudflare tunnel on a Colab VM."""

import json
import os
import re
import shutil
import signal
import struct
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

COMFY_DIR = Path("/content/ComfyUI")
MODELS_DIR = COMFY_DIR / "models"
INPUT_DIR = COMFY_DIR / "input"
WORKFLOWS_DIR = COMFY_DIR / "user" / "default" / "workflows"
DEPS_MARKER = Path("/content/.krea2_deps_installed")
COMFY_LOG = Path("/content/comfyui.log")
COMFY_PID = Path("/content/comfyui.pid")
CF_BIN = Path("/usr/local/bin/cloudflared")
CF_LOG = Path("/content/cloudflared.log")
CF_PID = Path("/content/cloudflared.pid")
CF_URL_FILE = Path("/content/krea2_tunnel_url.txt")
WATCHDOG_SCRIPT = Path("/content/krea2_watchdog.py")
WATCHDOG_PID = Path("/content/krea2_watchdog.pid")
WATCHDOG_LOG = Path("/content/krea2_watchdog.log")

COMFY_URL = "http://127.0.0.1:8188"
TUNNEL_RE = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")

COMMON_FILES = [
    (
        "vae/qwen_image_vae.safetensors",
        "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/vae/qwen_image_vae.safetensors",
        50 * 1024 * 1024,
    ),
    (
        "loras/krea2_anime_tuned_turbo_lora_r128.safetensors",
        "https://huggingface.co/Regigicas/Krea-2-Anime-tuned-Turbo-LoRA/resolve/main/krea2_anime_tuned_turbo_lora_r128.safetensors",
        100 * 1024 * 1024,
    ),
    (
        "loras/luminous-anime-film-comfy.safetensors",
        "https://huggingface.co/ilkerzgi/krea-2-luminous-anime-film-lora/resolve/main/luminous-anime-film-comfy.safetensors",
        10 * 1024 * 1024,
    ),
    (
        "loras/flat-cel-anime-comfy.safetensors",
        "https://huggingface.co/ilkerzgi/krea-2-flat-cel-anime-lora/resolve/main/flat-cel-anime-comfy.safetensors",
        10 * 1024 * 1024,
    ),
    (
        "loras/open-sky-anime-comfy.safetensors",
        "https://huggingface.co/ilkerzgi/krea-2-open-sky-anime-lora/resolve/main/open-sky-anime-comfy.safetensors",
        10 * 1024 * 1024,
    ),
    (
        "loras/krea2_retroanime.safetensors",
        "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/loras/krea2_retroanime.safetensors",
        10 * 1024 * 1024,
    ),
    (
        "vae/qwen_image_HDR_vae_fp32_comfy.safetensors",
        "https://huggingface.co/Kijai/QwenImage_experimental/resolve/main/qwen_image_HDR_vae_fp32_comfy.safetensors",
        200 * 1024 * 1024,
    ),
    (
        "loras/krea2_style_reference.safetensors",
        "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/loras/krea2_style_reference.safetensors",
        200 * 1024 * 1024,
    ),
    (
        "loras/NSSv3_KREA2.safetensors",
        "https://huggingface.co/k2loras/krea2-lora-archive/resolve/main/2026-11-16/Krea-2/2554999_Niji-Sweet-Spot/3475481/NSSv3_KREA2.safetensors",
        200 * 1024 * 1024,
    ),
    (
        "loras/ZaeY_UltraQuality_Krea2.safetensors",
        "https://huggingface.co/k2loras/krea2-lora-archive/resolve/main/2026-08-12/Krea-2/2853315_Zaey-Ultra-Quality-Style/3222428/ZaeY_UltraQuality_Krea2.safetensors",
        100 * 1024 * 1024,
    ),
    (
        "loras/mrpopo_anime_v3.safetensors",
        "https://huggingface.co/k2loras/krea2-lora-archive/resolve/main/2026-07-26/Krea-2/2744585_Mrpopo-s-Krea2-Anime-enhanced/3168308/Mrpopo%20anime%20full%20potential.safetensors",
        200 * 1024 * 1024,
    ),
    (
        "loras/z3zz4-k2-5_c1-st6000.safetensors",
        "https://huggingface.co/k2loras/krea2-lora-archive/resolve/main/2026-08-27/Krea-2/2771337_Z3ZZ4-Krea-2/3270971/z3zz4-k2-5_c1-st6000.safetensors",
        100 * 1024 * 1024,
    ),
    (
        "loras/krea2-masterpieces-v51.safetensors",
        "https://huggingface.co/k2loras/krea2-lora-archive/resolve/main/2026-06-28/Krea-2/929497_Aesthetic-Quality-Modifiers---Masterpiece/3077110/krea2-masterpieces-v51.safetensors",
        100 * 1024 * 1024,
    ),
    (
        "loras/Afterlight_v1.safetensors",
        "https://huggingface.co/k2loras/krea2-lora-archive/resolve/main/2026-07-13/Krea-2/2776767_KREA-2--Afterlight/3126819/Afterlight_v1.safetensors",
        50 * 1024 * 1024,
    ),
    (
        "loras/Detailer-KREA2.safetensors",
        "https://huggingface.co/k2loras/krea2-lora-archive/resolve/main/2026-06-25/Krea-2/2729908_KREA-2--Detail-Slider/3068874/Detailer-KREA2.safetensors",
        5 * 1024 * 1024,
    ),
    (
        "loras/AddMicroDetails_Krea2_v2.safetensors",
        "https://huggingface.co/k2loras/krea2-lora-archive/resolve/main/2026-10-30/Krea-2/1377820_Add-Micro-Details---Concept--Illustrious---Pony---NoobAI/3407019/AddMicroDetails_Krea2_v2.safetensors",
        100 * 1024 * 1024,
    ),
]

PRECISION_FILES = {
    "fp8": [
        (
            "diffusion_models/krea2_turbo_fp8_scaled.safetensors",
            "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/diffusion_models/krea2_turbo_fp8_scaled.safetensors",
            1024 * 1024 * 1024,
        ),
        (
            "text_encoders/qwen3vl_4b_fp8_scaled.safetensors",
            "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/text_encoders/qwen3vl_4b_fp8_scaled.safetensors",
            512 * 1024 * 1024,
        ),
    ],
    "bf16": [
        (
            "diffusion_models/krea2_turbo_bf16.safetensors",
            "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/diffusion_models/krea2_turbo_bf16.safetensors",
            1024 * 1024 * 1024,
        ),
        (
            "text_encoders/qwen3vl_4b_bf16.safetensors",
            "https://huggingface.co/Comfy-Org/Krea-2/resolve/main/text_encoders/qwen3vl_4b_bf16.safetensors",
            512 * 1024 * 1024,
        ),
    ],
}


def log(msg: str) -> None:
    print(f"[setup] {msg}", flush=True)


def run_cmd(cmd: list[str], check: bool = True, **kwargs) -> subprocess.CompletedProcess:
    log(f"$ {' '.join(cmd)}")
    return subprocess.run(cmd, check=check, **kwargs)


def is_valid_safetensors(path: Path, min_bytes: int) -> bool:
    """Verify file exists, meets minimum size, and has a valid safetensors JSON header."""
    if not path.is_file():
        return False
    size = path.stat().st_size
    if size < min_bytes:
        return False
    try:
        with path.open("rb") as fh:
            raw_len = fh.read(8)
            if len(raw_len) < 8:
                return False
            header_len = struct.unpack("<Q", raw_len)[0]
            if header_len == 0 or header_len > 100_000_000 or header_len + 8 > size:
                return False
            first_byte = fh.read(1)
            return first_byte == b"{"
    except OSError:
        return False


def http_get_json(url: str, timeout: float = 5.0):
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def comfy_healthy() -> bool:
    try:
        http_get_json(f"{COMFY_URL}/system_stats", timeout=3.0)
        return True
    except Exception:
        return False


def pid_alive(pid_file: Path, expected_substr: str) -> int | None:
    if not pid_file.is_file():
        return None
    try:
        pid = int(pid_file.read_text().strip())
        cmdline_path = Path(f"/proc/{pid}/cmdline")
        if not cmdline_path.is_file():
            return None
        cmdline = cmdline_path.read_bytes().replace(b"\x00", b" ").decode("utf-8", "ignore")
        if expected_substr in cmdline:
            return pid
    except Exception:
        return None
    return None


def stop_pid(pid_file: Path, expected_substr: str) -> None:
    pid = pid_alive(pid_file, expected_substr)
    if pid is not None:
        try:
            os.killpg(pid, signal.SIGTERM)
        except Exception:
            try:
                os.kill(pid, signal.SIGTERM)
            except Exception:
                pass
        time.sleep(1.0)
    pid_file.unlink(missing_ok=True)


def ensure_watchdog(ttl_sec: int) -> None:
    """Arm a detached remote dead-man's switch to shut down processes and runtime after ttl_sec."""
    if ttl_sec <= 0:
        return
    stop_pid(WATCHDOG_PID, "krea2_watchdog.py")
    WATCHDOG_SCRIPT.write_text(
        f"""import os
import signal
import time
from pathlib import Path

TTL_SEC = {ttl_sec}
LOG = Path({str(WATCHDOG_LOG)!r})

def wlog(msg: str) -> None:
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(f"[watchdog {{time.strftime('%Y-%m-%d %H:%M:%S')}}] {{msg}}\\n")

def kill_from_pidfile(pid_path: str) -> None:
    p = Path(pid_path)
    if not p.is_file():
        return
    try:
        pid = int(p.read_text().strip())
    except Exception:
        return
    for fn in (lambda x: os.killpg(x, signal.SIGTERM), lambda x: os.kill(x, signal.SIGTERM)):
        try:
            fn(pid)
            wlog(f"Sent SIGTERM to {{pid_path}} pid={{pid}}")
            break
        except Exception:
            pass

wlog(f"Armed with TTL={{TTL_SEC}}s")
time.sleep(TTL_SEC)
wlog("TTL expired; cleaning up remote processes and unassigning runtime.")
kill_from_pidfile({str(COMFY_PID)!r})
kill_from_pidfile({str(CF_PID)!r})
try:
    from google.colab import runtime
    runtime.unassign()
    wlog("Called google.colab.runtime.unassign()")
except Exception as exc:
    wlog(f"runtime.unassign() unavailable or failed: {{exc}}")
""",
        encoding="utf-8",
    )
    log_fh = WATCHDOG_LOG.open("ab")
    proc = subprocess.Popen(
        [sys.executable, str(WATCHDOG_SCRIPT)],
        stdin=subprocess.DEVNULL,
        stdout=log_fh,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        close_fds=True,
    )
    log_fh.close()
    WATCHDOG_PID.write_text(f"{proc.pid}\n")
    log(f"Armed remote dead-man's switch watchdog (TTL={ttl_sec}s, pid={proc.pid}).")


def select_common_downloads(raw_required: str) -> list[tuple[str, str, int]]:
    """Filter COMMON_FILES when KREA2_REQUIRED_FILES is provided."""
    if not raw_required:
        return COMMON_FILES
    required_names = {item.strip() for item in raw_required.split(",") if item.strip()}
    selected = [entry for entry in COMMON_FILES if Path(entry[0]).name in required_names]
    known_names = {Path(entry[0]).name for entry in COMMON_FILES}
    unknown = sorted(required_names - known_names)
    if unknown:
        log(f"Warning: custom/unlisted asset(s) not in built-in catalog: {', '.join(unknown)}")
    log(f"Selective download: {len(selected)}/{len(COMMON_FILES)} common assets required.")
    return selected


def detect_gpu_and_precision(requested: str) -> tuple[str, str]:
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU is not available in this Colab runtime.")
    props = torch.cuda.get_device_properties(0)
    gpu_name = props.name
    vram_gb = props.total_memory / (1024 ** 3)
    log(f"Detected GPU: {gpu_name} ({vram_gb:.1f} GiB VRAM)")

    if requested == "auto":
        resolved = "bf16" if vram_gb >= 36.0 else "fp8"
    elif requested in ("fp8", "bf16"):
        resolved = requested
    else:
        raise ValueError(f"Unsupported KREA2_PRECISION: {requested}")
    log(f"Resolved precision: {resolved}")
    return gpu_name, resolved


def ensure_comfy_and_deps() -> None:
    if not COMFY_DIR.is_dir():
        log("Cloning ComfyUI repository...")
        run_cmd(
            [
                "git",
                "clone",
                "--depth",
                "1",
                "https://github.com/comfyanonymous/ComfyUI.git",
                str(COMFY_DIR),
            ]
        )
    else:
        log("ComfyUI directory already present.")

    INPUT_DIR.mkdir(parents=True, exist_ok=True)
    WORKFLOWS_DIR.mkdir(parents=True, exist_ok=True)

    if DEPS_MARKER.is_file():
        log("Dependencies marker found; skipping package installation.")
        return

    if shutil.which("aria2c") is None:
        log("Installing aria2 for multi-connection model downloads...")
        res = subprocess.run(
            "apt-get update -qq && apt-get install -y -qq aria2",
            shell=True,
            check=False,
        )
        if res.returncode != 0:
            log("Warning: apt-get install aria2 failed; will use curl fallback.")

    req_file = COMFY_DIR / "requirements.txt"
    log("Installing ComfyUI Python dependencies (preserving CUDA PyTorch)...")
    if shutil.which("uv"):
        run_cmd(
            [
                "uv",
                "pip",
                "install",
                "--system",
                "--no-cache",
                "-r",
                str(req_file),
            ]
        )
    else:
        run_cmd(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "-q",
                "-r",
                str(req_file),
            ]
        )

    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("torch.cuda.is_available() became False after installing requirements!")

    DEPS_MARKER.write_text("ok\n")
    log("Dependencies installed successfully.")


def download_file(rel_path: str, url: str, min_bytes: int, hf_token: str) -> None:
    dest = MODELS_DIR / rel_path
    dest.parent.mkdir(parents=True, exist_ok=True)
    aria2_ctrl = dest.with_name(dest.name + ".aria2")

    if is_valid_safetensors(dest, min_bytes) and not aria2_ctrl.exists():
        size_gb = dest.stat().st_size / (1024 ** 3)
        log(f"Already present & valid: {rel_path} ({size_gb:.2f} GiB)")
        return

    if dest.exists() and not aria2_ctrl.exists():
        log(f"Removing incomplete/invalid file before re-download: {rel_path}")
        dest.unlink()

    log(f"Downloading {rel_path} ...")
    headers = []
    if hf_token:
        headers.append(f"Authorization: Bearer {hf_token}")

    downloaded = False
    if shutil.which("aria2c"):
        cmd = [
            "aria2c",
            "-x",
            "8",
            "-s",
            "8",
            "-k",
            "4M",
            "-c",
            "--file-allocation=none",
            "--auto-file-renaming=false",
            "--summary-interval=10",
            "--console-log-level=warn",
            "-d",
            str(dest.parent),
            "-o",
            dest.name,
        ]
        for h in headers:
            cmd.extend(["--header", h])
        cmd.append(url)
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            line = line.strip()
            if line:
                print(f"  [aria2] {line}", flush=True)
        if proc.wait() == 0 and is_valid_safetensors(dest, min_bytes):
            downloaded = True
        else:
            log(f"aria2c did not finish cleanly for {rel_path}; trying curl fallback.")

    if not downloaded:
        dest.unlink(missing_ok=True)
        aria2_ctrl.unlink(missing_ok=True)
        cmd = ["curl", "-fL", "-sS", "-o", str(dest)]
        for h in headers:
            cmd.extend(["-H", h])
        cmd.append(url)
        run_cmd(cmd)

    if not is_valid_safetensors(dest, min_bytes):
        actual = dest.stat().st_size if dest.exists() else 0
        raise RuntimeError(
            f"Downloaded file failed validation: {dest} (size={actual}, expected>={min_bytes})"
        )

    size_gb = dest.stat().st_size / (1024 ** 3)
    log(f"Verified {rel_path} ({size_gb:.2f} GiB)")


def start_comfyui() -> None:
    if comfy_healthy():
        log("ComfyUI is already running and healthy on 127.0.0.1:8188.")
    else:
        stop_pid(COMFY_PID, "main.py")
        log("Starting ComfyUI server on 127.0.0.1:8188...")
        log_fh = COMFY_LOG.open("wb")
        proc = subprocess.Popen(
            [
                sys.executable,
                "main.py",
                "--listen",
                "127.0.0.1",
                "--port",
                "8188",
                "--enable-cors-header",
            ],
            cwd=str(COMFY_DIR),
            stdin=subprocess.DEVNULL,
            stdout=log_fh,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            close_fds=True,
        )
        log_fh.close()
        COMFY_PID.write_text(f"{proc.pid}\n")

        deadline = time.time() + 120.0
        last_print = 0.0
        while time.time() < deadline:
            if comfy_healthy():
                break
            if proc.poll() is not None:
                tail = COMFY_LOG.read_text(errors="replace").splitlines()[-60:]
                print("\n".join(tail), flush=True)
                raise RuntimeError(f"ComfyUI exited early with code {proc.returncode}")
            now = time.time()
            if now - last_print >= 6.0:
                log("Waiting for ComfyUI server to become ready...")
                last_print = now
            time.sleep(2.0)
        else:
            tail = COMFY_LOG.read_text(errors="replace").splitlines()[-60:]
            print("\n".join(tail), flush=True)
            raise RuntimeError("Timed out waiting for ComfyUI on 127.0.0.1:8188")

    info = http_get_json(f"{COMFY_URL}/object_info/CLIPLoader", timeout=10.0)
    clip_types = (
        info.get("CLIPLoader", {})
        .get("input", {})
        .get("required", {})
        .get("type", [[]])[0]
    )
    if "krea2" not in clip_types:
        raise RuntimeError(
            f"ComfyUI CLIPLoader does not support 'krea2'. Available types: {clip_types}"
        )
    log(f"Verified ComfyUI CLIPLoader supports 'krea2' (available: {len(clip_types)} types).")
    for node_name in ("TextEncodeQwenImageEditPlus", "FluxKontextMultiReferenceLatentMethod"):
        try:
            node_info = http_get_json(f"{COMFY_URL}/object_info/{node_name}", timeout=5.0)
            if node_name in node_info:
                log(f"Verified ComfyUI Style Reference node available: {node_name}")
            else:
                log(f"Warning: ComfyUI node '{node_name}' not found in /object_info.")
        except Exception as exc:
            log(f"Warning: could not verify node '{node_name}': {exc}")


def ensure_tunnel(restart: bool = False) -> str:
    if not restart and pid_alive(CF_PID, "cloudflared") and CF_URL_FILE.is_file():
        existing = CF_URL_FILE.read_text().strip()
        if TUNNEL_RE.fullmatch(existing):
            log(f"Reusing active Cloudflare Tunnel: {existing}")
            return existing

    stop_pid(CF_PID, "cloudflared")
    CF_URL_FILE.unlink(missing_ok=True)

    if not CF_BIN.is_file():
        log("Downloading cloudflared binary...")
        run_cmd(
            [
                "curl",
                "-fL",
                "-sS",
                "-o",
                str(CF_BIN),
                "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64",
            ]
        )
        CF_BIN.chmod(0o755)

    log("Starting Cloudflare Quick Tunnel to http://127.0.0.1:8188...")
    log_fh = CF_LOG.open("wb")
    proc = subprocess.Popen(
        [
            str(CF_BIN),
            "tunnel",
            "--no-autoupdate",
            "--url",
            COMFY_URL,
        ],
        stdin=subprocess.DEVNULL,
        stdout=log_fh,
        stderr=subprocess.STDOUT,
        start_new_session=True,
        close_fds=True,
    )
    log_fh.close()
    CF_PID.write_text(f"{proc.pid}\n")

    deadline = time.time() + 45.0
    while time.time() < deadline:
        if CF_LOG.is_file():
            text = CF_LOG.read_text(errors="replace")
            match = TUNNEL_RE.search(text)
            if match:
                url = match.group(0)
                CF_URL_FILE.write_text(url + "\n")
                return url
        if proc.poll() is not None:
            tail = CF_LOG.read_text(errors="replace").splitlines()[-40:]
            print("\n".join(tail), flush=True)
            raise RuntimeError(f"cloudflared exited early with code {proc.returncode}")
        time.sleep(1.0)

    tail = CF_LOG.read_text(errors="replace").splitlines()[-40:]
    print("\n".join(tail), flush=True)
    raise RuntimeError("Timed out waiting for trycloudflare.com URL")


def main() -> int:
    raw_ttl = os.environ.get("KREA2_TTL_SEC", "0").strip()
    try:
        ttl_sec = int(raw_ttl)
    except ValueError:
        ttl_sec = 0
    ensure_watchdog(ttl_sec)

    only_tunnel = os.environ.get("KREA2_ONLY_TUNNEL", "0") == "1"
    restart_tunnel = os.environ.get("KREA2_RESTART_TUNNEL", "0") == "1"
    requested_precision = os.environ.get("KREA2_PRECISION", "auto").strip().lower()
    enable_tunnel = os.environ.get("KREA2_TUNNEL", "1") != "0"
    tunnel_best_effort = os.environ.get("KREA2_TUNNEL_BEST_EFFORT", "0") == "1"
    hf_token = os.environ.get("HF_TOKEN", "").strip()
    raw_required = os.environ.get("KREA2_REQUIRED_FILES", "").strip()

    if only_tunnel:
        if not comfy_healthy():
            start_comfyui()
        tunnel_url = ensure_tunnel(restart=restart_tunnel)
        print(f"KREA2_TUNNEL_URL={tunnel_url}", flush=True)
        return 0

    df_out = subprocess.run(["df", "-h", "/content"], capture_output=True, text=True)
    if df_out.stdout:
        for line in df_out.stdout.strip().splitlines():
            log(f"Disk: {line}")

    gpu_name, precision = detect_gpu_and_precision(requested_precision)
    ensure_comfy_and_deps()

    downloads = PRECISION_FILES[precision] + select_common_downloads(raw_required)
    for rel_path, url, min_bytes in downloads:
        download_file(rel_path, url, min_bytes, hf_token)

    start_comfyui()

    tunnel_url = ""
    if enable_tunnel:
        if tunnel_best_effort:
            try:
                tunnel_url = ensure_tunnel(restart=restart_tunnel)
            except Exception as exc:
                log(f"Warning: tunnel startup failed ({exc}); caller will fall back to colab exec.")
                tunnel_url = ""
        else:
            tunnel_url = ensure_tunnel(restart=restart_tunnel)

    print(f"KREA2_GPU={gpu_name}", flush=True)
    print(f"KREA2_PRECISION={precision}", flush=True)
    if tunnel_url:
        print(f"KREA2_TUNNEL_URL={tunnel_url}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
