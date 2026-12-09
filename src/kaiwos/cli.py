import typer

app = typer.Typer(help="KAIwos – AI Agent hỗ trợ đấu thầu AWOS (VTD)")


@app.callback()
def main() -> None:
    """KAIwos CLI."""


@app.command()
def version() -> None:
    """In phiên bản."""
    from kaiwos import __version__
    typer.echo(__version__)


if __name__ == "__main__":
    app()
