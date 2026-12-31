"""Tests for the runtime config that moves hardcoded searches to YAML."""

import os
import tempfile
import unittest
from pathlib import Path

import yaml

from job_harbor.run_config import (
    CONFIG_PATH_ENV,
    DEFAULT_CONFIG,
    DEFAULT_ENABLED,
    SOURCE_ORDER,
    ensure_config,
    load_config,
    save_default_config,
)
from job_harbor.scrapers.jooble import NON_TECH_TITLE_WORDS, SEARCH_QUERIES
from job_harbor.scrapers.linkedin import QUERIES, TECH_KEYWORDS


class RunConfigTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.dir = Path(self.temp_dir.name)
        self.previous_env = os.environ.pop(CONFIG_PATH_ENV, None)

    def tearDown(self):
        os.environ.pop(CONFIG_PATH_ENV, None)
        if self.previous_env is not None:
            os.environ[CONFIG_PATH_ENV] = self.previous_env
        self.temp_dir.cleanup()

    def _write(self, data: dict) -> Path:
        path = self.dir / "config.yaml"
        path.write_text(yaml.dump(data, allow_unicode=True), encoding="utf-8")
        return path

    def test_defaults_match_frozen_behavior(self):
        config = load_config(self.dir / "missing.yaml")

        self.assertEqual(DEFAULT_ENABLED, list(config["sources"]["enabled"]))
        self.assertEqual(
            QUERIES,
            [tuple(pair) for pair in config["sources"]["linkedin"]["queries"]],
        )
        self.assertEqual(
            TECH_KEYWORDS, config["sources"]["linkedin"]["title_keywords"]
        )
        self.assertEqual(SEARCH_QUERIES, config["sources"]["jooble"]["queries"])
        self.assertEqual(
            NON_TECH_TITLE_WORDS,
            config["sources"]["jooble"]["exclude_title_words"],
        )
        self.assertEqual([], config["sources"]["bne"]["queries"])
        self.assertIsNone(config["sources"]["bne"]["region"])
        self.assertEqual([], config["sources"]["computrabajo"]["queries"])
        self.assertEqual(20, config["sources"]["limit"])
        self.assertEqual(30, config["preferences"]["min_match_score"])

    def test_partial_override_keeps_other_defaults(self):
        path = self._write(
            {
                "sources": {
                    "jooble": {
                        "queries": ["tecnólogo médico"],
                        "exclude_title_words": [],
                    }
                }
            }
        )
        config = load_config(path)

        self.assertEqual(["tecnólogo médico"], config["sources"]["jooble"]["queries"])
        self.assertEqual([], config["sources"]["jooble"]["exclude_title_words"])
        self.assertEqual(
            QUERIES,
            [tuple(pair) for pair in config["sources"]["linkedin"]["queries"]],
        )
        self.assertEqual(20, config["sources"]["limit"])
        self.assertEqual(30, config["preferences"]["min_match_score"])

    def test_unknown_source_is_rejected(self):
        path = self._write({"sources": {"enabled": ["remotive", "indeed"]}})

        with self.assertRaises(ValueError):
            load_config(path)

    def test_chiletrabajos_is_opt_in(self):
        config = load_config(self.dir / "missing.yaml")

        self.assertIn("chiletrabajos", SOURCE_ORDER)
        self.assertNotIn("chiletrabajos", config["sources"]["enabled"])

    def test_chilean_sources_are_opt_in(self):
        config = load_config(self.dir / "missing.yaml")

        for name in ("bne", "computrabajo"):
            self.assertIn(name, SOURCE_ORDER)
            self.assertNotIn(name, DEFAULT_ENABLED)
            self.assertNotIn(name, config["sources"]["enabled"])

    def test_bne_requires_queries_when_enabled(self):
        path = self._write({"sources": {"enabled": ["bne"]}})

        with self.assertRaises(ValueError):
            load_config(path)

    def test_computrabajo_requires_queries_when_enabled(self):
        path = self._write({"sources": {"enabled": ["computrabajo"]}})

        with self.assertRaises(ValueError):
            load_config(path)

    def test_bne_queries_and_region_are_kept(self):
        path = self._write(
            {
                "sources": {
                    "enabled": ["bne"],
                    "bne": {"queries": ["vendedor"], "region": 375},
                }
            }
        )
        config = load_config(path)

        self.assertEqual(["vendedor"], config["sources"]["bne"]["queries"])
        self.assertEqual(375, config["sources"]["bne"]["region"])

    def test_bne_region_must_be_an_integer(self):
        path = self._write(
            {
                "sources": {
                    "enabled": ["bne"],
                    "bne": {"queries": ["vendedor"], "region": "valparaiso"},
                }
            }
        )

        with self.assertRaises(ValueError):
            load_config(path)

    def test_chiletrabajos_region_must_be_an_integer(self):
        path = self._write(
            {
                "sources": {
                    "enabled": ["chiletrabajos"],
                    "chiletrabajos": {
                        "queries": ["vendedor"],
                        "region": "valparaiso",
                    },
                }
            }
        )

        with self.assertRaises(ValueError):
            load_config(path)

    def test_computrabajo_queries_are_kept(self):
        path = self._write(
            {
                "sources": {
                    "enabled": ["computrabajo"],
                    "computrabajo": {"queries": ["vendedor"]},
                }
            }
        )
        config = load_config(path)

        self.assertEqual(
            ["vendedor"], config["sources"]["computrabajo"]["queries"]
        )

    def test_chiletrabajos_requires_queries_when_enabled(self):
        path = self._write({"sources": {"enabled": ["chiletrabajos"]}})

        with self.assertRaises(ValueError):
            load_config(path)

    def test_chiletrabajos_queries_and_region_are_kept(self):
        path = self._write(
            {
                "sources": {
                    "enabled": ["chiletrabajos"],
                    "chiletrabajos": {"queries": ["vendedora"], "region": 1014},
                }
            }
        )
        config = load_config(path)

        self.assertEqual(["vendedora"], config["sources"]["chiletrabajos"]["queries"])
        self.assertEqual(1014, config["sources"]["chiletrabajos"]["region"])

    def test_chiletrabajos_title_keywords_are_kept(self):
        path = self._write(
            {
                "sources": {
                    "enabled": ["chiletrabajos"],
                    "chiletrabajos": {
                        "queries": ["tecnólogo médico"],
                        "title_keywords": ["tecnólogo", "citodiagnóstico"],
                    },
                }
            }
        )
        config = load_config(path)

        self.assertEqual(
            ["tecnólogo", "citodiagnóstico"],
            config["sources"]["chiletrabajos"]["title_keywords"],
        )

    def test_chiletrabajos_title_keywords_must_be_a_list(self):
        path = self._write(
            {
                "sources": {
                    "enabled": ["chiletrabajos"],
                    "chiletrabajos": {
                        "queries": ["tecnólogo médico"],
                        "title_keywords": "tecnólogo",
                    },
                }
            }
        )

        with self.assertRaises(ValueError):
            load_config(path)

    def test_missing_env_path_fails_loudly(self):
        os.environ[CONFIG_PATH_ENV] = str(self.dir / "nope.yaml")

        with self.assertRaises(FileNotFoundError):
            load_config()

    def test_ensure_config_rejects_missing_env_path(self):
        os.environ[CONFIG_PATH_ENV] = str(self.dir / "nope.yaml")

        with self.assertRaises(FileNotFoundError):
            ensure_config()

    def test_ensure_config_creates_default_file(self):
        from unittest.mock import patch

        target = self.dir / "config.yaml"
        with patch("job_harbor.run_config.DEFAULT_CONFIG_PATH", target):
            path = ensure_config()

        self.assertEqual(target, path)
        self.assertEqual(DEFAULT_CONFIG, load_config(path))

    def test_env_path_is_used(self):
        path = self._write({"preferences": {"min_match_score": 55}})
        os.environ[CONFIG_PATH_ENV] = str(path)

        self.assertEqual(55, load_config()["preferences"]["min_match_score"])

    def test_save_default_config_roundtrips(self):
        path = self.dir / "config.yaml"

        save_default_config(path)

        self.assertEqual(DEFAULT_CONFIG, load_config(path))


if __name__ == "__main__":
    unittest.main()
