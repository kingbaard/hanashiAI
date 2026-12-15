"""Convert intfloat/multilingual-e5-small to GGUF for llama-server (ADR 041).

    python tools/convert_e5.py MODEL_DIR OUT.gguf [--llama-cpp ~/llama.cpp]

The model is a BERT network with an XLM-R (SentencePiece) tokenizer. llama.cpp's converter reads
that tokenizer only on its XLM-R path, which also drops ``pad_token_id + 1`` position embeddings
(right for XLM-R, wrong for this BERT). So: a copy of the config that names XLMRobertaModel, and
the position offset turned off. Run with the Python of llama.cpp's own environment (torch, gguf,
sentencepiece). Checked on 2026-12-15: cosine 1.0000 against the Transformers model on five
Japanese and English texts.
"""

from __future__ import annotations

import argparse
import json
import runpy
import sys
import tempfile
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("model_dir", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--llama-cpp", type=Path, default=Path.home() / "llama.cpp")
    args = parser.parse_args()
    src = args.model_dir.resolve()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for item in src.iterdir():
            if item.name != "config.json":
                (work / item.name).symlink_to(item)
        config = json.loads((src / "config.json").read_text())
        config["architectures"] = ["XLMRobertaModel"]
        config.pop("pad_token_id", None)
        (work / "config.json").write_text(json.dumps(config, indent=1))
        sys.path.insert(0, str(args.llama_cpp))
        from conversion import bert  # type: ignore[import-not-found]

        bert.XLMRobertaModel._xlmroberta_tokenizer_init = lambda self: setattr(self, "_position_offset", None)
        sys.argv = ["convert_hf_to_gguf.py", str(work), "--outtype", "f16", "--outfile", str(args.out)]
        runpy.run_path(str(args.llama_cpp / "convert_hf_to_gguf.py"), run_name="__main__")


if __name__ == "__main__":
    main()
