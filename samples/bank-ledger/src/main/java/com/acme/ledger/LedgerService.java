package com.acme.ledger;

import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.Date;
import java.util.Enumeration;
import java.util.Hashtable;
import java.util.List;

public class LedgerService {

    private final Hashtable<String, Account> accounts = new Hashtable<String, Account>();

    public Account open(String number, String owner, Date openedOn) {
        if (accounts.containsKey(number)) {
            throw new IllegalStateException("Account already exists: " + number);
        }
        Account account = new Account(number, owner, openedOn);
        accounts.put(number, account);
        return account;
    }

    public Account find(String number) {
        Account account = accounts.get(number);
        if (account == null) {
            throw new IllegalArgumentException("Unknown account: " + number);
        }
        return account;
    }

    public void transfer(String fromNumber, String toNumber, long amountCents, Date when) {
        if (fromNumber.equals(toNumber)) {
            throw new IllegalArgumentException("Cannot transfer to the same account");
        }
        Account from = find(fromNumber);
        Account to = find(toNumber);
        from.withdraw(amountCents, when, "Transfer to " + toNumber);
        to.deposit(amountCents, when, "Transfer from " + fromNumber);
    }

    public long totalBalance() {
        long sum = 0;
        Enumeration<Account> e = accounts.elements();
        while (e.hasMoreElements()) {
            sum += e.nextElement().balance();
        }
        return sum;
    }

    public List<Account> accountsByBalanceDesc() {
        List<Account> list = new ArrayList<Account>(accounts.values());
        Collections.sort(list, new Comparator<Account>() {
            @Override
            public int compare(Account a, Account b) {
                int byBalance = Long.compare(b.balance(), a.balance());
                return byBalance != 0 ? byBalance : a.getNumber().compareTo(b.getNumber());
            }
        });
        return list;
    }

    public String monthlyStatement(String number, int year, int month) {
        Account account = find(number);
        Date from = DateUtil.startOfMonth(year, month);
        Date to = month == 12 ? DateUtil.startOfMonth(year + 1, 1) : DateUtil.startOfMonth(year, month + 1);
        StringBuffer sb = new StringBuffer();
        sb.append("Statement ").append(number).append(' ').append(year).append('-');
        sb.append(month < 10 ? "0" + month : String.valueOf(month)).append('\n');
        for (Transaction t : account.transactionsBetween(from, to)) {
            sb.append(t.toString()).append('\n');
        }
        sb.append("Closing balance: ").append(account.balance());
        return sb.toString();
    }
}
