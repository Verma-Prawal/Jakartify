package com.acme.orders;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertTrue;

import java.util.List;

import org.junit.Test;

public class OrderValidatorTest {

    private final OrderValidator validator = new OrderValidator();

    @Test
    public void validOrderHasNoErrors() {
        assertTrue(validator.validate(new Order("O-1", "Meera", "500081", 2)).isEmpty());
    }

    @Test
    public void reportsEveryViolation() {
        List<String> errors = validator.validate(new Order(null, " ", "50A", 0));
        assertEquals("all four constraints violated", 4, errors.size());
    }

    @Test
    public void postcodeMustBeSixDigits() {
        List<String> errors = validator.validate(new Order("O-2", "Ravi", "5000812", 1));
        assertEquals(1, errors.size());
        assertEquals("postcode must be 6 digits", errors.get(0));
    }
}
