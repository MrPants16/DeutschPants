// Fälle quiz: pick the article that fits the gap for the given case.
// Uses the shared card logic in cards.js.

// The sentence with the gap goes on the front of the card
window.cardFront = (card) => card.sentence;

async function guessCase(button) {
    const card = document.getElementById("card");
    const response = await fetch("/api/cases/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: currentCardId(), case: card.dataset.case, guess: button.dataset.article }),
    });
    const result = await response.json();
    if (!response.ok) {
        alert(result.error);
        return;
    }

    // Lock the buttons: right answer green, wrong guess red
    document.querySelectorAll(".case-btn").forEach((btn) => {
        btn.disabled = true;
        if (btn.dataset.article === result.answer) btn.classList.add("right");
        else if (btn === button) btn.classList.add("wrong");
    });

    const text = document.getElementById("feedback-text");
    text.textContent = result.correct ? "Richtig!" : `Falsch: it's ${result.answer}`;
    text.className = `feedback-text ${result.correct ? "right" : "wrong"}`;
    document.getElementById("feedback-sentence").textContent = result.sentence;
    document.getElementById("feedback-note").textContent = result.note;
    document.getElementById("feedback").hidden = false;

    setConfidence(result.confidence);
    document.getElementById("next-btn").focus();
}

// New card: show its case and English, reset the buttons
window.onNewCard = (card) => {
    document.getElementById("card").dataset.case = card.case;
    document.getElementById("case-label").textContent = card.case;
    document.getElementById("case-english").textContent = card.sentence_en;
    document.querySelectorAll(".case-btn").forEach((btn) => {
        btn.disabled = false;
        btn.classList.remove("right", "wrong");
    });
    document.getElementById("feedback").hidden = true;
};
