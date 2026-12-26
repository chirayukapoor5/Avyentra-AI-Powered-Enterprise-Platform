"""Download pinned CPU models for the optional benchmark methods."""

import argparse
from hashlib import file_digest, sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import urlopen


NLI_REPOSITORY = "MoritzLaurer/DeBERTa-v3-xsmall-mnli-fever-anli-ling-binary"
NLI_REVISION = "b80e2b3219194b8685948dedfb73d594ed088732"
NLI_TOKENIZER = ("tokenizer.json", "tokenizer.json", "05402ffae6dd382a8491b1d29bfc139bec5d332662e86a026f433ce54c25c202")
NLI_CONFIG = ("config.json", "config.json", "568aff30490850aebc333551cd40ca9255d2ad755616dbe69f37031a5a4ddfd8")


MODELS = {
    "tinyroberta": (
        "onnx-community/tinyroberta-squad2-ONNX", "7c9f69b7e6228375169a4553bcfa6639152e3a69",
        [
            ("tokenizer.json", "tokenizer.json", "7b62d797c95d1563d3467f48daad0eca3e150f2d587e7e687b557c9ef1b25473"),
            ("onnx/model_quantized.onnx", "model.onnx", "4db70e7a019e32bf652fb9d30a5c24d18b6949fae2f1dd00d9fe6d43052b77cd"),
        ],
    ),
    "minilm": (
        "sentence-transformers/all-MiniLM-L6-v2", "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
        [
            ("tokenizer.json", "tokenizer.json", "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
            ("onnx/model_quint8_avx2.onnx", "model.onnx", "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21"),
        ],
    ),
    "reranker": (
        "cross-encoder/ms-marco-MiniLM-L6-v2", "233902d25c440f23af6f7d6e94d2946bac0bee0a",
        [
            ("tokenizer.json", "tokenizer.json", "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"),
            ("onnx/model_quint8_avx2.onnx", "model.onnx", "c80a8b34256ea453093d612e3ac48d3d965a0c0a48c7906709af8b8e28461bf9"),
        ],
    ),
    "qnli-roberta": (
        "cross-encoder/qnli-distilroberta-base", "7dd04ee0a6040c06fb381ad7edcb8585f4d937fd",
        [
            ("tokenizer.json", "tokenizer.json", "727009a8214ddfa5af1deedf1006d4d06e8e51e54aa5f03566263d4e19bfcdce"),
            ("onnx/model_quint8_avx2.onnx", "model.onnx", "7037afc2d93bfabb15637a98f0a183eab8c3064dfd2b62d286d6f38a149cefe1"),
        ],
    ),
    "qnli-electra": (
        "cross-encoder/qnli-electra-base", "c7dea87c98b2269a935686c31336e97e837cbbeb",
        [
            ("tokenizer.json", "tokenizer.json", "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66"),
            ("onnx/model_quint8_avx2.onnx", "model.onnx", "06b08fd2c1eaca66567ce68a9086f40e8784f5bc77de113ac90aa89e24f0ea16"),
        ],
    ),
    "nli-deberta-xsmall": (
        NLI_REPOSITORY, NLI_REVISION,
        [NLI_TOKENIZER, NLI_CONFIG,
         ("onnx/model_quantized.onnx", "model.onnx", "7a2d2f5608a8ee0a8a098d6efe4f9f14a14e210c4994cf7ec45110b423287ef9")],
    ),
    "nli-deberta-xsmall-fp32": (
        NLI_REPOSITORY, NLI_REVISION,
        [NLI_TOKENIZER, NLI_CONFIG,
         ("onnx/model.onnx", "model.onnx", "7a0a3d4e02a3775a182177b42380b61da65bc632c76fb5795b25ba28c22e7066")],
    ),
    "smollm2": (
        "HuggingFaceTB/SmolLM2-360M-Instruct-GGUF", "593b5a2e04c8f3e4ee880263f93e0bd2901ad47f",
        [
            ("smollm2-360m-instruct-q8_0.gguf", "smollm2-360m-instruct-q8_0.gguf",
             "48ab3034d0dd401fbc721eb1df3217902fee7dab9078992d66431f09b7750201"),
        ],
    ),
    "granite350m": (
        "ibm-granite/granite-4.0-350m-GGUF", "e9eb7109c8415b16669bb0a2207c151babc4d18a",
        [
            ("granite-4.0-350m-Q4_K_M.gguf", "granite-4.0-350m-Q4_K_M.gguf",
             "771c588a49607f274a2bba3185733607ebe6f74b996ab90e2d6bee0d98bcec52"),
        ],
    ),
    "qwen35": (
        "unsloth/Qwen3.5-0.8B-GGUF", "6ab461498e2023f6e3c1baea90a8f0fe38ab64d0",
        [
            ("Qwen3.5-0.8B-Q4_K_M.gguf", "Qwen3.5-0.8B-Q4_K_M.gguf",
             "bd258782e35f7f458f8aced1adc053e6e92e89bc735ba3be89d38a06121dc517"),
        ],
    ),
}
LOCAL_COMPARE = ("smollm2", "granite350m", "qwen35")
VERIFIERS = ("qnli-roberta", "qnli-electra")
NLI_MODELS = ("nli-deberta-xsmall", "nli-deberta-xsmall-fp32")


def get_file(url: str, target: Path, expected: str):
    if target.is_file():
        with target.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() == expected:
                return
        raise ValueError(f"{target} exists with different contents. Choose another destination.")
    temporary = None
    try:
        with urlopen(url, timeout=60) as response, NamedTemporaryFile(dir=target.parent, delete=False) as output:
            temporary = Path(output.name)
            digest = sha256()
            while data := response.read(1024 * 1024):
                digest.update(data)
                output.write(data)
        if digest.hexdigest() != expected:
            raise ValueError(f"Hash mismatch for {target.name}.")
        temporary.replace(target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path(".workspace/models"))
    parser.add_argument("--with-llm", action="store_true", help="Also download the 386 MB local model.")
    parser.add_argument("--compare-llms", action="store_true", help="Download all three selectors (about 1.16 GB).")
    parser.add_argument("--with-reader", action="store_true", help="Also download the local extractive reader.")
    parser.add_argument("--with-verifiers", action="store_true", help="Also download the two QNLI verifiers.")
    parser.add_argument("--with-nli", action="store_true", help="Also download the 87 MB quantized NLI model.")
    parser.add_argument("--with-nli-fp32", action="store_true", help="Also download the 284 MB FP32 NLI model.")
    args = parser.parse_args()
    for model, (repository, revision, files) in MODELS.items():
        if model == "tinyroberta" and not args.with_reader:
            continue
        if model in VERIFIERS and not args.with_verifiers:
            continue
        if model == NLI_MODELS[0] and not args.with_nli or model == NLI_MODELS[1] and not args.with_nli_fp32:
            continue
        if model in LOCAL_COMPARE and not (args.compare_llms or model == "smollm2" and args.with_llm):
            continue
        folder = args.out / model
        folder.mkdir(parents=True, exist_ok=True)
        for remote, local, digest in files:
            get_file(f"https://huggingface.co/{repository}/resolve/{revision}/{remote}", folder / local, digest)
        print(f"Verified {model} in {folder}")


if __name__ == "__main__":
    main()
