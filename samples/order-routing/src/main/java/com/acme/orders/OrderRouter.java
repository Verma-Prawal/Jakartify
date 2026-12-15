package com.acme.orders;

import java.io.IOException;
import java.io.InputStream;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Properties;
import java.util.Stack;
import java.util.concurrent.Callable;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;

import javax.annotation.PostConstruct;

public class OrderRouter {

    private final Map<String, String> regionsByPrefix = new HashMap<String, String>();
    private final Stack<Order> history = new Stack<Order>();
    private final OrderValidator validator = new OrderValidator();
    private final AuditLog audit;

    public OrderRouter(AuditLog audit) {
        this.audit = audit;
    }

    @PostConstruct
    public void init() {
        Properties props = new Properties();
        InputStream in = OrderRouter.class.getResourceAsStream("/regions.properties");
        if (in == null) {
            throw new IllegalStateException("regions.properties not found on classpath");
        }
        try {
            props.load(in);
        } catch (IOException e) {
            throw new IllegalStateException("Could not read regions.properties", e);
        } finally {
            try {
                in.close();
            } catch (IOException ignored) {
                // ignore
            }
        }
        for (String key : props.stringPropertyNames()) {
            regionsByPrefix.put(key, props.getProperty(key));
        }
    }

    public Order route(Order order) {
        List<String> errors = validator.validate(order);
        String region = errors.isEmpty() ? regionsByPrefix.get(order.getPostcode().substring(0, 1)) : null;
        if (region == null) {
            order.markRejected();
            audit.record("REJECTED " + order.getId() + " " + (errors.isEmpty() ? "no region" : errors));
        } else {
            order.markRouted(region);
            audit.record("ROUTED " + order.getId() + " -> " + region);
        }
        history.push(order);
        return order;
    }

    /** Undo the most recent routing decision. Returns the order, or null if there is nothing to undo. */
    public Order undoLast() {
        if (history.isEmpty()) {
            return null;
        }
        Order last = history.pop();
        last.reset();
        audit.record("UNDO " + last.getId());
        return last;
    }

    public int historySize() {
        return history.size();
    }

    /** Routes a batch concurrently and returns how many orders were routed successfully. */
    public int routeAll(List<Order> orders) throws InterruptedException {
        ExecutorService pool = Executors.newFixedThreadPool(4);
        try {
            int routed = 0;
            List<Future<OrderStatus>> futures = new java.util.ArrayList<Future<OrderStatus>>();
            for (final Order order : orders) {
                futures.add(pool.submit(new Callable<OrderStatus>() {
                    @Override
                    public OrderStatus call() {
                        synchronized (OrderRouter.this) {
                            return route(order).getStatus();
                        }
                    }
                }));
            }
            for (Future<OrderStatus> f : futures) {
                try {
                    if (f.get() == OrderStatus.ROUTED) {
                        routed++;
                    }
                } catch (ExecutionException e) {
                    throw new IllegalStateException("Routing failed", e.getCause());
                }
            }
            return routed;
        } finally {
            pool.shutdown();
        }
    }
}
