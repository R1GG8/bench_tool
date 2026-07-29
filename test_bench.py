import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from pathlib import Path
import httpx

from bench import (
    HostStats,
    is_valid_url,
    get_hosts_from_file,
    parse_hosts,
    generate_report,
    benchmark_host,
    async_main,
)


class TestBenchToolAsync(unittest.IsolatedAsyncioTestCase):
    def test_is_valid_url(self):
        """Проверка валидации различных URL."""
        self.assertTrue(is_valid_url("https://ya.ru"))
        self.assertTrue(is_valid_url("http://google.com/path"))
        self.assertTrue(is_valid_url("http://localhost:8000"))
        self.assertTrue(is_valid_url("http://127.0.0.1:8080"))
        self.assertFalse(is_valid_url("invalid_url"))
        self.assertFalse(is_valid_url("ftp://example.com"))

    def test_get_hosts_from_file_success(self):
        """Чтение файла с фильтрацией пустых строк и комментариев (#)."""
        file = Path("test_hosts.txt")
        file.write_text(
            "https://ya.ru\n# комментарий\nhttp://google.com\n\n", encoding="utf-8"
        )
        self.addCleanup(lambda: file.unlink(missing_ok=True))

        hosts = get_hosts_from_file(file)
        self.assertEqual(hosts, ["https://ya.ru", "http://google.com"])

    def test_parse_hosts_from_string(self):
        """Парсинг строки аргумента -H."""
        args = MagicMock(hosts="https://ya.ru, http://google.com", file=None)
        hosts = parse_hosts(args)
        self.assertEqual(hosts, ["https://ya.ru", "http://google.com"])

    async def test_benchmark_host_success(self):
        """Успешный асинхронный замер (200 OK)."""
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_client.get.return_value = mock_response

        import asyncio

        semaphore = asyncio.Semaphore(5)

        stats = await benchmark_host(
            mock_client, "https://ya.ru", count=2, semaphore=semaphore
        )

        self.assertEqual(stats.success, 2)
        self.assertEqual(stats.failed, 0)
        self.assertEqual(stats.errors, 0)
        self.assertEqual(len(stats.times), 2)

    async def test_benchmark_host_failed_status(self):
        """Обработка статусов 4xx/5xx (Failed)."""
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_response = MagicMock()
        mock_response.status_code = 500
        mock_client.get.return_value = mock_response

        import asyncio

        semaphore = asyncio.Semaphore(5)

        stats = await benchmark_host(
            mock_client, "https://ya.ru", count=1, semaphore=semaphore
        )

        self.assertEqual(stats.success, 0)
        self.assertEqual(stats.failed, 1)

    async def test_benchmark_host_network_error(self):
        """Обработка сетевых ошибок (httpx.RequestError)."""
        mock_client = AsyncMock(spec=httpx.AsyncClient)
        mock_client.get.side_effect = httpx.RequestError("Connection timeout")

        import asyncio

        semaphore = asyncio.Semaphore(5)

        stats = await benchmark_host(
            mock_client, "https://ya.ru", count=1, semaphore=semaphore
        )

        self.assertEqual(stats.errors, 1)
        self.assertEqual(len(stats.times), 0)

    def test_generate_report(self):
        """Форматирование итогового текстового отчета."""
        stats = HostStats(host="https://ya.ru", success=1)
        stats.times = [0.1234]
        report = generate_report([stats])

        self.assertIn("Host: https://ya.ru", report)
        self.assertIn("Min: 0.1234s", report)

    @patch("httpx.AsyncClient")
    async def test_async_main_full_flow(self, mock_async_client_cls):
        """Проверка асинхронного запуска всего CLI через async_main()."""
        mock_client_instance = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_client_instance.get.return_value = mock_response
        mock_async_client_cls.return_value.__aenter__.return_value = (
            mock_client_instance
        )

        test_args = ["bench_oop.py", "-H", "https://ya.ru", "-C", "1"]
        with patch("sys.argv", test_args):
            await async_main()

        mock_client_instance.get.assert_called_with("https://ya.ru")


if __name__ == "__main__":
    unittest.main()
