import sys


def run() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--import-worker":  # a CAD import for an open window, no GUI here
        from basicam.import_worker import worker_main

        return worker_main(sys.argv[2])
    if len(sys.argv) == 3 and sys.argv[1] == "--self-test":  # check an installed build without a window
        from basicam.self_test import run as self_test

        return self_test(sys.argv[2])
    from basicam.app import main

    return main()


if __name__ == "__main__":
    raise SystemExit(run())
