package com.acme.orders;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNull;
import static org.junit.Assert.assertTrue;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

import org.junit.After;
import org.junit.Before;
import org.junit.Test;

public class OrderRouterTest {

    private List<String> sink;
    private AuditLog audit;
    private OrderRouter router;

    @Before
    public void setUp() {
        sink = new ArrayList<String>();
        audit = new AuditLog(sink);
        router = new OrderRouter(audit);
        router.init();
    }

    @After
    public void tearDown() {
        audit.close();
    }

    @Test
    public void routesByPostcodePrefix() {
        Order order = router.route(new Order("O-1", "Meera", "500081", 1));
        assertEquals(OrderStatus.ROUTED, order.getStatus());
        assertEquals("SOUTH", order.getRegion());
    }

    @Test
    public void rejectsUnknownRegion() {
        Order order = router.route(new Order("O-2", "Kabir", "900001", 1));
        assertEquals("prefix 9 has no region", OrderStatus.REJECTED, order.getStatus());
        assertNull(order.getRegion());
    }

    @Test
    public void undoRestoresLastOrder() {
        router.route(new Order("O-3", "Anu", "110001", 1));
        Order undone = router.undoLast();
        assertEquals("O-3", undone.getId());
        assertEquals(OrderStatus.NEW, undone.getStatus());
        assertEquals(0, router.historySize());
        assertNull(router.undoLast());
    }

    @Test
    public void routesBatchConcurrently() throws Exception {
        List<Order> batch = Arrays.asList(
                new Order("B-1", "A", "110001", 1),
                new Order("B-2", "B", "400001", 1),
                new Order("B-3", "C", "900001", 1),
                new Order("B-4", "D", "700001", 1));
        assertEquals(3, router.routeAll(batch));
        assertEquals(4, router.historySize());
    }

    @Test
    public void auditLogIsFlushedOnClose() {
        router.route(new Order("O-5", "Zoya", "600001", 1));
        audit.close();
        assertTrue(sink.get(0).startsWith("ROUTED O-5"));
    }

    @Test(expected = IllegalStateException.class)
    public void closedAuditLogRejectsWrites() {
        audit.close();
        audit.record("late");
    }
}
