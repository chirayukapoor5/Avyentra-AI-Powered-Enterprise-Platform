from collections import OrderedDict
from pathlib import Path
from threading import Lock


class OnnxEncoder:
    """CPU inference using a pinned Sentence Transformers ONNX export."""

    def __init__(self, path: str | Path):
        import numpy as np
        import onnxruntime as ort
        from tokenizers import Tokenizer

        path = Path(path)
        self.np = np
        self.tokenizer = Tokenizer.from_file(str(path / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=256)
        self.tokenizer.enable_padding()
        options = ort.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(path / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.inputs = {item.name for item in self.session.get_inputs()}

    def predict(self, texts):
        encoded = self.tokenizer.encode_batch(texts)
        arrays = {
            "input_ids": self.np.asarray([item.ids for item in encoded], dtype=self.np.int64),
            "attention_mask": self.np.asarray([item.attention_mask for item in encoded], dtype=self.np.int64),
            "token_type_ids": self.np.asarray([item.type_ids for item in encoded], dtype=self.np.int64),
        }
        output = self.session.run(None, {key: arrays[key] for key in self.inputs})[0]
        return output, arrays["attention_mask"]


class MiniLM(OnnxEncoder):
    def __init__(self, path: str | Path):
        super().__init__(path)
        self.lock = Lock()
        self.cache = OrderedDict()

    def vectors(self, texts: list[str]):
        hidden, mask = self.predict(texts)
        pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1)[:, None]
        norms = self.np.linalg.norm(pooled, axis=1, keepdims=True)
        return (pooled / self.np.maximum(norms, 1e-12)).astype(self.np.float32)

    def documents(self, texts: list[str]):
        with self.lock:
            missing = list(dict.fromkeys(text for text in texts if text not in self.cache))
            for start in range(0, len(missing), 16):
                batch = missing[start:start + 16]
                self.cache.update(zip(batch, self.vectors(batch), strict=True))
            result = self.np.stack([self.cache[text] for text in texts])
            for text in set(texts):
                self.cache.move_to_end(text)
            while len(self.cache) > 1024:
                self.cache.popitem(last=False)
            return result

    def query(self, text: str):
        return self.vectors([text])[0]


class CrossEncoder(OnnxEncoder):
    def scores(self, query: str, texts: list[str]) -> list[float]:
        output, _ = self.predict([(query, text) for text in texts])
        return output.reshape(-1).tolist()
