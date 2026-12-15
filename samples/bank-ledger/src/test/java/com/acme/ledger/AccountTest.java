package com.acme.ledger;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.Date;
import java.util.List;

import org.junit.Before;
import org.junit.Test;

public class AccountTest {

    private Account account;
    private Date jan15;

    @Before
    public void setUp() {
        jan15 = DateUtil.parse("2024-01-15");
        account = new Account("ACC-1", "Asha", DateUtil.parse("2024-01-01"));
    }

    @Test
    public void depositAndWithdrawUpdateBalance() {
        account.deposit(10000, jan15, "salary");
        account.withdraw(2500, jan15, "rent");
        assertEquals("balance after deposit and withdrawal", 7500L, account.balance());
        assertEquals(2, account.getTransactions().size());
    }

    @Test(expected = InsufficientFundsException.class)
    public void cannotOverdrawWithoutLimit() {
        account.deposit(1000, jan15, null);
        account.withdraw(1001, jan15, null);
    }

    @Test
    public void overdraftLimitAllowsNegativeBalance() {
        account.setOverdraftLimitCents(500);
        account.withdraw(500, jan15, "within limit");
        assertEquals(-500L, account.balance());
    }

    @Test(expected = IllegalArgumentException.class)
    public void rejectsNonPositiveAmounts() {
        account.deposit(0, jan15, "nothing");
    }

    @Test
    public void transactionIdsAreSequential() {
        Transaction first = account.deposit(100, jan15, null);
        Transaction second = account.deposit(200, jan15, null);
        assertEquals("ACC-1-1", first.getId());
        assertEquals("ACC-1-2", second.getId());
    }

    @Test
    public void filtersTransactionsByDateRange() {
        account.deposit(100, DateUtil.parse("2023-12-31"), "old");
        account.deposit(200, jan15, "in range");
        account.deposit(300, DateUtil.parse("2024-02-01"), "next month");
        List<Transaction> january = account.transactionsBetween(DateUtil.startOfMonth(2024, 1), DateUtil.startOfMonth(2024, 2));
        assertEquals(1, january.size());
        assertTrue("memo of the January transaction", january.get(0).getMemo().equals("in range"));
    }
}
