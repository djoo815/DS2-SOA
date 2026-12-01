"""
Idempotent demo data: 5 universities, 1 national admin, 1 mentor per university, 6 students (Anvil wallets),
the 6 simulator projects (2 with real source archives) and indicative job-market demand.

    python manage.py seed_demo            # password = $DEMO_PASSWORD (default Demo@2026!)
"""
import io
import os
import zipfile
from pathlib import Path

from django.conf import settings
from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand

from backend.tunisovereign_core.models import MarketCompetency, StakeholderUser, StudentProject, University
from simulator.tunisian_simulator import DEMO_PROJECTS

Role = StakeholderUser.Role
UNIVERSITIES = {"Tunis": "ISG Tunis", "Sfax": "FSEG Sfax", "Sousse": "ISG Sousse",
                "Monastir": "ISIMM Monastir", "Gafsa": "ISET Gafsa"}
# Foundry Anvil default accounts #1..#6 (account #0 is the agent / contract deployer).
STUDENTS = [
    ("amira", "PRJ-TUN-001", "0x70997970C51812dc3A010C7d01b50e0d17dc79C8", "clean_shop"),
    ("youssef", "PRJ-TUN-002", "0x3C44CdDdB6a900fa2b585dd299e03d12FA4293BC", "leaky_shop"),
    ("salma", "PRJ-SFX-001", "0x90F79bf6EB2c4f870365E785982E1f101E93b906", None),
    ("mehdi", "PRJ-SOU-001", "0x15d34AAf54267DB7D7c367839AAf71A00a2C6A65", None),
    ("ines", "PRJ-MON-001", "0x9965507D1a55bcC2695C58ba16FB37d819B0A4dc", None),
    ("karim", "PRJ-GAF-001", "0x976EA74026E726554dB657fA54763abd0C3a0aa9", None),
]
# Indicative shares of job offers mentioning each skill (refreshed daily by the n8n workflow).
MARKET = {
    "EU": {"Docker": 0.62, "Automated Testing": 0.58, "REST APIs": 0.55, "SQL": 0.50, "Django": 0.38,
           "Caching": 0.30, "Machine Learning": 0.25, "GraphQL": 0.22, "AI Agents": 0.20, "WebSockets": 0.12},
    "TN": {"SQL": 0.55, "REST APIs": 0.50, "Django": 0.45, "Docker": 0.35, "Data Analysis": 0.35,
           "Automated Testing": 0.30, "Data Visualization": 0.25, "Machine Learning": 0.20},
}
SUBMISSIONS = Path(settings.BASE_DIR) / "demo_data" / "submissions"


def zip_folder(folder: Path) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for path in sorted(folder.rglob("*.py")):
            zf.write(path, path.relative_to(folder))
    return buf.getvalue()


class Command(BaseCommand):
    help = "Creates TuniSkill-DID demo data (idempotent)."

    def _user(self, username, password, **fields):
        user, created = StakeholderUser.objects.get_or_create(username=username, defaults=fields)
        if created:
            user.set_password(password)
            user.save()
        return user

    def handle(self, *args, **options):
        password = os.getenv("DEMO_PASSWORD", "Demo@2026!")
        unis = {gov: University.objects.get_or_create(name=name, defaults={"governorate": gov})[0]
                for gov, name in UNIVERSITIES.items()}
        self._user("admin", password, role=Role.NATIONAL_ADMIN, is_staff=True, is_superuser=True)
        self._user("agent", password, role=Role.AGENT_SERVICE)
        for gov, uni in unis.items():
            self._user(f"mentor_{gov.lower()}", password, role=Role.MENTOR_AUDITOR, governorate=gov, university=uni)

        for (username, code, wallet, folder), meta in zip(STUDENTS, DEMO_PROJECTS):
            assert meta["project_code"] == code
            uni = unis[meta["governorate"]]
            student = self._user(username, password, role=Role.STUDENT, governorate=meta["governorate"],
                                 university=uni, wallet_address=wallet)
            project, created = StudentProject.objects.get_or_create(
                project_code=code,
                defaults={"university": uni, "owner": student, "title": f"Projet DS2 de {username.title()}",
                          "tech_stack": "Django REST"},
            )
            if folder and not project.source_archive:
                project.source_archive.save(f"{code}.zip", ContentFile(zip_folder(SUBMISSIONS / folder)))

        for region, skills in MARKET.items():
            for skill, score in skills.items():
                MarketCompetency.objects.get_or_create(skill=skill, region=region,
                                                       defaults={"demand_score": score, "source": "seed (indicative)"})
        self.stdout.write(self.style.SUCCESS(
            f"Seeded {University.objects.count()} universities, {StakeholderUser.objects.count()} users, "
            f"{StudentProject.objects.count()} projects, {MarketCompetency.objects.count()} market skills."
        ))
