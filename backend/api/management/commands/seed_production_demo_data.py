import os
from datetime import date

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.models import Role, UserProfile
from api.models import (
    Assignment,
    Division,
    Feedback,
    FeedbackCategory,
    Issue,
    IssueCategory,
    IssuePriority,
    IssueStatus,
    MentoringSession,
    SatisfactionSurvey,
)


PASSWORD_ENV_VARS = {
    "admin": "DEMO_ADMIN_PASSWORD",
    "mentor_priya": "DEMO_MENTOR_PRIYA_PASSWORD",
    "student_aarav": "DEMO_STUDENT_AARAV_PASSWORD",
}

DEMO_USERS = {
    "admin": {
        "email": "admin@mentorsync.edu",
        "first_name": "System",
        "last_name": "Administrator",
        "role": Role.ADMIN,
        "department": "Administration",
        "is_staff": True,
        "is_superuser": True,
    },
    "mentor_priya": {
        "email": "priya.verma@mentorsync.edu",
        "first_name": "Priya",
        "last_name": "Verma",
        "role": Role.MENTOR,
        "department": "Information Technology",
        "designation": "Associate Professor",
        "phone": "+91 98765 12345",
    },
    "student_aarav": {
        "email": "aarav.patel@mentorsync.edu",
        "first_name": "Aarav",
        "last_name": "Patel",
        "role": Role.STUDENT,
        "department": "Computer Science",
        "roll_number": "CS2026-042",
        "phone": "+91 91234 56789",
    },
}


class Command(BaseCommand):
    help = (
        "Provision the three existing MentorSync demo accounts and related "
        "records. Requires --allow-production."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--allow-production",
            action="store_true",
            help="Confirm this intentional write to the configured database.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Validate credentials and collisions, then report without saving.",
        )

    def handle(self, *args, **options):
        if settings.DEBUG:
            raise CommandError(
                "DEBUG must be False to run production demo provisioning."
            )
        if not options["allow_production"]:
            raise CommandError(
                "Pass --allow-production to confirm demo data provisioning."
            )

        passwords = self._load_and_validate_passwords()

        # Preflight and all writes share one transaction. Dry-run performs reads only.
        with transaction.atomic():
            self._preflight()
            if options["dry_run"]:
                self.stdout.write(
                    self.style.WARNING(
                        "Dry run passed. Would create 3 users, 1 division, "
                        "1 assignment, 3 issues, 1 mentoring session, "
                        "1 feedback record, and 1 satisfaction survey. "
                        "No records were saved."
                    )
                )
                return

            users = self._create_users(passwords)
            self._seed_application_data(users)

        self.stdout.write(
            self.style.SUCCESS(
                "Demo data created: 3 users, 1 division, 1 assignment, "
                "3 issues, 1 mentoring session, 1 feedback record, "
                "and 1 satisfaction survey."
            )
        )

    def _load_and_validate_passwords(self):
        passwords = {}
        errors = []

        for username, env_name in PASSWORD_ENV_VARS.items():
            password = os.getenv(env_name)
            if not password or not password.strip():
                errors.append(f"{env_name} is missing or empty")
            else:
                passwords[username] = password

        if errors:
            raise CommandError("Invalid demo credentials: " + "; ".join(errors) + ".")
        return passwords

    def _preflight(self):
        usernames = list(DEMO_USERS)
        emails = [data["email"] for data in DEMO_USERS.values()]
        roll_numbers = [DEMO_USERS["student_aarav"]["roll_number"]]

        existing_usernames = list(
            User.objects.filter(username__in=usernames)
            .order_by("username")
            .values_list("username", flat=True)
        )
        existing_emails = list(
            User.objects.filter(email__in=emails)
            .exclude(username__in=usernames)
            .order_by("email")
            .values_list("email", flat=True)
        )
        existing_roll_numbers = list(
            UserProfile.objects.filter(roll_number__in=roll_numbers)
            .exclude(user__username__in=usernames)
            .order_by("roll_number")
            .values_list("roll_number", flat=True)
        )
        existing_divisions = list(
            Division.objects.filter(name="Division B")
            .order_by("name")
            .values_list("name", flat=True)
        )

        errors = []
        if existing_usernames:
            errors.append(
                "these usernames already exist: " + ", ".join(existing_usernames)
            )
        if existing_emails:
            errors.append("these demo email addresses already exist: " + ", ".join(existing_emails))
        if existing_roll_numbers:
            errors.append(
                "these demo roll numbers already exist: " + ", ".join(existing_roll_numbers)
            )
        if existing_divisions:
            errors.append("Division B already exists and will not be changed")

        if errors:
            raise CommandError(
                "Preflight failed; no changes were made. " + "; ".join(errors) + "."
            )

    def _create_users(self, passwords):
        users = {}
        profile_fields = ("department", "designation", "phone", "roll_number")

        for username, account_data in DEMO_USERS.items():
            user = User(
                username=username,
                email=account_data["email"],
                first_name=account_data["first_name"],
                last_name=account_data["last_name"],
                is_active=True,
                is_staff=account_data.get("is_staff", False),
                is_superuser=account_data.get("is_superuser", False),
            )
            user.set_password(passwords[username])
            user.save()

            # User.post_save creates this profile; retrieve it to avoid duplicates.
            profile = UserProfile.objects.get(user=user)
            profile.role = account_data["role"]
            for field in profile_fields:
                setattr(profile, field, account_data.get(field, ""))
            profile.save()
            users[username] = user

        return users

    def _seed_application_data(self, users):
        # Division A's mentor in the old seed is excluded, so only Division B remains.
        division_b = Division.objects.create(
            name="Division B",
            mentor=users["mentor_priya"],
        )
        Assignment.objects.create(
            student=users["student_aarav"],
            division=division_b,
        )

        issues = (
            (
                "Library access card not activated",
                IssueCategory.FACILITIES,
                IssuePriority.MEDIUM,
                IssueStatus.OPEN,
                "My RFID smart card is not recognized at the main digital library turnstiles.",
                None,
                None,
            ),
            (
                "Lab workstation Python environment setup",
                IssueCategory.ACADEMIC,
                IssuePriority.HIGH,
                IssueStatus.IN_PROGRESS,
                "Need administrative privileges to configure virtual environments for Machine Learning lab assignment.",
                "Coordinated with IT helpdesk ticket #4091.",
                "Discussed with lab administrator. Permissions will be updated by tomorrow afternoon.",
            ),
            (
                "Elective course registration confirmation",
                IssueCategory.ADMINISTRATIVE,
                IssuePriority.LOW,
                IssueStatus.RESOLVED,
                "Awaiting confirmation of enrollment in Advanced Database Systems elective.",
                "Approved course change form and submitted to Dean's office.",
                "Verified enrollment with the academic registrar. Seat confirmed.",
            ),
        )
        for title, category, priority, issue_status, description, action, response in issues:
            Issue.objects.create(
                student=users["student_aarav"],
                title=title,
                category=category,
                priority=priority,
                status=issue_status,
                description=description,
                mentor_action=action,
                mentor_response=response,
            )

        MentoringSession.objects.create(
            student=users["student_aarav"],
            mentor=users["mentor_priya"],
            date=date(2026, 9, 25),
            discussion="Curriculum planning, technical elective choices, and cloud architecture project scoping.",
            observation="Demonstrates clear interest in backend and distributed systems.",
            action_follow_up="Review prerequisite topics before next mentoring slot.",
        )
        Feedback.objects.create(
            student=users["student_aarav"],
            category=FeedbackCategory.ACADEMIC,
            rating=5,
            comments="The interactive lab sessions and practical demonstrations have been really helpful.",
        )
        SatisfactionSurvey.objects.create(
            student=users["student_aarav"],
            mentor_satisfaction_rating=5,
            mentor_helpfulness_rating=5,
            comments="Very accessible mentor who always follows up on pending issues.",
        )
