from orderflow.recorder.gaps import GapTracker

PATIENCE = 120


def track(*messages, subject="s"):
    """Each message is (run_id, seq), all at time 0."""
    tracker = GapTracker(PATIENCE)
    for run_id, seq in messages:
        tracker.saved(subject, run_id, seq, now=0)
    return tracker


def missing(tracker, now=PATIENCE):
    return [(gap.run_id, gap.first, gap.last, gap.missing) for gap in tracker.confirmed(now)]


def test_consecutive_numbers_have_no_gap():
    assert missing(track((1, 1), (1, 2), (1, 3))) == []


def test_starting_in_the_middle_of_a_run_is_not_a_gap():
    assert missing(track((1, 500), (1, 501))) == []


def test_a_gap_counts_once_and_only_after_the_wait():
    tracker = track((1, 1), (1, 5))

    assert missing(tracker, now=PATIENCE - 1) == []
    assert missing(tracker) == [(1, 2, 4, 3)]
    assert missing(tracker) == []


def test_messages_that_arrive_late_close_the_gap():
    assert missing(track((1, 1), (1, 4), (1, 2), (1, 3))) == []


def test_a_late_message_that_arrives_twice_fills_one_place():
    assert missing(track((1, 1), (1, 4), (1, 2), (1, 2))) == [(1, 2, 3, 1)]


def test_a_batch_delivered_again_changes_nothing():
    assert missing(track((1, 1), (1, 2), (1, 3), (1, 1), (1, 2), (1, 3), (1, 4))) == []


def test_a_new_run_starts_at_one():
    assert missing(track((1, 7), (2, 1), (2, 2))) == []
    assert missing(track((1, 7), (2, 3))) == [(2, 1, 2, 2)]


def test_an_old_run_delivered_again_after_a_restart_is_not_a_gap():
    assert missing(track((2, 50), (1, 90), (1, 95), (2, 51))) == []


def test_a_late_message_of_another_run_or_subject_does_not_close_a_gap():
    tracker = track((2, 1), (2, 3), (1, 2))
    tracker.saved("other", 2, 1, now=0)
    tracker.saved("other", 2, 2, now=0)

    assert missing(tracker) == [(2, 2, 2, 1)]


def test_a_huge_jump_costs_no_memory():
    assert missing(track((1, 1), (1, 2**63 - 1))) == [(1, 2, 2**63 - 2, 2**63 - 3)]
