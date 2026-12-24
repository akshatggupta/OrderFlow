"""Finds numbered messages that were never saved."""

from dataclasses import dataclass, field


@dataclass(slots=True)
class Gap:
    subject: str
    run_id: int
    first: int
    last: int
    found_at: float
    _arrived_late: set[int] = field(default_factory=set)

    @property
    def missing(self) -> int:
        return self.last - self.first + 1 - len(self._arrived_late)

    def fill(self, subject: str, run_id: int, seq: int) -> None:
        if (subject, run_id) == (self.subject, self.run_id) and self.first <= seq <= self.last:
            self._arrived_late.add(seq)


class GapTracker:
    """Follows `seq` per subject and run.

    A jump is not a loss yet: when the connection breaks, JetStream sends the messages that were
    under way again, after newer ones. A gap counts only if it is still open after `patience_s`.
    """

    def __init__(self, patience_s: float) -> None:
        self._patience_s = patience_s
        self._newest: dict[str, tuple[int, int]] = {}  # (run_id, seq); run_id grows with time
        self._open: list[Gap] = []

    def saved(self, subject: str, run_id: int, seq: int, now: float) -> None:
        newest = self._newest.get(subject)
        if newest is not None and (run_id, seq) <= newest:  # delivered late or twice
            for gap in self._open:
                gap.fill(subject, run_id, seq)
            return
        self._newest[subject] = (run_id, seq)
        if newest is None:
            return  # we may have started in the middle of a run
        expected = newest[1] + 1 if run_id == newest[0] else 1
        if seq > expected:
            self._open.append(Gap(subject, run_id, expected, seq - 1, now))

    def confirmed(self, now: float) -> list[Gap]:
        """The gaps that nothing filled in time. Each is returned once."""
        due = [gap for gap in self._open if now - gap.found_at >= self._patience_s]
        self._open = [gap for gap in self._open if now - gap.found_at < self._patience_s]
        return [gap for gap in due if gap.missing]
