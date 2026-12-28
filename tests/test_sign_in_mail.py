"""An emailed code is used only when the mail clearly belongs to this employer and is for signing in."""

import time
import unittest
from email.message import EmailMessage

from applydesk.sign_in_mail import find_codes, for_employer, message_text, other_purpose, sent_by

NO_REPLY = "no-reply@acme.com"
# Sender, subject and text as recruiting sites write them; the names are made up.
SIGN_IN_MAILS = [
    (NO_REPLY, "Your Acme Careers sign-in code", "Hi Alex,\nUse 482913 to sign in to Acme Careers. The code is valid for 10 minutes.\nIf you didn't request this, you can safely ignore this email.\nAcme Robotics, 1200 Main Street, San Jose, CA 95112"),
    (NO_REPLY, "Verification code", "Acme Talent Portal\nYour verification code is:\n482913\nEnter it on the sign-in page. It expires in 15 minutes.\n© 2026 Acme Robotics. All rights reserved."),
    (NO_REPLY, "One-time passcode", "Dear Candidate,\nYour one-time passcode for logging in to your candidate home is 482913.\nPlease do not share it with anyone.\nThis is an automated message, please do not reply."),
    (NO_REPLY, "Log in to Acme Careers", "Someone is trying to log in to your candidate profile. If this was you, enter this code: 482913. If this wasn't you, change your password immediately."),
    (NO_REPLY, "Your login code for Acme Jobs", "482913 is your login code for Acme Jobs. It will expire in 5 minutes."),
    (NO_REPLY, "482913 is your Acme Careers code", "Your sign-in code: 482913\nThis code can only be used once.\nNeed help? Visit https://acme.com/help/12345678 or call 1-800-555-1234."),
    (NO_REPLY, "Two-step verification", "To finish signing in to Acme Careers, enter the verification code below.\n482 913\nWe'll never call you to ask for this code."),
    (NO_REPLY, "Your code", "You requested a code to log on to the Acme recruiting site.\nCode: AB12CD\nThe code expires at 10:45 AM."),
    ("acme@myworkday.com", "Your one-time passcode", "Hello,\nUse the one-time passcode below to sign in to your account.\n482913\nThis passcode expires in 10 minutes."),
    ("otp.workday@myworkday.com", "Acme Robotics: verification code", "You have requested to sign in to Acme Robotics careers. Your verification code is 482913."),
    (NO_REPLY, "Your Acme Careers verification code", "We noticed a sign-in from a new device. Confirm it's you with this code: 482913"),
    (NO_REPLY, "Security code", "Use this security code to access your login at Acme Careers: 482913\nThanks,\nThe Acme Recruiting Team"),
    (NO_REPLY, "Acme candidate sign in", "Hi kim2001@mail.test,\nHere is your sign in code:\n482913\nIf you did not try to sign in, contact support."),
    (NO_REPLY, "Sign in to Acme Careers", "Click the button below to sign in, or enter the code 482913.\nThis link and code will expire in 24 hours."),
    (NO_REPLY, "Acme Careers login", "Your temporary login code is 482913. Didn't request this? You can ignore this message."),
    (NO_REPLY, "Your access code", "Welcome back to Acme Careers! Your access code is 482913. Use it to log back in."),
    (NO_REPLY, "MFA code", "Your multi-factor authentication code for signing in to the Acme candidate portal is 482913."),
    ("no-reply@us.greenhouse-mail.io", "Your security code", "Sign in to My Greenhouse to view your Acme Robotics application. Security code: 482913."),
    (NO_REPLY, "Sign in code", "Acme Careers sign in code: 482913. Never share this code or your password. Acme staff will never ask for it."),
    (NO_REPLY, "Acme Careers", "Enter the following code to sign in\n482913\nHaving trouble? Reply to this email."),
]
# The user has the agent enter every code that only verifies them: a new account, an email check, a password
# reset, a check that a person is applying, and codes whose purpose the email leaves open.
VERIFY_MAILS = [
    (NO_REPLY, "Welcome to Acme Careers", "Thanks for signing up! Use code 482913 to complete your registration."),
    (NO_REPLY, "Confirm your email", "Hi Alex, to start your Acme Careers profile, confirm your email address with code 482913. Then sign in."),
    (NO_REPLY, "Verify your Acme Careers account", "Your verification code is 482913. Once verified, you can sign in."),
    (NO_REPLY, "Acme Careers: password reset", "We got a request to reset your password. Code: 482913. If you didn't ask for this, ignore this email or sign in to check your account."),
    (NO_REPLY, "Trouble signing in?", "Use code 482913 to choose a new password for Acme Careers."),
    (NO_REPLY, "Account recovery", "Your Acme Careers recovery code is 482913. Use it to sign in."),
    (NO_REPLY, "One more step", "To submit your application to Acme, enter security code 482913. You do not need to sign in."),
    (NO_REPLY, "Verify your application", "Please verify that you are applying to Acme Careers: 482913 is your code. Sign in is not required."),
    (NO_REPLY, "Confirm you're human", "Acme careers check: enter code 482913 to log in."),
    (NO_REPLY, "Your code", "Your Acme careers code is 482913."),
    (NO_REPLY, "Activate your profile", "Activate your Acme candidate profile using code 482913 and log in."),
    (NO_REPLY, "Complete your profile", "Finish creating your Acme candidate login with code 482913."),
    (NO_REPLY, "Assessment", "Acme Careers: your assessment access code is 482913. Log in at the test site to begin."),
    (NO_REPLY, "Interview", "Acme recruiting: join the video interview with PIN 482913. Log in 5 minutes early."),
]
# Mail about another employer or another product, and codes that change or end something, stay with the user.
OTHER_MAILS = [
    (NO_REPLY, "Your Acme store order", "Your sign-in code is 482913. Shop the winter sale!"),
    ("other@myworkday.com", "Your code", "Use the code 482913 to sign in to your Other Corp account."),
    ("no-reply@us.greenhouse-mail.io", "Security code", "Sign in to continue your Other Corp application. Code: 482913."),
    (NO_REPLY, "Email change", "Acme Careers: use code 482913 to update your email address. If you didn't request this, sign in."),
    (NO_REPLY, "Phone number", "Acme Careers: use code 482913 to add this phone number to your profile. Sign in to review."),
    (NO_REPLY, "Withdraw application", "Acme Careers: use code 482913 to withdraw your application. Sign in for details."),
    (NO_REPLY, "Delete your data", "Acme Careers: use code 482913 to confirm your data deletion request, then sign in."),
    (NO_REPLY, "E-signature code", "Acme Careers: use code 482913 to sign your offer letter. Sign in to view it."),
    (NO_REPLY, "Referral", "Your Acme careers referral code is 482913. Sign in to share."),
]


def released(sender, subject, body):
    """The code that ApplyDesk would give the agent for Acme Robotics, or None."""
    site = {"myworkday.com": "acme.wd5.myworkdayjobs.com", "us.greenhouse-mail.io": "my.greenhouse.io"}.get(sender.split("@")[1], "careers.acme.com")
    text, codes = f"{subject}\n{body}", find_codes(f"{subject}\n{body}", "Acme Robotics")
    usable = sent_by(sender, site) and for_employer(sender, subject, body, "Acme Robotics", site) and not other_purpose(text, "Acme Robotics")
    return codes[0] if usable and len(codes) == 1 else None


class SignInMailTests(unittest.TestCase):
    def test_a_shared_recruiting_site_must_name_the_employer(self):
        site, text = "example.wd1.myworkdayjobs.com", "Your code for Other Corp is 482913."
        self.assertFalse(for_employer("othercorp@myworkday.com", "", text, "Example Co", site))
        self.assertTrue(for_employer("example@myworkday.com", "", text, "Example Co", site))
        self.assertTrue(for_employer("no-reply@myworkday.com", "", "Your Example Co. code is 482913.", "Example Co", site))
        self.assertFalse(for_employer("no-reply@myworkday.com", "", "Your Example Company code", "Example Co", site))
        self.assertFalse(for_employer("jobs@lever.co", "", text, "Example Co", "jobs.lever.co"))
        for name, body in (("Procter & Gamble", "Your Procter & Gamble code"), ("L’Oréal", "Your L'Oréal code"), ("Acme, Inc.", "Your ACME code")):
            self.assertTrue(for_employer("no-reply@greenhouse.io", "", body, name, "my.greenhouse.io"))

    def test_an_unlisted_recruiting_system_must_name_the_employer_too(self):
        for site in ("acme.taleo.net", "acme.bamboohr.com", "acme.applytojob.com", "acme.avature.net", "workforcenow.adp.com", "acme.eightfold.ai"):
            sender = "no-reply@" + ".".join(site.split(".")[-2:])
            with self.subTest(site=site):
                self.assertFalse(for_employer(sender, "", "Your Other Corp candidate sign-in code is 482913", "Acme", site))
                self.assertTrue(for_employer(sender, "", "Your Acme candidate sign-in code is 482913", "Acme", site))
        self.assertTrue(for_employer("no-reply@boeing.com", "Your candidate code", "", "The Boeing Company", "jobs.boeing.com"))

    def test_only_a_code_that_changes_or_ends_something_is_held_back(self):
        for text in ("Your code is 1234.", "Welcome! Please verify your email address. Your code is 1234.", "Sign-in: account creation code 1234.",
                     "Set a new password with code 1234.", "Confirm that you are a real person: code 1234.", "Confirm your job application: code 1234.",
                     "Your code is 1234. If this wasn't you, change your password or delete this email."):
            with self.subTest(text=text):
                self.assertIsNone(other_purpose(text))
        for text in ("Use code 1234 to update your email address.", "Use code 1234 to withdraw your application.",
                     "Use code 1234 to confirm your data deletion request.", "Use code 1234 to sign your offer letter."):
            with self.subTest(text=text):
                self.assertTrue(other_purpose(text))

    def test_large_hostile_html_is_read_quickly(self):
        mail = EmailMessage()
        mail.set_content("<style " * 28000, subtype="html")
        started = time.monotonic()
        message_text(mail.as_bytes())
        self.assertLess(time.monotonic() - started, 2)

    def test_codes_are_read_near_the_word_code(self):
        for text, codes in (("Your verification code is 482913", ["482913"]), ("482913 is your code", ["482913"]),
                            ("Security code: AB12CD", ["AB12CD"]), ("Your code\n\n 0042 ", ["0042"]),
                            ("Your code expires in 2026. Order 12345678901", []), ("No digits in this code: SECRET", [])):
            with self.subTest(text=text):
                self.assertEqual(find_codes(text), codes)

    def test_other_numbers_are_not_taken_for_the_code(self):
        address = " Example Co, 1200 Main Street, San Jose, CA 95112"
        for text, codes in (("Your sign-in code is 482 913." + address, ["482913"]), ("Your sign-in code is 482-913." + address, ["482913"]),
                            ("Your sign-in code is a8kd92lm." + address, ["a8kd92lm"]), ("Your code is SECRET." + address, []),
                            ("Your code is 482913. This code expires in 10 minutes." + address, ["482913"]),
                            ("Use this code to sign in.\nIt expires soon:\n482913\n1200 Main Street", ["482913"]),
                            ("Job code: 48213", []), ("New jobs near zip code 95112", []), ("Our code of conduct, 4821 words", []),
                            ("Call 415 555 1234 about this code", []), ("Application 48213 code: 482913", ["48213", "482913"]),
                            ("Your sign-in code for job R0012345 is 482913", ["R0012345", "482913"]),
                            ("Enter this code to sign in as kim2001@mail.test:\n482913", ["482913"]), ("Your code for kim@mail.test:482913", ["482913"]),
                            ("We sent this code to kim2001@mail.test at 10:45PM: 482913. Call 800.555.1234.", ["482913"]),
                            ("Use the code below to sign in.\n*482913*", ["482913"]), ("Use this code:\n482913 (expires in 10 minutes)", ["482913"])):
            with self.subTest(text=text):
                self.assertEqual(find_codes(text), codes)

    def test_html_only_mail_hides_styles_and_tags(self):
        mail = EmailMessage()
        mail["Subject"] = "Code"
        mail.set_content("<style>.a{color:#123456}</style><p>Your code is&nbsp;<b>482913</b></p>", subtype="html")
        self.assertEqual(message_text(mail.as_bytes()), ("Code", "Your code is 482913"))
        mail.set_content("<table><tr><td>Your code</td></tr><tr><td>482913</td></tr></table>1200 Main Street", subtype="html")
        self.assertEqual(find_codes("\n".join(message_text(mail.as_bytes()))), ["482913"])

    def test_senders_match_the_registered_domain_or_its_recruiting_system(self):
        self.assertTrue(sent_by("acme@myworkday.com", "acme.wd1.myworkdayjobs.com"))
        self.assertTrue(sent_by("jobs@mail.example.co.uk", "careers.example.co.uk"))
        for sender in ("a@other.co.uk", "a@example.co.uk.evil.com", "a@notexample.co.uk", ""):
            with self.subTest(sender=sender):
                self.assertFalse(sent_by(sender, "careers.example.co.uk"))

    def test_ordinary_sign_in_mail_is_read(self):
        for mail in SIGN_IN_MAILS:
            with self.subTest(subject=mail[1], body=mail[2]):
                self.assertIn(released(*mail), {"482913", "AB12CD"})

    def test_codes_that_verify_the_user_for_any_step_are_released(self):
        for mail in VERIFY_MAILS:
            with self.subTest(subject=mail[1], body=mail[2]):
                self.assertEqual(released(*mail), "482913")

    def test_codes_for_anything_else_stay_with_the_user(self):
        for mail in OTHER_MAILS:
            with self.subTest(subject=mail[1], body=mail[2]):
                self.assertIsNone(released(*mail))

    def test_notices_and_footers_do_not_change_the_purpose(self):
        for notice in ("Never share your password or this code with anyone.", "We will never ask you for your password.", "No password needed.",
                       "Didn't request this? Change your password right away.", "If that wasn't you, please reset your password.", "Not you? Change your password.",
                       "Acme Ltd is registered in England and Wales. Company registration number 01234567.", "Acme is a registered trademark of Acme.",
                       "If you did not request this code, someone may be trying to access your account. We recommend changing your password.",
                       "Didn't request this code? Your account may be at risk.  Change your password now.", "If this was you, no action is needed. If not, please change your password.",
                       "If you suspect unauthorized access, please change your password.",
                       "\nYou are receiving this email because you registered at Acme Careers.", "\nThis email was sent because you signed up for Acme Careers.",
                       "You can change your email preferences.", "Please delete this email if you received it in error."):
            with self.subTest(notice=notice):
                self.assertEqual(released(NO_REPLY, "Acme Careers", f"Your sign-in code is 482913. {notice}"), "482913")
        for text in ("Enter this code on the login page to finish setting up your account: 482913", "Your reset code is 482913. Sign in with it.",
                     "Your email must be verified before you can log in: code 482913", "Validate your email address to sign in: code 482913",
                     "Please confirm that alex@mail.test is your email address by entering this code: 482913. Sign in",
                     "Your email address alex@mail.test must be verified before you can log in: code 482913",
                     "If this was you, sign in. If not, reset your password with code 482913.", "Did you request a password reset? If not, please change your password. Sign in code 482913.",
                     "You are receiving this because you registered. Use code 482913 to sign in.", "Your code is 482913. Sign in. You are receiving this because you just created an account.",
                     "Your code is 482913. If you did not request a password reset, ignore this email. Sign in", "Sign in to finish applying: code 482913"):
            with self.subTest(text=text):  # Account setup, resets and email checks are the agent's to enter as well.
                self.assertEqual(released(NO_REPLY, "Acme Careers", text), "482913")

    def test_a_name_or_number_beside_the_word_code_is_never_given_instead_of_the_code(self):
        below = " use the code below to sign in to Example Careers:\n482913"
        for text, codes in (("Hi kim2001," + below, ["482913"]), ("Hi kim2001, your sign-in code is 482913.", ["482913"]), ("Hi kim2001, your code is in the picture.", []),
                            ("To return to Data Analyst (JR104821)," + below, ["JR104821", "482913"]), ("Valid for 1440 minutes:" + below, ["1440", "482913"]),
                            ("Your 23andMe sign-in code\n482913", ["23andMe", "482913"])):
            with self.subTest(text=text):
                self.assertEqual(find_codes(text), codes)
        self.assertEqual(find_codes("Your 23andMe sign-in code\n482913", "23andMe, Inc."), ["482913"])
        text = "Your sign-in code is 482913.\n23andMe Careers"
        self.assertFalse(for_employer("no-reply@accounts.23andme.com", "", text, "23andMe", "careers.23andme.com"))
        self.assertIsNone(other_purpose("Sign in to your account alex@mail.test. Verification code: 482913"))

    def test_the_html_version_is_read_when_the_plain_one_is_only_a_notice(self):
        mail = EmailMessage()
        mail["Subject"] = "Code"
        mail.set_content("This message needs an HTML mail program.")
        mail.add_alternative("<p>Your sign-in code is <b>482913</b></p>", subtype="html")
        self.assertEqual(message_text(mail.as_bytes()), ("Code", "Your sign-in code is 482913"))


if __name__ == "__main__":
    unittest.main()
