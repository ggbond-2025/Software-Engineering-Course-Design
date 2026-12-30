"""One-time Windows x64 setup. Only downloads pinned public files, never reads home data."""
import hashlib
import os
import platform
import subprocess
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent / ".local-ai"
MODEL_HASH = "85e4a5b7b8ef0e48af0e8658f5aaab9c2324c76c1641493f4d1e25fce54b18b9"
MODEL_URL = f"https://registry.ollama.ai/v2/library/qwen3/blobs/sha256:{MODEL_HASH}"
MODEL_SIZE = 2497280480  # qwen3:4b-instruct
RUNTIME_URL = "https://github.com/ggml-org/llama.cpp/releases/download/b13494/llama-b13494-bin-win-vulkan-x64.zip"
RUNTIME_HASH = "8f818781ad7e71cd4456761a57a8dde9b070dc4ec925d8aa76fc5ba84985452f"


def verified(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest() == digest


def fetch(url, path, *options):
    subprocess.run(["curl.exe", "--fail", "--silent", "--show-error", "--location",
                    "--proto", "=https", "--connect-timeout", "25", "--retry", "4",
                    "--speed-limit", "1024", "--speed-time", "60", *options,
                    "--output", str(path), url], check=True)


def model():
    target = ROOT / "qwen3-4b-instruct.gguf"
    if verified(target, MODEL_HASH):
        return
    chunk = 16 * 1024 * 1024
    parts = list(range(0, MODEL_SIZE, chunk))

    def download(start):
        end = min(start + chunk, MODEL_SIZE) - 1
        part = ROOT / f"qwen.{start}.part"
        size = end - start + 1
        if not part.exists() or part.stat().st_size != size:
            fetch(MODEL_URL, part, "--range", f"{start}-{end}", "--max-filesize", str(size))
            if part.stat().st_size != size:
                raise RuntimeError(f"Incomplete chunk {start}; please retry.")
        return part

    temp = target.with_suffix(".tmp")
    with ThreadPoolExecutor(6) as pool, temp.open("wb") as output:
        for index, part in enumerate(pool.map(download, parts), 1):
            output.write(part.read_bytes())
            if index % 10 == 0:
                print(f"Model: {index}/{len(parts)} chunks", flush=True)
    valid = verified(temp, MODEL_HASH)
    for start in parts:
        (ROOT / f"qwen.{start}.part").unlink()
    if not valid:
        temp.unlink()
        raise RuntimeError("Model checksum mismatch. Please retry.")
    temp.replace(target)


def main():
    if os.name != "nt" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise SystemExit("This installer requires Windows x64.")
    ROOT.mkdir(exist_ok=True)
    archive = ROOT / "llama-b13494.zip"
    if not verified(archive, RUNTIME_HASH):
        fetch(RUNTIME_URL, archive)
        if not verified(archive, RUNTIME_HASH):
            raise RuntimeError("Runtime checksum mismatch.")
    with zipfile.ZipFile(archive) as package:
        package.extractall(ROOT / "runtime")
    print("llama.cpp ready. Checking Qwen3 4B Instruct ...", flush=True)
    model()
    print("Local assistant ready. Run start.cmd.")


if __name__ == "__main__":
    main()
