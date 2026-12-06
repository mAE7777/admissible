"""Download the L3 base LM and export the retrieval embedder to int8 ONNX under models/l3/."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import torch
from huggingface_hub import snapshot_download
from onnxruntime.quantization import QuantType, quantize_dynamic
from transformers import AutoModel, AutoTokenizer

BASE_LM = "Qwen/Qwen2.5-0.5B-Instruct"
BASE_LM_REVISION = "7ae557604adf67be50417f59c2c2f167def9a775"
EMBEDDER = "BAAI/bge-small-en-v1.5"


def main(out: str = "models") -> None:
    l3 = Path(out) / "l3"
    snapshot_download(BASE_LM, revision=BASE_LM_REVISION, local_dir=l3 / "base",
                      allow_patterns=["*.json", "*.safetensors", "merges.txt", "vocab.json", "LICENSE"])
    emb = l3 / "embedder"
    emb.mkdir(parents=True, exist_ok=True)
    tok = AutoTokenizer.from_pretrained(EMBEDDER)
    model = AutoModel.from_pretrained(EMBEDDER).eval()
    x = tok(["a b c"], return_tensors="pt")
    fp32 = emb / "model.fp32.onnx"
    torch.onnx.export(model, (x["input_ids"], x["attention_mask"], x["token_type_ids"]), str(fp32),
                      input_names=["input_ids", "attention_mask", "token_type_ids"], output_names=["last_hidden_state"],
                      opset_version=17, dynamo=False,
                      dynamic_axes={k: {0: "b", 1: "t"} for k in ("input_ids", "attention_mask", "token_type_ids",
                                                                  "last_hidden_state")})
    quantize_dynamic(str(fp32), str(emb / "model.int8.onnx"), weight_type=QuantType.QInt8)
    fp32.unlink()
    tok.backend_tokenizer.save(str(emb / "tokenizer.json"))
    (emb / "config.json").write_text(json.dumps({"base_model": EMBEDDER, "pooling": "cls"}))


if __name__ == "__main__":
    main(*sys.argv[1:])
