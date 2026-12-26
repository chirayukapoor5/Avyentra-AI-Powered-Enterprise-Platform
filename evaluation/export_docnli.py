"""Export the pinned DeBERTa-v3-small DocNLI checkpoint to a CPU FP32 graph."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import shutil

from evaluation.fetch_models import get_file


REPOSITORY = "MoritzLaurer/DeBERTa-v3-small-mnli-fever-docnli-ling-2c"
REVISION = "c67a6672ff0fd8ffd5417ccf84a8f1c951dee93f"
FILES = {
    "config.json": "5f3f6b6da52b80671f6ee1cfbb8d4d73ba070d63e879dfbbbf5cb7824308dec9",
    "tokenizer_config.json": "632fc0959cd706f7b013dcd8488c34f9fee998ac464f0104c2356bab5746f7f3",
    "added_tokens.json": "cd0141b19e809eb963a8f8244fad72530233f729e1f6960d281e1fbb3537b2fb",
    "special_tokens_map.json": "fcfbeb4e25cd37fb5b8030406394253b245230fd3b552750092bab7d24d827da",
    "spm.model": "c679fbf93643d19aab7ee10c0b99e460bdbc02fedf34b92b05af343b4af586fd",
    "model.safetensors": "05a534709abd197a72cc3fa4bf83a026d295c319c88b819d109cb7202c865c02",
}
ARTIFACTS = ("model.onnx", "config.json", "tokenizer.json")
OPSET = 17


def sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def export(source, output):
    import numpy as np
    import onnx
    import onnxruntime as ort
    import torch
    import transformers
    from tokenizers import Tokenizer
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    torch.set_num_threads(2)
    tokenizer = AutoTokenizer.from_pretrained(source, local_files_only=True, use_fast=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        source, local_files_only=True, use_safetensors=True, torch_dtype=torch.float32,
    ).eval()

    class Logits(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.encoder = model

        def forward(self, input_ids, attention_mask):
            return self.encoder(input_ids=input_ids, attention_mask=attention_mask).logits

    wrapper = Logits().eval()
    sample = tokenizer(["A dog sits at the door."], ["An animal is sitting."], return_tensors="pt")
    graph = output / "model.onnx"
    dynamic = {0: "batch", 1: "sequence"}
    with torch.inference_mode():
        torch.onnx.export(
            wrapper, (sample["input_ids"], sample["attention_mask"]), graph,
            input_names=["input_ids", "attention_mask"], output_names=["logits"],
            dynamic_axes={"input_ids": dynamic, "attention_mask": dynamic, "logits": {0: "batch"}},
            opset_version=OPSET, dynamo=False,
        )
    tokenizer.save_pretrained(output)
    shutil.copyfile(source / "config.json", output / "config.json")
    onnx.checker.check_model(graph)
    options = ort.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(str(graph), sess_options=options, providers=["CPUExecutionProvider"])
    exported_tokenizer = Tokenizer.from_file(str(output / "tokenizer.json"))
    exported_tokenizer.enable_padding()
    batches = [
        [("Rain starts after noon.", "Rain begins in the morning.")],
        [("The museum allows bicycles outside.", "Can I bring a bicycle indoors?"),
         ("The office closes at five on Fridays. Otherwise, employees can stay later.", "The office closes at five on Fridays.")],
    ]
    delta = 0.0
    for batch in batches:
        inputs = tokenizer([p for p, _ in batch], [h for _, h in batch], padding=True, return_tensors="pt")
        encoded = exported_tokenizer.encode_batch(batch)
        feed = {"input_ids": np.asarray([item.ids for item in encoded], dtype=np.int64),
                "attention_mask": np.asarray([item.attention_mask for item in encoded], dtype=np.int64)}
        with torch.inference_mode():
            expected = wrapper(inputs["input_ids"], inputs["attention_mask"]).numpy()
        observed = session.run(["logits"], feed)[0]
        assert observed.dtype == np.float32 and observed.shape == (len(batch), 2)
        np.testing.assert_allclose(observed, expected, rtol=1e-4, atol=1e-4)
        delta = max(delta, float(np.max(np.abs(observed - expected))))
    return {"repository": REPOSITORY, "revision": REVISION, "source_sha256": FILES,
            "artifacts": {name: {"sha256": sha256(output / name), "bytes": (output / name).stat().st_size}
                          for name in ARTIFACTS},
            "export": {"precision": "FP32", "opset": OPSET, "torch": torch.__version__, "onnx": onnx.__version__,
                       "transformers": transformers.__version__, "onnxruntime": ort.__version__,
                       "parity_max_abs_logit_difference": delta}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    args.source.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        get_file(f"https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}", args.source / name, digest)
    args.out.mkdir(parents=True, exist_ok=True)
    manifest = export(args.source, args.out)
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
