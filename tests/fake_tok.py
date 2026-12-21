class FakeTok:
    """Whitespace 'tokenizer' over words w0..w999, matching fake_server's counting."""
    vocab_size = 1000
    special_ids = {0}

    def encode(self, text):
        return [int(w[1:]) for w in text.split()]

    def decode(self, ids):
        return " ".join(f"w{i}" for i in ids)
