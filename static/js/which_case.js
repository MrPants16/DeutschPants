// Welcher Fall? quiz: which of the 4 cases is the highlighted phrase in?
// Uses the shared card logic in cards.js.

// cards.js puts this plain text on the front; onNewCard then adds the highlight
window.cardFront = (card) => card.plain;

async function guessWhichCase(button) {
    const response = await fetch("/api/which-case/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: currentCardId(), guess: button.dataset.case }),
    });
    const result = await response.json();
    if (!response.ok) {
        alert(result.error);
        return;
    }

    // Lock the buttons: right answer green, wrong guess red
    document.querySelectorAll(".case-name-btn").forEach((btn) => {
        btn.disabled = true;
        if (btn.dataset.case === result.answer) btn.classList.add("right");
        else if (btn === button) btn.classList.add("wrong");
    });

    const text = document.getElementById("feedback-text");
    text.textContent = result.correct ? "Richtig!" : `Falsch: it's ${result.answer}`;
    text.className = `feedback-text ${result.correct ? "right" : "wrong"}`;
    document.getElementById("feedback-reason").textContent = result.reason;
    document.getElementById("feedback").hidden = false;

    setConfidence(result.confidence);
    document.getElementById("next-btn").focus();
}

// New card: rebuild the sentence with the phrase highlighted, reset the buttons
window.onNewCard = (card) => {
    const mark = document.createElement("mark");
    mark.className = "case-phrase";
    mark.textContent = card.phrase;
    document.getElementById("card-front").replaceChildren(card.before, mark, card.after);
    document.getElementById("case-english").textContent = card.english;

    document.querySelectorAll(".case-name-btn").forEach((btn) => {
        btn.disabled = false;
        btn.classList.remove("right", "wrong");
    });
    document.getElementById("feedback").hidden = true;
};
