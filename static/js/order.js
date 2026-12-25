// Satzbau quiz: click the shuffled words to build the German sentence in order.
// Uses the shared card logic in cards.js.

// The English sentence goes on the front of the card
window.cardFront = (card) => card.english;

const pool = () => document.getElementById("tile-pool");
const answer = () => document.getElementById("tile-answer");

// Clicking a tile moves it between the pool and the answer line
document.addEventListener("click", (event) => {
    const tile = event.target.closest(".tile");
    if (!tile || tile.disabled) return;
    (tile.parentElement.id === "tile-pool" ? answer() : pool()).appendChild(tile);
});

// Put every placed tile back in the pool
function resetTiles() {
    [...answer().children].forEach((tile) => pool().appendChild(tile));
}

function setTiles(words) {
    answer().replaceChildren();
    pool().replaceChildren(...words.map((word) => {
        const tile = document.createElement("button");
        tile.type = "button";
        tile.className = "tile";
        tile.textContent = word;
        return tile;
    }));
}

async function checkOrder() {
    const words = [...answer().children].map((tile) => tile.textContent);
    if (pool().children.length) {
        alert("Use every word first.");
        return;
    }

    const response = await fetch("/api/order/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: currentCardId(), answer: words.join(" ") }),
    });
    const result = await response.json();
    if (!response.ok) {
        alert(result.error);
        return;
    }

    const text = document.getElementById("feedback-text");
    const nextBtn = document.getElementById("next-btn");
    if (result.almost) {
        // Nearly right: one more try. The tiles stay movable, the answer stays hidden,
        // nothing is saved yet; the server marks the next check of this card either way.
        answer().classList.add("almost");
        text.textContent = result.hint;
        text.className = "feedback-text almost";
        document.getElementById("feedback-german").textContent = "";
        nextBtn.hidden = true;  // use the try first
        document.getElementById("feedback").hidden = false;
        return;
    }
    nextBtn.hidden = false;
    answer().classList.remove("almost");

    // Lock the tiles and show the result
    document.querySelectorAll(".tile").forEach((tile) => (tile.disabled = true));
    answer().classList.add(result.correct ? "right" : "wrong");
    document.getElementById("order-actions").hidden = true;

    text.textContent = result.correct ? "Richtig!" : "Falsch";
    text.className = `feedback-text ${result.correct ? "right" : "wrong"}`;
    document.getElementById("feedback-german").textContent = `Answer: ${result.answer_display}`;
    document.getElementById("feedback").hidden = false;

    setConfidence(result.confidence);
    document.getElementById("next-btn").focus();
}

// New card: new tiles, clear the result
window.onNewCard = (card) => {
    setTiles(card.tiles);
    answer().classList.remove("right", "wrong", "almost");
    document.getElementById("order-actions").hidden = false;
    document.getElementById("feedback").hidden = true;
    document.getElementById("next-btn").hidden = false;
};
