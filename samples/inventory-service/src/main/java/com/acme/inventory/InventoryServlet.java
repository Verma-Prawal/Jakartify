package com.acme.inventory;

import java.io.IOException;
import java.util.List;

import javax.servlet.ServletException;
import javax.servlet.http.HttpServlet;
import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;

/**
 * GET /inventory          -> all items
 * GET /inventory?sku=ABC  -> one item or 404
 */
public class InventoryServlet extends HttpServlet {

    private InventoryRepository repository;

    @Override
    public void init() throws ServletException {
        String url = getServletContext().getInitParameter("jdbcUrl");
        repository = new InventoryRepository(url != null ? url : "jdbc:h2:mem:inventory;DB_CLOSE_DELAY=-1");
        repository.createSchema();
    }

    @Override
    protected void doGet(HttpServletRequest req, HttpServletResponse resp) throws ServletException, IOException {
        resp.setContentType("application/json");
        String sku = req.getParameter("sku");
        if (sku != null) {
            InventoryItem item = repository.findBySku(sku);
            if (item == null) {
                resp.sendError(HttpServletResponse.SC_NOT_FOUND, "Unknown SKU " + sku);
                return;
            }
            resp.getWriter().write(toJson(item));
            return;
        }
        List<InventoryItem> items = repository.findAll();
        StringBuffer json = new StringBuffer("[");
        for (int i = 0; i < items.size(); i++) {
            if (i > 0) {
                json.append(',');
            }
            json.append(toJson(items.get(i)));
        }
        json.append(']');
        resp.getWriter().write(json.toString());
    }

    static String toJson(InventoryItem item) {
        return "{\"sku\":\"" + escape(item.getSku()) + "\",\"name\":\"" + escape(item.getName())
                + "\",\"quantity\":" + item.getQuantity() + ",\"reorderLevel\":" + item.getReorderLevel()
                + ",\"needsReorder\":" + item.needsReorder() + "}";
    }

    private static String escape(String s) {
        return s == null ? "" : s.replace("\\", "\\\\").replace("\"", "\\\"");
    }
}
