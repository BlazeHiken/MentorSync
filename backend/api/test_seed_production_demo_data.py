import hmac
import os
import re
import secrets
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.core.management import call_command, CommandError
from django.test import SimpleTestCase, TestCase, override_settings

from accounts.models import Role, UserProfile
from api.management.commands.seed_production_demo_data import PASSWORD_ENV_VARS, Command
from api.models import (
    Assignment,
    Division,
    Feedback,
    Issue,
    MentoringSession,
    SatisfactionSurvey,
)


LOCAL_CREDENTIAL_ENV_VARS = {
    "admin": "DEMO_ADMIN_PASSWORD",
    "mentor_priya": "DEMO_MENTOR_PRIYA_PASSWORD",
    "student_aarav": "DEMO_STUDENT_AARAV_PASSWORD",
}
LOCAL_QUICK_FILL_PATTERN = re.compile(
    r"handleQuickFill\(\s*['\"](?P<username>[^'\"]+)['\"]\s*,\s*"
    r"['\"](?P<password>[^'\"]+)['\"]\s*\)"
)


class LocalDemoCredentialConsistencyTests(SimpleTestCase):
    """Optional local check; the production command does not use this parser."""

    def test_environment_credentials_match_frontend_quick_fill(self):
        missing = [
            env_name
            for env_name in LOCAL_CREDENTIAL_ENV_VARS.values()
            if not os.getenv(env_name)
        ]
        if missing:
            self.skipTest(
                "Set the demo credential environment variables to run the local "
                "frontend consistency check."
            )

        repo_root = Path(__file__).resolve().parents[2]
        login_path = repo_root / "frontend" / "src" / "pages" / "Login.jsx"
        if not login_path.is_file():
            self.skipTest(
                "Frontend source is unavailable; run this optional check from the full repository."
            )

        source = login_path.read_text(encoding="utf-8")
        frontend_credentials = {
            match.group("username"): match.group("password")
            for match in LOCAL_QUICK_FILL_PATTERN.finditer(source)
        }

        for username, env_name in LOCAL_CREDENTIAL_ENV_VARS.items():
            expected = frontend_credentials.get(username)
            if not expected or not hmac.compare_digest(os.environ[env_name], expected):
                self.fail(
                    f"{env_name} does not match the frontend quick-fill setting; values withheld."
                )


@override_settings(DEBUG=False)
class ProductionDemoSeedCommandTests(TestCase):
    def setUp(self):
        self.environment_patcher = patch.dict(os.environ, {}, clear=False)
        self.environment_patcher.start()
        self.addCleanup(self.environment_patcher.stop)

        self.test_passwords = {}
        for username, env_name in PASSWORD_ENV_VARS.items():
            password = "DemoTest!" + secrets.token_urlsafe(24)
            self.test_passwords[username] = password
            os.environ[env_name] = password

    def run_seed(self, *args, **kwargs):
        kwargs.setdefault("stdout", StringIO())
        return call_command("seed_production_demo_data", *args, **kwargs)

    def record_counts(self):
        return (
            User.objects.count(),
            UserProfile.objects.count(),
            Division.objects.count(),
            Assignment.objects.count(),
            Issue.objects.count(),
            MentoringSession.objects.count(),
            Feedback.objects.count(),
            SatisfactionSurvey.objects.count(),
        )

    def test_command_works_without_frontend_file_access(self):
        with patch(
            "pathlib.Path.read_text",
            side_effect=AssertionError("Production command attempted a file read."),
        ):
            self.run_seed(allow_production=True, dry_run=True)

        self.assertEqual(self.record_counts(), (0, 0, 0, 0, 0, 0, 0, 0))

    def test_debug_false_creates_exactly_the_three_existing_accounts(self):
        self.run_seed(allow_production=True)

        self.assertEqual(
            set(User.objects.values_list("username", flat=True)),
            {"admin", "mentor_priya", "student_aarav"},
        )
        self.assertEqual(self.record_counts()[0:2], (3, 3))

    def test_confirmation_flag_is_required(self):
        with self.assertRaisesMessage(CommandError, "--allow-production"):
            self.run_seed()

        self.assertEqual(self.record_counts(), (0, 0, 0, 0, 0, 0, 0, 0))

    @override_settings(DEBUG=True)
    def test_debug_true_is_rejected_even_with_confirmation(self):
        with self.assertRaisesMessage(CommandError, "DEBUG must be False"):
            self.run_seed(allow_production=True)

        self.assertEqual(self.record_counts(), (0, 0, 0, 0, 0, 0, 0, 0))

    def test_each_missing_or_blank_password_is_rejected_before_writes(self):
        for env_name in PASSWORD_ENV_VARS.values():
            with self.subTest(env_name=env_name):
                original = os.environ.pop(env_name)
                try:
                    with self.assertRaisesMessage(CommandError, env_name):
                        self.run_seed(allow_production=True)
                    self.assertEqual(self.record_counts(), (0, 0, 0, 0, 0, 0, 0, 0))
                finally:
                    os.environ[env_name] = original

                os.environ[env_name] = "   "
                with self.assertRaisesMessage(CommandError, env_name):
                    self.run_seed(allow_production=True)
                self.assertEqual(self.record_counts(), (0, 0, 0, 0, 0, 0, 0, 0))
                os.environ[env_name] = original

    def test_existing_username_is_rejected_without_overwrite(self):
        existing_password = "Existing!" + secrets.token_urlsafe(20)
        existing = User.objects.create_user(
            username="mentor_priya",
            password=existing_password,
        )

        with self.assertRaisesMessage(CommandError, "mentor_priya"):
            self.run_seed(allow_production=True)

        existing.refresh_from_db()
        self.assertTrue(existing.check_password(existing_password))
        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(Division.objects.count(), 0)

    def test_existing_demo_email_is_rejected_before_writes(self):
        User.objects.create_user(
            username="different_user",
            email="priya.verma@mentorsync.edu",
            password=secrets.token_urlsafe(24),
        )

        with self.assertRaisesMessage(CommandError, "email addresses already exist"):
            self.run_seed(allow_production=True)

        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(Division.objects.count(), 0)

    def test_existing_demo_roll_number_is_rejected_before_writes(self):
        existing = User.objects.create_user(
            username="different_student",
            password=secrets.token_urlsafe(24),
        )
        existing.profile.roll_number = "CS2026-042"
        existing.profile.save()

        with self.assertRaisesMessage(CommandError, "roll numbers already exist"):
            self.run_seed(allow_production=True)

        self.assertEqual(User.objects.count(), 1)
        self.assertEqual(Division.objects.count(), 0)

    def test_existing_division_is_rejected_before_writes(self):
        Division.objects.create(name="Division B")

        with self.assertRaisesMessage(CommandError, "Division B already exists"):
            self.run_seed(allow_production=True)

        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(Division.objects.count(), 1)

    def test_roles_admin_flags_and_passwords_are_correctly_stored(self):
        output = StringIO()
        self.run_seed(allow_production=True, stdout=output)

        expected_roles = {
            "admin": Role.ADMIN,
            "mentor_priya": Role.MENTOR,
            "student_aarav": Role.STUDENT,
        }
        for username, role in expected_roles.items():
            user = User.objects.get(username=username)
            self.assertEqual(user.profile.role, role)
            self.assertTrue(user.check_password(self.test_passwords[username]))
            self.assertTrue(
                user.password != self.test_passwords[username],
                "Stored password should be hashed.",
            )

        admin = User.objects.get(username="admin")
        self.assertTrue(admin.is_active)
        self.assertTrue(admin.is_staff)
        self.assertTrue(admin.is_superuser)
        self.assertEqual(UserProfile.objects.count(), 3)
        for password in self.test_passwords.values():
            self.assertNotIn(
                password,
                output.getvalue(),
                msg="Command output must not contain password values.",
            )

    def test_only_relationships_supported_by_the_three_accounts_are_created(self):
        self.run_seed(allow_production=True)

        mentor = User.objects.get(username="mentor_priya")
        student = User.objects.get(username="student_aarav")

        division = Division.objects.get(name="Division B")
        self.assertEqual(division.mentor, mentor)
        self.assertEqual(Assignment.objects.get(student=student).division, division)

        self.assertEqual(Issue.objects.count(), 3)
        self.assertEqual(
            set(Issue.objects.values_list("student_id", flat=True)),
            {student.id},
        )
        session = MentoringSession.objects.get()
        self.assertEqual(session.student, student)
        self.assertEqual(session.mentor, mentor)

        self.assertEqual(Feedback.objects.get().student, student)
        self.assertEqual(SatisfactionSurvey.objects.get().student, student)
        self.assertEqual(User.objects.count(), 3)

    def test_failure_after_all_related_writes_rolls_back_everything(self):
        original_seed = Command._seed_application_data

        def fail_after_related_records(command, users):
            original_seed(command, users)
            raise RuntimeError("simulated late seed failure")

        with patch.object(
            Command,
            "_seed_application_data",
            fail_after_related_records,
        ):
            with self.assertRaisesMessage(RuntimeError, "simulated late seed failure"):
                self.run_seed(allow_production=True)

        self.assertEqual(self.record_counts(), (0, 0, 0, 0, 0, 0, 0, 0))

    def test_repeated_run_stops_without_creating_duplicates(self):
        self.run_seed(allow_production=True)
        counts_after_first_run = self.record_counts()

        with self.assertRaisesMessage(CommandError, "already exist"):
            self.run_seed(allow_production=True)

        self.assertEqual(self.record_counts(), counts_after_first_run)
        self.assertEqual(counts_after_first_run, (3, 3, 1, 1, 3, 1, 1, 1))

    def test_dry_run_reports_plan_without_saving_or_signaling(self):
        output = StringIO()
        self.run_seed(allow_production=True, dry_run=True, stdout=output)

        self.assertIn("Dry run passed", output.getvalue())
        self.assertIn("No records were saved", output.getvalue())
        self.assertEqual(self.record_counts(), (0, 0, 0, 0, 0, 0, 0, 0))
