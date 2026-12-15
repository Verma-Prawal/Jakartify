package com.acme.orders;

import java.util.ArrayList;
import java.util.List;

/** Mirrors the bean-validation constraints declared on {@link Order}, without needing a provider. */
public class OrderValidator {

    public List<String> validate(Order order) {
        List<String> errors = new ArrayList<String>();
        if (order.getId() == null) {
            errors.add("id must not be null");
        }
        if (order.getCustomer() == null || order.getCustomer().trim().isEmpty()) {
            errors.add("customer must not be blank");
        }
        if (order.getPostcode() == null || !order.getPostcode().matches("\\d{6}")) {
            errors.add("postcode must be 6 digits");
        }
        if (order.getQuantity() < new Integer(1).intValue()) {
            errors.add("quantity must be at least 1");
        }
        return errors;
    }
}
