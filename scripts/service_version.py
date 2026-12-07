import argparse
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
SERVICES = {item["id"]: item for item in json.loads((ROOT / "ci/services.json").read_text())}
VERSION_PATTERN = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?")


def parse_version(value):
    match = VERSION_PATTERN.fullmatch(value)
    if match is None or len(value) > 64:
        raise ValueError("Use MAJOR.MINOR.PATCH with an optional prerelease suffix, without build metadata")
    numbers = tuple(int(component) for component in match.groups()[:3])
    if any(component > 65534 for component in numbers):
        raise ValueError("Version components must fit .NET assembly version fields (0..65534)")
    prerelease = match.group(4)
    identifiers = () if prerelease is None else tuple(prerelease.split("."))
    if any(identifier.isdecimal() and len(identifier) > 1 and identifier.startswith("0") for identifier in identifiers):
        raise ValueError("Numeric prerelease identifiers cannot have leading zeros")
    return numbers, identifiers


def precedence(value):
    numbers, identifiers = parse_version(value)
    return numbers, not identifiers, tuple((0, int(identifier)) if identifier.isdecimal()
                                          else (1, identifier) for identifier in identifiers)


def read_version(directory):
    target = Path(directory) / "Version.props"
    root = ET.parse(target).getroot()
    versions = root.findall("./PropertyGroup/Version")
    if len(versions) != 1 or versions[0].text is None:
        raise ValueError(f"Expected one Version property in {target}")
    value = versions[0].text.strip()
    parse_version(value)
    return value


def update_version(directory, value):
    parse_version(value)
    target = Path(directory) / "Version.props"
    current = read_version(directory)
    if precedence(value) <= precedence(current):
        raise ValueError("The new release version must be greater than the current version")
    content = target.read_text(encoding="utf-8")
    updated, count = re.subn(r"(<Version>)[^<]*(</Version>)",
                             lambda match: match.group(1) + value + match.group(2), content)
    if count != 1:
        raise ValueError("Cannot update an ambiguous Version property")
    target.write_text(updated, encoding="utf-8", newline="\n")
    return current


def main():
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest="command", required=True)
    show = commands.add_parser("show")
    selection = show.add_mutually_exclusive_group(required=True)
    selection.add_argument("--service", choices=SERVICES)
    selection.add_argument("--all", action="store_true")
    bump = commands.add_parser("bump")
    bump.add_argument("--service", required=True, choices=SERVICES)
    bump.add_argument("--part", required=True, choices=["major", "minor", "patch"])
    assign = commands.add_parser("set")
    assign.add_argument("--service", required=True, choices=SERVICES)
    assign.add_argument("--version", required=True)
    options = parser.parse_args()
    if options.command == "show":
        if options.all:
            print(json.dumps({name: read_version(ROOT / service["path"])
                              for name, service in SERVICES.items()}, indent=2))
        else:
            print(read_version(ROOT / SERVICES[options.service]["path"]))
        return
    directory = ROOT / SERVICES[options.service]["path"]
    current = read_version(directory)
    if options.command == "bump":
        numbers = list(parse_version(current)[0])
        position = ["major", "minor", "patch"].index(options.part)
        numbers[position] += 1
        numbers[position + 1:] = [0] * (2 - position)
        value = ".".join(str(component) for component in numbers)
    else:
        value = options.version
    update_version(directory, value)
    print(json.dumps({"service": options.service, "previous": current, "version": value}))


if __name__ == "__main__":
    main()
