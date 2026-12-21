"""Synthetic, token-exact, unique prompts (D9).

Semantics don't matter for hardware measurement, so prompts are random token
sequences of an exact length under the model's tokenizer. Every request gets a
fresh sequence from its own seed, so no two requests share even a first token
by construction: prefix/prompt caching can't help, even if a cache is left on.

Text round-trips (decode -> encode) can change the token count, so we re-encode,
trim and retry until the count is exact.
"""
from __future__ import annotations

import random
from typing import Protocol


class Tok(Protocol):
    def encode(self, text: str) -> list[int]: ...
    def decode(self, ids: list[int]) -> str: ...
    vocab_size: int
    special_ids: set[int]


class HFTok:
    """Wraps a Hugging Face `tokenizers` tokenizer (all Qwen3 sizes share one)."""

    def __init__(self, repo: str):
        from tokenizers import Tokenizer

        self._t = Tokenizer.from_pretrained(repo)
        self.vocab_size = self._t.get_vocab_size(with_added_tokens=False)
        self.special_ids = {i for i in range(self._t.get_vocab_size(with_added_tokens=True))
                            if i >= self.vocab_size}

    def encode(self, text: str) -> list[int]:
        return self._t.encode(text, add_special_tokens=False).ids

    def decode(self, ids: list[int]) -> str:
        return self._t.decode(ids, skip_special_tokens=True)


def make_prompt(tok: Tok, n_tokens: int, seed: int, max_tries: int = 8) -> tuple[str, int]:
    """Return (text, exact_token_count). Count equals n_tokens unless retries ran out."""
    rng = random.Random(seed)
    ids = [rng.randrange(tok.vocab_size) for _ in range(n_tokens + 16)]
    ids = [i for i in ids if i not in tok.special_ids]
    best = ("", 0)
    for _ in range(max_tries):
        text = tok.decode(ids[:n_tokens])
        enc = tok.encode(text)
        if len(enc) == n_tokens:
            return text, n_tokens
        if len(enc) > n_tokens:
            ids = enc[:n_tokens]
        else:
            ids = enc + [rng.randrange(tok.vocab_size) for _ in range(n_tokens - len(enc) + 4)]
            ids = [i for i in ids if i not in tok.special_ids]
        best = (text, len(enc))
    return best


class PromptPool:
    """Pre-generates unique prompts for a block *outside* the measured window."""

    def __init__(self, tok: Tok, n_tokens: int, base_seed: int, size: int):
        self.tok, self.n, self.base_seed = tok, n_tokens, base_seed
        self._i = 0
        self._items = [make_prompt(tok, n_tokens, base_seed + k) for k in range(size)]
        self.inline_generated = 0

    def next(self) -> tuple[str, int]:
        if self._i < len(self._items):
            item = self._items[self._i]
        else:  # pool exhausted: generate inside the window, and count it
            item = make_prompt(self.tok, self.n, self.base_seed + self._i)
            self.inline_generated += 1
        self._i += 1
        return item
