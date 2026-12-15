import xml.etree.ElementTree as ET

from jakartify.analyzer import MavenInfo, parse_pom
from jakartify.scaffold import application_class, base_package, build_pom, detect_features

from .conftest import SAMPLES

NS = {"m": "http://maven.apache.org/POM/4.0.0"}


def _artifacts(pom: str) -> list[str]:
    root = ET.fromstring(pom)
    return [d.find("m:artifactId", NS).text for d in root.find("m:dependencies", NS)]


def test_pom_replaces_javax_and_junit4_with_starters():
    info = parse_pom(SAMPLES / "inventory-service" / "pom.xml")
    pom = build_pom(info, {"web", "jdbc"}, "3.5.0", "21")
    arts = _artifacts(pom)
    assert "spring-boot-starter-web" in arts
    assert "spring-boot-starter-jdbc" in arts
    assert "spring-boot-starter-test" in arts
    assert "javax.servlet-api" not in arts
    assert "junit" not in arts
    root = ET.fromstring(pom)
    parent_version = root.find("m:parent/m:version", NS).text
    assert parent_version == "3.5.0"
    # H2 version is managed by Spring Boot, the old 1.4.200 pin must be gone
    h2 = [d for d in root.find("m:dependencies", NS) if d.find("m:artifactId", NS).text == "h2"][0]
    assert h2.find("m:version", NS) is None


def test_vintage_engine_added_only_when_junit4_remains():
    info = MavenInfo(group_id="g", artifact_id="a")
    assert "junit-vintage-engine" not in _artifacts(build_pom(info, set(), "3.5.0", "21"))
    assert "junit-vintage-engine" in _artifacts(build_pom(info, {"junit4"}, "3.5.0", "21"))


def test_superseded_javax_implementations_are_dropped():
    info = MavenInfo(dependencies=[
        {"groupId": "org.hibernate.validator", "artifactId": "hibernate-validator", "version": "6.1.7.Final", "scope": ""},
        {"groupId": "org.apache.commons", "artifactId": "commons-lang3", "version": "3.12.0", "scope": ""},
        {"groupId": "x", "artifactId": "y", "version": "${old.prop}", "scope": ""},
    ])  # fmt: skip
    pom = build_pom(info, {"validation"}, "3.5.0", "21")
    arts = _artifacts(pom)
    assert "hibernate-validator" not in arts
    assert "commons-lang3" in arts and "3.12.0" in pom
    assert "${old.prop}" not in pom


def test_pom_values_are_xml_escaped():
    info = MavenInfo(group_id="a&b", artifact_id="<x>")
    ET.fromstring(build_pom(info, set(), "3.5.0", "21"))  # must stay well-formed


def test_detect_features():
    feats = detect_features(
        {"A.java": "import jakarta.servlet.http.HttpServlet;", "B.java": "import java.sql.Connection;"}
    )
    assert feats == {"web", "jdbc"}


def test_base_package_and_application_class():
    assert (
        base_package(["com.acme.ledger", "com.acme.ledger.util", "com.acme.ledger.api"]) == "com.acme.ledger"
    )
    assert base_package(["com.acme.a", "org.other"]) == ""
    assert "@SpringBootApplication" in application_class("com.acme")
