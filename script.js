const $ = (id) => document.getElementById(id);

const elements = {
    lostButton: $("lostBtn"),
    foundButton: $("foundBtn"),
    lostForm: $("lostForm"),
    foundForm: $("foundForm"),
    lostMessage: $("message"),
    foundMessage: $("foundMessage"),
    submitLost: $("submitLost"),
    submitFound: $("submitFound"),
    cancelLost: $("cancelLostEdit"),
    cancelFound: $("cancelFoundEdit"),
    reports: $("recentItemsContainer"),
    emptyReports: $("emptyReportsMessage"),
    matches: $("matchesContainer"),
    emptyMatches: $("emptyMatchesMessage"),
    search: $("reportSearch"),
    categoryFilter: $("categoryFilter"),
    typeFilter: $("typeFilter"),
    statusFilter: $("statusFilter"),
    clearFilters: $("clearFilters"),
    lostCount: $("lostCount"),
    foundCount: $("foundCount"),
    matchCount: $("matchCount"),
    connectionStatus: $("connectionStatus"),
    deleteDialog: $("deleteDialog"),
    deleteDialogMessage: $("deleteDialogMessage"),
    cancelDelete: $("cancelDelete"),
    confirmDelete: $("confirmDelete")
};
const account = {
    button: $("accountButton"), dialog: $("authDialog"), close: $("closeAuth"),
    signedOut: $("signedOutPanel"), signedIn: $("signedInPanel"), loginTab: $("loginTab"),
    registerTab: $("registerTab"), loginForm: $("loginForm"), registerForm: $("registerForm"),
    message: $("authMessage"), name: $("accountName"), email: $("accountEmail"),
    adminLink: $("adminLink"), logout: $("logoutButton")
};

const chat = {
    launcher: $("chatLauncher"),
    widget: $("chatWidget"),
    close: $("closeChat"),
    messages: $("chatMessages"),
    form: $("chatForm"),
    input: $("chatInput"),
    mode: $("chatMode")
};
let chatHistory = [];

let items = [];
let suggestions = [];
let editingReport = null;
let reportPendingDeletion = null;
let currentUser = null;

const today = new Date().toISOString().split("T")[0];
$("lostDate").max = today;
$("foundDate").max = today;

async function api(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (options.body && !(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
    const response = await fetch(path, {
        headers,
        ...options
    });
    if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || "Something went wrong. Please try again.");
    }
    return response.status === 204 ? null : response.json();
}

async function refreshData() {
    try {
        setConnectionState("loading", "Updating reports…");
        [items, suggestions] = await Promise.all([
            api("/api/items"),
            api("/api/matches")
        ]);
        renderAll();
        setConnectionState("online", "Connected to CampusConnect database");
    } catch (error) {
        setConnectionState(
            "error",
            location.protocol === "file:"
                ? "Backend is not running. Start Flask and open http://127.0.0.1:5000"
                : error.message
        );
    }
}

async function refreshAccount() {
    const result = await api("/api/auth/me");
    currentUser = result.user;
    account.button.textContent = currentUser ? currentUser.name : "Sign in";
    account.signedOut.hidden = Boolean(currentUser);
    account.signedIn.hidden = !currentUser;
    if (currentUser) {
        account.name.textContent = currentUser.name;
        account.email.textContent = currentUser.email;
        account.adminLink.hidden = currentUser.role !== "admin";
    }
}

function setConnectionState(state, text) {
    elements.connectionStatus.className = "connection-status " + state;
    elements.connectionStatus.textContent = text;
    elements.connectionStatus.hidden = state !== "error";
}

function capitalize(value) {
    return value.charAt(0).toUpperCase() + value.slice(1);
}

function formatDate(value) {
    return new Date(value + "T00:00:00").toLocaleDateString();
}

function addDetail(card, label, value) {
    const paragraph = document.createElement("p");
    const strong = document.createElement("strong");
    strong.textContent = label + ": ";
    paragraph.append(strong, value);
    card.appendChild(paragraph);
}

function makeButton(text, className, label, handler) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    button.textContent = text;
    button.setAttribute("aria-label", label);
    button.addEventListener("click", handler);
    return button;
}

function renderReportCard(item) {
    const card = document.createElement("article");
    card.className = "item-card " + item.reportType + "-item";
    card.dataset.searchText = [item.itemName, item.category, item.location, item.description]
        .join(" ").toLowerCase();
    card.dataset.category = item.category;
    card.dataset.reportType = item.reportType;
    card.dataset.status = item.status;

    const title = document.createElement("h3");
    title.textContent = item.itemName;
    card.appendChild(title);
    if (item.imageUrl) {
        const image = document.createElement("img");
        image.className = "report-image"; image.src = item.imageUrl; image.alt = "Photo of " + item.itemName;
        card.appendChild(image);
    }
    addDetail(card, "Category", item.category);
    addDetail(card, "Location", item.location);
    addDetail(card, "Date", formatDate(item.eventDate));
    addDetail(card, "Description", item.description);

    const status = document.createElement("span");
    status.className = "item-status " + item.status + "-status";
    status.textContent = capitalize(item.reportType) + " · " + capitalize(item.status);
    card.appendChild(status);

    const actions = document.createElement("div");
    actions.className = "item-actions";
    if (item.isOwner) actions.append(
        makeButton("Edit", "edit-report", "Edit " + item.itemName, () => startEditing(item)),
        makeButton("Delete", "delete-report", "Delete " + item.itemName, () => requestDeletion(item))
    );

    if (item.isOwner && item.status === "matched") {
        actions.append(makeButton(
            "Mark Returned", "return-report", "Mark " + item.itemName + " as returned",
            () => changeStatus(item.id, "returned")
        ));
    } else if (item.isOwner && item.status === "returned") {
        actions.append(makeButton(
            "Reopen", "reopen-report", "Reopen " + item.itemName,
            () => changeStatus(item.id, "open")
        ));
    }

    card.appendChild(actions);
    elements.reports.appendChild(card);
}

function renderReports() {
    elements.reports.querySelectorAll(".item-card").forEach((card) => card.remove());
    items.forEach(renderReportCard);
    applyFilters();
}

function renderMatches() {
    elements.matches.querySelectorAll(".match-card").forEach((card) => card.remove());
    const confirmed = items.filter((item) => item.reportType === "lost" && item.status === "matched").length;

    if (suggestions.length === 0) {
        elements.emptyMatches.textContent = confirmed
            ? `No new suggestions. ${confirmed} ${confirmed === 1 ? "match is" : "matches are"} currently confirmed.`
            : "No possible matches found yet.";
        elements.emptyMatches.style.display = "block";
        return;
    }

    elements.emptyMatches.style.display = "none";
    suggestions.forEach((suggestion) => {
        const card = document.createElement("article");
        card.className = "match-card";

        const score = document.createElement("span");
        score.className = "match-score";
        score.textContent = suggestion.score + "% match";

        const pair = document.createElement("div");
        pair.className = "match-pair";
        const lost = matchItem("LOST", suggestion.lostItem.itemName);
        const arrow = document.createElement("span");
        arrow.className = "match-arrow";
        arrow.textContent = "↔";
        arrow.setAttribute("aria-hidden", "true");
        const found = matchItem("FOUND", suggestion.foundItem.itemName);
        pair.append(lost, arrow, found);

        const reasons = document.createElement("p");
        reasons.className = "match-reasons";
        reasons.textContent = "Why: " + suggestion.reasons.join(", ");

        const button = makeButton(
            "Confirm Match", "confirm-match",
            `Confirm match between ${suggestion.lostItem.itemName} and ${suggestion.foundItem.itemName}`,
            () => confirmMatch(suggestion.lostItem.id, suggestion.foundItem.id)
        );
        card.append(score, pair, reasons, button);
        elements.matches.appendChild(card);
    });
}

function matchItem(label, name) {
    const wrapper = document.createElement("div");
    wrapper.className = "match-item";
    const small = document.createElement("small");
    small.textContent = label;
    const strong = document.createElement("strong");
    strong.textContent = name;
    wrapper.append(small, strong);
    return wrapper;
}

function renderStatistics() {
    elements.lostCount.textContent = items.filter((item) => item.reportType === "lost").length;
    elements.foundCount.textContent = items.filter((item) => item.reportType === "found").length;
    elements.matchCount.textContent = items.filter(
        (item) => item.reportType === "lost" && ["matched", "returned"].includes(item.status)
    ).length;
}

function renderAll() {
    renderReports();
    renderMatches();
    renderStatistics();
}

function applyFilters() {
    const cards = [...document.querySelectorAll(".item-card")];
    const search = elements.search.value.trim().toLowerCase();
    let visible = 0;
    cards.forEach((card) => {
        const show = card.dataset.searchText.includes(search)
            && (elements.categoryFilter.value === "all" || card.dataset.category === elements.categoryFilter.value)
            && (elements.typeFilter.value === "all" || card.dataset.reportType === elements.typeFilter.value)
            && (elements.statusFilter.value === "all" || card.dataset.status === elements.statusFilter.value);
        card.hidden = !show;
        if (show) visible += 1;
    });
    elements.emptyReports.textContent = cards.length ? "No matching reports found." : "No items reported yet.";
    elements.emptyReports.style.display = visible ? "none" : "block";
}

function reportPayload(type) {
    const found = type === "found";
    return {
        itemName: $(found ? "foundItemName" : "itemName").value.trim(),
        category: $(found ? "foundCategory" : "category").value,
        location: $(found ? "foundLocation" : "location").value.trim(),
        eventDate: $(found ? "foundDate" : "lostDate").value,
        description: $(found ? "foundDescription" : "description").value.trim(),
        reportType: type
    };
}

function reportFormData(type) {
    const payload = reportPayload(type);
    const data = new FormData();
    Object.entries(payload).forEach(([key, value]) => data.append(key, value));
    const found = type === "found";
    const image = $(found ? "foundImage" : "lostImage").files[0];
    if (image) data.append("image", image);
    data.append("isPrivate", $(found ? "foundPrivate" : "lostPrivate").checked ? "true" : "false");
    return data;
}

async function submitReport(type, form, messageElement) {
    const payload = reportPayload(type);
    if (!currentUser) { account.dialog.showModal(); account.message.textContent = "Please sign in before submitting a report."; return; }
    const isEditing = editingReport && editingReport.reportType === type;
    const path = isEditing ? `/api/items/${editingReport.id}` : "/api/items";
    try {
        setFormBusy(form, true);
        await api(path, { method: isEditing ? "PUT" : "POST", body: reportFormData(type) });
        messageElement.textContent = `${payload.itemName} ${isEditing ? "was updated" : "was reported"} successfully.`;
        messageElement.className = "success-message";
        stopEditing(type);
        await refreshData();
    } catch (error) {
        messageElement.textContent = error.message;
        messageElement.className = "error-message";
    } finally {
        setFormBusy(form, false);
    }
}

function setFormBusy(form, busy) {
    form.querySelectorAll("button, input, select, textarea").forEach((control) => {
        control.disabled = busy;
    });
}

function showForm(type) {
    if (editingReport && editingReport.reportType !== type) {
        stopEditing(editingReport.reportType);
    }
    const showLost = type === "lost";
    elements.lostForm.style.display = showLost ? "block" : "none";
    elements.foundForm.style.display = showLost ? "none" : "block";
    (showLost ? elements.lostForm : elements.foundForm).scrollIntoView({ behavior: "smooth" });
}

function startEditing(item) {
    editingReport = { id: item.id, reportType: item.reportType };
    const found = item.reportType === "found";
    $(found ? "foundItemName" : "itemName").value = item.itemName;
    $(found ? "foundCategory" : "category").value = item.category;
    $(found ? "foundLocation" : "location").value = item.location;
    $(found ? "foundDate" : "lostDate").value = item.eventDate;
    $(found ? "foundDescription" : "description").value = item.description;
    $(found ? "foundPrivate" : "lostPrivate").checked = item.isPrivate;
    (found ? elements.submitFound : elements.submitLost).textContent = "Update Report";
    (found ? elements.cancelFound : elements.cancelLost).hidden = false;
    showForm(item.reportType);
}

function stopEditing(type) {
    const found = type === "found";
    const form = found ? elements.foundForm : elements.lostForm;
    form.reset();
    (found ? elements.submitFound : elements.submitLost).textContent = found ? "Submit Found Report" : "Submit Report";
    (found ? elements.cancelFound : elements.cancelLost).hidden = true;
    editingReport = null;
}

function requestDeletion(item) {
    reportPendingDeletion = item;
    elements.deleteDialogMessage.textContent = `The report “${item.itemName}” will be permanently removed. This action cannot be undone.`;
    elements.deleteDialog.showModal();
}

async function confirmDeletion() {
    if (!reportPendingDeletion) return;
    const deletedItem = reportPendingDeletion;
    elements.confirmDelete.disabled = true;
    try {
        await api(`/api/items/${deletedItem.id}`, { method: "DELETE" });
        if (editingReport && editingReport.id === deletedItem.id) {
            stopEditing(editingReport.reportType);
        }
        reportPendingDeletion = null;
        elements.deleteDialog.close();
        await refreshData();
    } catch (error) {
        elements.deleteDialogMessage.textContent = error.message;
    } finally {
        elements.confirmDelete.disabled = false;
    }
}

async function confirmMatch(lostId, foundId) {
    try {
        await api("/api/matches", { method: "POST", body: JSON.stringify({ lostId, foundId }) });
        await refreshData();
        document.querySelector("#statistics").scrollIntoView({ behavior: "smooth" });
    } catch (error) {
        setConnectionState("error", error.message);
    }
}

async function changeStatus(itemId, status) {
    try {
        await api(`/api/items/${itemId}/status`, { method: "PATCH", body: JSON.stringify({ status }) });
        await refreshData();
    } catch (error) {
        setConnectionState("error", error.message);
    }
}

elements.lostButton.addEventListener("click", () => showForm("lost"));
elements.foundButton.addEventListener("click", () => showForm("found"));
elements.lostForm.addEventListener("submit", (event) => {
    event.preventDefault();
    submitReport("lost", elements.lostForm, elements.lostMessage);
});
elements.foundForm.addEventListener("submit", (event) => {
    event.preventDefault();
    submitReport("found", elements.foundForm, elements.foundMessage);
});
elements.cancelLost.addEventListener("click", () => stopEditing("lost"));
elements.cancelFound.addEventListener("click", () => stopEditing("found"));
[elements.search, elements.categoryFilter, elements.typeFilter, elements.statusFilter]
    .forEach((control) => control.addEventListener(control.tagName === "INPUT" ? "input" : "change", applyFilters));
elements.clearFilters.addEventListener("click", () => {
    elements.search.value = "";
    elements.categoryFilter.value = "all";
    elements.typeFilter.value = "all";
    elements.statusFilter.value = "all";
    applyFilters();
    elements.search.focus();
});
elements.cancelDelete.addEventListener("click", () => {
    reportPendingDeletion = null;
    elements.deleteDialog.close();
});
elements.confirmDelete.addEventListener("click", confirmDeletion);
elements.deleteDialog.addEventListener("cancel", () => { reportPendingDeletion = null; });

Promise.all([refreshAccount(), refreshData()]).catch((error) => setConnectionState("error", error.message));

function showAuthMode(mode) {
    const login = mode === "login";
    account.loginForm.hidden = !login; account.registerForm.hidden = login;
    account.loginTab.classList.toggle("active", login); account.registerTab.classList.toggle("active", !login);
    account.message.textContent = "";
}
async function submitAuth(path, body) {
    try {
        const result = await api(path, { method: "POST", body: JSON.stringify(body) });
        currentUser = result.user; await refreshAccount(); account.dialog.close(); await refreshData();
    } catch (error) { account.message.textContent = error.message; account.message.className = "error-message"; }
}
account.button.addEventListener("click", () => account.dialog.showModal());
account.close.addEventListener("click", () => account.dialog.close());
account.loginTab.addEventListener("click", () => showAuthMode("login"));
account.registerTab.addEventListener("click", () => showAuthMode("register"));
account.loginForm.addEventListener("submit", (event) => { event.preventDefault(); submitAuth("/api/auth/login", { email: $("loginEmail").value, password: $("loginPassword").value }); });
account.registerForm.addEventListener("submit", (event) => { event.preventDefault(); submitAuth("/api/auth/register", { name: $("registerName").value, email: $("registerEmail").value, password: $("registerPassword").value }); });
account.logout.addEventListener("click", async () => { await api("/api/auth/logout", { method: "POST" }); currentUser = null; await refreshAccount(); account.dialog.close(); await refreshData(); });

function toggleChat(open) {
    chat.widget.hidden = !open;
    chat.launcher.setAttribute("aria-expanded", String(open));
    if (open) chat.input.focus();
}

function addChatMessage(content, role) {
    const message = document.createElement("div");
    message.className = "chat-message " + (role === "user" ? "user-message" : "assistant-message");
    message.textContent = content;
    chat.messages.appendChild(message);
    chat.messages.scrollTop = chat.messages.scrollHeight;
    return message;
}

async function sendChatMessage(text) {
    const message = text.trim();
    if (!message) return;
    addChatMessage(message, "user");
    chatHistory.push({ role: "user", content: message });
    chat.input.value = "";
    chat.input.disabled = true;
    const typing = addChatMessage("Thinking…", "assistant");
    typing.classList.add("typing-message");

    try {
        const response = await api("/api/chat", {
            method: "POST",
            body: JSON.stringify({ message, history: chatHistory.slice(-6, -1) })
        });
        typing.remove();
        addChatMessage(response.reply, "assistant");
        chatHistory.push({ role: "assistant", content: response.reply });
        chatHistory = chatHistory.slice(-8);
        chat.mode.textContent = response.mode === "ai" ? "AI-powered CampusConnect assistant" : "CampusConnect help assistant · local mode";
    } catch (error) {
        typing.remove();
        addChatMessage("I couldn’t answer just now. Please try again.", "assistant");
    } finally {
        chat.input.disabled = false;
        chat.input.focus();
    }
}

chat.launcher.addEventListener("click", () => toggleChat(chat.widget.hidden));
chat.close.addEventListener("click", () => toggleChat(false));
chat.form.addEventListener("submit", (event) => {
    event.preventDefault();
    sendChatMessage(chat.input.value);
});
document.querySelectorAll("[data-chat-question]").forEach((button) => {
    button.addEventListener("click", () => sendChatMessage(button.dataset.chatQuestion));
});
