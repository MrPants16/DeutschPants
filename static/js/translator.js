// Übersetzer page: translate free text German <-> English through DeepL (via /api/translator).

const LANGS = {
    "de-en": { from: "Deutsch", to: "English", fromCode: "de", toCode: "en", placeholder: "Text auf Deutsch eingeben..." },
    "en-de": { from: "English", to: "Deutsch", fromCode: "en", toCode: "de", placeholder: "Type English text..." },
};

let direction = "de-en";

const input = document.getElementById("translator-input");
const output = document.getElementById("translator-output");
const status = document.getElementById("translator-status");

// Show the current direction in the labels, placeholder and spell-check language
function showDirection() {
    const lang = LANGS[direction];
    document.getElementById("from-lang").textContent = lang.from;
    document.getElementById("to-lang").textContent = lang.to;
    input.placeholder = lang.placeholder;
    input.lang = lang.fromCode;
    output.lang = lang.toCode;
}

// Flip the direction; the last translation becomes the new text to translate
function swapDirection() {
    direction = direction === "de-en" ? "en-de" : "de-en";
    if (output.value) {
        input.value = output.value;
        output.value = "";
        updateCount();
    }
    showDirection();
    input.focus();
}

function updateCount() {
    document.getElementById("char-count").textContent = `${input.value.length} / ${input.maxLength}`;
}

function clearTranslator() {
    input.value = "";
    output.value = "";
    status.textContent = "";
    updateCount();
    input.focus();
}

async function copyTranslation() {
    if (!output.value) return;
    try {
        await navigator.clipboard.writeText(output.value);
        status.textContent = "Copied!";
    } catch {
        output.select();  // clipboard blocked: select it so Ctrl+C works
        status.textContent = "Press Ctrl+C to copy";
    }
}

async function translateText() {
    const text = input.value.trim();
    if (!text) {
        input.focus();
        return;
    }

    const button = document.getElementById("translate-btn");
    button.disabled = true;
    button.textContent = "Übersetze...";
    status.textContent = "";

    try {
        const response = await fetch("/api/translator", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ text: text, direction: direction }),
        });
        const result = await response.json();
        if (response.ok) {
            output.value = result.translation;
        } else {
            status.textContent = result.error;
        }
    } catch {
        status.textContent = "Could not reach the server.";
    } finally {
        button.disabled = false;
        button.textContent = "Übersetzen";
    }
}

input.addEventListener("input", updateCount);
// Ctrl+Enter (or Cmd+Enter on a Mac) translates
input.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) {
        event.preventDefault();
        translateText();
    }
});

showDirection();
updateCount();
