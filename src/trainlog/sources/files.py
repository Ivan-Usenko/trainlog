"""Каталог експортів: пошук файлів і їх розбір — послідовно або в кількох процесах.

Структура каталогу: <root>/<email спортсмена>/<файли .gpx і .csv>.
"""

from collections.abc import Iterable, Iterator
from concurrent.futures import ProcessPoolExecutor
from itertools import batched
from pathlib import Path

from trainlog.errors import ParseError
from trainlog.services.ports import ParsedFile
from trainlog.sources.csv_export import parse_csv
from trainlog.sources.gpx import parse_gpx

SUPPORTED_SUFFIXES = frozenset({".gpx", ".csv"})


def discover(root: Path) -> Iterator[Path]:
    """Файли експорту по одному, у стабільному порядку.

    Генератор: у памʼяті щоразу лише вміст одного каталогу спортсмена.
    """
    if not root.is_dir():
        raise ParseError(f"import directory not found: {root}")
    for athlete_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        for path in sorted(athlete_dir.iterdir()):
            if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES:
                yield path


def parse_file(path: Path) -> ParsedFile:
    """Розбирає один файл і ніколи не кидає: помилки повертаються в ParsedFile.

    Функція верхнього рівня, бо її виконують дочірні процеси: їм обʼєкт
    функції передається за іменем модуля.
    """
    try:
        content = path.read_bytes()
    except OSError as exc:
        return ParsedFile(path, path.parent.name, errors=[f"cannot read file: {exc}"])
    return parse_content(path.name, path.parent.name, content)


def parse_content(name: str, owner: str, content: bytes) -> ParsedFile:
    """Розбирає вміст файлу за розширенням назви; помилки — у ParsedFile.

    Окремо від parse_file, бо файл, завантажений через API, на диск не пишеться.
    """
    path = Path(name)
    try:
        match path.suffix.lower():
            case ".gpx":
                return ParsedFile(path, owner, records=[parse_gpx(content)])
            case ".csv":
                records, errors = parse_csv(content)
                return ParsedFile(path, owner, records=records, errors=errors)
            case suffix:
                raise ParseError(f"unsupported file type: {suffix or 'none'}")
    except ParseError as exc:
        return ParsedFile(path, owner, errors=[str(exc)])


def parse_files(
    paths: Iterable[Path], workers: int = 1, chunk_size: int = 16
) -> Iterator[ParsedFile]:
    """Розібрані файли в тому самому порядку, що й шляхи.

    Розбір GPX — обчислення, тож паралелять його процеси, а не asyncio чи
    потоки (див. ADR-002). Шляхи подаються порціями, щоб не тримати в
    памʼяті весь каталог: Executor.map інакше одразу забрав би все.
    """
    if workers <= 1:
        yield from map(parse_file, paths)
        return
    with ProcessPoolExecutor(max_workers=workers) as pool:
        for portion in batched(paths, chunk_size * workers):
            yield from pool.map(parse_file, portion, chunksize=chunk_size)
