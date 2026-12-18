"""Speech-to-text engine: AI4Bharat IndicConformer 600M multilingual (22 Indian languages, ONNX, GPU).

    multi-rnnt   RNNT decoder: the more accurate one (default)
    multi-ctc    CTC decoder: faster; the one a domain language model / hotwords can steer later

Interface: transcribe(list of 16 kHz float32 arrays) -> list of text.

Not included: the per-language Marathi NeMo checkpoint (ai4bharat/indicconformer_stt_mr_hybrid_ctc_rnnt_large).
It uses AI4Bharat's multi-language tokenizer, which only their NeMo fork can load. It matters later
for fine-tuning (the 600M model is published only as ONNX, which cannot be trained).

The Hugging Face repo is gated: accept the terms on the model page once and put a read token on the
server (`hf auth login`).
"""
import importlib.util
import os

MODELS_DIR = os.environ.get(
    "CALLASR_MODELS", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")
)
MULTI_REPO = "ai4bharat/indic-conformer-600m-multilingual"

ENGINES = ("multi-rnnt", "multi-ctc")


class MultilingualEngine:
    def __init__(self, decoder: str, language: str = "mr"):
        import onnxruntime as ort
        import torch
        from huggingface_hub import snapshot_download

        self.torch = torch
        self.decoder, self.language = decoder, language
        # Load the CUDA/cuDNN libraries that pip installed, so ONNX Runtime runs on the GPU.
        ort.preload_dlls()
        # A plain folder, not the Hugging Face cache: ONNX Runtime refuses external weight files
        # reached through the cache's symlinks.
        local = os.path.join(MODELS_DIR, MULTI_REPO.split("/")[1])
        if not os.path.exists(os.path.join(local, "assets", "encoder.onnx")):  # first run: download (2.4 GB)
            snapshot_download(MULTI_REPO, local_dir=local)
        # The model's own from_pretrained() always re-downloads into the cache, so build it from its
        # code in the folder directly (what trust_remote_code would run anyway).
        spec = importlib.util.spec_from_file_location("indic_conformer_onnx", os.path.join(local, "model_onnx.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        # The model picks the GPU whenever torch sees one. CALLASR_ASR_DEVICE=cpu keeps this (large) model
        # on the CPU while speaker separation (small) still uses the GPU: the GPU is shared with other services.
        real = torch.cuda.is_available
        if os.environ.get("CALLASR_ASR_DEVICE", "auto").lower() == "cpu":
            torch.cuda.is_available = lambda: False
        try:
            self.model = module.IndicASRModel(module.IndicASRConfig(ts_folder=local))
        finally:
            torch.cuda.is_available = real

    def transcribe(self, segments: list) -> list:
        out = []
        with self.torch.inference_mode():
            for audio in segments:
                wav = self.torch.from_numpy(audio).unsqueeze(0)
                out.append(str(self.model(wav, self.language, self.decoder)).strip())
        return out


def load_engine(name: str):
    if name not in ENGINES:
        raise ValueError(f"unknown engine {name!r}; choose from {', '.join(ENGINES)}")
    return MultilingualEngine(name.split("-", 1)[1])
