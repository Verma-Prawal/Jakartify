package com.acme.inventory;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;

import java.text.SimpleDateFormat;
import java.util.Date;

import org.junit.Test;

public class StockCalculatorTest {

    private final StockCalculator calc = new StockCalculator();

    @Test
    public void daysOfCoverRoundsDown() {
        assertEquals(3, calc.daysOfCover(10, 3.0));
    }

    @Test
    public void noUsageMeansInfiniteCover() {
        assertEquals(Integer.MAX_VALUE, calc.daysOfCover(10, 0));
    }

    @Test
    public void latestReorderDateSubtractsLeadTime() throws Exception {
        SimpleDateFormat f = new SimpleDateFormat("yyyy-MM-dd");
        Date today = f.parse("2024-03-28");
        Date reorder = calc.latestReorderDate(today, 100, 10.0, 3);
        assertEquals("10 days of cover minus 3 days lead time", "2024-04-04", f.format(reorder));
    }

    @Test
    public void latestReorderDateIsNullWithoutUsage() throws Exception {
        assertNull(calc.latestReorderDate(new Date(), 5, 0, 2));
    }

    @Test
    public void suggestedQuantityIsNeverNegative() {
        assertEquals(0, calc.suggestedOrderQuantity(500, 2.0, 5, 10));
        assertEquals(25, calc.suggestedOrderQuantity(5, 2.0, 5, 10));
    }
}
