"""Every suggestion the agent sees is at most two short points."""
from gateway.brief import MAX_POINT_CHARS, points, two_points


def test_one_sentence_stays_a_plain_line():
    assert two_points("Free-look is 30 days.") == "Free-look is 30 days."


def test_sentences_are_cut_to_two_bullets():
    assert two_points("One. Two! Three? Four.") == "• One.\n• Two!"


def test_hindi_full_stop_splits_sentences():
    assert points("पहला वाक्य। दूसरा वाक्य। तीसरा।") == ["पहला वाक्य।", "दूसरा वाक्य।"]


def test_lines_win_over_sentences_and_old_bullets_or_numbers_are_dropped():
    assert two_points("1. Check limit. Then retry.\n2. Try another app.\n3. Offer card.") == \
        "• Check limit. Then retry.\n• Try another app."
    assert two_points("- a\n* b") == "• a\n• b"


def test_long_points_are_clipped_on_a_word():
    out = points("word " * 100)[0]
    assert len(out) <= MAX_POINT_CHARS and out.endswith("…") and not out[:-1].endswith(" ")


def test_empty_text():
    assert two_points("") == "" and two_points("   \n ") == ""
