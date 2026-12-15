package com.acme.ledger;

public class InsufficientFundsException extends RuntimeException {

    private final String accountNumber;
    private final long requestedCents;

    public InsufficientFundsException(String accountNumber, long requestedCents, long balanceCents) {
        super("Account " + accountNumber + " cannot withdraw " + requestedCents + " (balance " + balanceCents + ")");
        this.accountNumber = accountNumber;
        this.requestedCents = requestedCents;
    }

    public String getAccountNumber() {
        return accountNumber;
    }

    public long getRequestedCents() {
        return requestedCents;
    }
}
