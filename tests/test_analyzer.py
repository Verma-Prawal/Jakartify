from jakartify.analyzer import analyze_project, find_patterns, migration_order
from jakartify.models import Category, JavaFile

from .conftest import SAMPLES


def test_bank_ledger_inventory():
    a = analyze_project(SAMPLES / "bank-ledger")
    assert a.build_system == "maven"
    assert a.maven.artifact_id == "bank-ledger"
    assert a.maven.java_version == "1.8"
    assert len(a.files) == 9
    assert sum(f.is_test for f in a.files) == 3
    counts = a.pattern_counts()
    assert counts["legacy_date_time"] > 0
    assert counts["junit4"] > 0
    assert all(f.parse_ok for f in a.files)


def test_dependencies_come_before_dependents_and_tests_last():
    a = analyze_project(SAMPLES / "bank-ledger")
    order = a.order
    pos = {p.rsplit("/", 1)[-1]: i for i, p in enumerate(order)}
    assert pos["Transaction.java"] < pos["Account.java"] < pos["LedgerService.java"]
    assert pos["DateUtil.java"] < pos["Transaction.java"]
    first_test = min(i for i, p in enumerate(order) if "/src/test/" in f"/{p}")
    assert all("/src/test/" not in f"/{p}" for p in order[:first_test])


def test_pattern_detection_skips_comments():
    code = "// new Integer(1) in a comment\nclass A { Integer x = new Integer(1); }\n"
    findings = find_patterns(code)
    assert [f.line for f in findings if f.category == Category.BOXED_CONSTRUCTOR] == [2]


def test_jdk_javax_packages_are_not_flagged():
    findings = find_patterns("import javax.sql.DataSource;\nimport javax.crypto.Cipher;\n")
    assert not [f for f in findings if f.category == Category.JAKARTA_NAMESPACE]


def test_cycle_falls_back_to_stable_order():
    files = [
        JavaFile("src/main/java/A.java", "", [], ["A"], False, True, depends_on=["src/main/java/B.java"]),
        JavaFile("src/main/java/B.java", "", [], ["B"], False, True, depends_on=["src/main/java/A.java"]),
        JavaFile("src/test/java/ATest.java", "", [], ["ATest"], True, True),
    ]
    order, cycles = migration_order(files)
    assert cycles is True
    assert order[-1] == "src/test/java/ATest.java"
    assert set(order) == {f.path for f in files}


def test_resources_are_listed_for_copying():
    a = analyze_project(SAMPLES / "order-routing")
    assert "src/main/resources/regions.properties" in a.other_files
