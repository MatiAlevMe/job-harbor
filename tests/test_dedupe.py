import unittest

from job_harbor.matcher.dedupe import canonical_url, dedupe_jobs, job_key
from job_harbor.model import Job


def _job(title="Backend Engineer", company="Acme", location="Remote", **overrides):
    values = {
        "title": title,
        "company": company,
        "location": location,
    }
    values.update(overrides)
    return Job(**values)


class CanonicalUrlTest(unittest.TestCase):
    def test_strips_tracking_params_and_fragment(self):
        url = (
            "https://cl.linkedin.com/jobs/view/123"
            "?position=2&pageNum=5&refId=x&trackingId=y#frag"
        )

        self.assertEqual(
            canonical_url(url), "https://cl.linkedin.com/jobs/view/123"
        )

    def test_keeps_meaningful_query_and_lowercases_host(self):
        url = "HTTPS://Jobs.Example.COM/apply/?utm_source=x&gh_jid=42"

        self.assertEqual(
            canonical_url(url),
            "https://jobs.example.com/apply?gh_jid=42",
        )

    def test_handles_empty_url(self):
        self.assertEqual(canonical_url(""), "")


class JobKeyTest(unittest.TestCase):
    def test_key_normalizes_case_accents_and_punctuation(self):
        left = _job(
            title="Backend Engineer",
            company="Acme, Inc.",
            location="Viña del Mar",
        )
        right = _job(
            title="  backend   engineer ",
            company="ACME INC",
            location="Vina del Mar",
        )

        self.assertEqual(job_key(left), job_key(right))

    def test_key_changes_with_company_title_or_location(self):
        base = _job()

        self.assertNotEqual(job_key(base), job_key(_job(company="Globex")))
        self.assertNotEqual(job_key(base), job_key(_job(title="Data Engineer")))
        self.assertNotEqual(job_key(base), job_key(_job(location="Valparaíso")))

    def test_key_ignores_url(self):
        left = _job(url="https://example.com/a?utm_source=x")
        right = _job(url="https://example.com/b")

        self.assertEqual(job_key(left), job_key(right))


class DedupeTest(unittest.TestCase):
    def test_merges_rows_and_keeps_richest_description(self):
        short = _job(
            description="Descripción corta",
            source="linkedin",
            requirements=["Python"],
        )
        rich = _job(
            description="Descripción mucho más completa con requisitos y contexto",
            source="getonboard",
            requirements=["SQL"],
        )

        result = dedupe_jobs([short, rich])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].description, rich.description)
        self.assertEqual(result[0].source, "getonboard+linkedin")
        self.assertEqual(result[0].requirements, ["Python", "SQL"])

    def test_keeps_richest_description_regardless_of_order(self):
        rich = _job(
            description="Descripción mucho más completa con requisitos y contexto",
            source="getonboard",
        )
        short = _job(description="Descripción corta", source="linkedin")

        result = dedupe_jobs([rich, short])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].description, rich.description)
        self.assertEqual(result[0].source, "getonboard+linkedin")

    def test_fills_missing_metadata_from_duplicate(self):
        primary = _job(remote=False)
        duplicate = _job(
            remote=True,
            salary_range="USD 2000 - 3000",
            posted_date="2026-11-30",
        )

        result = dedupe_jobs([primary, duplicate])

        self.assertEqual(len(result), 1)
        self.assertTrue(result[0].remote)
        self.assertEqual(result[0].salary_range, "USD 2000 - 3000")
        self.assertEqual(result[0].posted_date, "2026-11-30")

    def test_merges_same_job_from_different_urls(self):
        first = _job(url="https://example.com/a?utm_source=linkedin")
        second = _job(url="https://example.com/b")

        result = dedupe_jobs([first, second])

        self.assertEqual(len(result), 1)

    def test_merged_job_uses_canonical_url(self):
        first = _job(
            url="https://example.com/a?utm_source=linkedin&trackingId=x"
        )
        second = _job(url="https://example.com/a?refId=y")

        result = dedupe_jobs([first, second])

        self.assertEqual(len(result), 1)
        self.assertEqual(result[0].url, "https://example.com/a")

    def test_does_not_merge_different_jobs(self):
        jobs = [
            _job(),
            _job(company="Globex"),
            _job(title="Data Engineer"),
            _job(location="Valparaíso"),
        ]

        result = dedupe_jobs(jobs)

        self.assertEqual(len(result), 4)

    def test_preserves_first_seen_order(self):
        first = _job(title="A", company="One")
        second = _job(title="B", company="Two")
        duplicate = _job(title="A", company="One", description="descripción larga")

        result = dedupe_jobs([first, second, duplicate])

        self.assertEqual([job.title for job in result], ["A", "B"])
        self.assertEqual(result[0].description, "descripción larga")


if __name__ == "__main__":
    unittest.main()
