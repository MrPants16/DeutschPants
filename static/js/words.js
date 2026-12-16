// Alle Wörter: the level filter buttons, and "Show more" under each table.
// The filter starts with the levels from your settings (all levels for guests).

const ROW_LIMIT = 20;
const filter = document.getElementById("level-filter");
const shownLevels = new Set(filter.dataset.active.split(",").filter(Boolean));

// Show only rows at the chosen levels: the first ROW_LIMIT of them unless expanded
function updateTable(table) {
    const rows = [...table.querySelectorAll("tbody tr")];
    const matching = rows.filter((row) => shownLevels.has(row.dataset.level));
    const expanded = table.dataset.expanded === "true";

    rows.forEach((row) => { row.hidden = true; });
    matching.forEach((row, i) => { row.hidden = !expanded && i >= ROW_LIMIT; });

    // The heading's count, and an "empty" note instead of an empty table
    const heading = table.previousElementSibling.previousElementSibling;
    heading.querySelector(".row-count").textContent = matching.length;
    table.previousElementSibling.hidden = matching.length > 0;
    table.hidden = matching.length === 0;

    const button = table.nextElementSibling;
    button.hidden = matching.length <= ROW_LIMIT;
    button.textContent = expanded ? "Show less" : `Show more (${matching.length - ROW_LIMIT} more)`;
}

const tables = [...document.querySelectorAll(".words-table")];

// A Show more button under every table
tables.forEach((table) => {
    const button = document.createElement("button");
    button.className = "show-more-btn";
    button.addEventListener("click", () => {
        const expanding = table.dataset.expanded !== "true";
        table.dataset.expanded = expanding;
        updateTable(table);
        // When collapsing, jump back to the table so you don't lose your place
        if (!expanding) table.scrollIntoView({ block: "start" });
    });
    table.after(button);
});

function updateAll() {
    filter.querySelectorAll("button").forEach((b) => b.classList.toggle("off", !shownLevels.has(b.dataset.level)));
    tables.forEach(updateTable);
}

filter.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-level]");
    if (!button) return;
    const level = button.dataset.level;
    if (shownLevels.has(level)) {
        if (shownLevels.size === 1) return;  // keep at least one level on
        shownLevels.delete(level);
    } else {
        shownLevels.add(level);
    }
    updateAll();
});

updateAll();
