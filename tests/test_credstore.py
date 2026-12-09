import yaml

from sanae import credstore as C


class DictStore:
    def __init__(self):
        self.d = {}

    def get(self, n):
        return self.d.get(n)

    def put(self, n, v):
        self.d[n] = v

    def delete(self, n):
        self.d.pop(n, None)


SAMPLE = """# Sanae's private values
canvas:
  ics_url: "https://canvas.example.edu/feeds/calendars/user_AbC123.ics"   # from Canvas
email:
  smtp_user: "me@gmail.com"
  app_password: "abcd efgh ijkl mnop"
gmail:
  personal:
    address: me@gmail.com
    app_password: qrst uvwx yzab cdef
  university:
    address: me@asu.edu
    app_password: "xxxx xxxx xxxx xxxx"     # placeholder: stays visible
"""


def test_secrets_move_to_the_store_and_read_back(tmp_path):
    f = tmp_path / "secrets.yaml"
    f.write_text(SAMPLE, encoding="utf-8")
    s = DictStore()
    before = yaml.safe_load(SAMPLE)
    moved = C.migrate(f, s)
    assert sorted(moved) == ["canvas.ics_url", "email.app_password", "gmail.personal.app_password"]
    text = f.read_text(encoding="utf-8")
    assert "abcd efgh" not in text and "qrst" not in text and "AbC123" not in text
    assert "# from Canvas" in text and "xxxx xxxx" in text and "me@gmail.com" in text     # the rest stays
    assert C.resolve(yaml.safe_load(text), s) == before
    assert C.migrate(f, s) == []                                    # nothing left to move
    f.write_text(text.replace("smtp_user", "smtp_user") + "  # new\n".replace("# new", ""), encoding="utf-8")
    assert C.restore(f, s) == 3 and yaml.safe_load(f.read_text(encoding="utf-8")) == before


def test_the_phone_token_moves_out_of_its_file(tmp_path):
    s, f = DictStore(), tmp_path / "phone_token.txt"
    f.write_text("t" * 43, encoding="utf-8")
    assert C.phone_token(f, s, lambda: "new" * 10) == "t" * 43 and not f.exists() and s.get("phone_token") == "t" * 43
    assert C.phone_token(f, s, lambda: "new" * 10) == "t" * 43
    s.delete("phone_token")
    assert C.phone_token(f, s, lambda: "n" * 43) == "n" * 43        # deleted (privacy tab): a new one
