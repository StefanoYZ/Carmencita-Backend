from argparse import ArgumentParser
import json

from app.core.green_benchmark import benchmark
from app.core.recovery import record_report


def main():
    parser = ArgumentParser(description="Synthetic local packing A/B benchmark; no business database or remote API.")
    parser.add_argument("--repetitions", type=int, default=30)
    parser.add_argument("--groups", type=int, default=360)
    parser.add_argument("--packages", type=int, default=24)
    parser.add_argument("--memory-repetitions", type=int, default=3)
    args = parser.parse_args()
    try:
        report = benchmark(repetitions=args.repetitions, groups=args.groups, packages=args.packages,
                           memory_repetitions=args.memory_repetitions)
        path = record_report(report)
    except Exception:
        raise SystemExit("No se completó una comparación válida; no se afirma una mejora.") from None
    print(json.dumps(report))
    print(f"Private benchmark report: {path}")


if __name__ == "__main__":
    main()
