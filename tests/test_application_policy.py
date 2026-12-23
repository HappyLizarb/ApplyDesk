"""A run records the saved search defaults only for a confirmed profile."""

import unittest
from applydesk.application_policy import search_scope


class ApplicationPolicyTests(unittest.TestCase):
    """Saved defaults become a run's recorded scope only for a confirmed profile."""

    def test_blank_saved_defaults_do_not_block_confirmed_profile(self):
        """The active conversation can supply a role even without saved category or level tags."""
        profile = {"confirmed": True, "industries": [], "preferences": {"levels": []}}
        self.assertEqual(search_scope(profile, ["Anywhere"]),
                         {"industries": [], "levels": [], "locations": ["Anywhere"], "role_preferences": []})
        with self.assertRaisesRegex(ValueError, "Confirm your profile"):
            search_scope({**profile, "confirmed": False}, ["Anywhere"])


if __name__ == "__main__":
    unittest.main()
