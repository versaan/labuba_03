import argparse
import sys

from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn

from .errors import CatalogError
from .errors import CorruptedFileError
from .models import Book
from .repository import ReadOnlyCatalogView
from .repository import UndoableBookCatalog
from .storage import load_catalog
from .storage import save_catalog


class CatalogArgumentParser(argparse.ArgumentParser):
    """ArgumentParser that raises CatalogError on CLI syntax/argument errors."""

    def error(self, message: str) -> NoReturn:
        raise CatalogError(f"CLI error: {message}")


def build_parser() -> CatalogArgumentParser:
    """Create and configure the CLI argument parser."""
    parser = CatalogArgumentParser(
        prog="catalog",
        description="CLI pipeline for testing and working with BookCatalog.",
    )
    parser.add_argument(
        "--file",
        type=Path,
        default=Path("catalog_data.json"),
        help="Path to JSON catalog file (default: catalog_data.json).",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    seed_parser = subparsers.add_parser(
        "seed",
        help="Create sample books and save them to --file.",
    )
    seed_parser.add_argument(
        "--force",
        action="store_true",
        help="Overwrite --file if it already exists.",
    )

    subparsers.add_parser(
        "list",
        help="Print all books in the catalog via ReadOnlyCatalogView.",
    )

    find_parser = subparsers.add_parser(
        "find",
        help="Search books by name substring (case-insensitive) and/or category.",
    )
    find_parser.add_argument(
        "--name",
        type=str,
        default=None,
        help="Substring to search in book names.",
    )
    find_parser.add_argument(
        "--category",
        type=str,
        default=None,
        help="Exact category name to filter by.",
    )

    subparsers.add_parser(
        "undo-demo",
        help="Run an interactive-like check of add, remove, and undo.",
    )

    return parser


def _sample_books() -> list[Book]:
    return [
        Book("1", "Clean Code", "Craft", 2008, "Robert Martin", "978-0132350884"),
        Book("2", "Dune", "Sci-Fi", 1965, "Frank Herbert", "978-0441172719"),
        Book("3", "Refactoring", "Craft", 2018, "Martin Fowler", "978-0134757599", edition=2),
    ]


def _load_or_empty(path: Path) -> UndoableBookCatalog:
    if not path.exists():
        return UndoableBookCatalog()
    books = load_catalog(path)
    return UndoableBookCatalog(books)


def main(argv: Sequence[str] | None = None) -> int:
    """Main CLI entry point."""
    parser = build_parser()

    try:
        args = parser.parse_args(argv)

        if args.command == "seed":
            if args.file.exists() and not args.force:
                raise CatalogError(f"File '{args.file}' already exists. Use --force to overwrite.")
            books = _sample_books()
            save_catalog(args.file, books)
            sys.stdout.write(f"Saved {len(books)} books to '{args.file}'.\n")
            return 0

        catalog = _load_or_empty(args.file)
        view = ReadOnlyCatalogView(catalog)

        if args.command == "list":
            if len(view) == 0:
                sys.stdout.write("Catalog is empty.\n")
                return 0
            for book in view:
                sys.stdout.write(
                    f"[{book.item_id}] {book.name} — {book.author} "
                    f"({book.category}, {book.year}, ed. {book.edition})\n"
                )
            return 0

        if args.command == "find":
            if args.name is None and args.category is None:
                raise CatalogError("Specify at least --name or --category for 'find'.")

            results = list(view)
            if args.category is not None:
                by_cat = {b.item_id for b in view.find_by_category(args.category)}
                results = [b for b in results if b.item_id in by_cat]
            if args.name is not None:
                by_name = {b.item_id for b in view.find_by_name(args.name)}
                results = [b for b in results if b.item_id in by_name]

            if not results:
                sys.stdout.write("No matching books found.\n")
                return 0
            for book in results:
                sys.stdout.write(f"[{book.item_id}] {book.name} ({book.category}, {book.year})\n")
            return 0

        if args.command == "undo-demo":
            demo_book = Book("99", "Temporary Draft", "Debug", 2024, "Tester", "978-0000000099")
            sys.stdout.write(f"Initial count: {len(view)}\n")
            catalog.add(demo_book)
            sys.stdout.write(f"After add('99'): {len(view)}\n")
            catalog.remove("99")
            sys.stdout.write(f"After remove('99'): {len(view)}\n")
            catalog.undo()
            sys.stdout.write(f"After undo() of remove: {len(view)} ('99' in view: {'99' in view})\n")
            catalog.undo()
            sys.stdout.write(f"After undo() of add: {len(view)} ('99' in view: {'99' in view})\n")
            return 0

    except CorruptedFileError as error:
        sys.stderr.write(f"Storage Error: {error}\n")
        return 2
    except CatalogError as error:
        sys.stderr.write(f"Error: {error}\n")
        return 2
    except OSError as error:
        sys.stderr.write(f"OS Error: {error}\n")
        return 2

    return 0


if __name__ == "__main__":
    sys.exit(main())
