package com.acme.orders;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/** Buffers audit lines and flushes them to a sink. Relies on finalize() as a safety net. */
public class AuditLog {

    private final List<String> buffer = new ArrayList<String>();
    private final List<String> sink;
    private boolean closed;

    public AuditLog(List<String> sink) {
        this.sink = sink;
    }

    public synchronized void record(String line) {
        if (closed) {
            throw new IllegalStateException("Audit log is closed");
        }
        buffer.add(line);
        if (buffer.size() >= 10) {
            flush();
        }
    }

    public synchronized void flush() {
        sink.addAll(buffer);
        buffer.clear();
    }

    public synchronized void close() {
        if (!closed) {
            flush();
            closed = true;
        }
    }

    public synchronized List<String> pending() {
        return Collections.unmodifiableList(new ArrayList<String>(buffer));
    }

    @Override
    protected void finalize() throws Throwable {
        try {
            close();
        } finally {
            super.finalize();
        }
    }
}
