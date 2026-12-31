"""CLI for validating the local benchmark without starting an application."""

import argparse
import sys

from .dataset_loader import DatasetValidationError, PACKAGE_ROOT, load_dataset


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=PACKAGE_ROOT, help="directory containing datasets/ and fixtures/")
    args = parser.parse_args(argv)
    try:
        dataset = load_dataset(args.root)
    except DatasetValidationError as error:
        summary = error.summary
        errors = error.errors
    else:
        summary = dataset.summary()
        errors = ()
        print(f"Dataset {dataset.manifest.dataset_version} ({dataset.manifest.annotation_status})")

    print(f"Total cases: {summary.total_cases}")
    print("Categories:")
    for name, total in summary.category_counts.items():
        print(f"  {name}: {total}")
    print("Splits:")
    for name, total in summary.split_counts.items():
        print(f"  {name}: {total}")
    if errors:
        for error in errors:
            print(f"Error: {error}", file=sys.stderr)
        return 1
    print("Validation passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
