package com.acme.inventory;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertNotNull;
import static org.junit.Assert.assertNull;

import java.util.List;

import org.junit.Before;
import org.junit.Test;

public class InventoryRepositoryTest {

    private InventoryRepository repo;

    @Before
    public void setUp() {
        repo = new InventoryRepository("jdbc:h2:mem:test" + System.nanoTime() + ";DB_CLOSE_DELAY=-1");
        repo.createSchema();
        repo.save(new InventoryItem("B-200", "Bolt", 40, 50));
        repo.save(new InventoryItem("A-100", "Anchor", 120, 20));
    }

    @Test
    public void findsItemBySku() {
        InventoryItem item = repo.findBySku("A-100");
        assertNotNull(item);
        assertEquals("Anchor", item.getName());
        assertEquals(120, item.getQuantity());
    }

    @Test
    public void unknownSkuReturnsNull() {
        assertNull(repo.findBySku("NOPE"));
    }

    @Test
    public void saveUpdatesExistingItem() {
        repo.save(new InventoryItem("A-100", "Anchor XL", 5, 20));
        InventoryItem item = repo.findBySku("A-100");
        assertEquals("Anchor XL", item.getName());
        assertEquals("updated quantity", 5, item.getQuantity());
        assertEquals(2, repo.findAll().size());
    }

    @Test
    public void listsItemsInSkuOrder() {
        List<InventoryItem> all = repo.findAll();
        assertEquals("A-100", all.get(0).getSku());
        assertEquals("B-200", all.get(1).getSku());
    }

    @Test
    public void findsItemsBelowReorderLevel() {
        List<InventoryItem> toReorder = repo.findItemsToReorder();
        assertEquals(1, toReorder.size());
        assertEquals("B-200", toReorder.get(0).getSku());
    }
}
