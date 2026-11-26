"""Reguły ról, lokalizacji i stażu."""
from __future__ import annotations

import pytest

from jobradar.filters import (
    FilterRules,
    LocationRules,
    RoleRules,
    SeniorityRules,
    evaluate,
    evaluate_location,
    evaluate_role,
    has_dotnet_signal,
)
from jobradar.models import Workplace
from tests.fixtures import offer


def rules(**location_overrides) -> FilterRules:
    return FilterRules(
        role=RoleRules(),
        location=LocationRules(**location_overrides),
        seniority=SeniorityRules(),
        profile_skills=["C#", ".NET", "Angular", "SQL Server"],
    )


@pytest.mark.parametrize(
    ("workplace", "cities", "expected"),
    [
        (Workplace.REMOTE, ["Warszawa"], True),
        (Workplace.OFFICE, ["Gdańsk"], True),
        (Workplace.OFFICE, ["Sopot"], True),
        (Workplace.OFFICE, ["Gdansk"], True),
        (Workplace.OFFICE, ["Warszawa"], False),
        (Workplace.HYBRID, ["Gdańsk"], True),
        (Workplace.HYBRID, ["Kraków", "Warszawa"], False),
        (Workplace.UNKNOWN, ["Sopot"], True),
        (Workplace.UNKNOWN, ["Poznań"], False),
    ],
)
def test_location_rule(workplace, cities, expected):
    candidate = offer(city=cities[0], cities=cities, workplace=workplace)
    accepted, reason = evaluate_location(candidate, rules().location)
    assert accepted is expected, reason


def test_hybrid_remote_badge_is_not_fully_remote():
    candidate = offer(city="Warszawa", cities=["Warszawa", "Remote"], workplace=Workplace.HYBRID)
    accepted, reason = evaluate_location(candidate, rules().location)
    assert accepted is False
    assert "poza dozwoloną lokalizacją" in reason


def test_tricity_flag():
    candidate = offer(city="Gdynia", cities=["Gdynia"], workplace=Workplace.OFFICE)
    assert evaluate_location(candidate, rules().location)[0] is False
    assert evaluate_location(candidate, rules(allow_tricity=True).location)[0] is True


def test_remote_can_be_disabled():
    candidate = offer(workplace=Workplace.REMOTE)
    assert evaluate_location(candidate, rules(accept_remote=False).location)[0] is False


@pytest.mark.parametrize(
    "title",
    [
        ".NET Developer",
        "Fullstack Developer (.NET)",
        "Programista C#",
        "Software Engineer (.Net Core)",
        "Tech Lead (.NET / Angular)",
        "Senior .NET Developer with Azure DevOps and Databricks",
    ],
)
def test_role_accepts_dotnet_titles(title):
    accepted, reason = evaluate_role(offer(title=title, skills=[]), RoleRules())
    assert accepted is True, reason


@pytest.mark.parametrize(
    ("title", "skills"),
    [
        ("Java Developer", ["Java", "Spring"]),
        ("Python Engineer", ["Python"]),
        ("QA Engineer", ["C#", ".NET"]),
        ("DataOps Consultant, Lakehouse Support", ["Python", "Azure"]),
        ("Project Manager", [".NET"]),
        ("Frontend Developer", ["React", "TypeScript"]),
        ("Technical Recruiter", []),
    ],
)
def test_role_rejects_noise(title, skills):
    accepted, _ = evaluate_role(offer(title=title, skills=skills), RoleRules())
    assert accepted is False


def test_dotnet_in_description_needs_two_hits():
    weak = offer(title="Software Developer", skills=[], description="Poznasz .NET.")
    strong = offer(title="Software Developer", skills=[], description="Stack: .NET i C#. Zespół .NET.")
    assert evaluate_role(weak, RoleRules())[0] is False
    assert evaluate_role(strong, RoleRules())[0] is True


def test_internet_is_not_dotnet():
    assert has_dotnet_signal("Internet Developer") is False
    assert has_dotnet_signal("ASP.NET Developer") is True
    assert has_dotnet_signal("C# Developer") is True


def test_blocked_seniority():
    candidate = offer(title="Junior .NET Developer")
    ruleset = FilterRules(
        role=RoleRules(),
        location=LocationRules(),
        seniority=SeniorityRules(blocked=["junior"]),
    )
    decision = evaluate(candidate, ruleset)
    assert decision.accepted is False
    assert "poziom" in decision.reasons[0]


def test_min_salary_filter():
    from jobradar.models import Salary

    candidate = offer(salary=Salary(min=10_000, max=12_000))
    ruleset = rules()
    ruleset.min_monthly_salary = 15_000
    decision = evaluate(candidate, ruleset)
    assert decision.accepted is False
    assert "widełki" in decision.reasons[0]


def test_score_uses_profile_skills():
    candidate = offer(skills=["C#", ".NET", "Angular", "Azure"])
    decision = evaluate(candidate, rules())
    assert decision.accepted is True
    assert "C#" in decision.matched_skills
    assert "Angular" in decision.matched_skills
    assert 0 < decision.score <= 100
