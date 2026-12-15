package com.acme.ledger;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.Date;
import java.util.List;

import org.junit.Before;
import org.junit.Test;

public class LedgerServiceTest {

    private LedgerService ledger;
    private Date day;

    @Before
    public void setUp() {
        ledger = new LedgerService();
        day = DateUtil.parse("2024-05-10");
        ledger.open("A", "Asha", DateUtil.parse("2024-01-01")).deposit(5000, day, "seed");
        ledger.open("B", "Bilal", DateUtil.parse("2024-01-01")).deposit(1000, day, "seed");
    }

    @Test
    public void transferMovesMoneyBetweenAccounts() {
        ledger.transfer("A", "B", 1500, day);
        assertEquals(3500L, ledger.find("A").balance());
        assertEquals(2500L, ledger.find("B").balance());
        assertEquals("money is conserved", 6000L, ledger.totalBalance());
    }

    @Test(expected = IllegalStateException.class)
    public void cannotOpenDuplicateAccount() {
        ledger.open("A", "Someone else", day);
    }

    @Test(expected = InsufficientFundsException.class)
    public void failedTransferDoesNotPartiallyApply() {
        try {
            ledger.transfer("B", "A", 999999, day);
        } finally {
            assertEquals(1000L, ledger.find("B").balance());
            assertEquals(5000L, ledger.find("A").balance());
        }
    }

    @Test
    public void sortsAccountsByBalanceDescending() {
        List<Account> sorted = ledger.accountsByBalanceDesc();
        assertEquals("A", sorted.get(0).getNumber());
        assertEquals("B", sorted.get(1).getNumber());
    }

    @Test
    public void monthlyStatementListsOnlyThatMonth() {
        ledger.find("A").deposit(250, DateUtil.parse("2024-06-03"), "june");
        String may = ledger.monthlyStatement("A", 2024, 5);
        assertTrue(may.startsWith("Statement A 2024-05"));
        assertTrue("May statement must not contain June", !may.contains("june"));
        assertTrue(may.endsWith("Closing balance: 5250"));
    }
}
