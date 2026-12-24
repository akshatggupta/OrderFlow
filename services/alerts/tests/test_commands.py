"""What the commands refuse before they touch the database, and how the table looks."""

import pytest
from click.testing import CliRunner

from orderflow.alerts.commands import _table, alerts


@pytest.mark.parametrize(
    ("args", "problem"),
    [
        (("BTC", "price_over", "1"), "is not one of 'price_above'"),
        (("BTC", "price_above", "0"), "must be a number above 0"),
        (("BTC", "price_above", "nan"), "must be a number above 0"),
        (("BTC", "price_above", "inf"), "must be a number above 0"),
        (("BTC", "price_above", "a lot"), "is not a valid float"),
        (("BTC", "price_above", "1", "--window", "60"), "pct_move needs --window"),
        (("BTC", "pct_move", "2"), "pct_move needs --window"),
        (("BTC", "pct_move", "2", "--window", "0"), "is not in the range"),
        (("BTC", "price_above", "1", "--cooldown", "-1"), "is not in the range"),
        (("BTC.*", "price_above", "1"), "Not a valid NATS subject token: 'BTC.*'"),
        (("BTC", "price_above", "1", "--exchange", "a b"), "Not a valid NATS subject token: 'a b'"),
    ],
)
def test_a_wrong_rule_is_refused(args, problem):
    result = CliRunner().invoke(alerts, ["add", *args])

    assert result.exit_code == 2
    assert problem in result.output


@pytest.mark.parametrize("rule_id", ["0", "x", str(2**63)])
def test_an_impossible_id_is_refused(rule_id):
    assert CliRunner().invoke(alerts, ["remove", rule_id]).exit_code == 2


def test_the_table_lines_up():
    rows = [
        ("1", "enabled", "deribit", "BTC-PERPETUAL", "price_above 50000", "300 s"),
        ("12", "disabled", "deribit", "SOL", "pct_move 2%, 60 s", "0 s"),
    ]

    assert _table(rows).splitlines() == [
        "ID  STATUS    EXCHANGE  SYMBOL         RULE               COOLDOWN",
        "1   enabled   deribit   BTC-PERPETUAL  price_above 50000  300 s",
        "12  disabled  deribit   SOL            pct_move 2%, 60 s  0 s",
    ]
