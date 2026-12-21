from mtpj.synth import PromptPool, make_prompt
from tests.fake_tok import FakeTok


class LossyTok(FakeTok):
    """Round-trip merges pairs 'w1 w2' -> one token, to exercise the retry loop."""
    def encode(self, text):
        ids = super().encode(text)
        out, i = [], 0
        while i < len(ids):
            if ids[i] == 1 and i + 1 < len(ids) and ids[i + 1] == 2:
                out.append(999); i += 2
            else:
                out.append(ids[i]); i += 1
        return out


def test_exact_length_and_no_specials():
    t = FakeTok()
    text, n = make_prompt(t, 300, seed=7)
    assert n == 300 and len(t.encode(text)) == 300
    assert 0 not in t.encode(text)


def test_exact_length_with_lossy_roundtrip():
    t = LossyTok()
    t.vocab_size = 3  # force many 1,2 pairs
    t.special_ids = {0}
    text, n = make_prompt(t, 200, seed=1)
    assert len(t.encode(text)) == n == 200


def test_pool_prompts_unique_from_first_token():
    pool = PromptPool(FakeTok(), 64, base_seed=0, size=50)
    items = [pool.next()[0] for _ in range(60)]
    assert pool.inline_generated == 10
    firsts = [s.split()[:4] for s in items]
    assert len({tuple(f) for f in firsts}) == 60  # no shared 4-token prefix
