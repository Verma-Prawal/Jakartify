package com.acme.ledger;

import java.util.ArrayList;
import java.util.Collections;
import java.util.Date;
import java.util.List;
import java.util.Vector;

public class Account {

    private final String number;
    private final String owner;
    private final Date openedOn;
    private final Vector<Transaction> transactions = new Vector<Transaction>();
    private Long overdraftLimitCents = new Long(0);

    public Account(String number, String owner, Date openedOn) {
        if (number == null || number.trim().length() == 0) {
            throw new IllegalArgumentException("Account number is required");
        }
        this.number = number;
        this.owner = owner;
        this.openedOn = new Date(openedOn.getTime());
    }

    public String getNumber() {
        return number;
    }

    public String getOwner() {
        return owner;
    }

    public Date getOpenedOn() {
        return new Date(openedOn.getTime());
    }

    public void setOverdraftLimitCents(long limitCents) {
        if (limitCents < 0) {
            throw new IllegalArgumentException("Overdraft limit cannot be negative");
        }
        this.overdraftLimitCents = new Long(limitCents);
    }

    public long getOverdraftLimitCents() {
        return overdraftLimitCents.longValue();
    }

    public Transaction deposit(long amountCents, Date when, String memo) {
        return record(TransactionType.DEPOSIT, amountCents, when, memo);
    }

    public Transaction withdraw(long amountCents, Date when, String memo) {
        long balance = balance();
        if (balance - amountCents < -overdraftLimitCents.longValue()) {
            throw new InsufficientFundsException(number, amountCents, balance);
        }
        return record(TransactionType.WITHDRAWAL, amountCents, when, memo);
    }

    public long balance() {
        long total = 0;
        for (Transaction t : transactions) {
            total += t.signedAmount();
        }
        return total;
    }

    /** Transactions with from &lt;= timestamp &lt; to. */
    public List<Transaction> transactionsBetween(Date from, Date to) {
        List<Transaction> result = new ArrayList<Transaction>();
        for (Transaction t : transactions) {
            Date ts = t.getTimestamp();
            if (!ts.before(from) && ts.before(to)) {
                result.add(t);
            }
        }
        return result;
    }

    public List<Transaction> getTransactions() {
        return Collections.unmodifiableList(transactions);
    }

    private Transaction record(TransactionType type, long amountCents, Date when, String memo) {
        String id = number + "-" + new Integer(transactions.size() + 1);
        Transaction t = new Transaction(id, type, amountCents, when, memo);
        transactions.add(t);
        return t;
    }
}
