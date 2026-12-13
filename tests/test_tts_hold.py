"""Her voice waits while she walks over to you on her own screen (tts.Hold), never longer than 8 s."""
from sanae.tts import Hold


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_hold_waits_until_released_and_is_capped():
    c = Clock()
    h = Hold(clock=c, sleep=c.sleep)
    h.wait()
    assert c.t == 100.0                         # nothing asked: no wait
    h.set(2)
    h.wait()
    assert 101.9 < c.t < 102.2
    h.set(500)                                  # the page can't hold her voice forever
    start = c.t
    h.wait()
    assert c.t - start <= Hold.MAX_S + 0.1
    h.set(3)
    h.set(0)                                    # she arrived: go now
    start = c.t
    h.wait()
    assert c.t == start
