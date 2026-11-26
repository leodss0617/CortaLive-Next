"""Manual, isolated synthetic-image benchmark; never starts the publisher worker."""
import json

from publisher_local.local_multimodal import benchmark_synthetic


def main():
    print(json.dumps(benchmark_synthetic(), ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    main()
