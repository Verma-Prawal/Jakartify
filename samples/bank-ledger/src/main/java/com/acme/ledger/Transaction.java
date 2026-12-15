package com.acme.ledger;

import java.util.Date;

public class Transaction {

    private final String id;
    private final TransactionType type;
    private final long amountCents;
    private final Date timestamp;
    private final String memo;

    public Transaction(String id, TransactionType type, long amountCents, Date timestamp, String memo) {
        if (amountCents <= 0) {
            throw new IllegalArgumentException("Amount must be positive");
        }
        this.id = id;
        this.type = type;
        this.amountCents = amountCents;
        this.timestamp = new Date(timestamp.getTime());
        this.memo = memo == null ? "" : memo;
    }

    public String getId() {
        return id;
    }

    public TransactionType getType() {
        return type;
    }

    public long getAmountCents() {
        return amountCents;
    }

    public Date getTimestamp() {
        return new Date(timestamp.getTime());
    }

    public String getMemo() {
        return memo;
    }

    public long signedAmount() {
        return type == TransactionType.DEPOSIT ? amountCents : -amountCents;
    }

    @Override
    public String toString() {
        StringBuffer sb = new StringBuffer();
        sb.append(DateUtil.format(timestamp)).append(' ');
        sb.append(type).append(' ');
        sb.append(amountCents);
        if (memo.length() > 0) {
            sb.append(" (").append(memo).append(')');
        }
        return sb.toString();
    }
}
