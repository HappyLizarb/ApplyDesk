"""Role-specific seniority remains a preference, never a qualification."""

import unittest

from applydesk.profile import empty_profile, profile_with_defaults, validate_profile


class RolePreferenceTests(unittest.TestCase):
    def profile(self):
        """Keep distinct desired levels for two unrelated fictional role families."""
        profile = empty_profile()
        profile["identity"].update(legal_name="Example Applicant", email="example@example.test")
        profile["confirmed"] = True
        profile["industries"] = [{"name": "Publishing", "years": "2", "levels": ["Entry level", "Associate"]},
                                 {"name": "Museum operations", "years": "8", "levels": ["Senior", "Principal"]}]
        return profile

    def test_role_levels_round_trip_without_becoming_qualification_facts(self):
        """Sought levels stay with their role and never become facts about experience."""
        source = self.profile()
        saved = validate_profile(source, empty_profile())
        self.assertEqual(saved["industries"], source["industries"])
        self.assertEqual(saved["preferences"]["levels"], ["Entry level", "Associate", "Senior", "Principal"])
        self.assertEqual(profile_with_defaults(saved), saved)
        industry_facts = [row["text"] for row in saved["facts"] if row["kind"] == "industries"]
        self.assertEqual(industry_facts, ["name: Publishing; years: 2", "name: Museum operations; years: 8"])

    def test_each_row_requires_a_bounded_list_of_plain_level_names(self):
        """Malformed choices cannot be coerced into silently discarded role preferences."""
        for invalid in ["Senior", None, [{"level": "Senior"}], ["Senior"] * 201]:
            source = self.profile()
            source["industries"][0]["levels"] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_profile(source, empty_profile())
        source = self.profile()
        source["industries"][0]["levels"] = ["Associate", "Associate", ""]
        self.assertEqual(validate_profile(source, empty_profile())["industries"][0]["levels"], ["Associate"])


if __name__ == "__main__":
    unittest.main()
