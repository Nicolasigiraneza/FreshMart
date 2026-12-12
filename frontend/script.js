
// ==========================================
// FRESHMART USER NOTIFICATION SYSTEM
// ==========================================

let cachedProducts = [];

function addNotificationStyles() {
    if (document.getElementById("freshmartNotificationStyles")) return;

    const style = document.createElement("style");
    style.id = "freshmartNotificationStyles";

    style.textContent = `
        #freshmartNotifications {
            position: fixed;
            top: 20px;
            right: 20px;
            z-index: 99999;
            display: flex;
            flex-direction: column;
            gap: 10px;
            width: min(380px, calc(100vw - 40px));
        }

        .freshmart-notification {
            padding: 15px 18px;
            border-radius: 9px;
            background: white;
            color: #222;
            box-shadow: 0 5px 20px rgba(0,0,0,.18);
            border-left: 5px solid #64748b;
            font-size: 14px;
            line-height: 1.5;
            animation: freshmartSlideIn .25s ease;
        }

        .freshmart-notification.success { border-left-color: #16a34a; }
        .freshmart-notification.error { border-left-color: #dc2626; }
        .freshmart-notification.warning { border-left-color: #d97706; }
        .freshmart-notification.info { border-left-color: #2563eb; }

        .freshmart-notification strong {
            display: block;
            margin-bottom: 3px;
        }

        @keyframes freshmartSlideIn {
            from { opacity: 0; transform: translateX(25px); }
            to { opacity: 1; transform: translateX(0); }
        }
    `;

    document.head.appendChild(style);

    const container = document.createElement("div");
    container.id = "freshmartNotifications";
    container.setAttribute("aria-live", "polite");
    container.setAttribute("aria-atomic", "false");

    document.body.appendChild(container);
}


function showNotification(message, type = "info") {
    addNotificationStyles();

    const container = document.getElementById("freshmartNotifications");
    const notification = document.createElement("div");

    const titles = {
        success: "Success",
        error: "Something went wrong",
        warning: "Please check",
        info: "Information"
    };

    notification.className = `freshmart-notification ${type}`;
    notification.setAttribute(
        "role",
        type === "error" ? "alert" : "status"
    );

    const heading = document.createElement("strong");
    heading.textContent = titles[type] || "Information";

    const messageText = document.createElement("span");
    messageText.textContent = message;

    notification.append(heading, messageText);
    container.appendChild(notification);

    setTimeout(() => notification.remove(), 5000);
}


function showMessage(elementId, message, type = "info") {
    const element = document.getElementById(elementId);

    if (element) {
        element.textContent = message;

        element.style.color = {
            success: "#16a34a",
            error: "#dc2626",
            warning: "#d97706",
            info: "#2563eb"
        }[type] || "#2563eb";
    }

    showNotification(message, type);
}


// ==========================================
// API CONNECTION
// ==========================================

async function api(url, options = {}) {
    let response;

    try {
        response = await fetch(url, {
            ...options,
            headers: {
                "Content-Type": "application/json",
                ...options.headers
            }
        });
    } catch (error) {
        throw new Error(
            "Unable to connect to FreshMart. Check your connection and try again."
        );
    }

    let data;

    try {
        data = await response.json();
    } catch (error) {
        throw new Error(
            "The server returned an unexpected response. Please try again."
        );
    }

    if (!response.ok) {
        throw new Error(
            data.error || "Your request could not be completed."
        );
    }

    return data;
}


// ==========================================
// SAFE HTML DISPLAY
// ==========================================

function escapeHTML(value) {
    return String(value ?? "").replace(/[&<>"']/g, character => ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#039;"
    })[character]);
}


// ==========================================
// DASHBOARD
// ==========================================

async function loadDashboard({ notifySuccess = false } = {}) {
    try {
        const [products, branches, customers, report, suppliers] =
            await Promise.all([
                api("/api/products"),
                api("/api/branches"),
                api("/api/customers"),
                api("/api/reports/daily"),
                api("/api/suppliers")
            ]);

        // Keep products available for edit, stock and delete actions.
        cachedProducts = products;

        document.getElementById("productCount").textContent =
            products.length;

        document.getElementById("branchCount").textContent =
            branches.length;

        document.getElementById("customerCount").textContent =
            customers.length;

        document.getElementById("salesTotal").textContent =
            Number(report.total_sales).toLocaleString();

        // PRODUCT TABLE WITH ACTION BUTTONS
        document.getElementById("productTable").innerHTML =
            products.map(p => `
                <tr>
                    <td>${p.id}</td>
                    <td>${escapeHTML(p.name)}</td>
                    <td>${escapeHTML(p.barcode || "-")}</td>
                    <td>${escapeHTML(p.category || "-")}</td>
                    <td>${Number(p.price).toLocaleString()}</td>
                    <td>${p.stock_quantity}</td>
                    <td>
                        <button type="button"
                            class="edit-product"
                            data-id="${p.id}">
                            Edit
                        </button>

                        <button type="button"
                            class="add-stock"
                            data-id="${p.id}">
                            Add Stock
                        </button>
                        <button type="button"
                            class="delete-product"
                            data-id="${p.id}">
                            Delete
                        </button>
                    </td>
                </tr>
            `).join("");

        // SALE PRODUCT SELECT
        document.getElementById("saleProduct").innerHTML =
            '<option value="">Select product</option>' +
            products.map(p => `
                <option value="${p.id}" ${p.stock_quantity <= 0 ? "disabled" : ""}>
                    ${escapeHTML(p.name)} -
                    ${Number(p.price).toLocaleString()} RWF
                    (Stock: ${p.stock_quantity})
                </option>
            `).join("");

        // BRANCH SELECT
        document.getElementById("branchSelect").innerHTML =
            '<option value="">Select branch</option>' +
            branches.map(b => `
                <option value="${b.id}">
                    ${escapeHTML(b.name)}
                </option>
            `).join("");

        // CUSTOMER TABLE
        document.getElementById("customerTable").innerHTML =
            customers.map(c => `
                <tr>
                    <td>${c.id}</td>
                    <td>${escapeHTML(c.full_name)}</td>
                    <td>${escapeHTML(c.phone || "-")}</td>
                    <td>${c.loyalty_points}</td>
                </tr>
            `).join("");

        // BRANCH LIST
        document.getElementById("branchList").innerHTML =
            branches.map(b => `
                <div class="branch">
                    <h3>${escapeHTML(b.name)}</h3>
                    <p>${escapeHTML(b.location)}</p>
                </div>
            `).join("");

        // SUPPLIER TABLE
        document.getElementById("supplierTable").innerHTML =
            suppliers.map(s => `
                <tr>
                    <td>${s.id}</td>
                    <td>${escapeHTML(s.name)}</td>
                    <td>${escapeHTML(s.phone || "-")}</td>
                    <td>${escapeHTML(s.email || "-")}</td>
                </tr>
            `).join("");

        if (notifySuccess) {
            showNotification(
                "Dashboard information refreshed successfully.",
                "success"
            );
        }

    } catch (error) {
        console.error("Dashboard loading error:", error);

        showMessage(
            "productMessage",
            error.message,
            "error"
        );
    }
}


// ==========================================
// ADD PRODUCT
// ==========================================

document.getElementById("productForm").addEventListener(
    "submit",
    async event => {
        event.preventDefault();

        const form = event.currentTarget;
        const submitButton = form.querySelector('[type="submit"]');

        const name = document.getElementById("productName").value.trim();
        const barcode = document.getElementById("barcode").value.trim();
        const category = document.getElementById("category").value.trim();
        const priceValue = document.getElementById("price").value;
        const stockValue = document.getElementById("stock").value;

        if (!name || priceValue === "" || stockValue === "") {
            showMessage(
                "productMessage",
                "Please fill in all required product fields.",
                "warning"
            );
            return;
        }

        const price = Number(priceValue);
        const stock = Number(stockValue);

        if (!Number.isFinite(price) || price < 0) {
            showMessage(
                "productMessage",
                "Please enter a valid price of zero or greater.",
                "warning"
            );
            return;
        }

        if (!Number.isInteger(stock) || stock < 0) {
            showMessage(
                "productMessage",
                "Stock quantity must be a whole number of zero or greater.",
                "warning"
            );
            return;
        }

        try {
            submitButton.disabled = true;

            const result = await api("/api/products", {
                method: "POST",
                body: JSON.stringify({
                    name,
                    barcode: barcode || null,
                    category: category || null,
                    price,
                    stock_quantity: stock
                })
            });

            form.reset();

            showMessage(
                "productMessage",
                result.message || "Product added successfully!",
                "success"
            );

            await loadDashboard();

        } catch (error) {
            showMessage(
                "productMessage",
                error.message,
                "error"
            );

        } finally {
            submitButton.disabled = false;
        }
    }
);


// ==========================================
// PRODUCT MANAGEMENT ACTIONS
// ==========================================

document.getElementById("productTable").addEventListener(
    "click",
    async event => {

        const button = event.target.closest("button[data-id]");

        if (!button) return;

        const productId = Number(button.dataset.id);

        const product = cachedProducts.find(
            p => p.id === productId
        );

        if (!product) {
            showNotification(
                "Product information not found. Refresh the dashboard.",
                "error"
            );
            return;
        }

        try {
            button.disabled = true;

            // EDIT PRODUCT
            if (button.classList.contains("edit-product")) {

                const name = prompt(
                    "Product name:",
                    product.name
                );

                if (name === null) return;

                const barcode = prompt(
                    "Product barcode:",
                    product.barcode || ""
                );

                if (barcode === null) return;

                const category = prompt(
                    "Product category:",
                    product.category || ""
                );

                if (category === null) return;

                const priceInput = prompt(
                    "Product price (RWF):",
                    product.price
                );

                if (priceInput === null) return;

                const price = Number(priceInput);

                if (
                    !name.trim() ||
                    priceInput.trim() === "" ||
                    !Number.isFinite(price) ||
                    price < 0
                ) {
                    showNotification(
                        "Enter a valid product name and price.",
                        "warning"
                    );
                    return;
                }

                const result = await api(
                    `/api/products/${productId}`,
                    {
                        method: "PUT",
                        body: JSON.stringify({
                            name: name.trim(),
                            barcode: barcode.trim() || null,
                            category: category.trim() || null,
                            price
                        })
                    }
                );

                showNotification(
                    result.message || "Product updated successfully!",
                    "success"
                );

                await loadDashboard();
            }

            // ADD STOCK
            else if (button.classList.contains("add-stock")) {

                const quantityInput = prompt(
                    `Current stock: ${product.stock_quantity}\n` +
                    "How many units should be added?"
                );

                if (quantityInput === null) return;

                const quantity = Number(quantityInput);

                if (!Number.isInteger(quantity) || quantity <= 0) {
                    showNotification(
                        "Enter a whole number greater than zero.",
                        "warning"
                    );
                    return;
                }

                const result = await api(
                    `/api/products/${productId}/stock`,
                    {
                        method: "PATCH",
                        body: JSON.stringify({
                            action: "add",
                            quantity
                        })
                    }
                );

                showNotification(result.message, "success");

                await loadDashboard();
            }

            // REMOVE STOCK
            else if (button.classList.contains("remove-stock")) {

                const quantityInput = prompt(
                    `Current stock: ${product.stock_quantity}\n` +
                    "How many units should be removed?"
                );

                if (quantityInput === null) return;

                const quantity = Number(quantityInput);

                if (!Number.isInteger(quantity) || quantity <= 0) {
                    showNotification(
                        "Enter a whole number greater than zero.",
                        "warning"
                    );
                    return;
                }

                const result = await api(
                    `/api/products/${productId}/stock`,
                    {
                        method: "PATCH",
                        body: JSON.stringify({
                            action: "remove",
                            quantity
                        })
                    }
                );

                showNotification(result.message, "success");

                await loadDashboard();
            }

            // DELETE PRODUCT
            else if (button.classList.contains("delete-product")) {

                const confirmed = confirm(
                    `Are you sure you want to delete ${product.name}?`
                );

                if (!confirmed) return;

                const result = await api(
                    `/api/products/${productId}`,
                    {
                        method: "DELETE"
                    }
                );

                showNotification(
                    result.message,
                    "success"
                );

                await loadDashboard();
            }

        } catch (error) {
            showNotification(
                error.message,
                "error"
            );

        } finally {
            button.disabled = false;
        }
    }
);


// ==========================================
// COMPLETE SALE
// ==========================================

document.getElementById("saleForm").addEventListener(
    "submit",
    async event => {
        event.preventDefault();

        const form = event.currentTarget;
        const submitButton = form.querySelector('[type="submit"]');

        const branchId = document.getElementById("branchSelect").value;
        const productId = document.getElementById("saleProduct").value;

        const quantityValue =
            document.getElementById("saleQuantity").value;

        if (!branchId) {
            showMessage(
                "saleMessage",
                "Please select a branch before completing the sale.",
                "warning"
            );
            return;
        }

        if (!productId) {
            showMessage(
                "saleMessage",
                "Please select a product for this sale.",
                "warning"
            );
            return;
        }

        const quantity = Number(quantityValue);

        if (!Number.isInteger(quantity) || quantity <= 0) {
            showMessage(
                "saleMessage",
                "Please enter a valid quantity greater than zero.",
                "warning"
            );
            return;
        }

        try {
            submitButton.disabled = true;

            const result = await api("/api/sales", {
                method: "POST",
                body: JSON.stringify({
                    branch_id: Number(branchId),
                    items: [{
                        product_id: Number(productId),
                        quantity
                    }]
                })
            });

            showMessage(
                "saleMessage",
                `Sale completed! Receipt #${result.sale_id}. ` +
                `Total: ${Number(result.total_amount).toLocaleString()} RWF`,
                "success"
            );

            form.reset();

            await loadDashboard();

        } catch (error) {
            showMessage(
                "saleMessage",
                error.message,
                "error"
            );

        } finally {
            submitButton.disabled = false;
        }
    }
);


// ==========================================
// START FRESHMART
// ==========================================

addNotificationStyles();
loadDashboard();
