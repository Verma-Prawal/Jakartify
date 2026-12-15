package com.acme.orders;

import javax.validation.constraints.Min;
import javax.validation.constraints.NotNull;
import javax.validation.constraints.Pattern;

public class Order {

    @NotNull
    private final String id;

    @NotNull
    private final String customer;

    @Pattern(regexp = "\\d{6}")
    private final String postcode;

    @Min(1)
    private final int quantity;

    private OrderStatus status = OrderStatus.NEW;
    private String region;

    public Order(String id, String customer, String postcode, int quantity) {
        this.id = id;
        this.customer = customer;
        this.postcode = postcode;
        this.quantity = quantity;
    }

    public String getId() {
        return id;
    }

    public String getCustomer() {
        return customer;
    }

    public String getPostcode() {
        return postcode;
    }

    public int getQuantity() {
        return quantity;
    }

    public OrderStatus getStatus() {
        return status;
    }

    public String getRegion() {
        return region;
    }

    void markRouted(String region) {
        this.region = region;
        this.status = OrderStatus.ROUTED;
    }

    void markRejected() {
        this.region = null;
        this.status = OrderStatus.REJECTED;
    }

    void reset() {
        this.region = null;
        this.status = OrderStatus.NEW;
    }
}
