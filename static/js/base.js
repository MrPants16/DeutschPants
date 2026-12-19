// Code used on every page.

// ===== CSRF token =====
// The server rejects any POST without this page's token (so other websites can't
// post as you). Every fetch() to this site that isn't a GET gets it as a header.
const CSRF_TOKEN = document.querySelector('meta[name="csrf-token"]')?.content;
const originalFetch = window.fetch.bind(window);
window.fetch = (resource, options = {}) => {
    const method = (options.method || "GET").toUpperCase();
    const url = new URL(resource instanceof Request ? resource.url : resource, window.location.href);
    if (CSRF_TOKEN && method !== "GET" && method !== "HEAD" && url.origin === window.location.origin) {
        const headers = new Headers(options.headers || {});
        headers.set("X-CSRF-Token", CSRF_TOKEN);
        options = { ...options, headers };
    }
    return originalFetch(resource, options);
};

// ===== Buttons and forms: data-action / data-submit / data-confirm =====
// The templates have no onclick="..." (the Content-Security-Policy blocks inline scripts),
// they name the function instead:
//   <button data-action="loadNextCard">             calls loadNextCard(button, event)
//   <button data-action="speak" data-arg="0.6">      calls speak(0.6) (numbers become numbers)
//   <form data-submit="checkVerb">                   calls checkVerb(event) when it's submitted
//   <form data-confirm="Are you sure?">              asks first; Cancel stops the submit
// The functions are the page scripts' top-level functions (so they're on window).
function callAction(name, ...args) {
    const action = window[name];
    if (typeof action !== "function") {
        console.error(`data-action: no function called ${name}`);
        return;
    }
    action(...args);
}

document.addEventListener("click", (event) => {
    const element = event.target.closest("[data-action]");
    if (!element || element.disabled) return;
    if ("arg" in element.dataset) {
        const arg = element.dataset.arg;
        callAction(element.dataset.action, arg !== "" && !isNaN(arg) ? Number(arg) : arg);
    } else {
        callAction(element.dataset.action, element, event);
    }
});

document.addEventListener("submit", (event) => {
    const form = event.target;
    if (form.dataset.confirm && !confirm(form.dataset.confirm)) {
        event.preventDefault();
        return;
    }
    if (form.dataset.submit) callAction(form.dataset.submit, event);
});

// ===== Umlaut buttons (partials/umlaut_buttons.html) =====
// Clicking ä/ö/ü/ß types it into the box named in data-target, at the cursor.
// The ⇧ button (or holding Shift while clicking) types the capital: Ä Ö Ü.

// Keep the cursor in the text box when a button is pressed
document.addEventListener("mousedown", (event) => {
    if (event.target.closest(".umlaut-btn")) event.preventDefault();
});

document.addEventListener("click", (event) => {
    const button = event.target.closest(".umlaut-btn");
    if (!button) return;
    const group = button.closest(".umlaut-buttons");

    // ⇧: switch the letters between small and capital
    if (button.classList.contains("shift")) {
        const capitals = button.classList.toggle("on");
        group.querySelectorAll(".umlaut-btn[data-letter]").forEach((btn) => {
            const letter = btn.dataset.letter;
            btn.textContent = capitals && letter !== "ß" ? letter.toUpperCase() : letter;
        });
        return;
    }

    const box = document.getElementById(group.dataset.target);
    if (!box || box.disabled || box.readOnly) return;

    const capital = event.shiftKey || group.querySelector(".shift.on");
    const letter = capital && button.dataset.letter !== "ß"
        ? button.dataset.letter.toUpperCase()
        : button.dataset.letter;

    // Insert at the cursor (replacing any selected text)
    const start = box.selectionStart ?? box.value.length;
    const end = box.selectionEnd ?? box.value.length;
    box.setRangeText(letter, start, end, "end");
    box.focus();
    box.dispatchEvent(new Event("input", { bubbles: true }));  // e.g. updates the translator's counter
});

// ===== Grammar cheat sheets (partials/grammar_sheet.html) follow the card's level =====
// Rules at the card's level and below are shown; the ones at exactly its level open first.
// No level (e.g. a card without one): the levels picked in Einstellungen.
// Same logic as sheetRules() in app.py, which does it for the first card.
function updateGrammarSheets(level) {
    document.querySelectorAll(".grammar-sheet").forEach((sheet) => {
        const order = sheet.dataset.levels.split(",");
        const index = order.indexOf(level);
        const allowed = index >= 0 ? order.slice(0, index + 1) : sheet.dataset.userLevels.split(",");
        const current = index >= 0 ? level : null;
        // Only re-fold when the level changes, so rules you opened yourself stay open
        // while you work through cards of the same level
        const levelChanged = sheet.dataset.current !== String(current);
        sheet.dataset.current = String(current);
        let anyShown = false;

        sheet.querySelectorAll("details.rule[data-level]").forEach((rule) => {
            const shown = allowed.includes(rule.dataset.level);
            const isCurrent = shown && rule.dataset.level === current;
            rule.hidden = !shown;
            rule.classList.toggle("rule-current", isCurrent);
            if (levelChanged) rule.open = isCurrent;  // open this card's level, fold the rest
            anyShown = anyShown || shown;
        });
        sheet.hidden = !anyShown;

        const tag = sheet.querySelector(".sheet-level");
        if (tag) {
            tag.hidden = !current;
            tag.textContent = `bis ${current}`;
            tag.className = `sheet-level level-tag level-${(current || "").toLowerCase()}`;
        }
    });
}
