// Grammatik page: switch levels (A1 / A2 / B1) on and off.
// Logged in: the page starts with the levels from your Einstellungen every visit; toggling
// changes what you see now, but not your settings.
// Guests: which levels are hidden is remembered in this browser only.

const HIDDEN_KEY = "grammar-hidden-levels";

const levelFilter = document.getElementById("level-filter");
const allLevels = [...levelFilter.querySelectorAll("button[data-level]")].map((b) => b.dataset.level);
const profileLevels = levelFilter.dataset.profileLevels;  // undefined for guests

// Logged-in users: hidden levels kept in memory, starting from the profile's levels
let sessionHidden = profileLevels === undefined
    ? null
    : allLevels.filter((level) => !profileLevels.split(",").includes(level));

function loadHidden() {
    if (sessionHidden !== null) return sessionHidden;
    try {
        return JSON.parse(localStorage.getItem(HIDDEN_KEY)) || [];
    } catch {
        return [];
    }
}

function saveHidden(hidden) {
    if (sessionHidden !== null) {
        sessionHidden = hidden;
        return;
    }
    try {
        localStorage.setItem(HIDDEN_KEY, JSON.stringify(hidden));
    } catch {
        // private window etc.: the filter just won't be remembered
    }
}

// Hide rules (and their contents links) whose level is switched off
function applyGrammarFilter() {
    const hidden = loadHidden();
    document.querySelectorAll("#level-filter button").forEach((b) => {
        b.classList.toggle("active", !hidden.includes(b.dataset.level));
    });
    document.querySelectorAll(".rule-card[data-level], .grammar-toc li[data-level]").forEach((el) => {
        el.hidden = hidden.includes(el.dataset.level);
    });
    // Hide a group heading when every rule under it is hidden
    document.querySelectorAll(".group-title[data-group]").forEach((title) => {
        let el = title.nextElementSibling;
        let anyVisible = false;
        while (el && el.classList.contains("rule-card")) {
            if (!el.hidden) anyVisible = true;
            el = el.nextElementSibling;
        }
        title.hidden = !anyVisible;
    });
}

function toggleGrammarLevel(button) {
    const level = button.dataset.level;
    const hidden = loadHidden();
    const next = hidden.includes(level) ? hidden.filter((l) => l !== level) : [...hidden, level];
    saveHidden(next);
    applyGrammarFilter();
}

applyGrammarFilter();
