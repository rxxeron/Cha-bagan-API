"""Merge QLoRA adapter into 16-bit safetensors and register quantized Q4_K_M model in local Ollama.

No SYSTEM prompt is added to the Modelfile — all CHA-BAGAN thinking-state, evidence-breakdown,
attribution, and code-fixing behaviors come directly from the fine-tuned weights.
"""

from __future__ import annotations

import argparse
import subprocess
from pathlib import Path

from unsloth import FastLanguageModel


REPO_ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = REPO_ROOT / "training" / "output"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--adapter-dir", type=Path, default=OUT_DIR / "chabagan-qwen3-4b-lora")
    parser.add_argument("--merged-dir", type=Path, default=OUT_DIR / "merged_16bit")
    parser.add_argument("--ollama-name", type=str, default="chabagan-ops:4b")
    parser.add_argument("--quantize", type=str, default="q4_K_M")
    args = parser.parse_args()

    print(f"Loading adapter from {args.adapter_dir}...", flush=True)
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=str(args.adapter_dir),
        max_seq_length=2048,
        load_in_4bit=True,
        device_map={"": 0},
    )

    args.merged_dir.mkdir(parents=True, exist_ok=True)
    print(f"Merging LoRA weights to 16-bit safetensors -> {args.merged_dir}", flush=True)
    model.save_pretrained_merged(
        str(args.merged_dir),
        tokenizer,
        save_method="merged_16bit",
    )

    modelfile = OUT_DIR / "Modelfile"
    modelfile.write_text(
        f"FROM {args.merged_dir.resolve()}\n"
        "PARAMETER temperature 0.2\n"
        "PARAMETER num_ctx 4096\n",
        encoding="utf-8",
    )
    print(f"Wrote {modelfile}", flush=True)

    cmd = ["ollama", "create", args.ollama_name, "-f", str(modelfile), "-q", args.quantize]
    print(f"Running: {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, check=True)
    print(f"SUCCESS! Registered fine-tuned model in Ollama as `{args.ollama_name}`", flush=True)


if __name__ == "__main__":
    main()
