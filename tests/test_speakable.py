"""Kokoro v1.0 skips words its lexicon lacks: numbers, times, codes and names are made sayable."""
from sanae.speakable import ExtraLexicon, number_words, ordinal_words, speakable, to_kokoro

KNOWN = {"your", "next", "class", "is", "at", "due", "friday", "c", "s", "e", "p", "m", "he", "ha",
         "well", "known", "the", "were", "wild", "mhm", "that's", "it", "o'clock", "nine", "manas",
         "and", "five", "hundred", "seventy-nine", "seventy", "two", "thirty", "eleven", "fifty-nine", "fifty"}
TOKENS = set("sɑnˈIʧɜɹʤʌwɔɾəbmzpɪjAOYW")


def test_numbers_and_ordinals():
    assert number_words(579) == "five hundred seventy-nine"
    assert number_words(7412) == "seven thousand four hundred twelve"
    assert [ordinal_words(n) for n in (1, 3, 21, 20, 100)] == ["first", "third", "twenty-first", "twentieth", "one hundredth"]


def test_times_codes_and_sounds_become_words_kokoro_knows():
    out, unknown = speakable("Hehe! Your next class is CSE 579 at 2:30, due Friday at 11:59 PM.", KNOWN)
    assert out == ("he he! Your next class is C S E five hundred seventy-nine at two thirty, "
                   "due Friday at eleven fifty-nine P M.")
    assert unknown == []


def test_money_percent_years_plurals_and_oclock():
    out, _ = speakable("$12.50, 40%, in 2026, the 1500s, the 90s, at 9:00", None)
    assert out == ("twelve dollars fifty cents, forty percent, in twenty twenty-six, the fifteen hundreds, "
                   "the nineties, at nine o'clock")


def test_contractions_stay_whole_and_unknown_names_are_reported():
    out, unknown = speakable("That's it, Priya and Manas, well-known.", KNOWN)
    assert out == "That's it, Priya and Manas, well known." and unknown == ["Priya"]


def test_ipa_to_kokoro_tokens_matches_the_lexicon_style():
    assert to_kokoro("sɑnˈaɪ", TOKENS) == "s ɑ n ˈ I"
    assert to_kokoro("tʃˈɜːtʃ", TOKENS) == "ʧ ˈ ɜ ɹ ʧ"          # church, as lexicon-us-en.txt has it
    assert to_kokoro("wˈɔːɾɚ", TOKENS) == "w ˈ ɔ ɾ ə ɹ"          # water


def test_extra_lexicon_is_written_and_read_back(tmp_path):
    lex = ExtraLexicon(tmp_path / "extra.txt", TOKENS, KNOWN)
    assert lex.add("Sanae", "sɑnˈaɪ") and not lex.add("Sanae")    # known now; no espeak call
    assert not lex.add("bad word!", "x")
    again = ExtraLexicon(tmp_path / "extra.txt", TOKENS, KNOWN)
    assert again.words == {"sanae": "s ɑ n ˈ I"} and again.has("SANAE")
