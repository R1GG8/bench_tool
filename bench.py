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
    """Хранение и расчет статистики по хосту."""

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
    def min_time(self) -> float | None:
        return min(self.times) if self.times else None

    @property
    def max_time(self) -> float | None:
        return max(self.times) if self.times else None

    @property
    def avg_time(self) -> float | None:
        return sum(self.times) / len(self.times) if self.times else None


def is_valid_url(url: str) -> bool:
    """Проверка формата URL с поддержкой доменов, IP-адресов, localhost и портов."""
    pattern = r"^https?://(?:[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}|localhost|\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})(?::\d+)?(?:/.*)?$"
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
    """Запуск серии асинхронных замеров к одному хосту."""
    stats = HostStats(host=host)

    async with semaphore:
        for _ in range(count):
            start = time.perf_counter()
            try:
                response = await client.get(host)
                duration = time.perf_counter() - start

                # Ваша исходная классификация (2xx и 3xx — Успех, 4xx и 5xx — Ошибка)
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


def format_time(value: float | None) -> str:
    """Форматирование времени или вывод N/A при его отсутствии."""
    return f"{value:.4f}s" if value is not None else "N/A"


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
                f"Min: {format_time(stats.min_time)}",
                f"Max: {format_time(stats.max_time)}",
                f"Avg: {format_time(stats.avg_time)}",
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

    args = parser.parse_args()

    if args.count <= 0:
        print("Ошибка: Параметр --count должен быть больше 0")
        return

    try:
        hosts_list = parse_hosts(args)
    except (FileNotFoundError, ValueError) as e:
        print(f"Ошибка: {e}")
        return

    print(
        f"Запуск асинхронного тестирования {len(hosts_list)} хост(ов), "
        f"по {args.count} запросу(ов) на каждый...\n"
    )

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    semaphore = asyncio.Semaphore(10)

    # Клиент без принудительного следования редиректам (follow_redirects=False по умолчанию)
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
