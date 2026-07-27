import argparse
import asyncio
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
import httpx


@dataclass
class HostStats:
    """Хранение и авторасчет статистики по хосту."""

    host: str
    success: int = 0
    failed: int = 0
    errors: int = 0
    times: list[float] = field(default_factory=list)

    def add_success(self, duration: float):
        self.success += 1
        self.times.append(duration)

    def add_failed(self, duration: float):
        self.failed += 1
        self.times.append(duration)

    def add_error(self):
        self.errors += 1

    @property
    def min_time(self) -> float:
        return min(self.times) if self.times else 0.0

    @property
    def max_time(self) -> float:
        return max(self.times) if self.times else 0.0

    @property
    def avg_time(self) -> float:
        return sum(self.times) / len(self.times) if self.times else 0.0


def is_valid_url(url: str) -> bool:
    """Проверка правильности формата HTTP/HTTPS URL."""
    pattern = r"^https?://[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}(/.*)?$"
    return re.match(pattern, url) is not None


def get_hosts_from_file(filepath: Path) -> list[str]:
    """Чтение и очистка списка хостов из файла."""
    if not filepath.is_file():
        raise FileNotFoundError(f"Файл '{filepath}' не найден")

    hosts = []
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            url = line.strip()
            if url and not url.startswith("#"):
                hosts.append(url)
    return hosts


def parse_hosts(args) -> list[str]:
    """Парсинг и валидация хостов."""
    if args.hosts:
        hosts = [h.strip() for h in args.hosts.split(",") if h.strip()]
    else:
        hosts = get_hosts_from_file(args.file)

    if not hosts:
        raise ValueError("Список хостов пуст")

    for host in hosts:
        if not is_valid_url(host):
            raise ValueError(
                f"Некорректный формат URL: '{host}'. Валидный пример: https://example.com"
            )

    return hosts


async def benchmark_host(
    client: httpx.AsyncClient,
    host: str,
    count: int,
    semaphore: asyncio.Semaphore,
) -> HostStats:
    """Запуск серии асинхронных замеров к одному хосту с ограничением семафора."""
    stats = HostStats(host=host)

    async with semaphore:
        for _ in range(count):
            start = time.perf_counter()
            try:
                response = await client.get(host)
                duration = time.perf_counter() - start

                if 200 <= response.status_code < 400:
                    stats.add_success(duration)
                else:
                    stats.add_failed(duration)

            except httpx.RequestError:
                stats.add_error()
            except Exception as e:
                print(f"\nНепредвиденная ошибка при запросе к {host}: {e}")
                stats.add_error()

    return stats


def generate_report(results: list[HostStats]) -> str:
    """Форматирование и сборка текстового отчета."""
    lines = []
    for i, stats in enumerate(results, 1):
        lines.extend(
            [
                "-" * 40,
                f"{i} Host",
                f"Host: {stats.host}",
                f"Success: {stats.success}",
                f"Failed: {stats.failed}",
                f"Errors: {stats.errors}",
                f"Min: {stats.min_time:.4f}s",
                f"Max: {stats.max_time:.4f}s",
                f"Avg: {stats.avg_time:.4f}s",
            ]
        )
    return "\n".join(lines)


async def async_main():
    parser = argparse.ArgumentParser(
        description="Асинхронное тестирование доступности серверов по HTTP."
    )

    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("-H", "--hosts", type=str, help="Хосты через запятую")
    group.add_argument(
        "-F", "--file", type=Path, help="Путь до файла со входными данными"
    )
    parser.add_argument("-O", "--output", type=Path, help="Путь до файла вывода")
    parser.add_argument(
        "-C", "--count", type=int, default=1, help="Количество запросов на хост"
    )
    parser.add_argument(
        "-P",
        "--concurrency",
        type=int,
        default=5,
        help="Максимальное количество параллельных хостов (default: 5)",
    )

    args = parser.parse_args()

    if args.count <= 0:
        print("Ошибка: Параметр --count должен быть больше 0")
        return

    if args.concurrency <= 0:
        print("Ошибка: Параметр --concurrency должен быть больше 0")
        return

    try:
        hosts_list = parse_hosts(args)
    except (FileNotFoundError, ValueError) as e:
        print(f"Ошибка: {e}")
        return

    print(
        f"Запуск асинхронного тестирования {len(hosts_list)} хост(ов), "
        f"по {args.count} запросу(ов) на каждый (параллельность: {args.concurrency})...\n"
    )

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    semaphore = asyncio.Semaphore(args.concurrency)

    async with httpx.AsyncClient(headers=headers, timeout=5.0) as client:
        tasks = [
            benchmark_host(client, host, args.count, semaphore) for host in hosts_list
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)

    valid_results = [r for r in results if isinstance(r, HostStats)]

    report = generate_report(valid_results)

    if args.output:
        try:
            args.output.write_text(report + "\n", encoding="utf-8")
            print(f"Отчет успешно сохранен в файл: {args.output}")
        except Exception as e:
            print(f"Ошибка записи файла: {e}")
    else:
        print(report)


def main():
    try:
        asyncio.run(async_main())
    except KeyboardInterrupt:
        print("\nТестирование прервано пользователем.")
        sys.exit(0)


if __name__ == "__main__":
    main()
