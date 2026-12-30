"""Pure offline checks; exit 2 means structurally valid but experiment blocked."""
import argparse
import json
from pathlib import Path
from ramfs import inspect_archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--kernel-config', type=Path, required=True)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    report = inspect_archive(args.archive.read_bytes(), args.kernel_config.read_text(encoding='utf-8'))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print('Archive static checks: PASS')
    print('Experiment readiness: BLOCKED')
    print(json.dumps(report['kernel'], indent=2))
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
