// Hören quiz: the browser reads a German sentence aloud (Web Speech API,
// built into Chrome, Edge, Firefox and Safari; no API key), you type what you hear.
// Typing and checking is handled by translate.js.

let germanVoice = null;

// Pick a German voice once the browser has loaded its voice list
function findGermanVoice() {
    if (!("speechSynthesis" in window)) {
        showListenWarning("This browser can't read text aloud.");
        return;
    }
    const voices = speechSynthesis.getVoices();
    if (!voices.length) return;  // not loaded yet; "voiceschanged" will call again
    germanVoice = voices.find((v) => v.lang === "de-DE") || voices.find((v) => v.lang.startsWith("de"));
    showListenWarning(germanVoice ? "" :
        "No German voice is installed, so it will sound wrong. Add German speech in your " +
        "system settings (Windows: Settings > Time & language > Speech).");
}

function showListenWarning(message) {
    const el = document.getElementById("listen-warning");
    if (!el) return;
    el.textContent = message;
    el.hidden = !message;
}

// Read the current sentence aloud. rate 1 = normal, 0.6 = slow
function speak(rate = 1) {
    const text = document.getElementById("listen-text")?.textContent;
    if (!text || !("speechSynthesis" in window)) return;
    speechSynthesis.cancel();  // stop anything still playing
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = "de-DE";
    if (germanVoice) utterance.voice = germanVoice;
    utterance.rate = rate;
    speechSynthesis.speak(utterance);
    document.getElementById("translate-input")?.focus();
}

// Skip this card without answering (confidence stays the same).
// In a Heute lernen session the server adds a card from another quiz to the end instead.
function skipListen() {
    speechSynthesis?.cancel();
    const answered = !document.getElementById("feedback").hidden;
    if (document.body.dataset.daily && !answered) {
        window.location.href = "/daily/skip";
    } else {
        loadNextCard();  // already answered, or not in a session: just go on
    }
}

// New card: swap in the new sentence and play it straight away
window.afterNewCard = (word) => {
    document.getElementById("listen-text").textContent = word.german;
    speak(1);
};

if ("speechSynthesis" in window) {
    speechSynthesis.addEventListener("voiceschanged", findGermanVoice);
}
findGermanVoice();
