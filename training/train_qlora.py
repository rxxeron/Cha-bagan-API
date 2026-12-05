"""4-bit QLoRA fine-tuning of Qwen3-4B for CHA-BAGAN OPS AI on local RTX 4060 (8 GB).

Trains native `<think>...</think>` reasoning + exact evidence breakdown + fault attribution,
code/manifest bug fixing, blind-spot abstention, and prompt-injection resistance WITHOUT any
behavioral system prompt.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List

import torch
from datasets import Dataset
from unsloth import FastLanguageModel
from unsloth.chat_templates import train_on_responses_only
from trl import SFTConfig, SFTTrainer


REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "training" / "data"
OUT_DIR = REPO_ROOT / "training" / "output"


def _safe_repo_path(p: Path) -> Path:
    resolved = p.resolve()
    if not resolved.is_relative_to(REPO_ROOT):
        raise ValueError(f"Path must stay inside repository root: {resolved}")
    return resolved


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    safe_path = _safe_repo_path(path)
    rows: List[Dict[str, Any]] = []
    for line in safe_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def format_dataset(rows: List[Dict[str, Any]], tokenizer: Any) -> Dataset:
    texts: List[str] = []
    for row in rows:
        msgs = row["messages"]
        user_text = msgs[0]["content"]
        asst_msg = msgs[1]
        thinking = (asst_msg.get("thinking") or "").strip()
        content = (asst_msg.get("content") or "").strip()
        if thinking:
            assistant_full = f"<think>\n{thinking}\n</think>\n{content}"
        else:
            assistant_full = content

        formatted = tokenizer.apply_chat_template(
            [
                {"role": "user", "content": user_text},
                {"role": "assistant", "content": assistant_full},
            ],
            tokenize=False,
            add_generation_prompt=False,
        )
        texts.append(formatted)
    return Dataset.from_dict({"text": texts})


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=str, default="unsloth/Qwen3-4B-unsloth-bnb-4bit")
    parser.add_argument("--train-file", type=Path, default=DATA_DIR / "train.jsonl")
    parser.add_argument("--val-file", type=Path, default=DATA_DIR / "val.jsonl")
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR / "chabagan-qwen3-4b-lora")
    parser.add_argument("--epochs", type=float, default=3.0)
    parser.add_argument("--max-seq-len", type=int, default=2048)
    parser.add_argument("--lr", type=float, default=2e-4)
    parser.add_argument("--rank", type=int, default=16)
    parser.add_argument("--resume-adapter", type=Path, default=None)
    args = parser.parse_args()

    load_target = str(args.resume_adapter) if args.resume_adapter else args.model
    print(f"Loading model: {load_target}", flush=True)
    model, tokenizer = FastLanguageModel.from_pretrained(
        model_name=load_target,
        max_seq_length=args.max_seq_len,
        load_in_4bit=True,
        device_map={"": 0},
    )
    print(
        f"Loaded! VRAM alloc={torch.cuda.memory_allocated()/1e9:.2f} GB, "
        f"reserved={torch.cuda.memory_reserved()/1e9:.2f} GB",
        flush=True,
    )

    if args.resume_adapter is None:
        model = FastLanguageModel.get_peft_model(
            model,
            r=args.rank,
            target_modules=[
                "q_proj",
                "k_proj",
                "v_proj",
                "o_proj",
                "gate_proj",
                "up_proj",
                "down_proj",
            ],
            lora_alpha=args.rank * 2,
            lora_dropout=0,
            bias="none",
            use_gradient_checkpointing="unsloth",
            random_state=42,
        )

    train_rows = load_jsonl(args.train_file)
    val_rows = load_jsonl(args.val_file) if args.val_file.exists() else []
    print(f"Dataset loaded: {len(train_rows)} train, {len(val_rows)} val", flush=True)

    train_ds = format_dataset(train_rows, tokenizer)
    val_ds = format_dataset(val_rows, tokenizer) if val_rows else None

    out_dir = _safe_repo_path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    sft_cfg = SFTConfig(
        output_dir=str(out_dir / "checkpoints"),
        dataset_text_field="text",
        max_length=args.max_seq_len,
        per_device_train_batch_size=1,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=4,
        num_train_epochs=args.epochs,
        learning_rate=args.lr,
        lr_scheduler_type="cosine",
        warmup_ratio=0.05,
        optim="adamw_8bit",
        bf16=True,
        fp16=False,
        logging_steps=5,
        eval_strategy="epoch" if val_ds is not None else "no",
        save_strategy="epoch",
        save_total_limit=2,
        seed=42,
        report_to="none",
        dataset_num_proc=1,
    )

    trainer = SFTTrainer(
        model=model,
        processing_class=tokenizer,
        train_dataset=train_ds,
        eval_dataset=val_ds,
        args=sft_cfg,
    )

    trainer = train_on_responses_only(
        trainer,
        instruction_part="<|im_start|>user\n",
        response_part="<|im_start|>assistant\n",
    )

    print("Starting QLoRA fine-tuning...", flush=True)
    stats = trainer.train()
    print(f"Training complete! Metrics: {stats.metrics}", flush=True)

    model.save_pretrained(str(args.out_dir))
    tokenizer.save_pretrained(str(args.out_dir))
    print(f"Saved LoRA adapter -> {args.out_dir}", flush=True)


if __name__ == "__main__":
    main()
