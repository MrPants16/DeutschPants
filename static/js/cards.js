// Shared logic for every flash card game.
//
// A game page needs one element with id="card" and these attributes:
//   data-id        id of the word currently shown
//   data-next-url  API that returns the next word as JSON (e.g. /api/words/next)
// and inside it: #card-front and #card-confidence.
// Optional: #card-back (hidden answer) + #show-btn, and rating buttons that
// call rateWord(1..5) (sends to /api/words/confidence).
//
// A game can customise things by defining these in its own JS:
//   window.cardFront(word) / window.cardBack(word)  what goes on each side
//                                                   (default: German / English)
//   window.onNewCard(word)                          runs after a new card loads

function getFront(word) {
    return window.cardFront ? window.cardFront(word) : word.german;
}

function getBack(word) {
    return window.cardBack ? window.cardBack(word) : word.english;
}

// Reveal the answer for the current card
function showAnswer() {
    document.getElementById("card-back").hidden = false;
    document.getElementById("show-btn").hidden = true;
}

// Hide the answer again (used when a new card loads)
function hideAnswer() {
    const back = document.getElementById("card-back");
    const showBtn = document.getElementById("show-btn");
    if (back) back.hidden = true;
    if (showBtn) showBtn.hidden = false;
}

// Id of the card currently shown
function currentCardId() {
    return Number(document.getElementById("card").dataset.id);
}

// Show a new confidence value on the card
function setConfidence(value) {
    document.getElementById("card-confidence").textContent = value;
}

// Send a 1-5 rating for the current card, then load the next card
async function rateWord(rating) {
    const id = currentCardId();

    const response = await fetch("/api/words/confidence", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: id, rating: rating }),
    });

    if (!response.ok) {
        const data = await response.json();
        alert(data.error);
        return;
    }

    await loadNextCard();
}

// Ask the server for the next word (skipping the current one) and show it
async function loadNextCard() {
    // In a Heute lernen session, the next card may be in a different quiz
    if (document.body.dataset.daily) {
        window.location.href = "/daily/next";
        return;
    }

    const card = document.getElementById("card");
    const response = await fetch(`${card.dataset.nextUrl}?exclude=${currentCardId()}`);
    const word = await response.json();

    if (!response.ok) {
        alert(word.error);
        return;
    }

    card.dataset.id = word.id;
    document.getElementById("card-front").textContent = getFront(word);
    const back = document.getElementById("card-back");
    if (back) back.textContent = getBack(word);
    setConfidence(word.confidence);
    hideAnswer();

    if (window.onNewCard) window.onNewCard(word);
    if (window.updateGrammarSheets) window.updateGrammarSheets(word.level);  // cheat sheet follows the card's level
}
