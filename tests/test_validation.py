import unittest

from src.validation import derive_zone_name
from src.validation import positive_int
from src.validation import validate_cidrs
from src.validation import validate_db_instance_class
from src.validation import validate_hostname
from src.validation import validate_instance_name
from src.validation import validate_log_retention
from src.validation import validate_task_size


class ValidationTests(unittest.TestCase):
    def test_accepts_valid_hostname(self) -> None:
        self.assertEqual(validate_hostname("openhands.tritsch.org"), "openhands.tritsch.org")

    def test_rejects_invalid_hostnames(self) -> None:
        for value in ("", "-bad.tritsch.org", "openhands..org", "open hands.tritsch.org"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_hostname(value)

    def test_derives_zone_name(self) -> None:
        self.assertEqual(derive_zone_name("openhands.tritsch.org"), "tritsch.org")
        self.assertEqual(derive_zone_name("a.b.tritsch.email"), "tritsch.email")

    def test_derive_zone_name_requires_subdomain(self) -> None:
        with self.assertRaises(ValueError):
            derive_zone_name("tritsch.org")

    def test_validates_fargate_task_sizes(self) -> None:
        self.assertEqual(validate_task_size("2048", "4096"), ("2048", "4096"))
        self.assertEqual(validate_task_size("256", "512"), ("256", "512"))

    def test_rejects_invalid_fargate_task_sizes(self) -> None:
        with self.assertRaises(ValueError):
            validate_task_size("999", "2048")
        with self.assertRaises(ValueError):
            validate_task_size("256", "4096")

    def test_validates_db_instance_class(self) -> None:
        self.assertEqual(validate_db_instance_class("db.t4g.micro"), "db.t4g.micro")
        with self.assertRaises(ValueError):
            validate_db_instance_class("t4g.micro")

    def test_validates_log_retention(self) -> None:
        self.assertEqual(validate_log_retention(30), 30)
        with self.assertRaises(ValueError):
            validate_log_retention(31)

    def test_positive_int(self) -> None:
        self.assertEqual(positive_int("size", 20, 20), 20)
        with self.assertRaises(ValueError):
            positive_int("size", 19, 20)

    def test_validates_cidrs(self) -> None:
        self.assertEqual(validate_cidrs(["203.0.113.0/32"]), ["203.0.113.0/32"])
        self.assertEqual(
            validate_cidrs(["203.0.113.0/32", "198.51.100.0/24"]),
            ["203.0.113.0/32", "198.51.100.0/24"],
        )

    def test_rejects_empty_or_missing_cidrs(self) -> None:
        for value in (None, [], ""):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_cidrs(value)

    def test_rejects_invalid_cidr_entries(self) -> None:
        for value in (["not-a-cidr"], ["203.0.113.5/24"], ["0.0.0.0/0", "bad"]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_cidrs(value)

    def test_accepts_valid_instance_names(self) -> None:
        for value in ("openhands", "watchdog", "a", "a-b-c", "a1-2b"):
            self.assertEqual(validate_instance_name(value), value)

    def test_rejects_invalid_instance_names(self) -> None:
        for value in ("", "-bad", "bad-", "Bad", "has_underscore", "a" * 21):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_instance_name(value)


if __name__ == "__main__":
    unittest.main()
