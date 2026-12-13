"""Inspect exported flow packages and replace entries without extracting the archive."""

import argparse
import json
import shutil
import sys
from contextlib import contextmanager
from copy import copy
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from legacy_flow import inspect_legacy


MAX_ENTRIES = 2_000
MAX_BYTES = 128 * 1024 * 1024


def checked_entries(archive):
    entries = archive.infolist()
    if not entries or len(entries) > MAX_ENTRIES:
        raise ValueError("Empty archive or too many entries.")
    if sum(entry.file_size for entry in entries) > MAX_BYTES:
        raise ValueError("Uncompressed archive exceeds 128 MiB.")

    seen = set()
    for entry in entries:
        name = entry.orig_filename
        parts = name.removesuffix("/").split("/")
        if (
            any(part in ("", ".", "..") for part in parts)
            or any(ch in "\\:" or ord(ch) < 32 for ch in name)
            or name != entry.filename
        ):
            raise ValueError(f"Invalid archive entry name: {name!r}")
        key = name.rstrip("/").casefold()
        if key in seen:
            raise ValueError(f"Duplicate or conflicting archive entry: {name!r}")
        if entry.flag_bits & 1:
            raise ValueError(f"Encrypted archive entry: {name!r}")
        seen.add(key)
    return entries


def verify_crc(archive):
    bad_entry = archive.testzip()
    if bad_entry is not None:
        raise BadZipFile(f"CRC check failed for {bad_entry!r}.")


def package_hint(entries):
    names = {entry.filename.casefold() for entry in entries if not entry.is_dir()}
    if "solution.xml" in names:
        return "dataverse-solution"
    if "manifest.json" in names and any(
        name.startswith("microsoft.flow/flows/") for name in names
    ):
        return "legacy-flow-package"
    return "unknown"


def reject_json_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


@contextmanager
def new_file(path):
    stream = path.open("x+b")
    try:
        with stream:
            yield stream
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def pack(archive, entries, output, replacements):
    files = {entry.filename: entry for entry in entries if not entry.is_dir()}
    patches = {}
    output_size = sum(entry.file_size for entry in entries)
    for name, local_path in replacements:
        if name not in files or name in patches:
            raise ValueError(f"Replacement must name a unique existing file: {name!r}")
        with Path(local_path).open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
        output_size += len(data) - files[name].file_size
        if len(data) > MAX_BYTES or output_size > MAX_BYTES:
            raise ValueError("Uncompressed output exceeds 128 MiB.")
        if name.lower().endswith(".json"):
            try:
                json.loads(data, parse_constant=reject_json_constant)
            except ValueError as error:
                raise ValueError(f"Invalid JSON replacement for {name!r}.") from error
        patches[name] = data

    with new_file(output) as stream:
        with ZipFile(stream, "w") as result:
            result.comment = archive.comment
            for entry in entries:
                name = entry.filename
                target = copy(entry)
                if name in patches:
                    result.writestr(target, patches[name])
                else:
                    with archive.open(entry) as source, result.open(target, "w") as dest:
                        shutil.copyfileobj(source, dest)
        with ZipFile(stream) as result:
            checked_entries(result)
            verify_crc(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect")
    inspect.add_argument("archive", type=Path)
    validate = commands.add_parser("validate", help="check legacy flow definitions and references")
    validate.add_argument("archive", type=Path)
    entry = commands.add_parser("copy-entry")
    entry.add_argument("archive", type=Path)
    entry.add_argument("entry")
    entry.add_argument("output", type=Path)
    build = commands.add_parser("pack")
    build.add_argument("archive", type=Path)
    build.add_argument("output", type=Path)
    build.add_argument("--replace", nargs=2, action="append", required=True,
                       metavar=("ENTRY", "FILE"))
    args = parser.parse_args()

    try:
        with ZipFile(args.archive) as archive:
            entries = checked_entries(archive)
            hint = package_hint(entries)
            if hint == "dataverse-solution":
                raise ValueError("Dataverse solution ZIPs are out of scope. Use a non-solution Package (.zip) export.")
            if args.command in ("inspect", "validate"):
                verify_crc(archive)
                report = {
                    "format_hint": hint,
                    "entries": [
                        {"name": item.filename, "size": item.file_size} for item in entries
                    ],
                }
                if hint == "legacy-flow-package":
                    files = {item.filename for item in entries if not item.is_dir()}
                    report["flows"], report["validation_errors"] = inspect_legacy(archive, files)
                if args.command == "validate":
                    if hint != "legacy-flow-package":
                        raise ValueError(f"Legacy flow validation is unavailable for format: {hint}.")
                    for error in report["validation_errors"]:
                        print(f"Error: {error}", file=sys.stderr)
                    return int(bool(report["validation_errors"]))
                print(json.dumps(report, indent=2))
            elif args.command == "copy-entry":
                info = archive.getinfo(args.entry)
                if info.is_dir():
                    raise ValueError("Choose a file entry.")
                with archive.open(info) as source, new_file(args.output) as output:
                    shutil.copyfileobj(source, output)
            else:
                verify_crc(archive)
                pack(archive, entries, args.output, args.replace)
    except (OSError, BadZipFile, KeyError, ValueError, RuntimeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
