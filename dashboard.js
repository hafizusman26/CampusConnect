const dashboardState = { items: [], matches: [] };
const byId = (id) => document.getElementById(id);

async function dashboardApi(path) {
    const response = await fetch(path);
    if (!response.ok) throw new Error("Could not load dashboard data");
    return response.json();
}

function textElement(tag, className, content) {
    const element = document.createElement(tag);
    element.className = className;
    element.textContent = content;
    return element;
}

function statusLabel(value) {
    return value.charAt(0).toUpperCase() + value.slice(1);
}

function renderMetrics() {
    const lost = dashboardState.items.filter((item) => item.reportType === "lost").length;
    const found = dashboardState.items.filter((item) => item.reportType === "found").length;
    const matched = dashboardState.items.filter((item) => item.reportType === "lost" && item.status === "matched").length;
    const returned = dashboardState.items.filter((item) => item.reportType === "lost" && item.status === "returned").length;
    const open = dashboardState.items.filter((item) => item.status === "open").length;
    const resolved = matched + returned;
    const recovery = lost ? Math.round((resolved / lost) * 100) : 0;

    byId("dashboardLost").textContent = lost;
    byId("dashboardFound").textContent = found;
    byId("dashboardMatched").textContent = matched;
    byId("dashboardReturned").textContent = returned;
    byId("recoveryRate").textContent = recovery + "%";
    byId("pipelineOpen").textContent = open + " waiting for a match";
    byId("pipelineMatched").textContent = matched + " being verified";
    byId("pipelineReturned").textContent = returned + " successfully returned";
    byId("navMatchCount").textContent = dashboardState.matches.length;
    document.querySelector(".recovery-ring").style.setProperty("--progress", recovery * 3.6 + "deg");
}

function renderReports() {
    const container = byId("dashboardReports");
    container.querySelectorAll(".dashboard-report").forEach((report) => report.remove());
    const search = byId("dashboardSearch").value.trim().toLowerCase();
    const type = byId("dashboardType").value;
    const status = byId("dashboardStatus").value;
    const filtered = dashboardState.items.filter((item) => {
        const haystack = [item.itemName, item.category, item.location, item.description].join(" ").toLowerCase();
        return haystack.includes(search)
            && (type === "all" || item.reportType === type)
            && (status === "all" || item.status === status);
    }).slice(0, 8);

    byId("dashboardEmpty").style.display = filtered.length ? "none" : "block";
    filtered.forEach((item) => {
        const report = document.createElement("article");
        report.className = "dashboard-report";
        const icon = textElement("span", "report-icon " + item.reportType, item.reportType === "lost" ? "!" : "✓");
        const info = document.createElement("div");
        info.className = "report-info";
        info.append(textElement("strong", "", item.itemName), textElement("small", "", item.category + " · " + item.location));
        const meta = document.createElement("div");
        meta.className = "report-meta";
        meta.append(textElement("span", "status " + item.status, statusLabel(item.status)), textElement("time", "", new Date(item.eventDate + "T00:00:00").toLocaleDateString()));
        report.append(icon, info, meta);
        container.appendChild(report);
    });
}

function renderMatches() {
    const container = byId("dashboardMatches");
    container.querySelectorAll(".dashboard-match").forEach((match) => match.remove());
    byId("dashboardNoMatches").style.display = dashboardState.matches.length ? "none" : "block";
    dashboardState.matches.slice(0, 4).forEach((suggestion) => {
        const match = document.createElement("article");
        match.className = "dashboard-match";
        const score = textElement("strong", "match-percent", suggestion.score + "%");
        const names = document.createElement("div");
        names.append(
            textElement("strong", "", suggestion.lostItem.itemName + " ↔ " + suggestion.foundItem.itemName),
            textElement("small", "", suggestion.reasons.slice(0, 2).join(" · "))
        );
        match.append(score, names);
        container.appendChild(match);
    });
}

async function loadDashboard() {
    try {
        byId("databaseState").textContent = "Updating…";
        const [allItems, dashboardStateMatches, notifications] = await Promise.all([
            dashboardApi("/api/items"), dashboardApi("/api/matches"), dashboardApi("/api/notifications")
        ]);
        dashboardState.items = allItems.filter((item) => item.isOwner);
        dashboardState.matches = dashboardStateMatches;
        renderMetrics();
        renderReports();
        renderMatches();
        const inbox = byId("notifications");
        inbox.replaceChildren(...(notifications.length ? notifications.map(note => {
            const article = document.createElement("article"); article.className = "dashboard-report";
            article.append(textElement("span", "report-icon found", "i"), textElement("div", "report-info", note.message));
            if (!note.isRead) article.addEventListener("click", async () => { await fetch(`/api/notifications/${note.id}`, {method:"PATCH"}); article.style.opacity = ".65"; });
            return article;
        }) : [textElement("p", "empty-state", "No notifications yet.")]));
        byId("databaseState").textContent = "● Database connected";
        byId("databaseState").classList.add("connected");
    } catch (error) {
        byId("databaseState").textContent = "Database unavailable";
        byId("databaseState").classList.add("error");
    }
}

["dashboardSearch", "dashboardType", "dashboardStatus"].forEach((id) => {
    byId(id).addEventListener(id === "dashboardSearch" ? "input" : "change", renderReports);
});

byId("menuButton").addEventListener("click", () => {
    const open = byId("sidebar").classList.toggle("open");
    byId("menuButton").setAttribute("aria-expanded", String(open));
});

document.querySelectorAll(".sidebar nav a").forEach((link) => {
    link.addEventListener("click", () => byId("sidebar").classList.remove("open"));
});

loadDashboard();
