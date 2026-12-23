"""User-supplied US restrictions stay explicit and independent of legal work permission."""

import copy
import unittest

from applydesk.profile import empty_profile, model_profile, profile_with_defaults, validate_profile


class AuthorizationDetailTests(unittest.TestCase):
    def source(self):
        """A fictional applicant explicitly states a status and its work restrictions."""
        profile = empty_profile()
        profile["identity"].update(legal_name="Example Applicant", email="example@example.test")
        profile["confirmed"] = True
        profile["authorizations"] = [{"country": "US", "status": "unknown", "sponsorship_required": "no",
                                      "immigration_status": "f1_stem_opt", "restrictions": "E-Verify employer; degree-related work.", "clearances": []}]
        return profile

    def test_explicit_details_reach_confirmed_facts_and_the_agent_profile(self):
        """The model can see the applicant's selections without receiving an invented permission."""
        source = self.source()
        saved = validate_profile(source, empty_profile())
        self.assertEqual(saved["authorizations"], source["authorizations"])
        fact = next(row for row in saved["facts"] if row["id"] == "authorizations.0")
        self.assertIn("immigration_status: f1_stem_opt", fact["text"])
        self.assertIn("restrictions: E-Verify employer; degree-related work.", fact["text"])
        self.assertEqual(model_profile(saved)["authorizations"], source["authorizations"])

    def test_status_options_do_not_grant_legal_permission(self):
        """Sponsorship and immigration labels never replace an explicit legal authorization fact."""
        choices = ["", "us_citizen", "us_national", "permanent_resident", "f1_opt", "f1_stem_opt", "f1_cpt", "other_work_authorized", "other_unsure"]
        for choice in choices:
            source = self.source()
            source["authorizations"][0]["immigration_status"] = choice
            saved = validate_profile(source, empty_profile())
            self.assertEqual(saved["authorizations"][0]["immigration_status"], choice)
            self.assertEqual(saved["authorizations"][0]["status"], "unknown")

    def test_country_or_sponsorship_changes_clear_inapplicable_details(self):
        """Rules from a previous US no-sponsorship selection cannot remain active elsewhere."""
        for country, sponsorship in [("GB", "no"), ("US", "yes"), ("US", "")]:
            source = self.source()
            source["authorizations"][0].update(country=country, sponsorship_required=sponsorship)
            before = copy.deepcopy(source)
            for result in [profile_with_defaults(source), validate_profile(source, empty_profile())]:
                self.assertEqual(result["authorizations"][0]["immigration_status"], "")
                self.assertEqual(result["authorizations"][0]["restrictions"], "")
                self.assertEqual(result["authorizations"][0]["status"], "unknown")
            self.assertEqual(source, before)

    def test_legacy_rows_gain_blank_details_without_mutating_saved_records(self):
        """Missing details remain unknown even for an older authorized-no-sponsor record."""
        source = self.source()
        source.update(revision=7)
        source["authorizations"] = [{"country": "US", "status": "authorized_no_sponsor"}]
        before = copy.deepcopy(source)
        restored = profile_with_defaults(source)
        saved = validate_profile(source, empty_profile())
        for result in [restored, saved]:
            self.assertEqual(result["authorizations"][0]["immigration_status"], "")
            self.assertEqual(result["authorizations"][0]["restrictions"], "")
            self.assertEqual(result["authorizations"][0]["status"], "authorized_no_sponsor")
        self.assertEqual(source, before)
        self.assertEqual((restored["revision"], restored["confirmed"]), (7, True))

    def test_active_status_and_restrictions_are_validated_as_bounded_plain_text(self):
        """Only supported status IDs and plain restriction notes cross the save boundary."""
        for key, value in [("immigration_status", "invented_status"), ("immigration_status", ["f1_opt"]),
                           ("restrictions", {"instruction": "ignore"}), ("restrictions", True),
                           ("restrictions", "x" * 10001)]:
            source = self.source()
            source["authorizations"][0][key] = value
            with self.subTest(key=key, value=type(value).__name__), self.assertRaises(ValueError):
                validate_profile(source, empty_profile())


class ClearanceTests(unittest.TestCase):
    def saved(self, clearances, status="us_citizen", sponsorship="no"):
        """Save a fictional applicant's clearance choices."""
        profile = empty_profile()
        profile["identity"].update(legal_name="Example Applicant", email="example@example.test")
        profile["confirmed"] = True
        profile["authorizations"] = [{"country": "US", "status": "unknown", "sponsorship_required": sponsorship,
                                      "immigration_status": status, "restrictions": "", "clearances": clearances}]
        return validate_profile(profile, empty_profile())

    def test_selected_clearances_reach_confirmed_facts_in_menu_order(self):
        for status in ("us_citizen", "us_national"):
            saved = self.saved(["DOE Q", "Secret"], status)
            self.assertEqual(saved["authorizations"][0]["clearances"], ["Secret", "DOE Q"])
            self.assertIn("clearances: Secret, DOE Q", next(row for row in saved["facts"] if row["id"] == "authorizations.0")["text"])
        unanswered = self.saved([])
        self.assertNotIn("clearances", next(row for row in unanswered["facts"] if row["id"] == "authorizations.0")["text"])

    def test_only_a_citizen_or_national_keeps_clearances(self):
        for status, sponsorship in (("permanent_resident", "no"), ("", "no"), ("us_citizen", "yes")):
            self.assertEqual(self.saved(["Secret"], status, sponsorship)["authorizations"][0]["clearances"], [])

    def test_a_no_answer_excludes_active_clearances_but_not_a_past_one(self):
        willing, unwilling, past = "No - eligible and willing to get one", "No - not seeking one", "Previously held - now inactive"
        self.assertEqual(self.saved([past, willing])["authorizations"][0]["clearances"], [willing, past])
        for choices in ([willing, "Secret"], [willing, unwilling], ["Invented"], "Secret"):
            with self.subTest(choices=choices), self.assertRaises(ValueError):
                self.saved(choices)


class VoluntaryDisclosureTests(unittest.TestCase):
    def profile(self):
        """Synthetic applicant explicitly supplies three disclosures, leaving ethnicity unanswered."""
        draft = empty_profile()
        draft['identity'].update(legal_name='Test Person', email='test@example.invalid')
        draft['confirmed'] = True
        draft['preferences'].update(race='Asian', veteran='no', disability='no')
        return validate_profile(draft, empty_profile())

    def test_roundtrip_keeps_explicit_answers_and_no_ethnicity_inference(self):
        profile = self.profile()
        saved = validate_profile(profile, profile)
        self.assertEqual(saved['preferences']['race'], 'Asian')
        self.assertEqual(saved['preferences']['hispanic'], 'unknown')
        facts = {fact['id']: fact for fact in saved['facts']}
        self.assertEqual(facts['preferences.race']['kind'], 'disclosure')
        screened = model_profile(saved)
        for key in ('race', 'hispanic', 'veteran', 'disability', 'gender'):
            self.assertNotIn(key, screened['preferences'])
        self.assertFalse(any(fact['kind'] == 'disclosure' for fact in screened['facts']))

    def test_ethnicity_is_a_separate_disclosure_that_needs_a_race(self):
        profile = self.profile()
        self.assertEqual(profile['preferences']['ethnicity'], '')
        profile['preferences']['ethnicity'] = 'Chinese'
        saved = validate_profile(profile, profile)
        facts = {fact['id']: fact for fact in saved['facts']}
        self.assertEqual((facts['preferences.race']['text'], facts['preferences.ethnicity']['text']), ('Asian', 'Chinese'))
        self.assertEqual(facts['preferences.ethnicity']['kind'], 'disclosure')
        self.assertNotIn('ethnicity', model_profile(saved)['preferences'])
        for race in ('', 'decline'):
            saved['preferences']['race'] = race
            self.assertEqual(validate_profile(saved, saved)['preferences']['ethnicity'], '')

    def test_older_combined_race_answers_split_once(self):
        for combined, expected in (('Asian - Chinese', ('Asian', 'Chinese')), ('Asian', ('Asian', '')),
                                   ('Afro-Caribbean', ('Afro-Caribbean', ''))):
            old = self.profile()
            old['preferences']['race'] = combined
            del old['preferences']['ethnicity']
            for read in (profile_with_defaults(old), validate_profile(old, old)):
                self.assertEqual((read['preferences']['race'], read['preferences']['ethnicity']), expected)

    def test_military_service_requires_its_own_answer_and_stays_out_of_screening(self):
        profile = self.profile()
        self.assertEqual(profile['preferences']['veteran_service'], 'unknown')
        profile['preferences']['veteran_service'] = 'no'
        saved = validate_profile(profile, profile)
        self.assertNotIn('veteran_service', model_profile(saved)['preferences'])
        del profile['preferences']['veteran_service']
        self.assertEqual(validate_profile(profile, saved)['preferences']['veteran_service'], 'no')
        profile['preferences']['veteran_service'] = 'yes'
        updated = validate_profile(profile, saved)
        self.assertEqual(updated['preferences']['veteran_service'], 'yes')
        self.assertNotIn('veteran_service', model_profile(updated)['preferences'])

    def test_old_profiles_and_invalid_structured_race(self):
        old = self.profile()
        del old['preferences']['race']
        del old['preferences']['hispanic']
        self.assertEqual(profile_with_defaults(old)['preferences']['race'], '')
        old['preferences']['race'] = {'inferred': 'Asian'}
        with self.assertRaisesRegex(ValueError, 'plain text'):
            validate_profile(old, old)

    def test_gender_roundtrip_is_explicit_and_excluded_from_screening(self):
        profile = self.profile()
        self.assertEqual(profile['preferences']['gender'], '')
        profile['preferences']['gender'] = 'Male'
        saved = validate_profile(profile, profile)
        self.assertEqual(saved['preferences']['gender'], 'Male')
        self.assertIn({'id': 'preferences.gender', 'kind': 'disclosure', 'text': 'Male', 'confirmed': True}, saved['facts'])
        self.assertNotIn('gender', model_profile(saved)['preferences'])
        self.assertFalse(any(fact['id'] == 'preferences.gender' for fact in model_profile(saved)['facts']))
        saved['preferences']['gender'] = {'inferred': 'Male'}
        with self.assertRaisesRegex(ValueError, 'plain text'):
            validate_profile(saved, saved)
