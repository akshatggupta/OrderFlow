"""The `orderflow alerts` commands, which manage the rules."""

import click


@click.group()
def alerts() -> None:
    """Manage the alert rules."""
