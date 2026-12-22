"""Інтерфейс командного рядка. Команди import, seed і report зʼявляться на 2-й день."""

import argparse
from importlib.metadata import version


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="trainlog", description="Планувальник і журнал тренувань")
    parser.add_argument("--version", action="version", version=f"%(prog)s {version('trainlog')}")
    parser.parse_args(argv)
    parser.print_help()


if __name__ == "__main__":
    main()
