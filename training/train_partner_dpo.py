"""QLoRA DPO for the "person, not assistant" partner adapter (pilot).

Runs in its own environment, not the backend's (GPU training stack):

    uv venv ~/train-venv --python 3.12 && VIRTUAL_ENV=~/train-venv uv pip install unsloth
    ~/train-venv/bin/python training/train_partner_dpo.py .data/dpo/pilot-<time> --out .data/dpo/pilot-<time>/adapter

Input: ``pairs_train.jsonl`` and ``pairs_val.jsonl`` from ``backend/scripts/partner_dpo.py pairs``
(TRL conversational format). Prompts are rendered here with the model's chat template and the
generation prompt, which for Gemma 4 ends in an empty thought block: the same text llama-server
and Ollama send with thinking off. Replies get the end-of-turn marker. The base model is the
bf16 Hugging Face checkpoint, loaded in 4-bit; only LoRA weights on the language model train.

Stop anything else on the GPU first (``ollama stop <model>``).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from unsloth import FastModel  # isort: skip  (must be imported before transformers/trl)
import unsloth.models._utils as _uu  # isort: skip
import unsloth.models.vision as _uv  # isort: skip

# Unsloth 2026.12.5: its embedding-offload memory estimate reads one text_config.head_dim, which
# Gemma 4 does not have (sliding and full-attention layers differ) and raises. The estimate only
# decides whether to move the embedding table to CPU, so skip it.
_uu.offload_embedding_if_tight = _uv.offload_embedding_if_tight = lambda *a, **k: None

from datasets import Dataset
from trl import DPOConfig, DPOTrainer

END = "<turn|>"


def load(path: Path, tokenizer) -> Dataset:
    rows = []
    for line in path.open():
        r = json.loads(line)
        prompt = tokenizer.apply_chat_template(r["prompt"], tokenize=False, add_generation_prompt=True)
        # keep <bos>: this TRL does not add it (checked with --dry-run), and the server sends it
        rows.append(
            {
                "prompt": prompt,
                "chosen": r["chosen"][0]["content"] + END,
                "rejected": r["rejected"][0]["content"] + END,
            }
        )
    return Dataset.from_list(rows)


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("data")
    p.add_argument("--out", required=True)
    p.add_argument("--model", default="google/gemma-4-12B-it")
    p.add_argument("--rank", type=int, default=16)
    p.add_argument("--lr", type=float, default=2e-5)
    p.add_argument("--beta", type=float, default=0.1)
    p.add_argument("--epochs", type=float, default=2)
    p.add_argument("--accum", type=int, default=8)
    p.add_argument("--max-length", type=int, default=1536)
    p.add_argument("--dry-run", action="store_true", help="tokenize and check one row, no training")
    args = p.parse_args()

    model, processor = FastModel.from_pretrained(
        args.model, max_seq_length=args.max_length, load_in_4bit=True, full_finetuning=False
    )
    tokenizer = getattr(processor, "tokenizer", processor)
    model = FastModel.get_peft_model(
        model,
        finetune_vision_layers=False,
        finetune_language_layers=True,
        finetune_attention_modules=True,
        finetune_mlp_modules=True,
        r=args.rank,
        lora_alpha=args.rank,
        lora_dropout=0,
        bias="none",
        random_state=7,
    )

    data = Path(args.data)
    train, val = load(data / "pairs_train.jsonl", tokenizer), load(data / "pairs_val.jsonl", tokenizer)
    config = DPOConfig(
        output_dir=args.out,
        beta=args.beta,
        learning_rate=args.lr,
        lr_scheduler_type="cosine",
        warmup_steps=0.1,
        num_train_epochs=args.epochs,
        per_device_train_batch_size=1,
        per_device_eval_batch_size=1,
        gradient_accumulation_steps=args.accum,
        max_length=args.max_length,
        max_prompt_length=args.max_length - 256,
        bf16=True,
        optim="adamw_8bit",
        logging_steps=2,
        eval_strategy="steps",
        eval_steps=10,
        save_strategy="epoch",
        report_to="none",
        seed=7,
    )
    trainer = DPOTrainer(
        model=model, ref_model=None, args=config, train_dataset=train, eval_dataset=val, processing_class=tokenizer
    )
    row = trainer.train_dataset[0]
    print("columns", {k: (len(v) if isinstance(v, list) else v) for k, v in row.items() if not isinstance(v, str)})
    for k, v in row.items():
        if k.endswith("input_ids") or k.endswith("_ids"):
            print(k, len(v), "starts", repr(tokenizer.decode(v[:3])), "| ends", repr(tokenizer.decode(v[-6:])))
    lens = [sum(len(v) for k, v in r.items() if k.endswith("_ids") and "rejected" not in k) for r in trainer.train_dataset]
    print("longest prompt+chosen tokens", max(lens))
    if args.dry_run:
        return
    trainer.train()
    model.save_pretrained(args.out)
    tokenizer.save_pretrained(args.out)
    print("metrics", json.dumps(trainer.evaluate(), indent=1))


if __name__ == "__main__":
    main()
