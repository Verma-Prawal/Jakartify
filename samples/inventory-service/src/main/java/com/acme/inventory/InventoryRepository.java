package com.acme.inventory;

import java.sql.Connection;
import java.sql.DriverManager;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.List;

/**
 * Hand-written JDBC repository. Opens a connection per call and closes it in finally blocks.
 */
public class InventoryRepository {

    private final String jdbcUrl;

    public InventoryRepository(String jdbcUrl) {
        this.jdbcUrl = jdbcUrl;
    }

    public void createSchema() {
        Connection conn = null;
        Statement stmt = null;
        try {
            conn = DriverManager.getConnection(jdbcUrl, "sa", "");
            stmt = conn.createStatement();
            stmt.execute("CREATE TABLE IF NOT EXISTS inventory_item ("
                    + "sku VARCHAR(32) PRIMARY KEY, "
                    + "name VARCHAR(100) NOT NULL, "
                    + "quantity INT NOT NULL, "
                    + "reorder_level INT NOT NULL)");
        } catch (SQLException e) {
            throw new IllegalStateException("Could not create schema", e);
        } finally {
            closeQuietly(stmt);
            closeQuietly(conn);
        }
    }

    public void save(InventoryItem item) {
        Connection conn = null;
        PreparedStatement stmt = null;
        try {
            conn = DriverManager.getConnection(jdbcUrl, "sa", "");
            boolean exists = findBySku(conn, item.getSku()) != null;
            if (exists) {
                stmt = conn.prepareStatement(
                        "UPDATE inventory_item SET name = ?, quantity = ?, reorder_level = ? WHERE sku = ?");
                stmt.setString(1, item.getName());
                stmt.setInt(2, item.getQuantity());
                stmt.setInt(3, item.getReorderLevel());
                stmt.setString(4, item.getSku());
            } else {
                stmt = conn.prepareStatement(
                        "INSERT INTO inventory_item (sku, name, quantity, reorder_level) VALUES (?, ?, ?, ?)");
                stmt.setString(1, item.getSku());
                stmt.setString(2, item.getName());
                stmt.setInt(3, item.getQuantity());
                stmt.setInt(4, item.getReorderLevel());
            }
            stmt.executeUpdate();
        } catch (SQLException e) {
            throw new IllegalStateException("Could not save item " + item.getSku(), e);
        } finally {
            closeQuietly(stmt);
            closeQuietly(conn);
        }
    }

    public InventoryItem findBySku(String sku) {
        Connection conn = null;
        try {
            conn = DriverManager.getConnection(jdbcUrl, "sa", "");
            return findBySku(conn, sku);
        } catch (SQLException e) {
            throw new IllegalStateException("Could not load item " + sku, e);
        } finally {
            closeQuietly(conn);
        }
    }

    public List<InventoryItem> findAll() {
        return query("SELECT sku, name, quantity, reorder_level FROM inventory_item ORDER BY sku");
    }

    public List<InventoryItem> findItemsToReorder() {
        return query("SELECT sku, name, quantity, reorder_level FROM inventory_item "
                + "WHERE quantity <= reorder_level ORDER BY sku");
    }

    private List<InventoryItem> query(String sql) {
        Connection conn = null;
        Statement stmt = null;
        ResultSet rs = null;
        List<InventoryItem> items = new ArrayList<InventoryItem>();
        try {
            conn = DriverManager.getConnection(jdbcUrl, "sa", "");
            stmt = conn.createStatement();
            rs = stmt.executeQuery(sql);
            while (rs.next()) {
                items.add(map(rs));
            }
            return items;
        } catch (SQLException e) {
            throw new IllegalStateException("Query failed", e);
        } finally {
            closeQuietly(rs);
            closeQuietly(stmt);
            closeQuietly(conn);
        }
    }

    private InventoryItem findBySku(Connection conn, String sku) throws SQLException {
        PreparedStatement stmt = null;
        ResultSet rs = null;
        try {
            stmt = conn.prepareStatement(
                    "SELECT sku, name, quantity, reorder_level FROM inventory_item WHERE sku = ?");
            stmt.setString(1, sku);
            rs = stmt.executeQuery();
            return rs.next() ? map(rs) : null;
        } finally {
            closeQuietly(rs);
            closeQuietly(stmt);
        }
    }

    private static InventoryItem map(ResultSet rs) throws SQLException {
        return new InventoryItem(rs.getString("sku"), rs.getString("name"), rs.getInt("quantity"),
                rs.getInt("reorder_level"));
    }

    private static void closeQuietly(AutoCloseable resource) {
        if (resource != null) {
            try {
                resource.close();
            } catch (Exception ignored) {
                // nothing useful to do
            }
        }
    }
}
