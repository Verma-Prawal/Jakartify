package com.acme.ledger;

import static org.junit.Assert.assertEquals;

import org.junit.Test;

public class DateUtilTest {

    @Test
    public void formatsAndParsesRoundTrip() {
        assertEquals("round trip", "2024-02-29", DateUtil.format(DateUtil.parse("2024-02-29")));
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsInvalidDate() {
        DateUtil.parse("2023-02-30");
    }

    @Test
    public void startOfMonthIsFirstDay() {
        assertEquals("2024-03-01", DateUtil.format(DateUtil.startOfMonth(2024, 3)));
    }
}
