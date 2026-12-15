package com.acme.inventory;

import java.util.Calendar;
import java.util.Date;

public class StockCalculator {

    /** Whole days the current stock lasts at the given average daily usage. */
    public int daysOfCover(int quantity, double averageDailyUsage) {
        if (averageDailyUsage <= 0) {
            return Integer.MAX_VALUE;
        }
        return (int) Math.floor(quantity / averageDailyUsage);
    }

    /** Last day an order can be placed so that it arrives before stock runs out. */
    public Date latestReorderDate(Date today, int quantity, double averageDailyUsage, int leadTimeDays) {
        int cover = daysOfCover(quantity, averageDailyUsage);
        if (cover == Integer.MAX_VALUE) {
            return null;
        }
        Calendar calendar = Calendar.getInstance();
        calendar.setTime(today);
        calendar.add(Calendar.DAY_OF_MONTH, Math.max(0, cover - leadTimeDays));
        return calendar.getTime();
    }

    /** Quantity to order to cover lead time plus the target number of days, never negative. */
    public int suggestedOrderQuantity(int quantity, double averageDailyUsage, int leadTimeDays, int targetDays) {
        double needed = averageDailyUsage * (leadTimeDays + targetDays) - quantity;
        return needed <= 0 ? 0 : (int) Math.ceil(needed);
    }
}
