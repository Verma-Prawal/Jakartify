package com.acme.ledger;

import java.text.ParseException;
import java.text.SimpleDateFormat;
import java.util.Calendar;
import java.util.Date;

/**
 * Date helpers. SimpleDateFormat is not thread-safe, so a new instance is created per call.
 */
public final class DateUtil {

    private static final String PATTERN = "yyyy-MM-dd";

    private DateUtil() {
    }

    public static String format(Date date) {
        return new SimpleDateFormat(PATTERN).format(date);
    }

    public static Date parse(String text) {
        SimpleDateFormat format = new SimpleDateFormat(PATTERN);
        format.setLenient(false);
        try {
            return format.parse(text);
        } catch (ParseException e) {
            throw new IllegalArgumentException("Invalid date: " + text, e);
        }
    }

    public static Date startOfMonth(int year, int month) {
        Calendar calendar = Calendar.getInstance();
        calendar.clear();
        calendar.set(year, month - 1, 1);
        return calendar.getTime();
    }
}
