"""Caption translation with NLLB-200 (distilled 600M) — fully offline.

Timing is preserved: translation happens per caption page (word group), and
translated words are spread proportionally across the original page window.
"""

from __future__ import annotations

import gc

from app.config import get_settings
from app.core.logging import get_logger
from app.pipeline.captions.themes import CaptionTheme
from app.pipeline.ingest.importers import ProgressFn
from app.pipeline.schemas import CaptionWord

logger = get_logger(__name__)

# BCP-47-ish UI codes → NLLB FLORES-200 codes.
LANGUAGES: dict[str, str] = {
    "es": "spa_Latn",
    "pt": "por_Latn",
    "fr": "fra_Latn",
    "de": "deu_Latn",
    "it": "ita_Latn",
    "hi": "hin_Deva",
    "ar": "arb_Arab",
    "zh": "zho_Hans",
    "ja": "jpn_Jpan",
    "ko": "kor_Hang",
    "ru": "rus_Cyrl",
    "tr": "tur_Latn",
    "id": "ind_Latn",
    "nl": "nld_Latn",
    "en": "eng_Latn",
}


class NllbTranslator:
    def __init__(self) -> None:
        self._model = None
        self._tokenizer = None

    def _load(self):
        if self._model is not None:
            return
        from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

        settings = get_settings()
        repo = settings.models.translator.model
        local = settings.models_dir / repo.split("/")[-1]
        source = str(local) if local.exists() else repo
        self._tokenizer = AutoTokenizer.from_pretrained(source)
        self._model = AutoModelForSeq2SeqLM.from_pretrained(source)

    def translate_text(self, text: str, src: str, dst: str) -> str:
        self._load()
        import torch

        src_code = LANGUAGES.get(src, "eng_Latn")
        dst_code = LANGUAGES.get(dst)
        if dst_code is None:
            raise ValueError(f"unsupported target language '{dst}'")

        self._tokenizer.src_lang = src_code
        inputs = self._tokenizer(text, return_tensors="pt", truncation=True, max_length=512)
        with torch.no_grad():
            tokens = self._model.generate(
                **inputs,
                forced_bos_token_id=self._tokenizer.convert_tokens_to_ids(dst_code),
                max_length=512,
            )
        return self._tokenizer.batch_decode(tokens, skip_special_tokens=True)[0]

    def translate_captions(
        self,
        words: list[CaptionWord],
        src: str,
        dst: str,
        theme: CaptionTheme,
        progress: ProgressFn,
    ) -> list[CaptionWord]:
        from app.pipeline.captions.ass_writer import group_words

        pages = group_words(words, theme.max_words_per_line)
        out: list[CaptionWord] = []
        for i, page in enumerate(pages):
            text = " ".join(w.w.strip() for w in page)
            translated = self.translate_text(text, src, dst)
            new_tokens = translated.split()
            if not new_tokens:
                continue
            start, end = page[0].s, page[-1].e
            span = max(end - start, 0.05)
            per = span / len(new_tokens)
            for j, token in enumerate(new_tokens):
                out.append(
                    CaptionWord(
                        w=token,
                        s=round(start + j * per, 3),
                        e=round(start + (j + 1) * per, 3),
                        speaker=page[0].speaker,
                    )
                )
            progress((i + 1) / len(pages), f"translating {i + 1}/{len(pages)}")
        return out

    def unload(self) -> None:
        self._model = self._tokenizer = None
        gc.collect()
