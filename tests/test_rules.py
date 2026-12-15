from jakartify.java_syntax import is_valid_java
from jakartify.rules import apply_rules, migrate_junit

JUNIT4_TEST = """package com.acme;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import org.junit.Before;
import org.junit.BeforeClass;
import org.junit.Ignore;
import org.junit.Test;

public class CalcTest {

    @BeforeClass
    public static void boot() {}

    @Before
    public void setUp() {}

    @Test
    public void adds() {
        assertEquals("sum, with comma", 4, Calc.add(2, 2));
        assertEquals("plain", Calc.name());
        assertTrue("positive", Calc.add(1, 1) > 0);
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejects() {
        Calc.add(-1, f(1, 2));
    }

    @Ignore
    @Test(timeout = 200)
    public void slow() {}
}
"""


def test_javax_to_jakarta_but_not_jdk_javax():
    code = "import javax.servlet.http.HttpServlet;\nimport javax.persistence.Entity;\nimport javax.annotation.PostConstruct;\nimport javax.sql.DataSource;\nimport javax.crypto.Cipher;\n"
    out = apply_rules(code).code
    assert "jakarta.servlet.http.HttpServlet" in out
    assert "jakarta.persistence.Entity" in out
    assert "jakarta.annotation.PostConstruct" in out
    # javax.sql and javax.crypto are part of the JDK and must not be renamed
    assert "javax.sql.DataSource" in out and "javax.crypto.Cipher" in out


def test_boxed_constructors_and_string_buffer():
    res = apply_rules(
        "class A { Long x = new Long(5); Integer y = new Integer (3); StringBuffer b = new StringBuffer(); Integer[] z = new Integer[2]; }"
    )
    assert "Long.valueOf(5)" in res.code
    assert "Integer.valueOf(3)" in res.code
    assert "StringBuilder b = new StringBuilder()" in res.code
    assert "new Integer[2]" in res.code  # array creation is not a constructor call
    assert {"boxed_constructor_to_valueOf", "stringbuffer_to_stringbuilder"} <= set(res.applied)


def test_junit4_to_junit5_full():
    res = migrate_junit(JUNIT4_TEST)
    c = res.code
    assert "import org.junit.jupiter.api.Test;" in c
    assert "import org.junit.jupiter.api.BeforeEach;" in c
    assert "import org.junit.jupiter.api.BeforeAll;" in c
    assert "import org.junit.jupiter.api.Disabled;" in c
    assert "import static org.junit.jupiter.api.Assertions.assertEquals;" in c
    assert "@BeforeEach" in c and "@BeforeAll" in c and "@Disabled" in c
    # message moves to the end in JUnit 5
    assert 'assertEquals(4, Calc.add(2, 2), "sum, with comma")' in c
    assert 'assertEquals("plain", Calc.name())' in c  # 2 args: first is the expected value, not a message
    assert 'assertTrue(Calc.add(1, 1) > 0, "positive")' in c
    # expected -> assertThrows, with the import added
    assert "assertThrows(IllegalArgumentException.class, () -> {" in c
    assert "import static org.junit.jupiter.api.Assertions.assertThrows;" in c
    assert "Timeout(value = 200" in c
    assert "org.junit.Test;" not in c.replace("org.junit.jupiter.api.Test;", "")
    assert is_valid_java(c)
    assert res.unhandled == []


def test_rules_are_idempotent():
    once = apply_rules(JUNIT4_TEST).code
    twice = apply_rules(once)
    assert twice.code == once
    assert twice.applied == []


def test_unhandled_junit_features_are_reported():
    code = "import org.junit.Test;\nimport org.junit.runner.RunWith;\n@RunWith(Foo.class)\npublic class XTest { @Test public void a() {} }\n"
    res = apply_rules(code)
    assert any("RunWith" in n for n in res.unhandled)


def test_braces_in_strings_do_not_confuse_assert_throws():
    code = """import org.junit.Test;
public class STest {
    @Test(expected = IllegalStateException.class)
    public void weird() {
        String s = "}{ not a brace";
        throw new IllegalStateException(s);
    }
}
"""
    out = migrate_junit(code).code
    assert is_valid_java(out)
    assert '"}{ not a brace"' in out
