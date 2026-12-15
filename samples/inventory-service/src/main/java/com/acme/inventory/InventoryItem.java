package com.acme.inventory;

public class InventoryItem {

    private String sku;
    private String name;
    private int quantity;
    private int reorderLevel;

    public InventoryItem() {
    }

    public InventoryItem(String sku, String name, int quantity, int reorderLevel) {
        this.sku = sku;
        this.name = name;
        this.quantity = quantity;
        this.reorderLevel = reorderLevel;
    }

    public String getSku() {
        return sku;
    }

    public void setSku(String sku) {
        this.sku = sku;
    }

    public String getName() {
        return name;
    }

    public void setName(String name) {
        this.name = name;
    }

    public int getQuantity() {
        return quantity;
    }

    public void setQuantity(int quantity) {
        this.quantity = quantity;
    }

    public int getReorderLevel() {
        return reorderLevel;
    }

    public void setReorderLevel(int reorderLevel) {
        this.reorderLevel = reorderLevel;
    }

    public boolean needsReorder() {
        return quantity <= reorderLevel;
    }
}
