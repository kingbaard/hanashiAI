"""QLoRA imitation training (SFT) for a style the base model hardly knows, such as Tsugaru dialect.

    ~/train-venv/bin/python training/train_style_sft.py .data/dpo/tsugaru-v1 --out .data/dpo/tsugaru-v1/adapter-sft

Same input, environment and model as ``train_partner_dpo.py``, but only the chosen replies are
used, and only their tokens count in the loss. DPO needs the chosen reply to be merely likelier
than the rejected one: on Tsugaru it reached a loss of 0.001 while the chosen replies stayed
improbable, and the adapter wrote gibberish. Keeps the epoch with the lowest held-out loss.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from train_partner_dpo import FastModel, load  # isort: skip  (imports unsloth first)

import torch
from transformers import Trainer, TrainingArguments


def encode(dataset, tokenizer, max_length: int) -> list[dict[str, list[int]]]:
    rows = []
    for r in dataset:
        prompt = tokenizer(r["prompt"], add_special_tokens=False)["input_ids"]
        reply = tokenizer(r["chosen"], add_special_tokens=False)["input_ids"]
        ids = prompt + reply
        if len(ids) > max_length:
            raise SystemExit(f"{len(ids)} tokens is longer than --max-length")
        rows.append({"input_ids": ids, "labels": [-100] * len(prompt) + reply})
    return rows


def collate(rows: list[dict[str, list[int]]]) -> dict[str, torch.Tensor]:
    [row] = rows  # batch size 1: no padding
    batch = {k: torch.tensor([v]) for k, v in row.items()}
    return {**batch, "attention_mask": torch.ones_like(batch["input_ids"])}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("data")
    p.add_argument("--out", required=True)
    p.add_argument("--model", default="google/gemma-4-12B-it")
    p.add_argument("--rank", type=int, default=16)
    p.add_argument("--lr", type=float, default=1e-4)
    p.add_argument("--epochs", type=float, default=5)
    p.add_argument("--accum", type=int, default=4)
    p.add_argument("--max-length", type=int, default=1536)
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
    train, val = (
        encode(load(data / f"pairs_{n}.jsonl", tokenizer), tokenizer, args.max_length) for n in ("train", "val")
    )
    row = train[0]
    print("learns:", repr(tokenizer.decode([i for i in row["labels"] if i != -100])))
    trainer = Trainer(
        model=model,
        args=TrainingArguments(
            output_dir=args.out,
            learning_rate=args.lr,
            lr_scheduler_type="cosine",
            warmup_steps=5,
            num_train_epochs=args.epochs,
            per_device_train_batch_size=1,
            per_device_eval_batch_size=1,
            gradient_accumulation_steps=args.accum,
            bf16=True,
            optim="adamw_8bit",
            logging_steps=5,
            eval_strategy="epoch",
            save_strategy="epoch",
            load_best_model_at_end=True,
            metric_for_best_model="eval_loss",
            greater_is_better=False,
            prediction_loss_only=True,
            remove_unused_columns=False,
            report_to="none",
            seed=7,
        ),
        train_dataset=train,
        eval_dataset=val,
        data_collator=collate,
    )
    print("before", json.dumps(trainer.evaluate()))
    trainer.train()
    model.save_pretrained(args.out)
    tokenizer.save_pretrained(args.out)
    print("best", trainer.state.best_model_checkpoint, trainer.state.best_metric)


if __name__ == "__main__":
    main()
