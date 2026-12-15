"""Submit one or more API workflow JSON graphs to ComfyUI on Colab and report outputs."""

import json
import os
import time
import urllib.error
import urllib.request
from pathlib import Path

COMFY_URL = "http://127.0.0.1:8188"
COMFY_OUTPUT_DIR = Path("/content/ComfyUI/output")


def http_json(url: str, payload: dict | None = None, timeout: float = 15.0) -> dict:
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


def execute_single_workflow(prompt_graph: dict, job_label: str = "") -> dict:
    """Queue one workflow on local ComfyUI, wait for completion, and return output paths."""
    try:
        submit_resp = http_json(
            f"{COMFY_URL}/prompt",
            payload={"prompt": prompt_graph, "client_id": "krea2-cli"},
            timeout=30.0,
        )
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", "replace")
        raise RuntimeError(f"ComfyUI rejected prompt (HTTP {exc.code}):\n{err_body}") from exc

    prompt_id = submit_resp.get("prompt_id")
    if not prompt_id:
        raise RuntimeError(f"Unexpected /prompt response: {submit_resp}")

    prefix = f"[{job_label}] " if job_label else ""
    print(f"[run_prompt] {prefix}Queued prompt_id={prompt_id}", flush=True)
    t0 = time.time()
    last_log = t0
    deadline = t0 + 600.0

    while time.time() < deadline:
        history = http_json(f"{COMFY_URL}/history/{prompt_id}", timeout=10.0)
        entry = history.get(prompt_id)
        if entry is not None:
            status = entry.get("status", {})
            if status.get("status_str") == "error":
                raise RuntimeError(f"ComfyUI execution error:\n{json.dumps(status, indent=2)}")

            files: list[str] = []
            for node_out in entry.get("outputs", {}).values():
                for img in node_out.get("images", []):
                    filename = img.get("filename", "")
                    subfolder = img.get("subfolder", "")
                    img_type = img.get("type", "output")
                    if img_type != "output" or not filename:
                        continue
                    rel = Path(subfolder) / filename if subfolder else Path(filename)
                    full_path = COMFY_OUTPUT_DIR / rel
                    if not full_path.is_file():
                        raise RuntimeError(f"Missing expected output file: {full_path}")
                    files.append(str(full_path))

            if not files:
                raise RuntimeError(
                    f"Prompt finished with no output images:\n{json.dumps(entry, indent=2)}"
                )

            elapsed = round(time.time() - t0, 2)
            return {
                "prompt_id": prompt_id,
                "elapsed_sec": elapsed,
                "files": files,
            }

        now = time.time()
        if now - last_log >= 6.0:
            print(f"[run_prompt] {prefix}Generating... ({now - t0:.0f}s elapsed)", flush=True)
            last_log = now
        time.sleep(2.0)

    raise RuntimeError(f"{prefix}Timed out after 600s waiting for ComfyUI generation.")


def main() -> int:
    workflow_path = Path(os.environ.get("KREA2_WORKFLOW_PATH", "/content/krea2_job.json"))
    if not workflow_path.is_file():
        print(f"[run_prompt] Workflow JSON not found: {workflow_path}", flush=True)
        return 1

    try:
        http_json(f"{COMFY_URL}/system_stats", timeout=5.0)
    except Exception as exc:
        print(
            f"[run_prompt] ComfyUI server is not reachable on {COMFY_URL} ({exc}). "
            "Run './krea2.py up' first.",
            flush=True,
        )
        return 1

    payload = json.loads(workflow_path.read_text(encoding="utf-8"))

    try:
        if isinstance(payload, list):
            results = []
            total = len(payload)
            for idx, item in enumerate(payload, start=1):
                print(f"[run_prompt] Job {idx}/{total}...", flush=True)
                res = execute_single_workflow(item["workflow"], f"job {idx}/{total}")
                results.append({"meta": item.get("meta", {}), **res})
            print(f"KREA2_BATCH_RESULT_JSON={json.dumps({'jobs': results})}", flush=True)
            return 0

        res = execute_single_workflow(payload)
        print(f"KREA2_RESULT_JSON={json.dumps(res)}", flush=True)
        return 0
    except Exception as exc:
        print(f"[run_prompt] Error: {exc}", flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
